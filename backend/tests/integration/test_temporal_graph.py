"""
Integration test from the spec (Phase 6): ingest a later filing with a changed
fact (a new CEO) and confirm "who is CEO now" and "who was CEO in the earlier
filing" resolve to different, correct answers from the temporal graph.

Runs against the live Neo4j under a throwaway company (ticker ZZTEST) and
throwaway people, so the real graph is untouched; everything it writes is
deleted afterwards. Skipped when Neo4j is not reachable.
"""

import pytest

from app.graph.entity_resolution import CompanyRef
from app.graph.leadership import FilingSnapshot
from app.graph.neo4j_client import Neo4jClient
from app.graph.temporal import leaders_as_of, replay, write_timeline

TICKER = "ZZTEST"
OLD_CEO, INTERIM, NEW_CEO = "Zeta Oldfield", "Zeta Interimson", "Zeta Newcombe"


def _snap(doc, date, ceo, interim=False, ftype="10-K"):
    return FilingSnapshot(document_id=doc, ticker=TICKER, filing_type=ftype, filing_date=date,
                          ceo=list(ceo), interim_ceo=interim)


@pytest.fixture
async def neo4j():
    client = Neo4jClient()
    try:
        await client.connect()
    except Exception:
        pytest.skip("Neo4j is not reachable")
    yield client
    await client.execute_write(
        "MATCH (c:Company {ticker: $t}) OPTIONAL MATCH (c)-[r]->(p:Person) DETACH DELETE c, p",
        {"t": TICKER},
    )
    await client.close()


async def test_ceo_now_vs_then_after_a_later_filing(neo4j):
    companies = {TICKER: CompanyRef(TICKER, "Zeta Test Corporation", ["Zeta Test", TICKER])}

    # First filing only: the old CEO is the answer to both questions
    first = [_snap("DOC-ZZTEST-10-K-2024", "2024-02-01", [OLD_CEO])]
    await write_timeline(neo4j, companies, replay(first), remove_untimed_leadership=False)
    assert await leaders_as_of(neo4j, TICKER, "HAS_CEO") == [OLD_CEO]

    # Later filings report an interim CEO, then a new permanent CEO
    later = first + [
        _snap("DOC-ZZTEST-10-K-2025", "2025-01-30", [INTERIM], interim=True),
        _snap("DOC-ZZTEST-DEF14A-2025", "2025-04-10", [NEW_CEO], ftype="DEF-14A"),
    ]
    await write_timeline(neo4j, companies, replay(later), remove_untimed_leadership=False)

    assert await leaders_as_of(neo4j, TICKER, "HAS_CEO") == [NEW_CEO]                     # now
    assert await leaders_as_of(neo4j, TICKER, "HAS_CEO", "2024-06-30") == [OLD_CEO]       # earlier filing
    assert await leaders_as_of(neo4j, TICKER, "HAS_CEO", "2025-02-15") == [INTERIM]       # in between

    # Nothing was overwritten: all three versions exist with non-overlapping ranges
    rows = await neo4j.execute_read(
        """
        MATCH (:Company {ticker: $t})-[r:HAS_CEO]->(p:Person)
        RETURN p.name AS name, r.valid_from AS f, r.valid_to AS t ORDER BY f
        """,
        {"t": TICKER},
    )
    assert [(r["name"], r["f"], r["t"]) for r in rows] == [
        (OLD_CEO, "2024-02-01", "2025-01-30"),
        (INTERIM, "2025-01-30", "2025-04-10"),
        (NEW_CEO, "2025-04-10", None),
    ]


async def test_real_graph_has_intels_ceo_change(neo4j):
    """The corpus itself: Intel's interim co-CEOs, then Lip-Bu Tan (skipped if not built yet)."""
    if not await leaders_as_of(neo4j, "INTC", "HAS_CEO"):
        pytest.skip("Leadership graph not built (run scripts/build_leadership_graph.py)")
    assert await leaders_as_of(neo4j, "INTC", "HAS_CEO") == ["Lip-Bu Tan"]
    assert await leaders_as_of(neo4j, "INTC", "HAS_CEO", "2025-02-15") == [
        "David Zinsner", "Michelle Johnston Holthaus",
    ]
