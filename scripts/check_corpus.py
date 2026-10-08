"""
Corpus sanity check — does each filing actually belong to the company it's filed under?

Catches downloads fetched under the wrong SEC CIK. That happened once: all
four "Applied Materials" filings were Adobe's, and questions about Applied
Materials were answered from Adobe's text.

For every manifest record it counts, in the filing's text, mentions of the
expected company vs. other known names. A filing whose own company is (nearly)
absent is flagged. Mentions of competitors are normal ("AMD" appears in
Intel's 10-K), so the check only fails when the expected name is missing or
swamped.

Usage:
    python scripts/check_corpus.py            # checks ingested chunks (backend/data/chunks)
    python scripts/check_corpus.py --raw      # checks downloaded raw files (before ingestion)
Exit code 1 when any filing is flagged.
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "data" / "metadata" / "manifest.json"
CHUNKS = ROOT / "backend" / "data" / "chunks"

# Names each filer uses for itself in its filings (AMD mostly writes "AMD")
COMPANY_NAMES = {
    "AMAT": ["applied materials"],
    "AMD": ["advanced micro devices", "amd"],
    "AVGO": ["broadcom"],
    "INTC": ["intel"],
    "KLAC": ["kla"],
    "LRCX": ["lam research"],
    "MU": ["micron"],
    "NVDA": ["nvidia"],
    "QCOM": ["qualcomm"],
    "TXN": ["texas instruments", "ti"],
    # Phase 5 additions
    "ADI": ["analog devices", "adi"],
    "MCHP": ["microchip"],
    "ON": ["on semiconductor", "onsemi"],
    "MRVL": ["marvell"],
    "MPWR": ["monolithic power", "mps"],
    "TER": ["teradyne"],
    "ENTG": ["entegris"],
    "MKSI": ["mks"],
    "SNPS": ["synopsys"],
    "CDNS": ["cadence"],
    "SWKS": ["skyworks"],
    "QRVO": ["qorvo"],
}
# Other large filers a wrong CIK could point at
OTHER_NAMES = {n: [n] for n in ["adobe", "apple", "microsoft", "amazon", "alphabet", "oracle", "cisco", "salesforce", "ibm"]}
TEXT_SAMPLE_CHARS = 400_000
MIN_OWN_MENTIONS = 3
MIN_OWN_SHARE = 0.2  # own-name mentions vs. the most-mentioned name


def _filing_text(record: dict, raw: bool) -> str:
    if raw:
        path = Path(record["local_path"])
        if not path.is_absolute():
            path = ROOT / path
        text = path.read_text(encoding="utf-8", errors="replace")[: TEXT_SAMPLE_CHARS * 3]
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
        return text[:TEXT_SAMPLE_CHARS]
    chunks = json.loads((CHUNKS / record["document_id"] / "chunks.json").read_text(encoding="utf-8"))
    out, size = [], 0
    for c in chunks:
        out.append(c["text"])
        size += len(c["text"])
        if size > TEXT_SAMPLE_CHARS:
            break
    return " ".join(out)


def check(raw: bool = False) -> list[str]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    problems = []
    for rec in sorted(manifest, key=lambda r: r["document_id"]):
        ticker = rec["ticker"].upper()
        names = {**{t: a for t, a in COMPANY_NAMES.items()}, **OTHER_NAMES}
        names.setdefault(ticker, [rec["company"].lower()])
        expected = ticker
        try:
            text = _filing_text(rec, raw).lower()
        except OSError as e:
            problems.append(f"{rec['document_id']}: unreadable ({e})")
            print(f"  ?? {rec['document_id']}: unreadable")
            continue
        counts = {
            key: sum(len(re.findall(rf"\b{re.escape(alias)}\b", text)) for alias in aliases)
            for key, aliases in names.items()
        }
        own = counts[expected]
        top_name = max(counts, key=counts.get)
        top = counts[top_name]
        ok = own >= MIN_OWN_MENTIONS and own >= MIN_OWN_SHARE * top
        mark = "ok" if ok else "!!"
        print(f"  {mark} {rec['document_id']:24} CIK {rec['cik']:>8}  '{expected}'×{own}  top: '{top_name}'×{top}")
        if not ok:
            problems.append(
                f"{rec['document_id']}: expected '{expected}' ({own} mentions) but '{top_name}' dominates ({top})"
            )
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--raw", action="store_true", help="Check the downloaded raw files instead of chunks")
    args = parser.parse_args()
    problems = check(raw=args.raw)
    if problems:
        print(f"\n{len(problems)} filing(s) may belong to another company:")
        for p in problems:
            print("  - " + p)
        sys.exit(1)
    print("\nAll filings match their company.")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    main()
