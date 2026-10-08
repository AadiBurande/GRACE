"""
Unit tests for the temporally-versioned leadership graph (Contribution #3).

The CEO-change case mirrors the corpus: Intel's January 2025 10-K names
interim co-CEOs (Zinsner, Holthaus); its March 2025 proxy and January 2026
10-K name Lip-Bu Tan.
"""

from app.graph.leadership import FilingSnapshot
from app.graph.temporal import (
    Timeline,
    edge_history,
    is_authoritative,
    plan_snapshot,
    replay,
    write_timeline,
)
from app.graph.entity_resolution import CompanyRef, person_key

BOARD_2025 = ["Frank Yeary", "James Goetz", "Omar Ishrak", "Tsu-Jae King Liu", "Eric Meurice", "Steve Sanghi", "Stacy Smith"]


def _snap(doc, ftype, date, ceo=(), interim=False, execs=(), directors=()):
    return FilingSnapshot(
        document_id=doc, ticker="INTC", filing_type=ftype, filing_date=date,
        ceo=list(ceo), interim_ceo=interim, executives=list(execs), directors=list(directors),
    )


INTEL_FILINGS = [
    _snap("DOC-INTC-10-K-2025", "10-K", "2025-01-31",
          ceo=["David Zinsner", "Michelle Johnston Holthaus"], interim=True,
          execs=["April Miller Boise", "Scott Gawel"]),
    _snap("DOC-INTC-DEF14A-2025", "DEF-14A", "2025-03-27",
          ceo=["Lip-Bu Tan"], directors=BOARD_2025 + ["Lip-Bu Tan"]),
    _snap("DOC-INTC-10-K-2026", "10-K", "2026-01-23",
          ceo=["Lip-Bu Tan"], execs=["David Zinsner", "April Miller Boise"]),
]


class TestPlanSnapshot:
    def test_new_people_open_and_missing_people_close(self):
        snap = _snap("D2", "DEF-14A", "2025-03-27", ceo=["Lip-Bu Tan"])
        plan = plan_snapshot([person_key("David Zinsner")], snap, "HAS_CEO")
        assert plan.to_open == ["Lip-Bu Tan"]
        assert plan.to_close == [person_key("David Zinsner")]

    def test_people_still_reported_are_confirmed_not_reopened(self):
        snap = _snap("D3", "10-K", "2026-01-23", ceo=["Lip-Bu Tan"])
        plan = plan_snapshot([person_key("Lip-Bu Tan")], snap, "HAS_CEO")
        assert plan.to_open == [] and plan.to_close == []
        assert plan.confirmed == [person_key("Lip-Bu Tan")]

    def test_a_10k_never_closes_board_seats(self):
        ten_k = _snap("D3", "10-K", "2026-01-23", ceo=["Lip-Bu Tan"])
        assert not is_authoritative(ten_k, "BOARD_MEMBER")
        plan = plan_snapshot([person_key(n) for n in BOARD_2025], ten_k, "BOARD_MEMBER")
        assert plan.to_close == []

    def test_a_sitting_ceo_keeps_the_board_seat_when_a_proxy_misses_them(self):
        board = ["Hock E. Tan", "Diane Bryant", "Gayla Delly", "Kenneth Hao", "Eddy Hartenstein", "Check Kian Low"]
        snap = _snap("D5", "DEF-14A", "2026-03-02", ceo=["Hock E. Tan"], directors=board[1:])
        plan = plan_snapshot([person_key(n) for n in board], snap, "BOARD_MEMBER")
        assert person_key("Hock E. Tan") not in plan.to_close

    def test_an_incomplete_proxy_board_does_not_close_seats(self):
        thin = _snap("D4", "DEF-14A", "2026-03-23", directors=["Lip-Bu Tan", "Frank Yeary"])
        plan = plan_snapshot([person_key(n) for n in BOARD_2025], thin, "BOARD_MEMBER")
        assert plan.to_close == []


class TestCeoChange:
    def test_interim_co_ceos_are_closed_when_the_new_ceo_is_reported(self):
        timeline = replay(INTEL_FILINGS)
        history = edge_history(timeline, "INTC", "HAS_CEO")
        assert history == [
            ("David Zinsner", "2025-01-31", "2025-03-27"),
            ("Michelle Johnston Holthaus", "2025-01-31", "2025-03-27"),
            ("Lip-Bu Tan", "2025-03-27", None),
        ]

    def test_closed_edges_are_kept_with_provenance(self):
        timeline = replay(INTEL_FILINGS)
        zinsner = next(e for e in timeline.edges if e.rel_type == "HAS_CEO" and e.person_name == "David Zinsner")
        assert zinsner.interim and zinsner.source_document_id == "DOC-INTC-10-K-2025"
        assert zinsner.closed_by == "DOC-INTC-DEF14A-2025"
        tan = next(e for e in timeline.edges if e.rel_type == "HAS_CEO" and e.person_name == "Lip-Bu Tan")
        assert tan.confirmed_by == ["DOC-INTC-10-K-2026"]

    def test_exactly_one_open_ceo_edge_after_replay(self):
        timeline = replay(INTEL_FILINGS)
        assert list(timeline.open_edges("INTC", "HAS_CEO")) == [person_key("Lip-Bu Tan")]

    def test_board_seats_survive_the_following_10k(self):
        timeline = replay(INTEL_FILINGS)
        assert len(timeline.open_edges("INTC", "BOARD_MEMBER")) == len(BOARD_2025) + 1

    def test_replay_order_is_by_filing_date_not_input_order(self):
        assert edge_history(replay(reversed(INTEL_FILINGS)), "INTC", "HAS_CEO") == \
            edge_history(replay(INTEL_FILINGS), "INTC", "HAS_CEO")

    def test_a_returning_person_gets_a_second_interval(self):
        timeline = Timeline()
        timeline.apply(_snap("A", "10-K", "2024-01-01", ceo=["Ann Lee"]))
        timeline.apply(_snap("B", "10-K", "2025-01-01", ceo=["Bob Park"]))
        timeline.apply(_snap("C", "10-K", "2026-01-01", ceo=["Ann Lee"]))
        assert edge_history(timeline, "INTC", "HAS_CEO") == [
            ("Ann Lee", "2024-01-01", "2025-01-01"),
            ("Bob Park", "2025-01-01", "2026-01-01"),
            ("Ann Lee", "2026-01-01", None),
        ]


class FakeClient:
    def __init__(self):
        self.calls = []

    async def execute_write(self, query, params=None):
        self.calls.append((query, params or {}))
        return [{"n": 3}] if "RETURN count" in query else []


async def test_write_timeline_is_idempotent_and_writes_valid_dates():
    client = FakeClient()
    companies = {"INTC": CompanyRef("INTC", "Intel Corporation", ["Intel", "INTC"])}
    stats = await write_timeline(client, companies, replay(INTEL_FILINGS))

    queries = [q for q, _ in client.calls]
    # Old untimed leadership edges removed, then this company's temporal edges replaced
    assert any("r.temporal IS NULL" in q and "DELETE r" in q for q in queries)
    assert any("r.temporal = true" in q and "DELETE r" in q for q in queries)
    ceo_rows = next(p["rows"] for q, p in client.calls if "CREATE (c)-[r:HAS_CEO]" in q)
    assert {r["props"]["valid_from"] for r in ceo_rows} == {"2025-01-31", "2025-03-27"}
    assert all(r["props"]["temporal"] for r in ceo_rows)
    assert stats["companies"] == 1 and stats["removed_untimed_edges"] == 3


async def test_write_timeline_gives_people_who_only_share_a_name_separate_nodes():
    client = FakeClient()
    companies = {"INTC": CompanyRef("INTC", "Intel Corporation", ["Intel", "INTC"]),
                 "TER": CompanyRef("TER", "Teradyne", ["Teradyne", "TER"])}
    snaps = [
        FilingSnapshot(document_id="DOC-INTC-DEF14A-2026", ticker="INTC", filing_type="DEF-14A", filing_date="2026-03-20",
                       ceo=[], executives=[], directors=["Gregory D. Smith", "Frank Yeary"]),
        FilingSnapshot(document_id="DOC-TER-DEF14A-2026", ticker="TER", filing_type="DEF-14A", filing_date="2026-03-25",
                       ceo=["Gregory S. Smith"], executives=[], directors=["Gregory S. Smith"]),
    ]
    identities = {("INTC", "gregory smith"): "PERSON-GREGORY-SMITH--INTC",
                  ("TER", "gregory smith"): "PERSON-GREGORY-SMITH--TER"}
    stats = await write_timeline(client, companies, replay(snaps), identities=identities)

    people = {r["id"]: r for q, p in client.calls if "MERGE (p:Person" in q for r in p["rows"]}
    assert people["PERSON-GREGORY-SMITH--INTC"]["name"] == "Gregory D. Smith"
    assert people["PERSON-GREGORY-SMITH--TER"]["aliases"] == ["Gregory S. Smith"]
    assert "PERSON-FRANK-YEARY" in people and stats["people"] == 3            # no identity given: the name
    board = next(p["rows"] for q, p in client.calls if "CREATE (c)-[r:BOARD_MEMBER]" in q)
    assert {(r["company_id"], r["person_id"]) for r in board} >= {
        ("COMPANY-INTC", "PERSON-GREGORY-SMITH--INTC"), ("COMPANY-TER", "PERSON-GREGORY-SMITH--TER")}
    # people left without any relationship are removed
    assert any("NOT (p)--()" in q and "DELETE p" in q for q, _ in client.calls)
