"""
The held-out set is frozen: its bytes must match the hash recorded when it was frozen.

If this test fails, the held-out file was edited. Restore it from the tag
`heldout-v3-frozen` — never update the hash to match an edited file.
"""

import hashlib
import json
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"
HELDOUT = EVAL_DIR / "heldout_v3.jsonl"
FROZEN_SHA256 = "010032f53a0e5cf4609ea3af53cc299bc0715cca70644672948072ad2a642641"


def test_heldout_v3_is_byte_identical_to_the_frozen_version():
    assert hashlib.sha256(HELDOUT.read_bytes()).hexdigest() == FROZEN_SHA256


def test_the_recorded_hash_is_the_one_in_analysis_md():
    assert FROZEN_SHA256 in (EVAL_DIR / "ANALYSIS.md").read_text(encoding="utf-8")


HELDOUT_V4 = EVAL_DIR / "heldout_v4.jsonl"
FROZEN_V4_SHA256 = "760e0cb0bf9d1f0592b410e54bf56c7868410ac3c9aa4bd70e0957a5940ab093"


def test_heldout_v4_is_byte_identical_to_the_frozen_version():
    # If this fails the file was edited: restore it from the tag `heldout-v4-frozen`
    assert hashlib.sha256(HELDOUT_V4.read_bytes()).hexdigest() == FROZEN_V4_SHA256
    assert FROZEN_V4_SHA256 in (EVAL_DIR / "ANALYSIS.md").read_text(encoding="utf-8")


def test_heldout_v4_shape():
    items = [json.loads(line) for line in HELDOUT_V4.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(items) == 30 and len({i["id"] for i in items}) == 30
    assert len({i["category"] for i in items}) == 9
    for it in items:
        assert it["question"] and it["reference_answer"] and it["key_terms"], it["id"]
        assert all(c["document_id"] and c["quote"] and c["accession_number"] for c in it["source_citations"]), it["id"]
        for fact in it.get("xbrl_facts", []):
            assert fact["xbrl_tag"].startswith("us-gaap:") and fact["period_end"] and fact["accession_number"], it["id"]


def test_heldout_v3_shape():
    items = [json.loads(line) for line in HELDOUT.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(items) == 50 and len({i["id"] for i in items}) == 50
    for it in items:
        assert it["question"] and it["reference_answer"] and it["source_citations"], it["id"]
