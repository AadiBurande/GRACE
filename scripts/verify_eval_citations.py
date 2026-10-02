"""
Check that every source citation in an evaluation file is real.

For each item, each citation's quote must appear verbatim (after whitespace
normalisation) in the cited filing's text (backend/data/chunks/<doc>/chunks.json).
Reference answers in a frozen held-out set are only as good as their sources;
this makes "written from the filings" checkable by anyone.

Usage (from the repo root or backend/):
    python scripts/verify_eval_citations.py backend/eval/heldout_v3.jsonl
"""

from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHUNKS = ROOT / "backend" / "data" / "chunks"


def normalise(text: str) -> str:
    text = text.replace("​", "").replace("﻿", "")
    return re.sub(r"\s+", " ", text).strip()


_texts: dict[str, str] = {}


def filing_text(document_id: str) -> str:
    if document_id not in _texts:
        chunks = json.loads((CHUNKS / document_id / "chunks.json").read_text(encoding="utf-8"))
        _texts[document_id] = normalise(" ".join(c["text"] for c in chunks if c.get("is_parent")))
    return _texts[document_id]


def main(path: str) -> int:
    items = [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]
    failures = 0
    for it in items:
        for cite in it["source_citations"]:
            if normalise(cite["quote"]) not in filing_text(cite["document_id"]):
                failures += 1
                print(f"MISSING {it['id']} {cite['document_id']}: {cite['quote'][:90]!r}")
    print(f"{len(items)} items, {sum(len(i['source_citations']) for i in items)} citations, {failures} missing")
    print("categories:", dict(Counter(i["category"] for i in items)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "backend" / "eval" / "heldout_v3.jsonl")))
