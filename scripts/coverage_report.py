"""
Extraction coverage per company — what the index and the graph hold for each
company in the manifest, with thin or suspicious extractions flagged.

Per company: filings and chunks indexed, chart images, current directors,
current officers, CEO, leadership edges that ended, auditor and revenue facts,
and the company attributes used to identify it (headquarters, industry).

Flags (heuristics, to be read, not trusted blindly):
  - no CEO, or more than one current CEO
  - fewer than 6 or more than 15 current directors
  - fewer than 3 current officers
  - a third or more of all director edges ended (two proxies rarely differ that much)
  - a current director or officer whose name is not a full name
  - a person who is a current officer of two companies
  - no auditor / no revenue fact (scripts/build_auditors.py, scripts/build_financial_facts.py)
  - no headquarters or industry attribute

Usage (from backend/):
    poetry run python ../scripts/coverage_report.py [--tickers ADI ON] [--out eval/results/coverage.md]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.graph.entity_resolution import is_full_name  # noqa: E402
from app.graph.neo4j_client import neo4j_client  # noqa: E402

MANIFEST = ROOT / "data" / "metadata" / "manifest.json"
CHUNKS = ROOT / "backend" / "data" / "chunks"
IMAGES = ROOT / "backend" / "data" / "images"

LEADERSHIP = """
MATCH (c:Company {ticker: $ticker})-[r:HAS_CEO|HAS_EXECUTIVE|BOARD_MEMBER]->(p:Person)
RETURN type(r) AS rel, p.name AS person, r.title AS title, r.valid_from AS valid_from, r.valid_to AS valid_to
"""
FACTS = """
MATCH (c:Company {ticker: $ticker})
RETURN c.hq_city AS hq_city, c.hq_state AS hq_state, c.industry AS industry, c.profile AS profile
"""
# Auditors come from the audit reports (scripts/build_auditors.py) and revenue from SEC XBRL
# (scripts/build_financial_facts.py: REPORTED_METRIC edges whose concept is revenue); edges left by the
# older whole-filing extraction key companies by id or name, so every node with the company's name counts
BUSINESS_FACTS = """
MATCH (c:Company) WHERE c.ticker = $ticker OR c.name = $name
OPTIONAL MATCH (c)-[r:AUDITED_BY|REPORTED_REVENUE|REPORTED_METRIC]->()
RETURN count(CASE WHEN type(r) = 'AUDITED_BY' THEN 1 END) AS auditors,
       count(CASE WHEN type(r) = 'REPORTED_REVENUE' OR r.concept = 'revenue' THEN 1 END) AS revenue,
       count(CASE WHEN type(r) = 'REPORTED_METRIC' THEN 1 END) AS metrics
"""


def flags_for(row: Dict[str, Any]) -> List[str]:
    """The thin-or-suspicious flags for one company's coverage row."""
    out = []
    if not row["ceo"]:
        out.append("no CEO")
    elif len(row["ceo"]) > 1:
        out.append(f"{len(row['ceo'])} current CEOs: {', '.join(row['ceo'])}")
    if not 6 <= len(row["directors"]) <= 15:
        out.append(f"{len(row['directors'])} current directors")
    if len(row["officers"]) < 3:
        out.append(f"only {len(row['officers'])} current officers")
    total = len(row["directors"]) + row["directors_ended"]
    if total and row["directors_ended"] / total >= 1 / 3:
        out.append(f"{row['directors_ended']} of {total} director edges ended")
    partial = sorted(n for n in row["directors"] + row["officers"] if not is_full_name(n))
    if partial:
        out.append("not full names: " + ", ".join(partial))
    if not row["auditors"]:
        out.append("no auditor fact")
    if not row["revenue"]:
        out.append("no revenue fact")
    if not row["hq"]:
        out.append("no headquarters")
    if not row["industry"]:
        out.append("no industry")
    return out


async def coverage(tickers: List[str]) -> List[Dict[str, Any]]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    rows = []
    for ticker in tickers:
        own = [m for m in manifest if m["ticker"] == ticker]
        chunks = images = 0
        for m in own:
            path = CHUNKS / m["document_id"] / "chunks.json"
            if path.exists():
                chunks += sum(1 for c in json.loads(path.read_text(encoding="utf-8")) if c.get("parent_chunk_id"))
            images += len(list((IMAGES / m["document_id"]).glob("*.png")))
        edges = await neo4j_client.execute_read(LEADERSHIP, {"ticker": ticker})
        facts = (await neo4j_client.execute_read(FACTS, {"ticker": ticker}) or [{}])[0]
        facts.update((await neo4j_client.execute_read(
            BUSINESS_FACTS, {"ticker": ticker, "name": own[0]["company"]}) or [{}])[0])
        current = [e for e in edges if e["valid_to"] is None]
        row = {
            "ticker": ticker, "company": own[0]["company"],
            "filings": sorted(f"{m['filing_type']} {m['filing_date']}" for m in own), "chunks": chunks, "images": images,
            "ceo": sorted({e["person"] for e in current if e["rel"] == "HAS_CEO"}),
            "directors": sorted({e["person"] for e in current if e["rel"] == "BOARD_MEMBER"}),
            "officers": sorted({e["person"] for e in current if e["rel"] in ("HAS_EXECUTIVE", "HAS_CEO")}),
            "officer_titles": {e["person"]: e["title"] for e in current if e["rel"] in ("HAS_EXECUTIVE", "HAS_CEO")},
            "directors_ended": len({e["person"] for e in edges if e["rel"] == "BOARD_MEMBER" and e["valid_to"]}),
            "officers_ended": len({e["person"] for e in edges if e["rel"] != "BOARD_MEMBER" and e["valid_to"]}),
            "auditors": facts.get("auditors") or 0, "revenue": facts.get("revenue") or 0,
            "metrics": facts.get("metrics") or 0,
            "hq": ", ".join(x for x in (facts.get("hq_city"), facts.get("hq_state")) if x),
            "industry": facts.get("industry") or "", "profile": bool(facts.get("profile")),
        }
        row["flags"] = flags_for(row)
        rows.append(row)
    # the same person as a current officer of two companies is an extraction error far more often than a fact
    held = defaultdict(list)
    for row in rows:
        for name in row["officers"]:
            held[name].append(row["ticker"])
    for row in rows:
        shared = sorted(f"{n} (also {', '.join(t for t in held[n] if t != row['ticker'])})"
                        for n in row["officers"] if len(held[n]) > 1)
        if shared:
            row["flags"].append("officer of two companies: " + "; ".join(shared))
    return rows


def render(rows: List[Dict[str, Any]]) -> str:
    lines = ["# Extraction coverage per company", "",
             "| Company | Filings | Chunks | Charts | Directors (ended) | Officers (ended) | CEO | Auditor | Revenue | HQ | Flags |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(
            f"| {r['company']} ({r['ticker']}) | {len(r['filings'])} | {r['chunks']} | {r['images']} | "
            f"{len(r['directors'])} ({r['directors_ended']}) | {len(r['officers'])} ({r['officers_ended']}) | "
            f"{', '.join(r['ceo']) or '—'} | {r['auditors']} | {r['revenue']} | {r['hq'] or '—'} | "
            f"{len(r['flags'])} |")
    lines += ["", "## Detail", ""]
    for r in rows:
        lines += [f"### {r['company']} ({r['ticker']})", "",
                  f"- **Filings:** {'; '.join(r['filings'])}",
                  f"- **Industry:** {r['industry'] or '—'}",
                  f"- **Current directors ({len(r['directors'])}):** {', '.join(r['directors']) or '—'}",
                  f"- **Current officers ({len(r['officers'])}):** "
                  + ("; ".join(f"{n} — {r['officer_titles'].get(n) or 'no title'}" for n in r["officers"]) or "—"),
                  f"- **Flags:** {'; '.join(r['flags']) or 'none'}", ""]
    return "\n".join(lines)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tickers", nargs="*")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    tickers = [t.upper() for t in args.tickers] if args.tickers else sorted({m["ticker"] for m in manifest})
    await neo4j_client.connect()
    try:
        text = render(await coverage(tickers))
    finally:
        await neo4j_client.close()
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())
