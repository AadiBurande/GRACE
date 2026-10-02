"""
Resolve "the company" in a question that never names one.

Questions from outside the eval set often describe a company instead of
naming it ("…that allowed the company to anticipate the AI boom and become
the dominant supplier for data centers?"). With no company named, retrieval
ran over all 42 filings and the answer mixed equipment makers' text; the
filing that answers it (NVIDIA's 10-K) never came back.

Resolution combines two independent signals:
  1. LLM pick — the local model identifies the company from its description
     ("the dominant supplier for data centers"), given one-line profiles of the
     indexed companies (data/metadata/company_profiles.json,
     scripts/build_company_profiles.py). It is NOT shown the vote: in a first
     version it was, and it followed the vote to the company whose filings use
     the question's words most (AMD's 10-K says "AI boom"), not the company
     described.
  2. corpus check — whole-corpus vector search, similarity summed per ticker;
     the pick is accepted only if that company's filings are among the hits,
     so the answer can come from the filings.
Identifying the company may use what the model knows; the answer itself is
still built only from retrieved filing text. If the model can't decide, or
its pick has no matching filing text, the question is reported as ambiguous
with the top candidates by vote — never guessed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from app.config.settings import settings
from app.llm.provider import get_embedder, get_llm_provider
from app.tools.leadership_query import _companies, companies_in, person_anchor
from app.utils.logging import get_logger
from app.vector.chroma_client import chroma_client

logger = get_logger(__name__)

_PROFILES = Path(__file__).resolve().parents[3] / "data" / "metadata" / "company_profiles.json"
VOTE_TOP_K = 30
CANDIDATES_SHOWN = 3

# A singular company the question refers to without naming it
_IMPLICIT = re.compile(
    r"\b(the|this|that) (company|firm|business|chipmaker|chip maker|manufacturer|supplier|corporation)\b",
    re.IGNORECASE,
)
# Questions across companies are open on purpose ("which companies…", "each of…")
_PLURAL = re.compile(r"\b(companies|firms|which of|each of|all of|any of)\b", re.IGNORECASE)


@dataclass
class Resolution:
    triggered: bool
    ticker: Optional[str] = None
    name: str = ""
    candidates: List[str] = field(default_factory=list)   # company names, best first
    reason: str = ""

    @property
    def resolved(self) -> bool:
        return self.ticker is not None


class _Pick(BaseModel):
    ticker: str = Field(..., description="Ticker of the company the question describes, or 'unclear'")
    reason: str = Field("", description="One short sentence: which words in the question point to it")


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


@lru_cache(maxsize=1)
def load_profiles() -> Dict[str, Dict[str, str]]:
    try:
        return json.loads(_PROFILES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _names() -> Dict[str, str]:
    return {c.ticker: c.name for c in _companies()}


async def corpus_vote(question: str) -> List[tuple[str, float]]:
    """Tickers ranked by summed similarity of their chunks among the corpus-wide top hits."""
    if chroma_client._client is None:  # noqa: SLF001 — connect lazily outside the API lifespan
        chroma_client.connect()
    embedding = (await get_embedder().embed([settings.embed_query_prefix + question]))[0]
    hits = chroma_client.get_or_create_collection().query(
        query_embeddings=[embedding], n_results=VOTE_TOP_K, include=["metadatas", "distances"]
    )
    votes: Dict[str, float] = {}
    for meta, dist in zip(hits["metadatas"][0], hits["distances"][0]):
        m = re.match(r"DOC-([A-Z]+)-", meta.get("document_id", ""))
        if m:
            votes[m.group(1)] = votes.get(m.group(1), 0.0) + max(0.0, 1.0 - dist)
    return sorted(votes.items(), key=lambda kv: kv[1], reverse=True)


async def _llm_pick(question: str) -> _Pick:
    names, profiles = _names(), load_profiles()
    lines = [
        f"- {t}: {names.get(t, t)} — {profiles.get(t, {}).get('profile', '')[:300]}"
        for t in sorted(names)
    ]
    prompt = (
        f"Question: {question}\n\n"
        f"The question refers to one company without naming it. The candidate companies are:\n"
        + "\n".join(lines)
        + "\n\nWhich company does the question describe? Match its description (market position, "
        "products, history) to the company it best fits. Answer with the ticker, or 'unclear' if "
        "the description fits several companies about equally."
    )
    return await get_llm_provider().generate_structured(
        prompt=prompt, output_model=_Pick, temperature=0.0, max_tokens=120
    )


async def resolve_implicit_company(question: str) -> Resolution:
    """Which company an unnamed "the company" question is about (or why it is unclear)."""
    if not needs_resolution(question):
        return Resolution(triggered=False)
    names = _names()
    try:
        ranking = await corpus_vote(question)
        pick = await _llm_pick(question)
    except Exception as e:  # no index / model — leave the question as asked
        logger.warning("company_resolution_failed", error=str(e))
        return Resolution(triggered=False)

    in_corpus = {t for t, _ in ranking}
    ticker = pick.ticker.strip().upper()
    candidates = [names.get(t, t) for t, _ in ranking[:CANDIDATES_SHOWN]]
    if ticker in names and ticker in in_corpus:
        res = Resolution(True, ticker, names[ticker], candidates, pick.reason.strip())
    else:
        why = ("the description fits several companies" if ticker not in names
               else f"no filing text matching the question was found for {names[ticker]}")
        res = Resolution(True, None, "", candidates, why)
    logger.info("company_resolution", question=question[:80], ticker=res.ticker, vote=ranking[:5],
                pick=pick.ticker, reason=res.reason[:120])
    return res


def rewrite_question(question: str, res: Resolution) -> str:
    """The question with the company named ("the company" → "NVIDIA Corporation")."""
    if not res.resolved:
        return question
    rewritten, n = _IMPLICIT.subn(res.name, question, count=1)
    return rewritten if n else f"{question} (about {res.name})"


def clarification_answer(res: Resolution) -> str:
    """Final answer when the company can't be determined."""
    options = ", ".join(res.candidates) if res.candidates else "any of the indexed companies"
    return (
        "This question doesn't name a company, and the filings don't point clearly to one — "
        f"it could be about {options}. Please ask again with the company's name."
    )
