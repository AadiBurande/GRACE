"""
Deterministic Cypher for leadership questions (CEO, executives, board).

The local model writes shaky Cypher for these: it copied the company from the
prompt example ("CONTAINS 'nvidia'" for an Applied Materials question) and
referenced r.valid_from without binding r. Leadership questions about a known
company are regular enough to answer from templates over the temporal graph
(app/graph/temporal.py) — current holders, history over time, or directors
shared by two companies. Anything else still goes to LLM-generated Cypher.

Company names come from the filing manifest (one canonical Company node per
ticker), so a template can only ever reference a real ticker.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import List, Optional

from app.config.settings import settings
from app.graph.entity_resolution import CompanyRef, load_companies
from app.tools.role_wording import match_role
from app.utils.logging import get_logger

logger = get_logger(__name__)

_MANIFEST = Path(__file__).resolve().parents[3] / "data" / "metadata" / "manifest.json"

_HISTORY_CUES = re.compile(
    r"\b(was|were|earlier|previous|previously|former|history|historical|changed?|changes|before|prior|"
    r"over time|succeeded|replaced|then)\b",
    re.IGNORECASE,
)
_OVERLAP_CUES = re.compile(r"\b(overlap|both|shared?|in common|common|same)\b", re.IGNORECASE)
_JOINED_CUES = re.compile(r"\b(joined|joins?|joining|new|newly|appointed|added|elected)\b", re.IGNORECASE)
_LEFT_CUES = re.compile(
    r"\b(left|leave|leaving|departed|departure|no longer|stepped down|retired|resigned)\b", re.IGNORECASE
)

# A person the question anchors on instead of a company: "the company led by
# Timothy Archer", "the company whose CFO is Colette Kress", "does Sanjay
# Mehrotra lead". Names are two to four capitalised words.
_NAME = r"(?P<name>[A-Z][\w'’.-]*(?:\s+[A-Z][\w'’.-]*){1,3})"
_PERSON_ANCHORS = [
    re.compile(p) for p in (
        rf"\b(?:led|headed|run) by {_NAME}",
        rf"\bwhose (?:CEO|CFO|COO|CTO|[Cc]hief [a-z]+ [Oo]fficer|[a-z ]*executive) is {_NAME}",
        rf"\bwhere {_NAME} (?:is|serves as)\b[^?]*",
        rf"\b(?:does|did) {_NAME} (?:lead|head|run)\b",
        rf"\b(?:company|firm) named {_NAME}",
        rf"\b{_NAME}(?:'s|’s) company\b",
    )
]


@lru_cache(maxsize=1)
def _companies() -> tuple[CompanyRef, ...]:
    try:
        return tuple(load_companies(_MANIFEST).values())
    except (OSError, ValueError):
        return ()


def companies_in(question: str) -> List[str]:
    """Tickers of known companies named in the question, in order of mention."""
    found: list[tuple[int, str]] = []
    for company in _companies():
        best: Optional[int] = None
        for alias in company.aliases:
            if len(alias) < 2:
                continue
            # Tickers must be written in capitals ("MU" is a word otherwise), and so must a name that
            # is also an ordinary word ("Cadence"); other names match in any case
            m = re.search(rf"(?<![\w-]){re.escape(alias)}(?:'s|’s)?(?![\w-])", question, company.match_flags(alias))
            if m and (best is None or m.start() < best):
                best = m.start()
        if best is not None:
            found.append((best, company.ticker))
    return [t for _, t in sorted(found)]


@dataclass
class LeadershipIntent:
    rel_type: str                  # HAS_CEO | BOARD_MEMBER | HAS_EXECUTIVE
    tickers: List[str]
    history: bool = False
    overlap: bool = False
    title_filter: str = ""         # e.g. "financial" for CFO questions
    title_any: tuple = ()          # r.title contains one of these ("counsel", "legal" for General Counsel)
    title_none: tuple = ()         # … and none of these ("committee": a committee chair is not the board chair)
    joined: bool = False           # "which directors joined / were appointed"
    left: bool = False             # "which director is no longer on the board"
    anchor_name: str = ""          # person the question identifies the company by
    company_only: bool = False     # anchored question asks only for the company ("which company does X lead")


def _role_fields(question: str) -> Optional[dict]:
    """Relationship type and title filters for the role a question asks about (app.tools.role_wording)."""
    role = match_role(question)
    if role is None:
        return None
    return {"rel_type": role.rel_type, "title_filter": role.title_any[0] if role.title_any else "",
            "title_any": role.title_any, "title_none": role.title_none}


def person_anchor(question: str) -> Optional[re.Match]:
    """The clause naming the person a question identifies a company by, if any."""
    for pattern in _PERSON_ANCHORS:
        m = pattern.search(question)
        if m and not companies_in(m.group("name")):
            return m
    return None


def detect_intent(question: str) -> Optional[LeadershipIntent]:
    q = question.lower()
    tickers = companies_in(question)
    if not tickers:
        anchor = person_anchor(question)
        if anchor is None:
            return None
        # The role asked for is outside the anchor clause ("the CEO of the company
        # where Colette Kress is CFO" asks for the CEO)
        rest = question[:anchor.start()] + " " + question[anchor.end():]
        role = _role_fields(rest)
        return LeadershipIntent(
            **(role or {"rel_type": "HAS_CEO"}),
            tickers=[],
            anchor_name=anchor.group("name"),
            company_only=role is None,
        )
    role = _role_fields(question)
    if role is None:
        return None
    overlap = role["rel_type"] == "BOARD_MEMBER" and len(tickers) >= 2 and bool(_OVERLAP_CUES.search(question))
    joined = not overlap and bool(_JOINED_CUES.search(question))
    left = not overlap and not joined and bool(_LEFT_CUES.search(question))
    return LeadershipIntent(
        **role,
        tickers=tickers,
        history=bool(_HISTORY_CUES.search(question)),
        overlap=overlap,
        joined=joined,
        left=left,
    )


def _title_condition(intent: LeadershipIntent) -> str:
    """Cypher condition on r.title (empty when the role needs none). Filter words are fixed strings."""
    any_of = intent.title_any or ((intent.title_filter,) if intent.title_filter else ())
    parts = []
    if any_of:
        parts.append("(" + " OR ".join(f"toLower(r.title) CONTAINS '{t}'" for t in any_of) + ")")
    parts += [f"NOT toLower(r.title) CONTAINS '{t}'" for t in intent.title_none]
    return " AND ".join(parts)


def _ticker_list(tickers: List[str]) -> str:
    # Tickers come from the manifest whitelist, never from free text — safe to inline
    return "[" + ", ".join(f"'{t}'" for t in tickers) + "]"


def _name_conditions(var: str, name: str) -> str:
    # Letters only, so the name is safe to inline; initials are skipped
    tokens = [t.lower() for t in re.findall(r"[A-Za-z]{2,}", name)]
    return " AND ".join(f"toLower({var}.name) CONTAINS '{t}'" for t in tokens) or "false"


def leadership_cypher(question: str) -> Optional[str]:
    """Read-only Cypher answering a leadership question, or None if it isn't one."""
    intent = detect_intent(question)
    if intent is None:
        return None
    temporal = settings.temporal_graph

    def current(var: str) -> str:
        return f"{var}.valid_to IS NULL" if temporal else "true"

    title_cond = _title_condition(intent)
    title = f" AND {title_cond}" if title_cond else ""

    if intent.anchor_name:
        cypher = (
            f"MATCH (c:Company)-[a:HAS_CEO|HAS_EXECUTIVE]->(anchor:Person)\n"
            f"WHERE {_name_conditions('anchor', intent.anchor_name)} AND {current('a')}\n"
        )
        columns = ("c.name AS company, c.ticker AS ticker, anchor.name AS anchor_person, "
                   "type(a) AS anchor_role, a.title AS anchor_title")
        if not intent.company_only:
            cypher += (
                f"OPTIONAL MATCH (c)-[r:{intent.rel_type}]->(p:Person)\n"
                f"WHERE {current('r')}{title}\n"
            )
            columns += ", p.name AS person, r.title AS title"
        return cypher + f"RETURN DISTINCT {columns}\nLIMIT 25"

    if intent.overlap:
        a, b = intent.tickers[:2]
        # Always one row: an empty shared list is the answer "no overlap", with both
        # board sizes as evidence that the lookup itself found the boards
        return (
            f"MATCH (a:Company {{ticker: '{a}'}}), (b:Company {{ticker: '{b}'}})\n"
            f"OPTIONAL MATCH (a)-[r1:BOARD_MEMBER]->(p:Person)<-[r2:BOARD_MEMBER]-(b)\n"
            f"WHERE {current('r1')} AND {current('r2')}\n"
            f"WITH a, b, collect(DISTINCT p.name) AS shared\n"
            f"OPTIONAL MATCH (a)-[ra:BOARD_MEMBER]->(pa:Person)\n"
            f"WHERE {current('ra')}\n"
            f"WITH a, b, shared, count(DISTINCT pa) AS a_directors\n"
            f"OPTIONAL MATCH (b)-[rb:BOARD_MEMBER]->(pb:Person)\n"
            f"WHERE {current('rb')}\n"
            f"RETURN a.name AS company_a, b.name AS company_b, shared AS shared_directors, "
            f"size(shared) AS shared_count, a_directors AS company_a_directors, "
            f"count(DISTINCT pb) AS company_b_directors"
        )

    companies = f"c.ticker IN {_ticker_list(intent.tickers)}"
    if temporal and intent.joined:
        # Edges opened after a company's first snapshot are real arrivals; the
        # first snapshot opens every edge at once, so its members' join date is unknown
        return (
            f"MATCH (c:Company)-[r:{intent.rel_type}]->(p:Person)\n"
            f"WHERE {companies}{title}\n"
            f"WITH c, min(r.valid_from) AS first_snapshot, "
            f"collect({{person: p.name, title: r.title, valid_from: r.valid_from, valid_to: r.valid_to, "
            f"source: r.source_document_id}}) AS rows\n"
            f"UNWIND rows AS x\n"
            f"WITH c, first_snapshot, x WHERE x.valid_from > first_snapshot\n"
            f"RETURN c.name AS company, x.person AS person, x.title AS title, x.valid_from AS joined, "
            f"x.valid_to AS valid_to, x.source AS source_document_id\n"
            f"ORDER BY joined DESC\n"
            f"LIMIT 50"
        )
    if temporal and intent.left:
        return (
            f"MATCH (c:Company)-[r:{intent.rel_type}]->(p:Person)\n"
            f"WHERE {companies} AND r.valid_to IS NOT NULL{title}\n"
            f"RETURN c.name AS company, p.name AS person, r.title AS title, r.valid_from AS valid_from, "
            f"r.valid_to AS valid_to, r.closed_by AS closed_by\n"
            f"ORDER BY r.valid_to DESC\n"
            f"LIMIT 50"
        )

    where = [companies]
    if not intent.history:
        where.append(current("r"))
    if title_cond:
        where.append(title_cond)
    columns = ["c.name AS company", "p.name AS person", "r.title AS title"]
    if temporal:
        columns += [
            "r.valid_from AS valid_from", "r.valid_to AS valid_to",
            "r.interim AS interim", "r.source_document_id AS source_document_id",
        ]
    order = "c.name, r.valid_from, p.name" if temporal else "c.name, p.name"
    return (
        f"MATCH (c:Company)-[r:{intent.rel_type}]->(p:Person)\n"
        f"WHERE {' AND '.join(where)}\n"
        f"RETURN {', '.join(columns)}\n"
        f"ORDER BY {order}\n"
        f"LIMIT 50"
    )
