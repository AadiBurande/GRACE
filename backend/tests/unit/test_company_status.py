"""Companies whose filings stop at a known event: "reported in filings through …" wording (Phase 5)."""

import json

import pytest

from app.provenance import tracker
from app.tools import company_status, graph_query_tool


@pytest.fixture
def flagged(tmp_path, monkeypatch):
    """A corpus with one flagged company (Qorvo) and one ordinary one (NVIDIA)."""
    manifest = [
        {"ticker": "QRVO", "company": "Qorvo", "filing_date": "2025-06-26"},
        {"ticker": "QRVO", "company": "Qorvo", "filing_date": "2026-06-26"},
        {"ticker": "QRVO", "company": "Qorvo", "filing_date": "2026-05-08"},
        {"ticker": "NVDA", "company": "NVIDIA Corporation", "filing_date": "2026-05-12"},
    ]
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "company_status.json").write_text(
        json.dumps({"QRVO": {"event": "pre-merger filings only"}}), encoding="utf-8")
    monkeypatch.setattr(company_status, "MANIFEST_PATH", tmp_path / "manifest.json")
    monkeypatch.setattr(company_status, "STATUS_PATH", tmp_path / "company_status.json")
    company_status._status.cache_clear()
    yield
    company_status._status.cache_clear()


def test_through_date_is_the_companys_last_filing(flagged):
    assert company_status.filings_through("Qorvo") == "2026-06-26"
    assert company_status.filings_through("qrvo") == "2026-06-26"
    assert company_status.filings_through("NVIDIA Corporation") is None
    assert company_status.filings_through(None) is None


def test_no_status_file_flags_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(company_status, "STATUS_PATH", tmp_path / "missing.json")
    company_status._status.cache_clear()
    try:
        assert company_status.filings_through("Qorvo") is None
        assert company_status.with_coverage_note("Answer.", "Who is Qorvo's CEO?") == "Answer."
    finally:
        company_status._status.cache_clear()


def test_note_added_when_the_question_names_the_company(flagged):
    out = company_status.with_coverage_note("Robert Bruggeworth is the CEO.", "Who is Qorvo's CEO?")
    assert out.startswith("Robert Bruggeworth is the CEO.")
    assert "for Qorvo, this is as reported in filings through 2026-06-26 (pre-merger filings only)" in out


def test_note_added_when_the_answer_cites_the_companys_filing(flagged):
    out = company_status.with_coverage_note("It makes RF chips.", "What does the company make?", ["DOC-QRVO-10-K-2026"])
    assert "reported in filings through 2026-06-26" in out


def test_no_note_for_other_companies_and_no_duplicate(flagged):
    assert company_status.with_coverage_note("Jensen Huang.", "Who is NVIDIA's CEO?", ["DOC-NVDA-10-K-2026"]) == "Jensen Huang."
    once = company_status.with_coverage_note("A.", "Who is Qorvo's CEO?")
    assert company_status.with_coverage_note(once, "Who is Qorvo's CEO?") == once


def test_graph_row_of_flagged_company_says_through(flagged):
    row = {"company": "Qorvo", "person": "A B", "valid_from": "2025-06-26", "valid_to": None}
    text = graph_query_tool._records_to_text([row])
    assert "reported_in_filings: from 2025-06-26 through 2026-06-26" in text
    assert "the latest filing" not in text and "status: current" not in text


def test_graph_row_of_flagged_company_that_ended_is_unchanged(flagged):
    row = {"company": "Qorvo", "person": "A B", "valid_from": "2025-06-26", "valid_to": "2026-06-26"}
    assert "from 2025-06-26 to 2026-06-26" in graph_query_tool._records_to_text([row])


def test_graph_row_of_other_company_is_unchanged(flagged):
    row = {"company": "NVIDIA Corporation", "person": "A B", "valid_from": "2025-05-13", "valid_to": None}
    text = graph_query_tool._records_to_text([row])
    assert "from 2025-05-13 to the latest filing" in text and "status: current" in text


def test_provenance_pattern_reads_through_dates():
    m = tracker._FILING_DATES.match("from 2025-06-26 through 2026-06-26")
    assert m.group(1, 2, 3) == ("2025-06-26", "through", "2026-06-26")
    m = tracker._FILING_DATES.match("from 2025-05-13 to the latest filing")
    assert m.group(1, 2, 3) == ("2025-05-13", "to", "the latest filing")
