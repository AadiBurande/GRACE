"""
Business relationships — segments, product lines, major customers, suppliers and competitors
from each company's latest annual report, written to the graph with their sources.

For every company's latest 10-K:
  1. read the inline XBRL of the filing on disk: revenue by segment and by product line, and
     customers' shares of revenue or receivables (three fiscal years; no model)
  2. ask the local model about the Item 1 / Item 1A / notes passages that name customers,
     suppliers, competitors and product lines, and keep only what the passage itself supports
     (answers cached per passage: relationships_cache.json)
Then save every record to data/metadata/business_relationships.json and replace the
relationship edges of those companies in Neo4j.

Usage (from backend/):
    poetry run python ../scripts/build_relationships.py                    # extract + write the graph
    poetry run python ../scripts/build_relationships.py --tickers NVDA AMD
    poetry run python ../scripts/build_relationships.py --replay-only      # no model: caches only
    poetry run python ../scripts/build_relationships.py --no-graph         # records and report only
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.graph.entity_resolution import load_companies  # noqa: E402
from app.graph.relationships import (  # noqa: E402
    COMPETITOR, CUSTOMER, KINDS, PRODUCT, REL_TYPES, SEGMENT, SUPPLIER, Organisations, clean_text,
    defined_short_names, extract_text_records, merge_filing_records, structured_records,
)
from app.utils.logging import setup_logging  # noqa: E402

MANIFEST = ROOT / "data" / "metadata" / "manifest.json"
FACTS = ROOT / "data" / "metadata" / "financial_facts.json"
ORG_ALIASES = ROOT / "data" / "metadata" / "organization_aliases.json"
RECORDS = ROOT / "data" / "metadata" / "business_relationships.json"
CHUNKS = ROOT / "backend" / "data" / "chunks"
REPORT = ROOT / "backend" / "eval" / "results" / "phase6_relationships_coverage.md"
OLD_TYPES = ("COMPETITOR_OF", "CUSTOMER_OF", "SUPPLIES")       # the unsourced generic extraction these replace
TARGET_LABEL = {SEGMENT: "Segment", PRODUCT: "ProductLine"}


class _NoLLM:
    async def generate_structured(self, **kwargs):
        raise RuntimeError("replay-only: passage not cached")


def latest_annual_reports(manifest: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    latest: Dict[str, Dict[str, Any]] = {}
    for m in sorted((m for m in manifest if m["filing_type"] == "10-K"), key=lambda m: m["filing_date"]):
        latest[m["ticker"].upper()] = m
    return latest


def _slug(text: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "-", text.upper()).strip("-")[:80]


def target_of(record: Dict[str, Any]) -> Dict[str, Any]:
    """The node a record's edge points to: {label, id, props}."""
    ticker, kind, name = record["ticker"], record["kind"], record["name"]
    if kind in TARGET_LABEL:
        prefix = "SEG" if kind == SEGMENT else "PL"
        return {"label": TARGET_LABEL[kind], "id": f"{prefix}-{ticker}-{_slug(name)}",
                "props": {"name": name, "ticker": ticker, "company": record["company"]}}
    if record.get("target_ticker"):
        return {"label": "Company", "id": record["target_id"], "props": {}}
    if kind == CUSTOMER and not record.get("target_id"):
        # "Customer One" is somebody different in every company's filing
        return {"label": "Organization", "id": f"ORG-{ticker}-{_slug(name)}",
                "props": {"name": name, "external": True, "unnamed": True, "reported_by": ticker}}
    return {"label": "Organization", "id": record["target_id"], "props": {"name": name, "external": True}}


_EDGE_FIELDS = (
    "fiscal_year", "period_start", "period_end", "source", "source_document_id", "accession_number", "section",
    "source_chunk_id", "quote", "xbrl_tag", "xbrl_axis", "xbrl_member", "xbrl_fact_id", "value", "unit",
    "share_of_revenue_pct", "segments_sum_to_revenue", "includes", "percent", "of", "named", "group", "detail",
    "confirmed_by_xbrl", "stated_year", "ticker", "company", "filing_date",
)


async def write_graph(records: List[Dict[str, Any]], tickers: List[str], companies: Dict[str, Any]) -> Dict[str, int]:
    from app.graph.neo4j_client import neo4j_client

    await neo4j_client.connect()
    try:
        removed_old = await neo4j_client.execute_write(
            "MATCH ()-[r]->() WHERE type(r) IN $types DELETE r RETURN count(r) AS n", {"types": list(OLD_TYPES)})
        await neo4j_client.execute_write(
            "MATCH (c:Company)-[r]->() WHERE c.ticker IN $tickers AND type(r) IN $types DELETE r",
            {"tickers": tickers, "types": list(REL_TYPES.values())})
        await neo4j_client.execute_write(
            "UNWIND $rows AS row MERGE (c:Company {id: row.id}) "
            "SET c.name = row.name, c.ticker = row.ticker, c.aliases = row.aliases, c.canonical = true",
            {"rows": [{"id": companies[t].id, "name": companies[t].name, "ticker": t, "aliases": companies[t].aliases}
                      for t in sorted({r.get("target_ticker") for r in records if r.get("target_ticker")} | set(tickers))
                      if t in companies]})
        written = Counter()
        for kind in KINDS:
            rows_by_label: Dict[str, List[Dict[str, Any]]] = {}
            for record in (r for r in records if r["kind"] == kind):
                target = target_of(record)
                props = {k: record[k] for k in _EDGE_FIELDS if record.get(k) is not None}
                rows_by_label.setdefault(target["label"], []).append(
                    {"company_id": companies[record["ticker"]].id, "target_id": target["id"],
                     "target_props": target["props"], "props": props})
            for label, rows in rows_by_label.items():
                await neo4j_client.execute_write(
                    f"UNWIND $rows AS row MERGE (t:{label} {{id: row.target_id}}) SET t += row.target_props", {"rows": rows})
                await neo4j_client.execute_write(
                    f"UNWIND $rows AS row MATCH (c:Company {{id: row.company_id}}), (t:{label} {{id: row.target_id}}) "
                    f"CREATE (c)-[r:{REL_TYPES[kind]}]->(t) SET r = row.props", {"rows": rows})
                written[REL_TYPES[kind]] += len(rows)
        orphans = await neo4j_client.execute_write(
            "MATCH (n) WHERE (n:Segment OR n:ProductLine OR n:Organization) AND NOT (n)--() DELETE n RETURN count(n) AS n", {})
        # the generic extraction's nodes that its edges alone held in the graph
        stray = await neo4j_client.execute_write(
            "MATCH (c:Company) WHERE c.canonical IS NULL AND NOT (c)--() DELETE c RETURN count(c) AS n", {})
    finally:
        await neo4j_client.close()
    return {**written, "removed_old_generic_edges": removed_old[0]["n"] if removed_old else 0,
            "removed_unlinked_nodes": (orphans[0]["n"] if orphans else 0) + (stray[0]["n"] if stray else 0)}


def money(value: float) -> str:
    return f"${value / 1e6:,.0f}M"


def report(records: List[Dict[str, Any]], latest: Dict[str, Dict[str, Any]], companies: Dict[str, Any]) -> str:
    lines = [
        "# Business relationships: coverage per company",
        "",
        "Generated by `scripts/build_relationships.py` from each company's latest annual report "
        "(`data/metadata/business_relationships.json`). Segment, product-line and customer-share figures are read "
        "from the filing's inline XBRL; names of customers, suppliers and competitors from its text.",
        "",
        "| Company | 10-K (fiscal year) | Segments | with revenue | Product lines | with revenue | Customers | "
        "with % | named | Suppliers | Competitors | in corpus |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    totals = Counter()
    for ticker in sorted(latest):
        own = [r for r in records if r["ticker"] == ticker]
        year = max((r["fiscal_year"] for r in own), default=None)
        now = [r for r in own if r["fiscal_year"] == year]

        def n(kind: str, test=lambda r: True) -> int:
            return len({r["name"] for r in now if r["kind"] == kind and test(r)})

        linked = len({r["target_ticker"] for r in now if r.get("target_ticker")})
        row = [n(SEGMENT), n(SEGMENT, lambda r: r.get("value") is not None), n(PRODUCT),
               n(PRODUCT, lambda r: r.get("value") is not None), n(CUSTOMER),
               n(CUSTOMER, lambda r: r.get("percent") is not None), n(CUSTOMER, lambda r: r.get("named", True)),
               n(SUPPLIER), n(COMPETITOR), linked]
        totals.update(dict(zip("abcdefghij", row)))
        lines.append(f"| {companies[ticker].name} ({ticker}) | {latest[ticker]['document_id']} (FY{year}) | "
                     + " | ".join(str(v) for v in row) + " |")
    lines.append("| **All 22** | | " + " | ".join(f"**{totals[k]}**" for k in "abcdefghij") + " |")
    lines += ["", "Counts are for the latest fiscal year; segment, product-line and customer-share records also "
              "cover the two earlier years the same filing reports.", ""]
    for ticker in sorted(latest):
        own = [r for r in records if r["ticker"] == ticker]
        year = max((r["fiscal_year"] for r in own), default=None)
        now = [r for r in own if r["fiscal_year"] == year]
        lines += [f"### {companies[ticker].name} ({ticker}) — fiscal {year}", ""]

        def items(kind: str) -> List[Dict[str, Any]]:
            return [r for r in now if r["kind"] == kind]

        segments = items(SEGMENT)
        if segments:
            adds_up = segments[0].get("segments_sum_to_revenue")
            lines.append("- **Segments:** " + "; ".join(
                f"{r['name']} {money(r['value'])}" + (f" ({r['share_of_revenue_pct']}%)" if r.get("share_of_revenue_pct") else "")
                for r in segments) + ("" if adds_up is None else
                                      " — add up to total revenue" if adds_up else " — do **not** add up to total revenue"))
        else:
            lines.append("- **Segments:** none tagged in the filing")
        products = items(PRODUCT)
        lines.append("- **Product lines:** " + ("; ".join(
            r["name"] + (f" {money(r['value'])}" if r.get("value") is not None else "") for r in products) or "none found"))
        customers = items(CUSTOMER)
        lines.append("- **Customers:** " + ("; ".join(
            r["name"] + (f" {r['percent']:g}% of {r['of']}" if r.get("percent") is not None else "") for r in customers)
            or "none found"))
        for kind, label in ((SUPPLIER, "Suppliers"), (COMPETITOR, "Competitors")):
            found = items(kind)
            lines.append(f"- **{label}:** " + ("; ".join(
                r["name"] + (" ✓" if r.get("target_ticker") else "") + (f" ({r['detail']})" if r.get("detail") else "")
                for r in found) or "none named"))
        lines.append("")
    lines.append("✓ = a company in the corpus (the edge points to its node).")
    return "\n".join(lines) + "\n"


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tickers", nargs="*")
    parser.add_argument("--force", action="store_true", help="Ignore cached model answers")
    parser.add_argument("--replay-only", action="store_true", help="Cached answers only; no model calls")
    parser.add_argument("--no-graph", action="store_true", help="Write the records and the report, not the graph")
    args = parser.parse_args()
    setup_logging()

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    companies = load_companies(MANIFEST)
    aliases = json.loads(ORG_ALIASES.read_text(encoding="utf-8")) if ORG_ALIASES.exists() else {}
    organisations = Organisations(companies, aliases)
    facts = json.loads(FACTS.read_text(encoding="utf-8"))["facts"]
    latest = latest_annual_reports(manifest)
    wanted = [t.upper() for t in args.tickers] if args.tickers else sorted(latest)

    stored = json.loads(RECORDS.read_text(encoding="utf-8"))["records"] if RECORDS.exists() else []
    records = [r for r in stored if r["ticker"] not in wanted]
    for i, ticker in enumerate(wanted, 1):
        m = latest[ticker]
        revenue = [f for f in facts if f["ticker"] == ticker and f["concept"] == "revenue"]
        fiscal_years = {f["period_end"]: f["fiscal_year"] for f in revenue}
        consolidated = {f["period_end"]: f["value"] for f in revenue}
        chunk_dir = CHUNKS / m["document_id"]
        chunks = json.loads((chunk_dir / "chunks.json").read_text(encoding="utf-8"))
        text = clean_text(" ".join(c["text"] for c in chunks if c.get("is_parent")))
        html = Path(m["local_path"]).read_text(encoding="utf-8", errors="ignore")
        structured = structured_records(html, text, fiscal_years, consolidated)
        text_records = await extract_text_records(
            chunk_dir, companies[ticker], force=args.force, llm=_NoLLM() if args.replay_only else None)
        period_end = m["period_of_report"]
        year_start = next((f["period_start"] for f in revenue if f["period_end"] == period_end), None)
        merged = merge_filing_records(structured, text_records, organisations, defined_short_names(text),
                                      fiscal_years.get(period_end) or int(period_end[:4]), year_start, period_end)
        for r in merged:
            r.update(ticker=ticker, company=companies[ticker].name, source_document_id=m["document_id"],
                     accession_number=m["accession_number"], filing_date=m["filing_date"])
        records += merged
        counts = Counter(r["kind"] for r in merged if r["period_end"] == period_end)
        print(f"DONE [{i}/{len(wanted)}] {ticker} {m['document_id']}: " + ", ".join(f"{k}={counts[k]}" for k in KINDS), flush=True)

    records.sort(key=lambda r: (r["ticker"], KINDS.index(r["kind"]), -r["fiscal_year"], -(r.get("value") or r.get("percent") or 0), r["name"]))
    RECORDS.write_text(json.dumps({
        "source": "latest annual report (Form 10-K) of each company: inline XBRL for figures, filing text for names",
        "records": records}, indent=1, ensure_ascii=False), encoding="utf-8")
    REPORT.write_text(report(records, latest, companies), encoding="utf-8")
    print(f"{len(records)} records → {RECORDS}\nreport → {REPORT}")
    if not args.no_graph:
        stats = await write_graph(records, sorted(latest), companies)
        print("GRAPH", json.dumps(stats))


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())
