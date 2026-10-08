"""
Financial facts from SEC XBRL for every company in the manifest (Phase 6 Step 1).

Fetches each company's facts from the SEC Company Facts API
(https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json — with the
SEC_USER_AGENT contact header, under the SEC's rate limit, cached locally),
and selects the annual 10-K values and derived metrics with
app/financials/xbrl.py. No model is involved.

Each fact keeps its source: XBRL tag, unit, fiscal year, period, accession
number, form, and — when that 10-K is in the corpus — the document it is in.
Facts stop at each company's latest 10-K in the manifest, so the figures and
the indexed text describe the same filings.

Writes
  data/metadata/financial_facts.json            the facts, per-company coverage and notes
  backend/eval/results/phase6_financial_coverage.md   the coverage report (--report)
and with --write-graph
  (:Company {ticker})-[:REPORTED_METRIC {concept, fiscal_year, value, unit, xbrl_tag,
                                          period_start, period_end, accession_number, …}]->(:Metric)
replacing the REPORTED_REVENUE / REPORTED_METRIC edges of the old generic text
extraction, which carry no source and were wrong.

Usage (from backend/):
    poetry run python ../scripts/build_financial_facts.py --report
    poetry run python ../scripts/build_financial_facts.py --report --write-graph
    poetry run python ../scripts/build_financial_facts.py --refresh        # fetch again instead of using the cache
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.config.settings import settings  # noqa: E402
from app.financials.xbrl import CONCEPTS, LABELS, RATIOS, _value_in, select_facts  # noqa: E402

MANIFEST = ROOT / "data" / "metadata" / "manifest.json"
CHUNKS = ROOT / "backend" / "data" / "chunks"
CACHE = ROOT / "data" / "xbrl" / "companyfacts"
OUT = ROOT / "data" / "metadata" / "financial_facts.json"
REPORT = ROOT / "backend" / "eval" / "results" / "phase6_financial_coverage.md"
API = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_DELAY_S = 0.2            # 5 requests a second; the SEC allows 10


def fetch_company_facts(companies: Dict[str, Dict[str, str]], refresh: bool = False) -> Dict[str, Dict[str, Any]]:
    """ticker → companyfacts JSON, from the local cache or the SEC."""
    CACHE.mkdir(parents=True, exist_ok=True)
    headers = {"User-Agent": settings.sec_user_agent, "Accept-Encoding": "gzip, deflate"}
    out: Dict[str, Dict[str, Any]] = {}
    with httpx.Client(timeout=60, headers=headers) as client:
        for ticker, company in sorted(companies.items()):
            path = CACHE / f"{ticker}.json"
            if refresh or not path.exists():
                time.sleep(SEC_DELAY_S)
                response = client.get(API.format(cik=company["cik"].zfill(10)))
                response.raise_for_status()
                path.write_bytes(response.content)
                print(f"fetched {ticker} ({len(response.content) // 1024} KB)", flush=True)
            out[ticker] = json.loads(path.read_text(encoding="utf-8"))
    return out


_texts: Dict[str, str] = {}


def _filing_text(document_id: str) -> str:
    if document_id not in _texts:
        chunks = json.loads((CHUNKS / document_id / "chunks.json").read_text(encoding="utf-8"))
        text = " ".join(c["text"] for c in chunks if c.get("is_parent"))
        _texts[document_id] = re.sub(r"\s+", " ", text.replace("​", "").replace("﻿", ""))
    return _texts[document_id]


def value_in_text(value: float, document_id: str) -> bool:
    """Does the filing's text print this value (in thousands, or in millions with or without a decimal)?"""
    text, v = _filing_text(document_id), abs(value)
    forms = {f"{v / 1e3:,.0f}", f"{v / 1e6:,.0f}", f"{v / 1e6:,.1f}"}
    return any(re.search(rf"(?<![\d,.]){re.escape(f)}(?![\d,]|\.\d)", text) for f in forms)


def build(refresh: bool = False, years: int = 6) -> Dict[str, Any]:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    companies: Dict[str, Dict[str, str]] = {}
    latest_10k: Dict[str, str] = {}
    doc_by_accession = {m["accession_number"]: m["document_id"] for m in manifest}
    corpus_10ks: Dict[str, List[Dict[str, str]]] = {}
    for m in manifest:
        companies.setdefault(m["ticker"], {"cik": m["cik"], "name": m["company"]})
        if m["filing_type"] == "10-K":
            corpus_10ks.setdefault(m["ticker"], []).append(m)
            latest_10k[m["ticker"]] = max(latest_10k.get(m["ticker"], ""), m.get("period_of_report") or "")
    raw = fetch_company_facts(companies, refresh)

    facts: List[Dict[str, Any]] = []
    coverage: Dict[str, Any] = {}
    for ticker, company in sorted(companies.items()):
        selected = select_facts(raw[ticker], through=latest_10k.get(ticker) or None, years=years)
        confirmed = checked = 0
        for fact in selected["facts"]:
            fact.update(ticker=ticker, company=company["name"], cik=company["cik"])
            fact["source_document_id"] = doc_by_accession.get(fact["accession_number"])
            if fact["source_document_id"] is None and fact.get("xbrl_tag"):
                # an older fiscal year: the corpus 10-K that still reports it as a comparative, if any
                tag = (fact["xbrl_tag"].split(":", 1)[1],)
                for m in sorted(corpus_10ks.get(ticker, []), key=lambda r: r["filing_date"], reverse=True):
                    if _value_in(raw[ticker], tag, m["accession_number"], fact["period_end"],
                                 fact["period_start"] is None):
                        fact["comparative_in_document_id"] = m["document_id"]
                        break
            if fact["source_document_id"] and fact["unit"] == "USD" and not fact["derived"]:
                checked += 1
                fact["in_filing_text"] = value_in_text(fact["value"], fact["source_document_id"])
                confirmed += fact["in_filing_text"]
        facts.extend(selected["facts"])
        years_kept = sorted({f["fiscal_year"] for f in selected["facts"]})
        coverage[ticker] = {
            "company": company["name"], "through": latest_10k.get(ticker), "fiscal_years": years_kept,
            "missing": selected["missing"], "notes": selected["notes"],
            "text_checked": checked, "text_confirmed": confirmed,
        }
        print(f"{ticker:5} fiscal {years_kept[0] if years_kept else '—'}–{years_kept[-1] if years_kept else '—'} "
              f"facts {len(selected['facts']):3} missing {len(selected['missing']):2} "
              f"in text {confirmed}/{checked}", flush=True)
    return {
        "source": "SEC Company Facts API (data.sec.gov/api/xbrl/companyfacts)",
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "coverage": coverage, "facts": facts,
    }


def _money(value: float) -> str:
    return f"{value / 1e6:,.1f}"


def report(data: Dict[str, Any]) -> str:
    facts, coverage = data["facts"], data["coverage"]
    base = list(CONCEPTS)
    by = {(f["ticker"], f["concept"], f["fiscal_year"]): f for f in facts}
    lines = ["# Financial facts from SEC XBRL — coverage per company", "",
             f"Source: {data['source']}, fetched {data['generated']}. Annual 10-K values, the company's own fiscal "
             "years, up to its latest 10-K in the corpus. Generated by `scripts/build_financial_facts.py --report`.", "",
             "## Coverage", "",
             "Cells: fiscal years with a value, of the years kept. A dagger marks a concept with no XBRL tag that "
             "was derived (gross profit = revenue − cost of revenue).", "",
             "| Company | Fiscal years | " + " | ".join(LABELS[c] for c in base) + " | Printed in the filing |",
             "|---|---|" + "---|" * (len(base) + 1)]
    for ticker, cov in coverage.items():
        years = cov["fiscal_years"]
        cells = []
        for c in base:
            have = [by[(ticker, c, y)] for y in years if (ticker, c, y) in by]
            cells.append(("**0**" if not have else str(len(have))) + f"/{len(years)}"
                         + ("†" if any(f["derived"] for f in have) else ""))
        lines.append(f"| {cov['company']} ({ticker}) | {years[0]}–{years[-1]} | " + " | ".join(cells)
                     + f" | {cov['text_confirmed']}/{cov['text_checked']} |")
    lines += ["", "\"Printed in the filing\": of the values whose 10-K is in the corpus, how many the filing's own text "
              "prints (in thousands or millions) — a check that the XBRL value and the indexed text agree.", "",
              "## Missing tags", ""]
    any_missing = False
    for ticker, cov in coverage.items():
        gaps: Dict[str, List[int]] = {}
        for m in cov["missing"]:
            gaps.setdefault(m["concept"], []).append(m["fiscal_year"])
        for concept, yrs in gaps.items():
            any_missing = True
            tags = ", ".join(CONCEPTS[concept])
            lines.append(f"- **{cov['company']} ({ticker}) — {LABELS[concept]}:** no value for fiscal "
                         f"{', '.join(str(y) for y in sorted(yrs))} under {tags}.")
    if not any_missing:
        lines.append("None.")
    lines += ["", "## XBRL tag used for each concept (latest fiscal year)", "",
              "| Company | " + " | ".join(LABELS[c] for c in base) + " |", "|---|" + "---|" * len(base)]
    for ticker, cov in coverage.items():
        latest = cov["fiscal_years"][-1]
        cells = []
        for c in base:
            f = by.get((ticker, c, latest))
            cells.append("—" if f is None else ("derived" if f["derived"] else f["xbrl_tag"].split(":", 1)[1]))
        lines.append(f"| {ticker} | " + " | ".join(cells) + " |")
    lines += ["", "## Latest fiscal year (USD millions; margins and shares in %)", "",
              "| Company | FY | Period end | Revenue | YoY | Gross margin | Operating income | Net income | R&D | R&D share | "
              "Operating cash flow | Total assets |", "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for ticker, cov in coverage.items():
        y = cov["fiscal_years"][-1]

        def cell(concept: str, pct: bool = False, field: str = "value") -> str:
            f = by.get((ticker, concept, y))
            if f is None or f.get(field) is None:
                return "—"
            return f"{f[field]:.1f}%" if pct else _money(f[field])

        rev = by.get((ticker, "revenue", y), {})
        lines.append(f"| {ticker} | {y} | {rev.get('period_end', '—')} | {cell('revenue')} | "
                     f"{cell('revenue', True, 'yoy_pct')} | {cell('gross_margin_pct', True)} | {cell('operating_income')} | "
                     f"{cell('net_income')} | {cell('rd_expense')} | {cell('rd_pct_of_revenue', True)} | "
                     f"{cell('operating_cash_flow')} | {cell('total_assets')} |")
    restated = [f for f in facts if f.get("restated_later")]
    amended = [f for f in facts if f.get("amended")]
    lines += ["", "## Amendments, restatements and notes", "",
              f"- **Amended by a 10-K/A:** {len(amended)} value(s)"
              + ("".join(f"\n  - {f['ticker']} fiscal {f['fiscal_year']} {LABELS[f['concept']]}: "
                         f"{_money(f['original_value'])} → {_money(f['value'])} ({f['accession_number']})" for f in amended)),
              f"- **Restated in a later 10-K (the original value is kept, the restated one recorded):** {len(restated)} value(s)"]
    for f in restated:
        lines.append(f"  - {f['ticker']} fiscal {f['fiscal_year']} {LABELS[f['concept']]}: original {_money(f['value'])}, "
                     f"later {_money(f['restated_later']['value'])} (10-K filed {f['restated_later']['filed']})")
    for ticker, cov in coverage.items():
        for note in cov["notes"]:
            lines.append(f"- **{ticker}:** {note}")
    not_printed = [f for f in facts if f.get("in_filing_text") is False]
    lines += ["", f"- **Values not found printed in their own filing's text:** {len(not_printed)}"]
    for f in not_printed:
        lines.append(f"  - {f['ticker']} fiscal {f['fiscal_year']} {LABELS[f['concept']]}: {_money(f['value'])} "
                     f"({f['xbrl_tag']}, {f['source_document_id']})")
    return "\n".join(lines) + "\n"


def _flat(fact: Dict[str, Any]) -> Dict[str, Any]:
    """Graph properties: primitives only."""
    props = {k: v for k, v in fact.items() if not isinstance(v, (dict, list)) and v is not None}
    if fact.get("restated_later"):
        props.update(restated_later_value=fact["restated_later"]["value"],
                     restated_later_accession=fact["restated_later"]["accession_number"])
    if fact.get("inputs"):
        props["inputs_json"] = json.dumps(fact["inputs"])
    return props


async def write_graph(facts: List[Dict[str, Any]]) -> None:
    from app.graph.neo4j_client import neo4j_client

    await neo4j_client.connect()
    try:
        removed = await neo4j_client.execute_write(
            "MATCH ()-[r:REPORTED_REVENUE|REPORTED_METRIC]->() DELETE r RETURN count(r) AS n")
        orphans = await neo4j_client.execute_write(
            "MATCH (m:Metric) WHERE NOT (m)--() DELETE m RETURN count(m) AS n")
        print(f"graph: removed {removed[0]['n'] if removed else 0} earlier REPORTED_REVENUE/REPORTED_METRIC edges "
              f"and {orphans[0]['n'] if orphans else 0} Metric nodes left without an edge", flush=True)
        rows = [{"ticker": f["ticker"], "concept": f["concept"], "fiscal_year": f["fiscal_year"],
                 "id": f"METRIC-{f['ticker']}-{f['concept']}-FY{f['fiscal_year']}",
                 "name": f"{f['label']} fiscal {f['fiscal_year']}", "value": f["value"], "unit": f["unit"],
                 "props": _flat(f)} for f in facts]
        for start in range(0, len(rows), 200):
            await neo4j_client.execute_write(
                """
                UNWIND $rows AS row
                MATCH (c:Company {ticker: row.ticker})
                MERGE (m:Metric {id: row.id})
                SET m.name = row.name, m.concept = row.concept, m.fiscal_year = row.fiscal_year,
                    m.value = row.value, m.unit = row.unit, m.source = 'SEC XBRL'
                MERGE (c)-[r:REPORTED_METRIC {concept: row.concept, fiscal_year: row.fiscal_year}]->(m)
                SET r += row.props
                """,
                {"rows": rows[start:start + 200]})
        count = await neo4j_client.execute_read("MATCH ()-[r:REPORTED_METRIC]->() RETURN count(r) AS n")
        print(f"graph: {count[0]['n']} REPORTED_METRIC edges for {len({f['ticker'] for f in facts})} companies", flush=True)
    finally:
        await neo4j_client.close()


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--refresh", action="store_true", help="Fetch from the SEC again instead of using the cache")
    parser.add_argument("--years", type=int, default=6, help="Fiscal years to keep per company (default 6)")
    parser.add_argument("--report", action="store_true", help="Write the coverage report")
    parser.add_argument("--write-graph", action="store_true")
    args = parser.parse_args()
    data = build(refresh=args.refresh, years=args.years)
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {OUT}: {len(data['facts'])} facts for {len(data['coverage'])} companies")
    if args.report:
        REPORT.write_text(report(data), encoding="utf-8")
        print(f"Wrote {REPORT}")
    if args.write_graph:
        await write_graph(data["facts"])


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())
