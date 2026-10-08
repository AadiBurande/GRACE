"""Thin-extraction flags of the per-company coverage report (scripts/coverage_report.py)."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "coverage_report", Path(__file__).resolve().parents[3] / "scripts" / "coverage_report.py")
coverage_report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(coverage_report)


def _row(**changes):
    row = {
        "ceo": ["Ann Lee"], "directors": [f"Director Number{i}" for i in range(9)],
        "officers": ["Ann Lee", "Bo Chen", "Cy Diaz"], "directors_ended": 1, "auditors": 1, "revenue": 3,
        "hq": "Austin, Texas", "industry": "semiconductors",
    }
    row.update(changes)
    return row


def test_complete_company_has_no_flags():
    assert coverage_report.flags_for(_row()) == []


def test_missing_and_duplicate_ceo_are_flagged():
    assert "no CEO" in coverage_report.flags_for(_row(ceo=[]))
    assert any("2 current CEOs" in f for f in coverage_report.flags_for(_row(ceo=["Ann Lee", "Bo Chen"])))


def test_thin_board_and_officers_are_flagged():
    flags = coverage_report.flags_for(_row(directors=["Ann Lee", "Bo Chen"], officers=["Ann Lee"]))
    assert "2 current directors" in flags and "only 1 current officers" in flags


def test_heavy_board_turnover_is_flagged():
    assert any("director edges ended" in f for f in coverage_report.flags_for(_row(directors_ended=5)))


def test_partial_names_and_missing_facts_are_flagged():
    flags = coverage_report.flags_for(_row(officers=["Ann Lee", "Bo Chen", "Diaz"], auditors=0, revenue=0, hq="", industry=""))
    assert "not full names: Diaz" in flags
    assert {"no auditor fact", "no revenue fact", "no headquarters", "no industry"} <= set(flags)
