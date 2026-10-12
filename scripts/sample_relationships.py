"""
A random sample of extracted business relationships, each with what the filing says, for checking by hand.

Draws from the latest fiscal year of data/metadata/business_relationships.json with a fixed seed. For a
record from the filing text the sentence it rests on is printed; for one from inline XBRL, the places
where the filing's text prints the same figure next to the same name.

Usage (from backend/):
    poetry run python ../scripts/sample_relationships.py [--n 20] [--seed 2026]
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECORDS = ROOT / "data" / "metadata" / "business_relationships.json"
CHUNKS = ROOT / "backend" / "data" / "chunks"


def figure_in_text(record: dict, text: str) -> str:
    """Where the filing prints the tagged figure: the value in millions (or the percentage) near the name."""
    if record.get("value") is not None:
        millions = record["value"] / 1e6
        shown = [f"{millions:,.0f}", f"{millions:,.1f}", f"{record['value'] / 1e9:,.1f}", f"{record['value'] / 1e3:,.0f}"]
    else:
        shown = [f"{record['percent']:g}"]
    first = re.escape(re.sub(r"\s*\(.*", "", record["name"]).split()[0])
    for number in shown:
        for m in re.finditer(rf"(?<![\d,.]){re.escape(number)}(?![\d,])", text):
            window = text[max(0, m.start() - 260):m.end() + 60]
            if re.search(first, window, re.IGNORECASE):
                return " ".join(window.split())[-300:]
    return "(figure not found next to the name in the text)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--n", type=int, default=20)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    records = json.loads(RECORDS.read_text(encoding="utf-8"))["records"]
    latest = {}
    for r in records:
        latest[r["ticker"]] = max(latest.get(r["ticker"], 0), r["fiscal_year"])
    pool = [r for r in records if r["fiscal_year"] == latest[r["ticker"]]]
    sample = random.Random(args.seed).sample(pool, args.n)
    texts: dict = {}
    for i, r in enumerate(sample, 1):
        doc = r["source_document_id"]
        if doc not in texts:
            chunks = json.loads((CHUNKS / doc / "chunks.json").read_text(encoding="utf-8"))
            texts[doc] = " ".join(" ".join(c["text"] for c in chunks if c.get("is_parent")).replace("​", "").split())
        extra = ", ".join(f"{k}={r[k]}" for k in ("value", "percent", "of", "detail", "target_ticker", "includes", "named")
                          if r.get(k) not in (None, ""))
        print(f"{i:2}. [{r['ticker']} FY{r['fiscal_year']}] {r['kind']}: {r['name']}  ({extra})  — {r['source']}"
              f"{' ' + r['xbrl_member'] if r.get('xbrl_member') else ''}{' / ' + r['section'] if r.get('section') else ''}")
        print("      " + (r["quote"] if r.get("quote") else figure_in_text(r, texts[doc])))


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    main()
