"""
Temporal versioning — fact validity tracking on graph edges.

Research Contribution #3: a temporally-versioned, incrementally updated graph.

Each filing is a dated snapshot of a company's leadership. Applying snapshots
in filing-date order turns them into versioned edges:

  (:Company)-[:HAS_CEO {valid_from, valid_to, source_document_id,
                         closed_by, confirmed_by, interim}]->(:Person)

  - a person newly reported in a role → a new edge, valid_from = filing date
  - a person no longer reported      → the open edge is closed,
                                        valid_to = filing date (never deleted)
  - a person reported again          → the filing is added to confirmed_by

Nothing is silently overwritten: a CEO change leaves the old edge in place
with an end date, so "who was CEO in the earlier filing?" stays answerable.

Only authoritative sources close edges: a proxy statement lists the whole
board, so it can end a board seat; a 10-K does not list directors, so it
never does. valid_from / valid_to are the dates of the *filings* that first
reported / stopped reporting the fact — not the legal appointment dates.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.graph.entity_resolution import CompanyRef, person_id, person_key
from app.graph.leadership import FilingSnapshot
from app.utils.logging import get_logger

logger = get_logger(__name__)

LEADERSHIP_RELS = ("HAS_CEO", "HAS_EXECUTIVE", "BOARD_MEMBER")
# A proxy that yields fewer directors than this was probably extracted
# incompletely — it may add seats but must not close the others.
MIN_BOARD_SIZE_TO_CLOSE = 5


def snapshot_people(snapshot: FilingSnapshot, rel_type: str) -> List[str]:
    return {
        "HAS_CEO": snapshot.ceo,
        "HAS_EXECUTIVE": snapshot.executives,
        "BOARD_MEMBER": snapshot.directors,
    }[rel_type]


def is_authoritative(snapshot: FilingSnapshot, rel_type: str) -> bool:
    """May this filing END a relationship of this type?"""
    people = snapshot_people(snapshot, rel_type)
    if rel_type == "HAS_CEO":
        return bool(people)                       # any filing naming a CEO states who it is now
    if rel_type == "BOARD_MEMBER":
        if not snapshot.is_proxy:
            return False
        # Roster check: a director is gone only when the proxy's own list was read in full
        # (as many directors as it states) and the person is not on it
        complete = getattr(snapshot, "directors_complete", None)
        if complete is not None:
            return bool(complete)
        return len(people) >= MIN_BOARD_SIZE_TO_CLOSE     # snapshots from before the roster check
    if rel_type == "HAS_EXECUTIVE":
        # 10-Ks carry the "Information About Our Executive Officers" list;
        # proxies discuss named executive officers, including departed ones. A proxy's own
        # Roster check: only a filing's own executive-officer table, read as such, ends a tenure —
        # the 10-K's, or the proxy's when the 10-K incorporates it by reference. A 10-K without the
        # table names officers in passing, and a proxy's named-executive-officers list is partial.
        complete = getattr(snapshot, "executives_complete", None)
        if complete is not None:
            return bool(complete)
        return not snapshot.is_proxy and len(people) >= 2      # snapshots from before the roster check
    return False


@dataclass
class SnapshotPlan:
    """What applying one filing does to one relationship type."""
    rel_type: str
    to_open: List[str] = field(default_factory=list)      # display names
    to_close: List[str] = field(default_factory=list)     # person keys
    confirmed: List[str] = field(default_factory=list)    # person keys


def plan_snapshot(open_keys: Iterable[str], snapshot: FilingSnapshot, rel_type: str) -> SnapshotPlan:
    """Diff the currently open edges against a filing's snapshot (pure function)."""
    open_set = set(open_keys)
    reported = {person_key(n): n for n in snapshot_people(snapshot, rel_type)}
    plan = SnapshotPlan(rel_type)
    plan.to_open = sorted(name for key, name in reported.items() if key not in open_set)
    plan.confirmed = sorted(key for key in reported if key in open_set)
    if is_authoritative(snapshot, rel_type):
        to_close = open_set - set(reported)
        if rel_type == "BOARD_MEMBER":
            # A sitting CEO keeps their board seat: when a proxy that still names someone
            # CEO misses them in the director list, that is an extraction gap, not a departure
            to_close -= {person_key(n) for n in snapshot.ceo}
        if rel_type == "HAS_EXECUTIVE":
            # An executive the extraction missed but the filing still names as an
            # officer (signature page) stays open: confirmed, not closed
            still = {person_key(n) for n in getattr(snapshot, "executives_still_named", [])}
            kept = to_close & still
            to_close -= kept
            plan.confirmed = sorted(set(plan.confirmed) | kept)
        plan.to_close = sorted(to_close)
    return plan


# ── In-memory timeline (replay + tests) ──────────────────────────────────────

@dataclass
class EdgeVersion:
    rel_type: str
    ticker: str
    person_key: str
    person_name: str
    valid_from: str
    source_document_id: str
    valid_to: Optional[str] = None
    closed_by: Optional[str] = None
    confirmed_by: List[str] = field(default_factory=list)
    interim: bool = False
    title: str = ""

    @property
    def is_open(self) -> bool:
        return self.valid_to is None


class Timeline:
    """All edge versions for a set of companies, built by applying snapshots in order."""

    def __init__(self) -> None:
        self.edges: List[EdgeVersion] = []

    def open_edges(self, ticker: str, rel_type: str) -> Dict[str, EdgeVersion]:
        return {
            e.person_key: e for e in self.edges
            if e.ticker == ticker and e.rel_type == rel_type and e.is_open
        }

    def apply(self, snapshot: FilingSnapshot) -> Dict[str, SnapshotPlan]:
        plans: Dict[str, SnapshotPlan] = {}
        for rel in LEADERSHIP_RELS:
            open_now = self.open_edges(snapshot.ticker, rel)
            plan = plan_snapshot(open_now.keys(), snapshot, rel)
            for key in plan.to_close:
                open_now[key].valid_to = snapshot.filing_date
                open_now[key].closed_by = snapshot.document_id
            for key in plan.confirmed:
                open_now[key].confirmed_by.append(snapshot.document_id)
            for name in plan.to_open:
                self.edges.append(EdgeVersion(
                    rel_type=rel,
                    ticker=snapshot.ticker,
                    person_key=person_key(name),
                    person_name=name,
                    valid_from=snapshot.filing_date,
                    source_document_id=snapshot.document_id,
                    interim=rel == "HAS_CEO" and snapshot.interim_ceo,
                    title=snapshot.titles.get(name, ""),
                ))
            plans[rel] = plan
        return plans


def replay(snapshots: Iterable[FilingSnapshot]) -> Timeline:
    """Apply snapshots in filing-date order (per company) and return the timeline."""
    timeline = Timeline()
    for snap in sorted(snapshots, key=lambda s: (s.ticker, s.filing_date, s.document_id)):
        plans = timeline.apply(snap)
        logger.info(
            "temporal_snapshot_applied",
            document_id=snap.document_id,
            opened={r: len(p.to_open) for r, p in plans.items()},
            closed={r: len(p.to_close) for r, p in plans.items()},
        )
    return timeline


# ── Neo4j persistence ────────────────────────────────────────────────────────

async def write_timeline(
    client: Any,
    companies: Dict[str, CompanyRef],
    timeline: Timeline,
    remove_untimed_leadership: bool = True,
    clear_tickers: Optional[Iterable[str]] = None,
    identities: Optional[Dict[Tuple[str, str], str]] = None,
) -> Dict[str, int]:
    """Write the timeline to Neo4j (idempotent for the companies involved).

    identities: (ticker, person key) → Person node id (person_identity.resolve_identities). Two
    companies' people share a node only when it maps them to the same id; without it a person is
    identified by name alone.

    Existing temporal edges of these companies — plus any in clear_tickers,
    e.g. a company excluded from this build — are replaced by the replayed
    history. The old untimed leadership edges from the generic extractor
    (the source of mislabelled people) are removed when requested.
    """
    tickers = sorted({e.ticker for e in timeline.edges} | set(clear_tickers or ()))
    company_rows = [
        {"id": companies[t].id, "name": companies[t].name, "ticker": t, "aliases": companies[t].aliases}
        for t in sorted({e.ticker for e in timeline.edges}) if t in companies
    ]
    await client.execute_write(
        """
        UNWIND $rows AS row
        MERGE (c:Company {id: row.id})
        SET c.name = row.name, c.ticker = row.ticker, c.aliases = row.aliases, c.canonical = true
        """,
        {"rows": company_rows},
    )

    removed_untimed = 0
    if remove_untimed_leadership:
        res = await client.execute_write(
            """
            MATCH ()-[r]->() WHERE type(r) IN $rels AND r.temporal IS NULL
            DELETE r RETURN count(r) AS n
            """,
            {"rels": list(LEADERSHIP_RELS)},
        )
        removed_untimed = res[0]["n"] if res else 0

    await client.execute_write(
        """
        MATCH (c:Company)-[r]->(:Person) WHERE c.ticker IN $tickers AND r.temporal = true
        DELETE r
        """,
        {"tickers": tickers},
    )

    people: Dict[str, Dict[str, Any]] = {}
    node_of: Dict[Tuple[str, str], str] = {}
    for e in timeline.edges:
        node_id = (identities or {}).get((e.ticker, e.person_key)) or person_id(e.person_name)
        node_of[(e.ticker, e.person_key)] = node_id
        p = people.setdefault(node_id, {"id": node_id, "name": e.person_name, "aliases": set()})
        p["aliases"].add(e.person_name)
        if len(e.person_name) > len(p["name"]):
            p["name"] = e.person_name
    await client.execute_write(
        """
        UNWIND $rows AS row
        MERGE (p:Person {id: row.id})
        SET p.name = row.name, p.aliases = row.aliases
        """,
        {"rows": [{**p, "aliases": sorted(p["aliases"])} for p in people.values()]},
    )

    written = 0
    for rel in LEADERSHIP_RELS:
        rows = [
            {
                "company_id": companies[e.ticker].id,
                "person_id": node_of[(e.ticker, e.person_key)],
                "props": {
                    "temporal": True,
                    "valid_from": e.valid_from,
                    "valid_to": e.valid_to,
                    "source_document_id": e.source_document_id,
                    "closed_by": e.closed_by,
                    "confirmed_by": e.confirmed_by,
                    "interim": e.interim,
                    "title": e.title,
                },
            }
            for e in timeline.edges if e.rel_type == rel and e.ticker in companies
        ]
        if not rows:
            continue
        # CREATE (not MERGE): a person who leaves and returns gets a second, separate interval
        await client.execute_write(
            f"""
            UNWIND $rows AS row
            MATCH (c:Company {{id: row.company_id}}), (p:Person {{id: row.person_id}})
            CREATE (c)-[r:{rel}]->(p)
            SET r = row.props
            """,
            {"rows": rows},
        )
        written += len(rows)

    # A person node left with no relationship at all (a name that was split or dropped) says nothing
    res = await client.execute_write("MATCH (p:Person) WHERE NOT (p)--() DELETE p RETURN count(p) AS n", {})
    removed_people = res[0]["n"] if res else 0

    stats = {
        "companies": len(company_rows),
        "people": len(people),
        "removed_unlinked_people": removed_people,
        "edges": written,
        "open_edges": sum(1 for e in timeline.edges if e.is_open),
        "removed_untimed_edges": removed_untimed,
    }
    logger.info("temporal_timeline_written", **stats)
    return stats


async def leaders_as_of(client: Any, ticker: str, rel_type: str, as_of: Optional[str] = None) -> List[str]:
    """Names holding a leadership role at a company — now (as_of=None) or on a date.

    A role held on date D was first reported on or before D and not yet
    reported as ended on D: valid_from <= D < valid_to.
    """
    if rel_type not in LEADERSHIP_RELS:
        raise ValueError(f"Not a leadership relationship: {rel_type}")
    if as_of is None:
        where = "r.valid_to IS NULL"
    else:
        where = "r.valid_from <= $as_of AND (r.valid_to IS NULL OR r.valid_to > $as_of)"
    rows = await client.execute_read(
        f"""
        MATCH (c:Company {{ticker: $ticker}})-[r:{rel_type}]->(p:Person)
        WHERE r.temporal = true AND {where}
        RETURN p.name AS name ORDER BY name
        """,
        {"ticker": ticker, "as_of": as_of},
    )
    return [row["name"] for row in rows]


def edge_history(timeline: Timeline, ticker: str, rel_type: str) -> List[Tuple[str, str, Optional[str]]]:
    """(name, valid_from, valid_to) for a company's edges of one type, oldest first."""
    rows = [
        (e.person_name, e.valid_from, e.valid_to)
        for e in timeline.edges if e.ticker == ticker and e.rel_type == rel_type
    ]
    return sorted(rows, key=lambda r: (r[1], r[0]))
