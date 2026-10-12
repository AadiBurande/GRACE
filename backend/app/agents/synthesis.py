"""
Answer synthesis — claim-level answer construction with provenance.

Evidence items get stable IDs (E1, E2, ...) and the LLM cites them by ID.
Synthesis runs once per sub-question over that sub-question's evidence (so
multi-part questions are fully answered and no prompt overflows the local
model's context window), every claim is checked against the text it cites,
and a short summary is written from the verified claims only.

Produces structured {claim, evidence_ids} output, then renders the
human-readable answer FROM that structure. Never generates a normal
answer and attaches sources after the fact.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.config.settings import settings
from app.llm import stats as llm_stats
from app.llm.provider import get_llm_provider, parse_json_object
from app.models.provenance import Claim
from app.models.retrieval import SourceReference, SubQuestion, ToolResult
from app.provenance.validator import unsupported_numbers, validate_claims
from app.utils.logging import get_logger

logger = get_logger(__name__)


# ── Evidence item with stable ID for citation ────────────────────────────────

class EvidenceItem(BaseModel):
    """A single piece of evidence with a stable, LLM-citable ID."""
    evidence_id: str = Field(..., description="Stable ID like E1, E2, ...")
    chunk_id: str = Field(default="")
    document_id: str = Field(default="")
    section: str = Field(default="")
    page_start: int = Field(default=0)
    page_end: int = Field(default=0)
    filing_type: str = Field(default="")
    similarity: float = Field(default=0.0)
    tool: str = Field(default="vector")
    text: str = Field(default="")
    source_ref: Optional[SourceReference] = Field(default=None)
    sub_question_id: str = Field(default="", description="Sub-question whose evidence this is")
    cypher: str = Field(default="", description="Cypher that produced graph evidence")
    asset_id: str = Field(default="", description="Visual asset ID for chart evidence")


# Rows from the knowledge graph are short and each is a fact: a board of eleven is eleven rows
# (about 2,500 characters). They are kept whole — a list cut after its fourth row answers
# "who sits on the board?" with four names.
GRAPH_ITEM_CHARS = 3600


def whole_rows(content: str, limit: int = GRAPH_ITEM_CHARS) -> str:
    """Graph rows up to the limit, cut between rows — never inside one — with a note of what was left out."""
    if len(content) <= limit:
        return content
    lines = content.split("\n")
    kept: List[str] = []
    used = 0
    for line in lines:
        if used + len(line) + 1 > limit - 60:
            break
        kept.append(line)
        used += len(line) + 1
    return "\n".join(kept + [f"  (… {len(lines) - len(kept)} more rows not shown)"])


def _item_chars(item: "EvidenceItem", item_chars: int) -> int:
    return GRAPH_ITEM_CHARS if item.tool == "graph" else item_chars


def _graph_cypher(ev: ToolResult) -> str:
    """Find the Cypher behind a (possibly merged) tool result."""
    if ev.metadata.get("cypher"):
        return str(ev.metadata["cypher"])
    for meta in ev.metadata.get("tool_metadata") or []:
        if isinstance(meta, dict) and meta.get("cypher"):
            return str(meta["cypher"])
    return ""


def build_evidence_registry(
    evidence_list: List[ToolResult],
    sub_question_ids: Optional[List[str]] = None,
) -> List[EvidenceItem]:
    """Build a flat list of EvidenceItem from ToolResult objects.

    Each chunk in each ToolResult gets a unique, stable ID (E1, E2, ...).
    This is the single source of truth for citation validation.

    Handles merged content from multiple tools (marked with
    '--- Evidence from tool_name (confidence=X.XX) ---' separators).

    sub_question_ids, when given, is parallel to evidence_list and tags each
    item with the sub-question that produced it (the UI uses this to link a
    claim back to its trace nodes).
    """
    items: List[EvidenceItem] = []
    counter = 1

    for ev_index, ev in enumerate(evidence_list):
        sq_id = (
            sub_question_ids[ev_index]
            if sub_question_ids and ev_index < len(sub_question_ids)
            else ""
        )
        first_new = len(items)
        # Check if this is merged content from multiple tools
        if ev.metadata and ev.metadata.get("merged_tools"):
            # Split on tool section markers
            import re
            sections = re.split(r'--- Evidence from (\w+) \(confidence=[\d.]+\) ---\n', ev.content)
            # sections = ['', 'graph', 'graph_content', 'vector', 'vector_content', ...]

            i = 1  # skip leading empty string
            while i < len(sections) - 1:
                tool_name = sections[i]
                tool_content = sections[i + 1].strip()
                i += 2

                # Parse based on tool type
                if tool_name == "vector":
                    # Merged results mix refs from several tools; chunk [N] maps to the Nth text ref
                    text_refs = [r for r in ev.source_refs if r.source_type == "text_chunk"]
                    chunks = _parse_chunks_from_content(tool_content, text_refs, tool_name)
                    for chunk_data in chunks:
                        eid = f"E{counter}"
                        counter += 1
                        items.append(EvidenceItem(
                            evidence_id=eid,
                            chunk_id=chunk_data.get("chunk_id") or "",
                            document_id=chunk_data.get("document_id") or "",
                            section=chunk_data.get("section") or "",
                            page_start=chunk_data.get("page_start") or 0,
                            page_end=chunk_data.get("page_end") or 0,
                            filing_type=chunk_data.get("filing_type") or "",
                            similarity=chunk_data.get("similarity") or 0.0,
                            tool=tool_name,
                            text=chunk_data.get("text") or "",
                            source_ref=chunk_data.get("source_ref"),
                        ))
                elif tool_name == "graph":
                    # Parse graph results — format is "Found N result(s):\n  1. key: val, ...\n  2. ..."
                    graph_lines = [
                        line.strip()
                        for line in tool_content.split("\n")
                        if line.strip() and not line.strip().startswith("Found")
                    ]
                    # Create one evidence item for the graph entity data
                    if graph_lines:
                        eid = f"E{counter}"
                        counter += 1
                        items.append(EvidenceItem(
                            evidence_id=eid,
                            chunk_id="",
                            document_id="Knowledge Graph",
                            section="Knowledge graph query",
                            page_start=0,
                            page_end=0,
                            similarity=0.95,  # Graph data is precise
                            tool="graph",
                            text="\n".join(graph_lines[:15]),  # Cap at 15 records
                            cypher=_graph_cypher(ev),
                        ))
                else:
                    # Unknown tool — add as single evidence item
                    eid = f"E{counter}"
                    counter += 1
                    items.append(EvidenceItem(
                        evidence_id=eid,
                        tool=tool_name,
                        text=tool_content[:1000],
                    ))
        elif ev.metadata and ev.metadata.get("fact_lookup") == "relationship":
            # Business relationships: the rows of one annual report are one evidence item — a company's
            # eighteen named competitors are one list from one filing, not eighteen items to choose among
            import re

            groups: dict = {}
            current = "Knowledge Graph"
            for line in ev.content.split("\n"):
                row = line.strip()
                if not row[:1].isdigit() or ". " not in row[:5]:
                    continue
                found = re.search(r"source_document_id: (\S+)$", row)
                current = found.group(1) if found else current      # a summary row goes with the filing it is about
                groups.setdefault(current, []).append(re.sub(r", source_document_id: \S+$", "", row))
            if "Knowledge Graph" in groups and len(groups) > 1:
                # summary rows come first, before any filing's rows: they lead the first filing's item
                leading = groups.pop("Knowledge Graph")
                first = next(iter(groups))
                groups[first] = leading + groups[first]
            for document, rows in groups.items():
                ref = next((r for r in ev.source_refs if r.document_id == document), None)
                items.append(EvidenceItem(
                    evidence_id=f"E{counter}", document_id=document, section="Business relationships",
                    similarity=0.95, tool="graph", text=whole_rows("\n".join(rows)), source_ref=ref,
                    cypher=_graph_cypher(ev),
                ))
                counter += 1
        elif ev.metadata and ev.metadata.get("fact_lookup"):
            # Sourced facts (SEC XBRL figures, auditors of record): one evidence item per row, each
            # citing its own filing — two companies' figures come from two filings
            fact_refs = iter(ev.source_refs)
            section = "SEC XBRL facts" if ev.metadata["fact_lookup"] == "financial" else "Auditor of record"
            for line in ev.content.split("\n"):
                row = line.strip()
                if not row[:1].isdigit() or ". " not in row[:5]:
                    continue                     # the "Found …" and "Note: …" lines
                ref = next(fact_refs, None) if ", source: " in row else None    # comparison rows have no source
                items.append(EvidenceItem(
                    evidence_id=f"E{counter}",
                    document_id=(ref.document_id if ref and ref.document_id else "Knowledge Graph"),
                    section=section, similarity=0.95, tool="graph", text=row.split(". ", 1)[1],
                    source_ref=ref, cypher=_graph_cypher(ev),
                ))
                counter += 1
        else:
            # Non-merged content — original parsing logic
            chunks = _parse_chunks_from_content(ev.content, ev.source_refs, ev.tool_name.value)

            if chunks:
                for chunk_data in chunks:
                    eid = f"E{counter}"
                    counter += 1
                    items.append(EvidenceItem(
                        evidence_id=eid,
                        chunk_id=chunk_data.get("chunk_id") or "",
                        document_id=chunk_data.get("document_id") or "",
                        section=chunk_data.get("section") or "",
                        page_start=chunk_data.get("page_start") or 0,
                        page_end=chunk_data.get("page_end") or 0,
                        filing_type=chunk_data.get("filing_type") or "",
                        similarity=chunk_data.get("similarity") or 0.0,
                        tool=ev.tool_name.value,
                        text=chunk_data.get("text") or "",
                        source_ref=chunk_data.get("source_ref"),
                    ))
            else:
                # Fallback: treat the entire ToolResult as one evidence item
                eid = f"E{counter}"
                counter += 1
                first_ref = ev.source_refs[0] if ev.source_refs else None
                items.append(EvidenceItem(
                    evidence_id=eid,
                    document_id=(first_ref.document_id if first_ref else "")
                    or ("Knowledge Graph" if ev.tool_name.value == "graph" else ""),
                    page_start=first_ref.page if first_ref else 0,
                    page_end=first_ref.page if first_ref else 0,
                    tool=ev.tool_name.value,
                    text=whole_rows(ev.content) if ev.tool_name.value == "graph" else ev.content[:1000],
                    source_ref=first_ref,
                    cypher=_graph_cypher(ev),
                    asset_id=(first_ref.asset_id or "") if first_ref else "",
                ))

        for item in items[first_new:]:
            item.sub_question_id = sq_id

    return items



def _parse_chunks_from_content(
    content: str,
    source_refs: List[SourceReference],
    tool: str,
) -> List[Dict[str, Any]]:
    """Parse individual chunks from the vector_search_tool content format.

    The format is:
    Found 12 relevant chunk(s):

      [1] (similarity=0.68) DOC-NVDA-10-K-2025 | Item 1 Business | pages 11-24
          text content here...

      [2] (similarity=0.68) DOC-NVDA-10-K-2026 | Item 1A Risk Factors | pages 25-82
          text content here...
    """
    import re

    chunks: List[Dict[str, Any]] = []

    # Pattern to match chunk headers: [N] (similarity=X.XX) DOC-ID | Section | pages M-N
    chunk_pattern = re.compile(
        r'\[(\d+)\]\s*\(similarity=([\d.]+)\)\s*(\S+)\s*\|\s*([^|]+?)\s*\|\s*pages?\s*(\d+)-(\d+)\s*\n(.*?)(?=\n\s*\[\d+\]|\Z)',
        re.DOTALL,
    )

    matches = list(chunk_pattern.finditer(content))

    for match in matches:
        idx = int(match.group(1)) - 1  # 0-indexed
        similarity = float(match.group(2))
        doc_id = match.group(3).strip()
        section = match.group(4).strip()
        page_start = int(match.group(5))
        page_end = int(match.group(6))
        text = match.group(7).strip()

        # Find the corresponding source_ref if available
        source_ref = source_refs[idx] if idx < len(source_refs) else None
        chunk_id = source_ref.chunk_id if source_ref else ""
        filing_type = source_ref.filing_type if source_ref else ""

        chunks.append({
            "chunk_id": chunk_id,
            "document_id": doc_id,
            "section": section,
            "page_start": page_start,
            "page_end": page_end,
            "filing_type": filing_type,
            "similarity": similarity,
            "text": text,
            "source_ref": source_ref,
        })

    return chunks


# ── Pydantic models for LLM synthesis output ─────────────────────────────────

class ClaimSpec(BaseModel):
    """A single claim in the synthesized answer — cites evidence by ID."""
    claim: str = Field(..., description="The factual claim")
    evidence_ids: List[str] = Field(
        default_factory=list,
        description=(
            "IDs of evidence items supporting this claim (e.g., E1, E2). "
            "May be empty if the model failed to cite — such claims are "
            "dropped by the downstream citation validator."
        ),
    )


class SubQuestionSynthesis(BaseModel):
    """What the model extracted for ONE sub-question from its own evidence."""
    claims: List[ClaimSpec] = Field(default_factory=list)
    answerable: bool = Field(
        default=True,
        description="False when the evidence does not answer the sub-question",
    )
    gap: str = Field(default="", description="What the evidence does not show, when not answerable")


class SynthesisSummary(BaseModel):
    """The final one-to-two sentence answer written from the validated claims."""
    summary: str = Field(default="")


# Kept for callers that still import it
SynthesisOutput = SubQuestionSynthesis


# ── Prompt budget ─────────────────────────────────────────────────────────────
# Ollama silently drops the START of a prompt that exceeds num_ctx. With every
# sub-question's evidence in one prompt, that removed all but the last
# sub-questions from multi-part answers. Synthesis now runs per sub-question
# and every prompt is fitted to the context window before it is sent.

_CHARS_PER_TOKEN = 3.5
_MAP_MAX_TOKENS = 700
_SUMMARY_MAX_TOKENS = 250
_MAP_MAX_ITEMS = 8
# Evidence passages are sentence-widened chunks (~1,000 chars); the fact a passage
# was retrieved for often sits past its first 500 chars
_MAP_ITEM_CHARS = 900


def _prompt_char_budget(max_output_tokens: int) -> int:
    """Characters a prompt may use so prompt + output fit in the context window."""
    available_tokens = settings.llm_num_ctx - max_output_tokens - 64  # margin for chat template
    return int(available_tokens * _CHARS_PER_TOKEN)


def _fit_to_context(
    items: List[EvidenceItem],
    fixed_chars: int,
    max_output_tokens: int,
    item_chars: int = _MAP_ITEM_CHARS,
) -> List[EvidenceItem]:
    """Keep the highest-similarity items that fit in the prompt budget.

    fixed_chars is the size of the prompt without evidence (instructions,
    question). Items are dropped lowest-similarity first, and the drop is
    logged — the context window is never allowed to truncate silently.
    """
    budget = _prompt_char_budget(max_output_tokens) - fixed_chars
    ranked = sorted(items, key=lambda it: it.similarity, reverse=True)
    kept: List[EvidenceItem] = []
    used = 0
    for item in ranked:
        size = min(len(item.text), _item_chars(item, item_chars)) + 120  # header line
        if used + size > budget:
            break
        kept.append(item)
        used += size
    if len(kept) < len(items):
        logger.info(
            "synthesis_prompt_trimmed",
            kept=len(kept),
            dropped=len(items) - len(kept),
            budget_chars=budget,
        )
    return kept


# ── Prompts ───────────────────────────────────────────────────────────────────

_SYNTHESIS_SYSTEM = (
    "You are a senior financial research analyst producing evidence-grounded answers from SEC filings. "
    "State only facts that are written in the evidence you are given — names, figures, dates, products, "
    "risk descriptions. Never add facts from memory, never round or convert figures, never fabricate. "
    "If the evidence does not answer the question, say so instead of answering a different question. "
    "Never state a date, year or figure that is not written in the evidence. Leadership dates from the "
    "knowledge graph (rows marked 'reported_in_filings') are filing dates: if you state one, keep the "
    "evidence's own wording ('reported in filings from <date> to <date>') and never say a person started, "
    "served or left on those dates. A financial figure's 'period' is the fiscal year it covers: name the "
    "fiscal year, copy the figure and its change as written, and add no filing dates. "
    "You MUST cite evidence using the exact IDs shown (e.g., E1, E2). "
    "You MUST respond with valid JSON matching the requested schema."
)


def _format_evidence(items: List[EvidenceItem], item_chars: int = _MAP_ITEM_CHARS) -> str:
    blocks = []
    for item in items:
        header = f"[{item.evidence_id}] {item.document_id} | {item.section}"
        if item.page_start:
            header += f" | pages {item.page_start}-{item.page_end}"
        text = item.text[:_item_chars(item, item_chars)] if item.text else "(no text)"
        blocks.append(f"{header}\n{text}")
    return "\n\n".join(blocks)


_NARRATIVE_INSTRUCTION = """
   This question asks WHY or HOW (decisions, strategy, approach): write 2-4 claims, each a DIFFERENT
   decision, investment, product, platform or milestone, taken from different evidence items where
   possible — not several wordings of one fact.
"""


def _build_map_prompt(question: str, sub_question: str, evidence_block: str, valid_ids: List[str]) -> str:
    """Prompt for ONE sub-question over its own evidence."""
    from app.tools.vector_search_tool import _NARRATIVE_Q

    narrative = _NARRATIVE_INSTRUCTION if _NARRATIVE_Q.search(sub_question) else ""
    return f"""Original question: {question}
Sub-question to answer now: {sub_question}

Evidence (cite by ID — valid IDs are: {", ".join(valid_ids)}):
{evidence_block}

Instructions:
1. Write 1-4 claims that answer the SUB-QUESTION, each a single specific fact copied faithfully
   from the evidence (names, figures, dates, described mechanisms). Keep figures exactly as written.
   If the answer is a list (board members, executives, customers, indices), write ONE claim that
   names EVERY item in the evidence — do not stop after the first few.{narrative}
2. Every claim must cite the evidence ID(s) whose text states it. Do not cite an ID for a fact it does not state.
3. Do not include facts that do not answer the sub-question, even if they are in the evidence.
4. If the evidence does not answer the sub-question, return no claims, set "answerable" to false and
   say in "gap" what the evidence does not show.

Respond with ONLY valid JSON in this shape (replace every <...>):
```json
{{
  "claims": [
    {{"claim": "<specific fact from the evidence that answers the sub-question>", "evidence_ids": ["<ID>"]}}
  ],
  "answerable": <true or false>,
  "gap": "<what is missing, or empty>"
}}
```
Output ONLY the JSON object."""


def _build_summary_prompt(question: str, findings: str) -> str:
    return f"""Question: {question}

Verified findings, grouped by sub-question:
{findings}

Write a direct answer to the question in 1-2 sentences using ONLY these findings.
- Start with the answer itself (the name, figure, year or reason asked for) — no preamble.
- Answer only what was asked: no background, other years, other companies or other details.
- Use only dates and figures written in the findings, copied exactly; add none of your own, and leave
  dates out unless the question asks when or about a change over time.
- A finding worded "reported in filings from … to …" keeps that wording (filing dates, not dates of
  service): never rewrite it as "served from … to …".
- If the question compares companies or topics, compare them explicitly.
- If the question asks about overlap or what is shared, compare the listed names/items and state which
  appear in both lists (or that none do, based on the names listed).
- Every sub-question that has findings listed above IS answered — never say its information is missing.
- Only for a sub-question marked "(not found)", say plainly what could not be determined.
- Do not add any fact that is not in the findings.

Respond with ONLY valid JSON: {{"summary": "<your 1-2 sentence answer>"}}"""


def _build_retry_prompt(
    original_prompt: str,
    invalid_ids: set,
    valid_ids: set,
) -> str:
    """Build a retry prompt that tells the LLM which IDs were invalid."""
    return (
        f"{original_prompt}\n\n"
        f"IMPORTANT: Your previous response contained INVALID evidence IDs: {', '.join(sorted(invalid_ids))}.\n"
        f"The ONLY valid evidence IDs are: {', '.join(sorted(valid_ids))}.\n"
        f"Please use ONLY these valid IDs in your evidence_ids arrays."
    )


def _parse_json_counted(raw_response: str) -> tuple[Dict[str, Any], str]:
    """(object, "ok" | "repaired") via the shared parser; raises ValueError if unrecoverable."""
    return parse_json_object(raw_response)


def _parse_json_response(raw_response: str) -> Dict[str, Any]:
    """Extract the JSON object from a model response (tolerates ``` fences and chatter)."""
    json_str = raw_response.strip()
    if json_str.startswith("```"):
        lines = [ln for ln in json_str.split("\n") if not ln.strip().startswith("```")]
        json_str = "\n".join(lines)
    start_idx = json_str.find("{")
    end_idx = json_str.rfind("}")
    if start_idx != -1 and end_idx > start_idx:
        json_str = json_str[start_idx:end_idx + 1]
    return json.loads(json_str)


def _normalize_id(eid: str, valid_ids: set) -> Optional[str]:
    cleaned = eid.strip().upper().replace(" ", "")
    if cleaned in valid_ids:
        return cleaned
    if eid.strip() in valid_ids:
        return eid.strip()
    return None


def _resolve_claim(
    spec: ClaimSpec,
    valid_ids: set,
    id_to_item: Dict[str, EvidenceItem],
    sub_question_id: str,
    invalid_ids: set,
) -> Optional[Claim]:
    """Turn a model claim into a Claim if at least one citation resolves.

    Unresolvable IDs are added to invalid_ids (for the retry prompt).
    """
    resolved: List[str] = []
    for eid in spec.evidence_ids:
        norm = _normalize_id(eid, valid_ids)
        if norm:
            if norm not in resolved:
                resolved.append(norm)
        else:
            invalid_ids.add(eid)
    if not resolved:
        return None

    source_ids: List[str] = []
    similarities: List[float] = []
    for eid in resolved:
        item = id_to_item[eid]
        pages = f", p.{item.page_start}-{item.page_end}" if item.page_start else ""
        source_ids.append(f"{eid}: {item.document_id}, {item.section}{pages}")
        if item.similarity > 0:
            similarities.append(item.similarity)

    return Claim(
        claim=spec.claim.strip(),
        source_ids=source_ids,
        evidence_ids=resolved,
        confidence=round(sum(similarities) / len(similarities), 2) if similarities else 0.5,
        verified=True,  # citations resolve; the validator then checks the text supports it
        sub_question_id=sub_question_id,
    )


# ── Synthesis ─────────────────────────────────────────────────────────────────

async def _synthesize_sub_question(
    llm: Any,
    question: str,
    sq_text: str,
    sq_id: str,
    items: List[EvidenceItem],
    id_to_item: Dict[str, EvidenceItem],
) -> tuple[List[Claim], bool, str]:
    """Map step: claims for one sub-question from its own evidence only.

    Returns (claims, answerable, gap).
    """
    items = items[:]
    fixed = len(_build_map_prompt(question, sq_text, "", [])) + len(_SYNTHESIS_SYSTEM)
    items = _fit_to_context(items, fixed, _MAP_MAX_TOKENS)[:_MAP_MAX_ITEMS]
    if not items:
        return [], False, f"No evidence was retrieved for: {sq_text}"

    valid_ids = {it.evidence_id for it in items}
    prompt = _build_map_prompt(question, sq_text, _format_evidence(items), [it.evidence_id for it in items])

    invalid_ids: set = set()
    json_counted = False   # one JSON outcome per map request (a citation retry is not a JSON failure)
    for attempt in range(2):
        try:
            raw = await llm.generate(
                prompt=prompt if attempt == 0 else _build_retry_prompt(prompt, invalid_ids, valid_ids),
                system_prompt=_SYNTHESIS_SYSTEM,
                temperature=0.1,
                max_tokens=_MAP_MAX_TOKENS,
                format="json",
                attempt=attempt,
            )
            obj, how = _parse_json_counted(raw)
            parsed = SubQuestionSynthesis.model_validate(obj)
            if not json_counted:
                llm_stats.record_json("retried_ok" if attempt else ("ok" if how == "ok" else "repaired"))
                json_counted = True
        except Exception as e:  # malformed JSON / validation: retry once, then give up on this SQ
            logger.warning("synthesis_map_failed", sq_id=sq_id, attempt=attempt + 1, error=str(e))
            if attempt == 1 and not json_counted:
                llm_stats.record_json("failed")
                json_counted = True
            continue

        invalid_ids = set()
        claims: List[Claim] = []
        for spec in parsed.claims:
            if not spec.claim.strip() or _is_template_echo(spec.claim):
                logger.warning("claim_dropped_template_echo", claim=spec.claim[:80])
                continue
            claim = _resolve_claim(spec, valid_ids, id_to_item, sq_id, invalid_ids)
            if claim is None:
                logger.warning("claim_dropped_unresolved_citation", sq_id=sq_id, claim=spec.claim[:80])
                continue
            claims.append(claim)

        if invalid_ids and attempt == 0:
            logger.info("synthesis_retry_invalid_citations", sq_id=sq_id, invalid_ids=sorted(invalid_ids))
            continue

        gap = parsed.gap.strip() if not _is_template_echo(parsed.gap) else ""
        answerable = parsed.answerable and bool(claims)
        if not answerable and not gap:
            gap = f"The retrieved evidence does not answer: {sq_text}"
        return claims, answerable, gap

    return [], False, f"The answer for this part could not be generated: {sq_text}"


async def _summarize(llm: Any, question: str, groups: List[Dict[str, Any]]) -> str:
    """Reduce step: a 1-2 sentence answer from the verified claims only."""
    lines: List[str] = []
    for g in groups:
        lines.append(f"Sub-question: {g['question']}")
        verified = [c.claim for c in g["claims"] if c.verified]
        if verified:
            lines.extend(f"  - {text}" for text in verified)
        else:
            lines.append(f"  - (not found) {g['gap'] or 'no verified evidence'}")
    findings = "\n".join(lines)
    # Findings are short claim sentences, but still keep the prompt inside the window
    findings = findings[: _prompt_char_budget(_SUMMARY_MAX_TOKENS) - 1200]

    try:
        raw = await llm.generate(
            prompt=_build_summary_prompt(question, findings),
            system_prompt=_SYNTHESIS_SYSTEM,
            temperature=0.1,
            max_tokens=_SUMMARY_MAX_TOKENS,
            format="json",
        )
        obj, how = _parse_json_counted(raw)
        summary = SynthesisSummary.model_validate(obj).summary.strip()
        llm_stats.record_json("ok" if how == "ok" else "repaired")
        return "" if _is_template_echo(summary) else summary
    except Exception as e:
        llm_stats.record_json("failed")
        logger.warning("synthesis_summary_failed", error=str(e))
        return ""


INSUFFICIENT_EVIDENCE_LEAD = "The indexed filings don't contain enough evidence to answer this question reliably."
PARTIAL_EVIDENCE_LEAD = "Partial answer — the retrieved evidence only partly supports this:"


def only_asked_companies(question: str, items: List[EvidenceItem]) -> List[EvidenceItem]:
    """Drop filing evidence from companies the question doesn't ask about.

    An answer about one company must not be assembled from others' filings
    (a "the company" question was once answered from KLA and Lam text).
    Graph and chart items, and questions naming no company, are left alone;
    if filtering would leave nothing, the items are kept and the validator
    flags the claims instead.
    """
    from app.tools.leadership_query import companies_in

    asked = set(companies_in(question))
    if not asked:
        return items

    def foreign(item: EvidenceItem) -> bool:
        parts = (item.document_id or "").split("-")
        return len(parts) > 2 and parts[0] == "DOC" and parts[1] not in asked

    kept = [it for it in items if not foreign(it)]
    if kept and len(kept) < len(items):
        logger.info("synthesis_foreign_evidence_dropped", dropped=len(items) - len(kept), asked=sorted(asked))
        # Evidence IDs stay as assigned (E1, E3, …): claims cite them, the UI resolves them
        return kept
    return items


async def synthesize_answer(
    question: str,
    sub_questions: List[SubQuestion],
    evidence: List[ToolResult],
    confidence_scores: Optional[Dict[str, float]] = None,
    evidence_sub_question_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Synthesize evidence from all tools into a structured, sourced answer.

    1. Evidence items get stable IDs (E1, E2, …) in one registry.
    2. Map: one LLM call per sub-question, over that sub-question's evidence
       only — so every sub-question is answered and no prompt overflows the
       context window.
    3. Validate: each claim is checked against the text it cites
       (app.provenance.validator); unsupported claims stay, marked unverified.
    4. Reduce: a 1-2 sentence answer written only from verified claims, which
       says plainly what could not be determined.

    Returns:
        Dict with 'final_answer', 'claims', 'summary', 'source_refs', 'evidence_registry'
    """
    confidence_scores = confidence_scores or {}
    all_source_refs: List[SourceReference] = []
    for ev in evidence:
        all_source_refs.extend(ev.source_refs)

    # --- Evidence quality gate: only block when evidence is truly empty ---
    min_raw_confidence = 0.15
    has_sufficient_evidence = (
        bool(evidence)
        and any(ev.raw_confidence >= min_raw_confidence for ev in evidence)
        and any(len(ev.source_refs) > 0 for ev in evidence)
    )
    if not has_sufficient_evidence:
        logger.warning(
            "synthesis_insufficient_evidence",
            question=question[:80],
            llm_scores=list(confidence_scores.values()),
            raw_confidences=[ev.raw_confidence for ev in evidence],
        )
        tried_tools = sorted({ev.tool_name.value for ev in evidence})
        return {
            "final_answer": (
                f"{INSUFFICIENT_EVIDENCE_LEAD}\n\n"
                f"The retrieval system tried: {', '.join(tried_tools) or 'no tools'}, "
                f"and none produced meaningful evidence. The information may not be in the indexed "
                f"filings, or the knowledge graph may not yet contain the required entities."
            ),
            "claims": [],
            "summary": "Insufficient evidence retrieved.",
            "source_refs": [],
        }

    evidence_registry = only_asked_companies(
        question, build_evidence_registry(evidence, evidence_sub_question_ids)
    )
    if not evidence_registry:
        logger.warning("synthesis_no_evidence_items", question=question[:80])
        return {
            "final_answer": "No evidence items could be parsed from tool results.",
            "claims": [],
            "summary": "No evidence items available.",
            "source_refs": [],
        }
    id_to_item: Dict[str, EvidenceItem] = {item.evidence_id: item for item in evidence_registry}

    # --- Group evidence by sub-question, in the decomposition's order ---
    sq_text = {sq.id: sq.question for sq in sub_questions}
    order = [sq.id for sq in sub_questions]
    by_sq: Dict[str, List[EvidenceItem]] = {}
    for item in evidence_registry:
        by_sq.setdefault(item.sub_question_id, []).append(item)
    group_ids = [sid for sid in order if sid in by_sq] + [sid for sid in by_sq if sid not in order]

    llm = get_llm_provider()
    groups: List[Dict[str, Any]] = []
    for sid in group_ids:
        text = sq_text.get(sid) or question
        claims, answerable, gap = await _synthesize_sub_question(
            llm, question, text, sid, by_sq[sid], id_to_item
        )
        claims = validate_claims(claims, id_to_item, question, sub_question=text)
        has_verified = any(c.verified for c in claims)
        flagged = confidence_scores.get(sid, 1.0) < 0.40
        if not has_verified and (flagged or not answerable) and not gap:
            gap = f"The retrieved evidence does not answer: {text}"
        groups.append({
            "id": sid,
            "question": text,
            "claims": claims,
            "gap": gap if not has_verified else "",
        })
        logger.info(
            "synthesis_sub_question_done",
            sq_id=sid,
            claims=len(claims),
            verified=sum(1 for c in claims if c.verified),
            gap=bool(gap and not has_verified),
        )

    all_claims = [c for g in groups for c in g["claims"]]
    gaps = [g["gap"] for g in groups if g["gap"]]
    verified_count = sum(1 for c in all_claims if c.verified)

    if verified_count:
        summary = await _summarize(llm, question, groups)
        # The summary may only restate the verified claims: a date or figure of its own is replaced by
        # the claims themselves (the model once added "reported in filings from 2023 to 2024")
        verified_text = " ".join(c.claim.rstrip(". ") + "." for g in groups for c in g["claims"] if c.verified)
        invented = unsupported_numbers(summary, f"{question}\n{verified_text}")
        if invented:
            logger.warning("synthesis_summary_unsupported_numbers", numbers=invented, summary=summary[:160])
            summary = verified_text[:700]
        # "Partial answer" only when part of the question is genuinely unanswered (a
        # "Not found" line follows) — not merely because a confidence score was low
        if gaps:
            summary = f"{PARTIAL_EVIDENCE_LEAD} {summary}"
    else:
        summary = INSUFFICIENT_EVIDENCE_LEAD

    # --- Render the human-readable answer from the structure ---
    answer_parts: List[str] = []
    if summary:
        answer_parts.append(summary)
    if all_claims:
        bullets = []
        for claim in all_claims:
            refs_display = ", ".join(f"[{sid}]" for sid in claim.source_ids[:3])
            flag = "" if claim.verified else "(unverified) "
            bullets.append(f"* {flag}{claim.claim} {refs_display}")
        answer_parts.append("\n".join(bullets))
    if gaps:
        answer_parts.append("\n".join(f"Not found: {g}" for g in gaps))
    final_answer = "\n\n".join(answer_parts)

    logger.info(
        "synthesis_complete",
        sub_questions=len(groups),
        claims_count=len(all_claims),
        verified=verified_count,
        unverified=len(all_claims) - verified_count,
        gaps=len(gaps),
    )

    return {
        "final_answer": final_answer,
        "claims": [c.model_dump() for c in all_claims],
        "summary": summary,
        "gaps": gaps,
        "source_refs": [ref.model_dump() for ref in all_source_refs],
        "evidence_registry": [e.model_dump(exclude={"source_ref"}) for e in evidence_registry],
    }


def _is_template_echo(text: str) -> bool:
    """True if the model copied a prompt placeholder instead of writing a claim."""
    return "<" in text and ">" in text and ("<specific" in text or "<Company>" in text or "<ID" in text)


def _fallback_claims(items: List[EvidenceItem]) -> List[Claim]:
    """Generate minimal fallback claims from top evidence items."""
    claims = []
    for item in items:
        if item.text:
            # Take the first sentence as a claim
            text = item.text.strip()
            first_sentence = text.split(".")[0] + "." if "." in text else text[:200]
            claims.append(
                Claim(
                    claim=first_sentence,
                    source_ids=[
                        f"{item.evidence_id}: {item.document_id}, {item.section}, p.{item.page_start}-{item.page_end}"
                    ],
                    evidence_ids=[item.evidence_id],
                    confidence=0.0,
                    verified=True,
                )
            )
    return claims if claims else [
        Claim(
            claim="Insufficient evidence to generate specific claims.",
            source_ids=["N/A"],
            confidence=0.0,
            verified=False,
        )
    ]
