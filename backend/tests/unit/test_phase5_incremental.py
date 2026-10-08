"""Phase 5: adding filings — the download selection and the incremental leadership build."""

import importlib.util
from pathlib import Path

from app.graph.leadership import FilingSnapshot, merge_snapshots
from app.graph.temporal import edge_history, replay

_spec = importlib.util.spec_from_file_location(
    "download_filings", Path(__file__).resolve().parents[3] / "scripts" / "download_filings.py")
download_filings = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(download_filings)


def _submissions():
    rows = [  # newest first, as EDGAR lists them
        ("10-K", "2026-11-10", "A-6", "2026-10-02"),
        ("DEF 14A", "2026-04-03", "A-5", "2026-05-13"),
        ("10-K/A", "2026-01-20", "A-4", "2025-10-03"),
        ("10-K", "2025-11-07", "A-3", "2025-10-03"),
        ("DEF 14A", "2025-03-28", "A-2", "2025-05-14"),
        ("DEF 14A", "2024-03-29", "A-1", "2024-05-15"),
    ]
    return {"cik": "4127", "filings": {"recent": {
        "form": [r[0] for r in rows], "filingDate": [r[1] for r in rows],
        "accessionNumber": [r[2] for r in rows], "primaryDocument": [f"{r[2]}.htm" for r in rows],
        "reportDate": [r[3] for r in rows]}}}


def test_selection_takes_latest_10k_and_two_proxies_inside_the_window():
    picked = download_filings.extract_recent_filings(
        _submissions(), download_filings.FILING_TYPES, max_per_type=download_filings.PHASE5_FILINGS,
        filed_through="2026-09-24")
    assert [(f["form"], f["accession_number"]) for f in picked] == [
        ("DEF 14A", "A-5"), ("10-K", "A-3"), ("DEF 14A", "A-2")]
    assert picked[1]["report_date"] == "2025-10-03"   # the amended 10-K/A and the later 10-K are left out


def test_default_selection_is_unchanged():
    picked = download_filings.extract_recent_filings(_submissions(), download_filings.FILING_TYPES)
    assert [f["accession_number"] for f in picked] == ["A-6", "A-5", "A-3", "A-2"]


def test_phase5_companies_do_not_repeat_the_original_ones():
    original = {c["ticker"] for c in download_filings.SEMICONDUCTOR_COMPANIES}
    new = {c["ticker"] for c in download_filings.PHASE5_COMPANIES}
    assert len(new) == 12 and not original & new


def _snap(doc, ticker, date, directors):
    return FilingSnapshot(document_id=doc, ticker=ticker, filing_type="DEF-14A", filing_date=date, directors=directors)


def test_partial_build_keeps_other_filings_and_replays_whole_companies():
    board = ["Ann Lee", "Eli Fox", "Gia Hart", "Ian Jung", "Kai Long"]   # a board large enough for departures to count
    stored = [_snap("DOC-AAA-DEF14A-2025", "AAA", "2025-03-01", board + ["Bo Chen"]).__dict__,
              _snap("DOC-BBB-DEF14A-2025", "BBB", "2025-04-01", ["Cy Diaz"]).__dict__]
    new = [_snap("DOC-AAA-DEF14A-2026", "AAA", "2026-03-01", board + ["Di Evans"])]
    everything, to_replay = merge_snapshots(stored, new)
    assert [s.document_id for s in everything] == ["DOC-AAA-DEF14A-2025", "DOC-AAA-DEF14A-2026", "DOC-BBB-DEF14A-2025"]
    assert [s.document_id for s in to_replay] == ["DOC-AAA-DEF14A-2025", "DOC-AAA-DEF14A-2026"]
    # the new filing extends the company's history: the earlier director edge is kept and closed
    history = {name: (start, end) for name, start, end in edge_history(replay(to_replay), "AAA", "BOARD_MEMBER")}
    assert history["Ann Lee"] == ("2025-03-01", None)
    assert history["Bo Chen"] == ("2025-03-01", "2026-03-01")
    assert history["Di Evans"] == ("2026-03-01", None)


def test_rebuilt_filing_replaces_its_stored_snapshot():
    stored = [_snap("DOC-AAA-DEF14A-2025", "AAA", "2025-03-01", ["Old Name"]).__dict__]
    everything, _ = merge_snapshots(stored, [_snap("DOC-AAA-DEF14A-2025", "AAA", "2025-03-01", ["Ann Lee"])])
    assert len(everything) == 1 and everything[0].directors == ["Ann Lee"]
