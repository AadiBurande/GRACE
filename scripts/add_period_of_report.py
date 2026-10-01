"""
Add each 10-K's period of report (fiscal-year end) to the corpus manifest.

The manifest's `fiscal_year` is the filing year, but "Intel's revenue in 2025"
is in the 10-K filed in January 2026, and NVIDIA's fiscal 2026 ends in January
2026. Every company in the corpus names its fiscal year after the calendar year
in which it ends, so the cover page's "For the fiscal year ended <date>" tells
which 10-K holds a given year's figures. Writes `period_of_report` (ISO date)
on 10-K records; idempotent.

Usage (from the repo root or backend/):
    python scripts/add_period_of_report.py
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "data" / "metadata" / "manifest.json"
_YEAR_ENDED = re.compile(r"(?i)for the (?:fiscal )?year ended:?\s*([A-Z][a-z]+\s+\d{1,2}\s*,\s*\d{4})")


def period_of_report(path: str) -> str | None:
    """ISO date of the fiscal-year end stated on a 10-K's cover page."""
    raw = Path(path).read_text(encoding="utf-8", errors="replace")[:400_000]
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", raw)))
    m = _YEAR_ENDED.search(text)
    if not m:
        return None
    return datetime.strptime(re.sub(r"\s*,\s*", ", ", m.group(1)), "%B %d, %Y").date().isoformat()


def main() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for rec in manifest:
        if rec["filing_type"] != "10-K":
            continue
        rec["period_of_report"] = period_of_report(rec["local_path"])
        print(f"{rec['document_id']}: filed {rec['filing_date']}, fiscal year ended {rec['period_of_report']}")
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
