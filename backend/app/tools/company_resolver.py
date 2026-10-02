"""
Resolve "the company" in a question that never names one — from the data,
never from the model's own guess.

Questions from outside the eval set often describe a company instead of
naming it ("the company headquartered in Milpitas", "the company that
invented the GPU"). Earlier the local model picked the company itself and was
right 2 times in 5, differently from run to run. Now:

1. The model only EXTRACTS what the question states about the company: a
   headquarters city or state, a person, and short descriptive phrases
   (products, industry, history). Anything it returns that is not in the
   question — including any company name — is discarded.
2. Matching uses the companies' attributes in the knowledge graph, each with
   its source (scripts/build_company_attributes.py): the headquarters on each
   10-K cover page; people through the leadership graph; descriptive phrases
   scored by the reranker against each company's business profile, industry
   and products and against passages of its filings.
3. One company left → it is used, and the answer says why, citing the filing.
   None → the answer says no indexed company matches. Several → the answer
   asks which one is meant and lists them.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.config.settings import settings
from app.llm.provider import get_embedder, get_llm_provider
from app.tools.leadership_query import _name_conditions, companies_in, person_anchor
from app.utils.logging import get_logger
from app.vector.chroma_client import chroma_client
from app.vector.reranker import rerank_scores, reranker_enabled

logger = get_logger(__name__)

_ATTRIBUTES = Path(__file__).resolve().parents[3] / "data" / "metadata" / "company_attributes.json"
CANDIDATES_SHOWN = 4
PASSAGES_PER_DESCRIPTION = 30
# Reranker relevance (sigmoid of the cross-encoder logit): above 0.5 the model itself judges the text
# relevant. A description must be met by some evidence of the company at that level.
MIN_MATCH = 0.5
# Several companies meet every description: the best one is used only if it is clearly better
MIN_LEAD = 0.25

# A singular company the question refers to without naming it
_IMPLICIT = re.compile(
    r"\b(the|this|that) (company|firm|business|chipmaker|chip maker|manufacturer|supplier|corporation)\b",
    re.IGNORECASE,
)
# Questions across companies are open on purpose ("which companies…", "each of…")
_PLURAL = re.compile(r"\b(companies|firms|which of|each of|all of|any of)\b", re.IGNORECASE)
_STATES = {"ca": "california", "tx": "texas", "id": "idaho", "ny": "new york", "wa": "washington",
           "or": "oregon", "az": "arizona", "ma": "massachusetts"}

ScoreFn = Callable[[str, List[str]], Awaitable[List[float]]]


@dataclass
class Resolution:
    triggered: bool
    ticker: Optional[str] = None
    name: str = ""
    candidates: List[str] = field(default_factory=list)   # company names, best first
    reason: str = ""
    kind: str = ""                                         # resolved | ambiguous | none

    @property
    def resolved(self) -> bool:
        return self.ticker is not None


class _Constraints(BaseModel):
    hq_city: str = Field("", description="City the question says the company is headquartered in, or empty")
    hq_state: str = Field("", description="US state of the headquarters, if the question says it, or empty")
    person: str = Field("", description="A person the question says works at the company, or empty")
    descriptors: List[str] = Field(
        default_factory=list,
        description="Short phrases copied from the question that describe the company "
                    "(its products, industry, history, market position)")


def needs_resolution(question: str) -> bool:
    """A question that refers to one unnamed company.

    Not when a person identifies it ("the company led by Timothy Archer") —
    the leadership templates resolve those from the graph.
    """
    return (
        not companies_in(question)
        and bool(_IMPLICIT.search(question))
        and not _PLURAL.search(question)
        and person_anchor(question) is None
    )


def _norm(text: str) -> str:
    return re.sub(r"[^a-z ]+", " ", (text or "").lower()).strip()


def _same_place(a: str, b: str) -> bool:
    a, b = _norm(a), _norm(b)
    return bool(a and b) and _STATES.get(a, a) == _STATES.get(b, b)


def clean_constraints(question: str, c: _Constraints) -> _Constraints:
    """Keep only what the question itself says; never a company name the model supplied."""
    q = question.lower()

    def in_question(text: str) -> bool:
        words = re.findall(r"[a-z0-9]{3,}", text.lower())
        return bool(words) and all(w in q for w in words)

    descriptors = []
    for d in c.descriptors[:4]:
        d = d.strip().strip(".")
        if d and not companies_in(d) and in_question(d) and len(d.split()) <= 14:
            descriptors.append(d)
    return _Constraints(
        hq_city=c.hq_city.strip() if in_question(c.hq_city) else "",
        hq_state=c.hq_state.strip() if in_question(c.hq_state) else "",
        person=c.person.strip() if in_question(c.person) else "",
        descriptors=descriptors,
    )


async def extract_constraints(question: str) -> _Constraints:
    prompt = (
        f"Question: {question}\n\n"
        "The question refers to a company without naming it. Extract ONLY what the question itself says "
        "about that company. Do NOT name or guess the company.\n"
        "- hq_city / hq_state: where the question says it is headquartered (empty if not said)\n"
        "- person: a person the question says works there (empty if none)\n"
        "- descriptors: up to 4 short phrases COPIED from the question that describe the company — what it "
        "makes, its industry, its history, its market position. Keep a list as one phrase ('makes X, Y and "
        "Z'). Do not include what the question asks you to find out (in 'in what year did the company that "
        "invented the GPU introduce CUDA', the description is 'invented the GPU'; 'introduce CUDA' is what "
        "is asked). A topic the question asks about is not a description: 'what does the company say about "
        "tariffs?' describes nothing — return no descriptors."
    )
    raw = await get_llm_provider().generate_structured(
        prompt=prompt, output_model=_Constraints, temperature=0.0, max_tokens=200)
    return clean_constraints(question, raw)


async def company_attributes() -> Dict[str, dict]:
    """Ticker → attributes with provenance, from the graph (else the attribute file)."""
    try:
        from app.graph.neo4j_client import neo4j_client

        rows = await neo4j_client.execute_read(
            "MATCH (c:Company) WHERE c.ticker IS NOT NULL AND c.hq_city IS NOT NULL "
            "RETURN c.ticker AS ticker, c.name AS name, c.hq_city AS hq_city, c.hq_state AS hq_state, "
            "c.hq_quote AS hq_quote, c.hq_source_document_id AS hq_document_id, c.industry AS industry, "
            "c.products AS products, c.markets AS markets, c.industry_source_document_id AS industry_document_id, "
            "c.profile AS profile, c.profile_source_document_id AS profile_document_id")
        if rows:
            return {r["ticker"]: r for r in rows}
    except Exception as e:  # graph down or not connected: use the file the graph was built from
        logger.info("company_attributes_from_file", reason=str(e)[:80])
    data = json.loads(_ATTRIBUTES.read_text(encoding="utf-8"))
    out = {}
    for ticker, a in data.items():
        hq, biz, prof = a.get("hq") or {}, a.get("business") or {}, a.get("profile") or {}
        out[ticker] = {
            "ticker": ticker, "name": a.get("name", ticker), "hq_city": hq.get("city"), "hq_state": hq.get("state"),
            "hq_quote": hq.get("quote"), "hq_document_id": hq.get("source_document_id"),
            "industry": biz.get("industry"), "products": biz.get("products") or [], "markets": biz.get("markets") or [],
            "industry_document_id": biz.get("source_document_id"), "profile": prof.get("profile"),
            "profile_document_id": prof.get("document_id"),
        }
    return out


async def person_companies(person: str) -> set[str]:
    """Tickers where a person with this name currently holds a leadership role (graph)."""
    from app.graph.neo4j_client import neo4j_client

    rows = await neo4j_client.execute_read(
        "MATCH (c:Company)-[r:HAS_CEO|HAS_EXECUTIVE|BOARD_MEMBER]->(p:Person) "
        f"WHERE {_name_conditions('p', person)} AND r.valid_to IS NULL AND c.ticker IS NOT NULL "
        "RETURN DISTINCT c.ticker AS ticker")
    return {r["ticker"] for r in rows}


def _attribute_text(a: dict) -> str:
    parts = [a.get("name") or "", a.get("industry") or ""]
    if a.get("products"):
        parts.append("Products: " + ", ".join(a["products"]))
    if a.get("markets"):
        parts.append("Markets: " + ", ".join(a["markets"]))
    parts.append(a.get("profile") or "")
    return ". ".join(p for p in parts if p)


async def _filing_passages(description: str) -> List[Tuple[str, str]]:
    """(document_id, passage) — the whole-index top hits for a description."""
    if chroma_client._client is None:  # noqa: SLF001 — connect lazily outside the API lifespan
        chroma_client.connect()
    embedding = (await get_embedder().embed([settings.embed_query_prefix + description]))[0]
    hits = chroma_client.get_or_create_collection().query(
        query_embeddings=[embedding], n_results=PASSAGES_PER_DESCRIPTION, include=["documents", "metadatas"])
    return [(m.get("document_id", ""), d) for d, m in zip(hits["documents"][0], hits["metadatas"][0])]


async def description_scores(
    descriptors: List[str], companies: Dict[str, dict], score_fn: Optional[ScoreFn] = None,
    passages_fn: Optional[Callable[[str], Awaitable[List[Tuple[str, str]]]]] = None,
) -> Tuple[Dict[str, float], Dict[str, Tuple[str, str]]]:
    """Per company: its best evidence score for the whole description, and that evidence
    (document_id, text) — from its attributes or from passages of its filings.

    The description is scored as one statement ("The company makes DRAM; makes NAND; …"): split
    into fragments, each fragment matched weakly and the weakest decided.
    """
    score_fn = score_fn or rerank_scores
    passages_fn = passages_fn or _filing_passages
    tickers = list(companies)
    description = "; ".join(descriptors)
    query = f"The company {description}"
    attr_texts = [_attribute_text(companies[t]) for t in tickers]
    best = {t: (s, companies[t].get("profile_document_id") or "", attr_texts[i])
            for i, (t, s) in enumerate(zip(tickers, await score_fn(query, attr_texts)))}
    passages = await passages_fn(description)
    if passages:
        for (doc, text), s in zip(passages, await score_fn(query, [p for _, p in passages])):
            m = re.match(r"DOC-([A-Z]+)-", doc)
            t = m.group(1) if m else None
            if t in best and s > best[t][0]:
                best[t] = (s, doc, text)
    return {t: best[t][0] for t in tickers}, {t: (best[t][1], best[t][2]) for t in tickers}


def _quote(text: str, description: str = "", limit: int = 180) -> str:
    """The sentence of the evidence that shares most words with the description, shortened."""
    text = re.sub(r"\s+", " ", text).strip()
    words = set(re.findall(r"[a-z0-9]{3,}", description.lower()))
    sentences = re.split(r"(?<=[.!?])\s+", text) or [text]
    best = max(sentences, key=lambda s: len(words & set(re.findall(r"[a-z0-9]{3,}", s.lower()))))
    return best if len(best) <= limit else best[:limit].rsplit(" ", 1)[0] + "…"


async def resolve_implicit_company(question: str, score_fn: Optional[ScoreFn] = None) -> Resolution:
    """Which company an unnamed "the company" question is about — or why that can't be settled."""
    if not needs_resolution(question):
        return Resolution(triggered=False)
    try:
        constraints = await extract_constraints(question)
        companies = await company_attributes()
    except Exception as e:  # no model / no attributes — leave the question as asked
        logger.warning("company_resolution_failed", error=str(e))
        return Resolution(triggered=False)

    names = {t: a.get("name") or t for t, a in companies.items()}
    candidates = dict(companies)
    stated: List[str] = []
    if constraints.hq_city:
        candidates = {t: a for t, a in candidates.items() if _same_place(a.get("hq_city"), constraints.hq_city)}
        stated.append(f"headquartered in {constraints.hq_city}")
    if constraints.hq_state:
        candidates = {t: a for t, a in candidates.items() if _same_place(a.get("hq_state"), constraints.hq_state)}
        stated.append(f"headquartered in {constraints.hq_state}")
    if constraints.person:
        try:
            held = await person_companies(constraints.person)
            candidates = {t: a for t, a in candidates.items() if t in held}
            stated.append(f"where {constraints.person} works")
        except Exception as e:
            logger.warning("company_resolution_person_lookup_failed", error=str(e)[:120])

    res: Resolution
    if not candidates:
        res = Resolution(True, kind="none", reason="no indexed company is " + " and ".join(stated))
    elif constraints.descriptors and len(candidates) > 1 and (score_fn or reranker_enabled()):
        scores, evidence = await description_scores(constraints.descriptors, candidates, score_fn)
        ranked = sorted(candidates, key=lambda t: scores[t], reverse=True)
        matched = [t for t in ranked if scores[t] >= MIN_MATCH]
        clear = len(matched) == 1 or (len(matched) > 1 and scores[matched[0]] - scores[matched[1]] >= MIN_LEAD)
        if matched and clear:
            t = matched[0]
            doc, text = evidence[t]
            res = Resolution(True, t, names[t], [names[x] for x in matched[:CANDIDATES_SHOWN]],
                             f"its filings match \"{'; '.join(constraints.descriptors)}\" — {doc}: "
                             f"\"{_quote(text, ' '.join(constraints.descriptors))}\"", kind="resolved")
        elif matched:
            res = Resolution(True, candidates=[names[x] for x in matched[:CANDIDATES_SHOWN]], kind="ambiguous",
                             reason=f"{len(matched)} indexed companies match "
                                    f"\"{'; '.join(constraints.descriptors)}\" about equally")
        else:
            # Nothing clearly matches: say so, and offer the closest companies (if any come near)
            near = [names[x] for x in ranked if scores[x] >= MIN_MATCH / 5][:CANDIDATES_SHOWN]
            res = Resolution(True, candidates=near, kind="none",
                             reason=f"no indexed company clearly matches \"{'; '.join(constraints.descriptors)}\"")
        logger.info("company_resolution_scores", scores={t: round(s, 3) for t, s in scores.items()})
    elif len(candidates) == 1:
        t, a = next(iter(candidates.items()))
        where = (f"its 10-K gives its principal executive offices as {a.get('hq_city')}, {a.get('hq_state')} "
                 f"({a.get('hq_document_id')})" if constraints.hq_city or constraints.hq_state
                 else "it is the only indexed company " + " and ".join(stated))
        res = Resolution(True, t, names[t], [names[t]], where, kind="resolved")
    else:
        # Only a stated fact (e.g. the headquarters) makes the remaining companies worth listing
        shown = [names[t] for t in list(candidates)[:CANDIDATES_SHOWN]] if stated else []
        res = Resolution(True, candidates=shown, kind="ambiguous",
                         reason="the question doesn't say enough to tell the indexed companies apart"
                         + (f" ({len(candidates)} are {' and '.join(stated)})" if stated else ""))
    logger.info("company_resolution", question=question[:80], constraints=constraints.model_dump(),
                ticker=res.ticker, kind=res.kind, candidates=res.candidates, reason=res.reason[:160])
    return res


def rewrite_question(question: str, res: Resolution) -> str:
    """The question with the company named ("the company" → "NVIDIA Corporation")."""
    if not res.resolved:
        return question
    rewritten, n = _IMPLICIT.subn(res.name, question, count=1)
    return rewritten if n else f"{question} (about {res.name})"


def clarification_answer(res: Resolution) -> str:
    """Final answer when the company can't be determined from the data."""
    if res.kind == "none":
        closest = f" The closest are {', '.join(res.candidates)}." if res.candidates else ""
        return (f"This question doesn't name a company, and {res.reason} among the indexed filings.{closest} "
                "Which company do you mean?")
    if not res.candidates:
        return ("This question doesn't name a company or say enough to identify one among the indexed "
                "filings. Which company do you mean?")
    return (
        "This question doesn't name a company, and more than one indexed company fits it — "
        f"it could be about {', '.join(res.candidates)}. Which company do you mean?"
    )
