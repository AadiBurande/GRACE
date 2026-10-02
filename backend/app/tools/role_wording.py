"""
Which leadership role a question asks about, however it is worded.

"Who runs Qualcomm's finances?" and "Who is the finance chief at Texas
Instruments?" ask for the CFO without saying "CFO"; the keyword rules missed
them and the questions went to text search. Two steps, no per-question rules:

1. a small synonym list per role (precise; tried first), then
2. embedding similarity between the question (company names removed) and one
   short description per role — only for questions that ask for a person
   ("who…", "name the…"). The nearest description wins if it is close enough
   and clearly closer than the runner-up. Descriptions of non-leadership "who"
   questions (auditors, customers, competitors, suppliers) compete too: when
   one of those is nearest, the question is not a role question.

The embedding model is the configured embedding role (EMBED_*), the same one
the vector index uses.
"""

from __future__ import annotations

import asyncio
import math
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

from app.config.settings import settings
from app.utils.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class Role:
    key: str
    rel_type: str                       # HAS_CEO | HAS_EXECUTIVE | BOARD_MEMBER
    title_any: Tuple[str, ...]          # r.title must contain one of these (lower case); empty = any title
    title_none: Tuple[str, ...]         # … and none of these
    synonyms: Tuple[str, ...]           # regexes, matched at a word start in the lower-cased question
    description: str                    # what the role is, for embedding similarity


# Checked in this order (as the keyword rules were): the CEO, the board, then the
# executive functions; "chief executive officer" is the CEO, not "executive officers"
ROLES: Tuple[Role, ...] = (
    Role("ceo", "HAS_CEO", (), (),
         (r"ceos?\b", r"chief executives?\b", r"chief executive officers?\b"),
         "The chief executive officer (CEO): the person who leads, heads and runs the whole company."),
    Role("chair", "BOARD_MEMBER", ("chair",), ("committee",),
         (r"chair(?:man|woman|person)?\b", r"board chair"),
         "The chair of the board of directors: the person who chairs the company's board."),
    Role("board", "BOARD_MEMBER", (), (),
         (r"board", r"directors?\b"),
         "The members of the company's board of directors."),
    Role("general_counsel", "HAS_EXECUTIVE", ("counsel", "legal"), (),
         (r"general counsel", r"chief legal", r"top lawyer", r"legal chief", r"head of legal"),
         "The general counsel or chief legal officer: the company's top lawyer, in charge of its legal affairs."),
    Role("cfo", "HAS_EXECUTIVE", ("financial",), (),
         (r"cfos?\b", r"chief financial", r"finance chief", r"head of finance", r"finance head"),
         "The chief financial officer (CFO): the executive in charge of the company's finances, money, "
         "accounting and financial reporting."),
    Role("coo", "HAS_EXECUTIVE", ("operating",), (),
         (r"coos?\b", r"chief operating"),
         "The chief operating officer (COO): the executive in charge of the company's day-to-day operations."),
    Role("cto", "HAS_EXECUTIVE", ("chief technology",), (),
         (r"ctos?\b", r"chief technology"),
         "The chief technology officer (CTO): the executive in charge of the company's technology."),
    Role("executives", "HAS_EXECUTIVE", (), (),
         (r"executive officers?\b", r"executives\b", r"leadership team", r"officers\b"),
         "The company's executive officers: its senior leadership team."),
)
BY_KEY: Dict[str, Role] = {r.key: r for r in ROLES}

# "Who…" questions that are not about a company's leaders
NOT_A_ROLE: Tuple[str, ...] = (
    "Which accounting firm audits the company's financial statements?",
    "Who are the company's largest customers?",
    "Who are the company's main competitors?",
    "Who manufactures or supplies the company's products?",
    "Who owns the company's shares?",
)

# A question asking for a person ("who runs…", "name the…")
_PERSON_LOOKUP = re.compile(r"\b(who|whom|name the|which (?:person|executive|officer|leader))\b")
# A bare leadership verb with nothing after the company means its leader ("who heads KLA?");
# "who runs Qualcomm's finances?" names a function and is left to the embedding step
_LEADER_VERB = re.compile(r"\b(?:leads?|heads?|runs?|is in charge of)\s+the company\W*$")

# Calibrated for embeddinggemma on the OLD eval sets only (never held-out v3): plain role
# questions score 0.51-0.64 against their own description with margins 0.05-0.18; non-role
# "who" questions land nearest a not-a-role description. Recalibrate if EMBED_MODEL changes.
MIN_SIMILARITY = 0.50        # nearest role description at least this close (cosine)
MIN_MARGIN = 0.04            # … and this much closer than the runner-up (role or not-a-role)

_POOL = ThreadPoolExecutor(max_workers=1)


def synonym_role(question: str) -> Optional[Role]:
    """The role a question names with one of the listed words, if any."""
    q = question.lower()
    for role in ROLES:
        if any(re.search(rf"\b{s}", q) for s in role.synonyms):
            if role.key == "ceo" and re.search(r"\bboard\b", q):
                continue                      # "the CEO's seat on the board" is a board question
            return role
    return None


def _strip_companies(question: str) -> str:
    from app.tools.leadership_query import _companies

    text = question
    for company in _companies():
        for alias in sorted(company.aliases, key=len, reverse=True):
            if len(alias) >= 2:
                text = re.sub(rf"(?<![\w-]){re.escape(alias)}(?:'s|’s)?(?![\w-])", "the company", text,
                              flags=0 if alias.isupper() and len(alias) <= 5 else re.IGNORECASE)
    return text


def _embed_sync(texts: List[str]) -> List[List[float]]:
    """Embeddings from the configured embedding role, callable from sync code inside an event loop."""
    from app.llm.provider import get_embedder

    return _POOL.submit(lambda: asyncio.run(get_embedder().embed(texts))).result(timeout=60)


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


@lru_cache(maxsize=4)
def _prototype_vectors(embed_model: str) -> Tuple[Tuple[str, Tuple[float, ...]], ...]:
    """Role descriptions and not-a-role questions, embedded once per embedding model."""
    labels = [r.key for r in ROLES] + ["-"] * len(NOT_A_ROLE)
    texts = [settings.embed_document_prefix + r.description for r in ROLES] + \
            [settings.embed_document_prefix + t for t in NOT_A_ROLE]
    return tuple((label, tuple(v)) for label, v in zip(labels, _embed_sync(texts)))


@lru_cache(maxsize=512)
def embedding_role(question: str) -> Optional[str]:
    """Role key whose description is clearly nearest to a person-lookup question, else None."""
    if not _PERSON_LOOKUP.search(question.lower()):
        return None
    try:
        protos = _prototype_vectors(settings.embed_model)
        q = _embed_sync([settings.embed_query_prefix + _strip_companies(question)])[0]
    except Exception as e:  # no embedding model reachable: keyword rules only
        logger.warning("role_embedding_unavailable", error=str(e)[:120])
        return None
    ranked = sorted(((_cosine(q, v), label) for label, v in protos), reverse=True)
    (best, label), (second, _) = ranked[0], ranked[1]
    accepted = label != "-" and best >= MIN_SIMILARITY and best - second >= MIN_MARGIN
    logger.info("role_by_embedding", question=question[:80], best=label, similarity=round(best, 3),
                margin=round(best - second, 3), accepted=accepted)
    return label if accepted else None


def match_role(question: str) -> Optional[Role]:
    """The leadership role a question asks about: synonyms, a bare leadership verb, then embeddings."""
    role = synonym_role(question)
    if role is not None:
        return role
    if _PERSON_LOOKUP.search(question.lower()) and _LEADER_VERB.search(_strip_companies(question).lower()):
        return BY_KEY["ceo"]
    key = embedding_role(question)
    return BY_KEY[key] if key is not None else None
