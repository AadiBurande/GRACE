"""
Vector search tool — semantic similarity search over chunks.

Phase 3 upgrade: section boosting for risk-factor questions.
When the question is about risk factors/disclosures, a second
ChromaDB query filtered to 'Item 1A Risk Factors' is merged in,
ensuring relevant chunks are not displaced by general context.

query + top_k + filters → chunks + confidence, every result
carries full chunk metadata and provenance.
"""

from __future__ import annotations

import json
import re
import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config.settings import settings
from app.llm.provider import get_embedder, get_llm_provider
from app.models.retrieval import SourceReference, ToolName, ToolResult
from app.tools.leadership_query import companies_in
from app.utils.logging import get_logger
from app.vector.reranker import rerank_scores, reranker_enabled
from app.vector.chroma_client import chroma_client

logger = get_logger(__name__)

DEFAULT_TOP_K = 12
MAX_TOP_K = 20
# Fewest chunks per company when a question names several (comparisons)
MIN_PER_COMPANY_K = 4
# How far a hit may be widened (each side) to reach whole sentences
SENTENCE_EXPAND_CHARS = 300
# Characters of each chunk shown in the tool output
CHUNK_PREVIEW_CHARS = 1200

# Keywords that indicate a risk-factor / disclosure question
RISK_SECTION_GROUP = "Item 1A"       # section_group of settings.retrieval_risk_section
_RISK_KEYWORDS = (
    "risk factor", "risk", "disclose", "disclosure",
    "dependence", "concentration", "manufacturer", "supplier",
    "foundry", "supply chain",
)
_TEN_K_CUES = (
    "10-k", "10k", "annual report", "risk factor", "risk", "supplier", "manufacturer",
    # Reported financials live in the 10-K
    "revenue", "net sales", "net income", "earnings", "gross margin", "operating income",
    "cash flow", "per share", "fiscal",
)
# "the 2026 proxy statement", "its 2025 10-K", "filed in 2025" name the FILING year;
# any other year ("revenue in 2025", "fiscal 2025") names the fiscal year reported
_FILING_YEAR = re.compile(
    r"\b(20\d\d)\s+(10-?k|proxy|def\s*14a|annual report|filing)|\bfiled (?:in )?(20\d\d)", re.IGNORECASE
)
_YEAR = re.compile(r"\b(20\d\d)\b")
# Analyst-style questions ("why / how / what strategy…") that filings answer in other words
_NARRATIVE_Q = re.compile(
    r"\b(why|how(?!\s+(?:much|many|long|old|big|large))|strateg\w*|decisions?|approach|advantages?|"
    r"positioned|position|describe|explain|"
    r"drivers?|enabled|allowed|reasons?)\b",
    re.IGNORECASE,
)


async def filing_language_passage(question: str) -> str:
    """Two or three sentences in 10-K language that would answer the question (HyDE-style).

    Only used to find matching passages — never shown or cited. Empty on failure.
    """
    try:
        text = await get_llm_provider().generate(
            prompt=(
                f"Question about a company's SEC filings: {question}\n\n"
                "Write 2-3 sentences the way the company's annual report (Form 10-K) would state the "
                "answer, in its formal first-person style (\"We…\", \"Our…\"). Use generic wording "
                "where you are unsure of specifics. Output only the sentences."
            ),
            temperature=0.0,
            max_tokens=150,
        )
    except Exception as e:
        logger.warning("query_expansion_failed", error=str(e))
        return ""
    return text.strip()[:800]

_MANIFEST = Path(__file__).resolve().parents[3] / "data" / "metadata" / "manifest.json"
_SENTENCE_END = re.compile(r"[.!?][\"”’)]?(?=\s|$)")


@lru_cache(maxsize=1)
def _manifest_documents() -> tuple[tuple[str, str, str, str, str], ...]:
    """(document_id, ticker, filing_type, filing_date, period_of_report) for every filing."""
    try:
        records = json.loads(_MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ()
    return tuple(
        (r["document_id"], r["ticker"], r.get("filing_type", ""), r.get("filing_date", ""),
         r.get("period_of_report") or "")
        for r in records
    )


def company_documents(tickers: List[str], filing_type: Optional[str] = None, question: str = "") -> List[str]:
    """Indexed filings of the given companies (optionally one filing type), from the manifest.

    Years in the question narrow the filings, per company, when that leaves any:
    "2026 proxy" / "2025 10-K" / "filed in 2025" match the filing date; other years
    ("revenue in 2025", "fiscal 2026") match the 10-K's fiscal-year end (period of
    report) — Intel's 2025 figures are in the 10-K filed in January 2026. Proxies
    are kept for fiscal-year questions (they report the prior fiscal year).
    """
    docs = [
        d for d in _manifest_documents()
        if d[1] in tickers and (not filing_type or d[2] == filing_type)
    ]
    named = list(_FILING_YEAR.finditer(question))
    filing_years = {m.group(1) or m.group(3) for m in named}
    # "the 2026 proxy" also names the filing type
    named_types = {
        "DEF-14A" if re.match(r"proxy|def", m.group(2), re.IGNORECASE) else "10-K"
        for m in named if m.group(2) and m.group(2).lower() != "filing"
    }
    fiscal_years = set() if filing_years else set(_YEAR.findall(question))

    def matches(d: tuple[str, str, str, str, str]) -> bool:
        if filing_years:
            return d[3][:4] in filing_years and (not named_types or d[2] in named_types)
        if d[2] != "10-K":
            return True
        return bool(d[4]) and d[4][:4] in fiscal_years

    if filing_years or fiscal_years:
        narrowed = []
        for ticker in tickers:
            own = [d for d in docs if d[1] == ticker]
            kept = [d for d in own if matches(d)]
            narrowed += kept or own
        docs = narrowed
    return [d[0] for d in docs]


@lru_cache(maxsize=16)
def _parent_texts(document_id: str) -> Dict[str, str]:
    """parent_chunk_id → text for one filing (parents live on disk, only children are embedded)."""
    path = settings.data_path / "chunks" / document_id / "chunks.json"
    try:
        chunks = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {c["chunk_id"]: c["text"] for c in chunks if c.get("is_parent")}


def expand_to_sentences(child: str, parent: str, max_extra: int = SENTENCE_EXPAND_CHARS) -> str:
    """The child chunk widened, using its parent's text, to start and end on sentence boundaries.

    Child chunks are fixed-size windows that begin and end mid-sentence; the
    scorer, synthesis and claim validator all read them better as whole
    sentences. Widening is bounded so the tool output stays inside num_ctx.
    """
    pos = parent.find(child[:200])
    if pos < 0:
        return child
    end = pos + len(child)

    start = pos
    if pos > 0:
        head = parent[max(0, pos - max_extra):pos]
        ends = list(_SENTENCE_END.finditer(head))
        if ends:
            start = pos - len(head) + ends[-1].end()
        elif pos <= max_extra:
            start = 0  # the parent itself starts the sentence

    stop = end
    if not _SENTENCE_END.search(child.rstrip()[-2:] + " "):
        m = _SENTENCE_END.search(parent, end, min(len(parent), end + max_extra))
        if m:
            stop = m.end()

    return parent[start:stop].strip()


def _build_where_filter(
    company: Optional[str] = None,
    document_id: Optional[str] = None,
    section: Optional[str] = None,
    filing_type: Optional[str] = None,
    matched_doc_ids: Optional[List[str]] = None,
    exclude_sections: Optional[List[str]] = None,
    section_groups: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Build a ChromaDB metadata where-filter from optional parameters.

    Combines multiple filters with $and logic.
    """
    conditions: List[Dict[str, Any]] = []

    if matched_doc_ids:
        if len(matched_doc_ids) == 1:
            conditions.append({"document_id": {"$eq": matched_doc_ids[0]}})
        elif len(matched_doc_ids) > 1:
            conditions.append({"document_id": {"$in": matched_doc_ids}})
    elif document_id:
        conditions.append({"document_id": {"$eq": document_id}})

    if filing_type:
        conditions.append({"filing_type": {"$eq": filing_type}})
    if section:
        conditions.append({"section": {"$eq": section}})
    if exclude_sections:
        for exc in exclude_sections:
            conditions.append({"section": {"$ne": exc}})
    if section_groups:
        conditions.append({"section_group": {"$in": list(section_groups)}})

    if not conditions:
        return None
    if len(conditions) == 1:
        return conditions[0]
    return {"$and": conditions}


def _results_to_text(
    documents: List[str],
    metadatas: List[Dict[str, Any]],
    distances: List[float],
) -> str:
    """Convert ChromaDB query results into a readable text summary."""
    if not documents:
        return "No relevant chunks found in the vector store."

    lines = [f"Found {len(documents)} relevant chunk(s):\n"]
    for i, (doc, meta, dist) in enumerate(zip(documents, metadatas, distances), 1):
        similarity = max(0.0, 1.0 - dist)  # Cosine distance → similarity
        doc_id = meta.get("document_id", "?")
        section = meta.get("section", "?")
        page_start = meta.get("page_start", 0)
        page_end = meta.get("page_end", 0)

        header = f"  [{i}] (similarity={similarity:.2f}) {doc_id} | {section} | pages {page_start}-{page_end}"
        text_preview = doc[:CHUNK_PREVIEW_CHARS] + "..." if len(doc) > CHUNK_PREVIEW_CHARS else doc
        lines.append(header)
        lines.append(f"      {text_preview}")
        lines.append("")

    return "\n".join(lines)


def _extract_source_refs(
    metadatas: List[Dict[str, Any]],
    ids: List[str],
) -> List[SourceReference]:
    """Build SourceReference records from chunk metadata."""
    refs = []
    for meta, chunk_id in zip(metadatas, ids):
        refs.append(
            SourceReference(
                source_type="text_chunk",
                document_id=meta.get("document_id", ""),
                page=meta.get("page_start", 0),
                chunk_id=chunk_id,
                filing_type=meta.get("filing_type", ""),
            )
        )
    return refs


def _get_parent_context(metadatas: List[Dict[str, Any]]) -> Dict[str, str]:
    """parent_chunk_id → parent text for the parents of the retrieved chunks."""
    parent_map: Dict[str, str] = {}
    for meta in metadatas:
        pid, doc = meta.get("parent_chunk_id", ""), meta.get("document_id", "")
        if pid and doc and pid not in parent_map:
            text = _parent_texts(doc).get(pid)
            if text:
                parent_map[pid] = text
    return parent_map


def _query(collection: Any, embedding: List[float], where: Optional[Dict[str, Any]], n: int) -> Dict[str, list]:
    kwargs: Dict[str, Any] = {
        "query_embeddings": [embedding],
        "n_results": n,
        "include": ["documents", "metadatas", "distances"],
    }
    if where:
        kwargs["where"] = where
    r = collection.query(**kwargs)
    return {k: list((r.get(k) or [[]])[0]) for k in ("documents", "metadatas", "distances", "ids")}


async def _rerank_hits(
    question: str,
    documents: List[str],
    metadatas: List[Dict[str, Any]],
    distances: List[float],
    ids: List[str],
    tickers: List[str],
) -> tuple[List[str], List[Dict[str, Any]], List[float], List[str]]:
    """Keep the RERANK_TOP_N chunks the cross-encoder scores highest.

    With several companies, each keeps its share (as in retrieval), so a
    comparison never loses one side. Distances become 1 - rerank score, so
    downstream ordering (synthesis keeps the most "similar" items) follows
    the reranker.
    """
    scores = await rerank_scores(question, documents)
    groups: Dict[str, List[int]] = {}
    for i, meta in enumerate(metadatas):
        key = "all"
        if len(tickers) > 1:
            parts = (meta.get("document_id") or "").split("-")
            key = parts[1] if len(parts) > 2 else "other"
        groups.setdefault(key, []).append(i)
    n = settings.rerank_top_n
    per_group = n if len(groups) == 1 else max(MIN_PER_COMPANY_K, n // len(groups))
    keep: List[int] = []
    for members in groups.values():
        keep += sorted(members, key=lambda i: scores[i], reverse=True)[:per_group]
    keep.sort(key=lambda i: scores[i], reverse=True)
    return ([documents[i] for i in keep], [metadatas[i] for i in keep],
            [round(1.0 - scores[i], 4) for i in keep], [ids[i] for i in keep])


async def run_vector_search(
    question: str,
    top_k: int = DEFAULT_TOP_K,
    company: Optional[str] = None,
    document_id: Optional[str] = None,
    section: Optional[str] = None,
    filing_type: Optional[str] = None,
    expand_parents: bool = True,
    context: str = "",
    expand_query: Optional[bool] = None,
    sections: Optional[List[str]] = None,
) -> ToolResult:
    """Execute a vector similarity search.

    sections: 10-K section groups ("Item 1", "Item 1A", "Item 7", "Item 8") the planner chose
    for this sub-question. Candidates from those sections join the pool before reranking; the
    reranker still picks the final passages, so a better passage elsewhere is not lost.

    Pipeline: question → embed → ChromaDB query → parent expansion → ToolResult

    expand_query: also search with a passage written in filing language
    (None = automatically for "why / how / strategy" questions).

    Args:
        question: The query text to search for
        top_k: Number of results to retrieve (capped at MAX_TOP_K)
        company: Optional company filter
        document_id: Optional document_id filter
        section: Optional section filter (e.g., "Item 7 MD&A")
        filing_type: Optional filing type filter (e.g., "10-K")
        expand_parents: Whether to fetch parent chunks for context
        context: Optional context from prior sub-questions (prepended to query)

    Returns:
        ToolResult with content, source_refs, confidence, and latency
    """
    start_time = time.time()

    try:
        # Clamp top_k
        top_k = min(top_k, MAX_TOP_K)

        # Companies the search is about: an explicit company, else those the
        # question names, else the first one prior findings name
        tickers = companies_in(company) if company else []
        tickers = tickers or companies_in(question) or companies_in(context)[:1]

        matched_doc_ids: Optional[List[str]] = None
        target_filing_type = filing_type
        # No section exclusions: section labels come from a heuristic splitter and are
        # often wrong (Intel's MD&A revenue tables are labelled "Preamble"), so
        # excluding "Preamble" dropped the very chunks revenue questions need
        target_exclude_sections = None

        if tickers and not document_id:
            # 10-K / risk / supplier questions search the annual reports only
            q_lower = f"{question} {context}".lower()
            if any(w in q_lower for w in _TEN_K_CUES):
                target_filing_type = target_filing_type or "10-K"
            matched_doc_ids = company_documents(tickers, target_filing_type, question) or None

        # Build query text — incorporate prior context and add section hints for better retrieval
        query_text = question

        # For risk factor / disclosure questions, append section hints to improve retrieval targeting.
        question_lower = question.lower()
        if any(kw in question_lower for kw in ("risk factor", "disclose", "disclosure", "dependence", "concentration", "manufacturer", "supplier")):
            query_text = (
                f"{question}\n"
                f"supply chain concentration risk factors suppliers manufacturers foundries dependence"
            )
        elif context:
            query_text = f"{context}\n\n{question}"

        # 1. Generate embedding for the query (plus a filing-language passage when expanding)
        llm = get_embedder()
        if expand_query is None:
            expand_query = settings.retrieval_query_expansion and bool(_NARRATIVE_Q.search(question))
        passage = await filing_language_passage(question) if expand_query else ""
        texts = [settings.embed_query_prefix + query_text]
        if passage:
            texts.append(settings.embed_document_prefix + passage)
        embeddings = await llm.embed(texts)
        query_embedding = embeddings[0]

        if not query_embedding:
            raise ValueError("Failed to generate query embedding")

        # 2-3. Query ChromaDB — one query per company when several are named,
        # so a comparison gets evidence for each of them
        collection = chroma_client.get_or_create_collection()
        groups: List[Optional[List[str]]] = [matched_doc_ids]
        if matched_doc_ids and len(tickers) > 1:
            groups = [
                [d for d in matched_doc_ids if d.startswith(f"DOC-{t}-")] or None for t in tickers
            ]
        per_group_k = top_k if len(groups) == 1 else max(MIN_PER_COMPANY_K, top_k // len(groups))
        if reranker_enabled():
            # Over-fetch: the cross-encoder picks the final chunks from these candidates
            per_group_k = max(per_group_k, settings.rerank_candidates)

        best: Dict[str, tuple] = {}         # chunk id → (doc, meta, distance, id)
        question_best_distance = 1.0        # tool confidence uses the question's own match
        where_filter = None
        for n, embedding in enumerate(e for e in embeddings if e):
            for doc_ids in groups:
                where_filter = _build_where_filter(
                    document_id=document_id,
                    section=section,
                    filing_type=target_filing_type,
                    matched_doc_ids=doc_ids,
                    exclude_sections=target_exclude_sections,
                )
                r = _query(collection, embedding, where_filter, per_group_k)
                for hit in zip(r["documents"], r["metadatas"], r["distances"], r["ids"]):
                    if n == 0:
                        question_best_distance = min(question_best_distance, hit[2])
                    if hit[3] not in best or hit[2] < best[hit[3]][2]:
                        best[hit[3]] = hit
        hits = sorted(best.values(), key=lambda h: h[2])[: per_group_k * len(groups)]
        if passage:
            logger.info("query_expanded", question=question[:80], passage=passage[:160], hits=len(hits))
        documents = [h[0] for h in hits]
        metadatas = [h[1] for h in hits]
        distances = [h[2] for h in hits]
        ids = [h[3] for h in hits]

        logger.info(
            "vector_search_complete",
            query_length=len(query_text),
            results_count=len(documents),
            top_k=top_k,
            has_filter=where_filter is not None,
        )

        # --- Section scope ---
        # The planner's sections for this sub-question (section_scope.py), plus Item 1A for a
        # risk question (the Phase 3 boost, now on labels read from the filing's headings):
        # a second query limited to those sections, merged into the candidates.
        question_lower = question.lower()
        is_risk_question = any(kw in question_lower for kw in _RISK_KEYWORDS)
        scope = list(sections or [])
        if settings.retrieval_section_boost and is_risk_question and RISK_SECTION_GROUP not in scope:
            scope.append(RISK_SECTION_GROUP)

        if scope and section is None:   # an explicit section filter already narrows the search
            try:
                section_filter = _build_where_filter(
                    matched_doc_ids=matched_doc_ids,
                    section_groups=scope,
                    exclude_sections=None,
                )
                section_results = collection.query(
                    query_embeddings=[query_embedding],
                    # as many scoped candidates as the reranker takes; a handful without it
                    n_results=settings.rerank_candidates if reranker_enabled() else min(top_k, 8),
                    include=["documents", "metadatas", "distances"],
                    **({"where": section_filter} if section_filter else {}),
                )
                sec_docs = section_results.get("documents", [[]])[0]
                sec_metas = section_results.get("metadatas", [[]])[0]
                sec_dists = section_results.get("distances", [[]])[0]
                sec_ids = section_results.get("ids", [[]])[0]

                # Merge: deduplicate by chunk ID, keep existing order,
                # append section-boosted chunks that aren't already present
                existing_ids = set(ids)
                added = 0
                for sdoc, smeta, sdist, sid in zip(sec_docs, sec_metas, sec_dists, sec_ids):
                    if sid not in existing_ids:
                        documents.append(sdoc)
                        metadatas.append(smeta)
                        distances.append(sdist)
                        ids.append(sid)
                        existing_ids.add(sid)
                        added += 1

                if added:
                    logger.info(
                        "section_boost_applied",
                        sections=scope,
                        added_chunks=added,
                        total_chunks=len(documents),
                    )
            except Exception as boost_err:
                logger.warning("section_boost_error", error=str(boost_err))

        # 3b. Rerank with the cross-encoder (the same reranker the baseline uses)
        if reranker_enabled() and documents:
            documents, metadatas, distances, ids = await _rerank_hits(
                question, documents, metadatas, distances, ids, tickers)

        # 4. Parent expansion — widen each hit to whole sentences from its parent chunk
        if expand_parents and documents:
            parent_map = _get_parent_context(metadatas)
            if parent_map:
                documents = [
                    expand_to_sentences(doc, parent_map[meta.get("parent_chunk_id", "")])
                    if meta.get("parent_chunk_id", "") in parent_map else doc
                    for doc, meta in zip(documents, metadatas)
                ]
                logger.info("parent_expansion_applied", parents_found=len(parent_map))

        # 4b. Drop near-duplicates: consecutive 10-Ks repeat whole passages word for
        # word, and the copies crowd distinct evidence out of synthesis
        seen_text: set[str] = set()
        keep = []
        for i, doc in enumerate(documents):
            key = " ".join(doc.split())[:200].lower()
            if key not in seen_text:
                seen_text.add(key)
                keep.append(i)
        if len(keep) < len(documents):
            documents, metadatas, distances, ids = (
                [documents[i] for i in keep], [metadatas[i] for i in keep],
                [distances[i] for i in keep], [ids[i] for i in keep],
            )

        # 5. Build ToolResult
        content = _results_to_text(documents, metadatas, distances)
        source_refs = _extract_source_refs(metadatas, ids)

        # Confidence: best similarity score
        if distances:
            # The question's own best match: a filing-language passage matches filings
            # more closely by construction, which would inflate the tool's confidence
            best_similarity = max(0.0, 1.0 - min(question_best_distance, 1.0))
            raw_confidence = best_similarity
        else:
            raw_confidence = 0.0

        latency_ms = (time.time() - start_time) * 1000

        return ToolResult(
            content=content,
            source_refs=source_refs,
            raw_confidence=raw_confidence,
            latency_ms=latency_ms,
            tool_name=ToolName.VECTOR_SEARCH,
            metadata={
                "top_k": top_k,
                "results_count": len(documents),
                "best_similarity": round(raw_confidence, 4),
                "filters_applied": where_filter is not None,
                "query_expanded": bool(passage),
            },
        )

    except Exception as e:
        latency_ms = (time.time() - start_time) * 1000
        logger.error("vector_search_error", error=str(e))
        return ToolResult(
            content=f"Vector search error: {e}",
            source_refs=[],
            raw_confidence=0.0,
            latency_ms=latency_ms,
            tool_name=ToolName.VECTOR_SEARCH,
            metadata={"error": str(e)},
        )
