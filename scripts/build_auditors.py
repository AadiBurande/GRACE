"""
Auditor facts for every 10-K in the manifest, read from the audit report itself
(app/graph/auditors.py — patterns only, no model).

Each fact keeps its source: the filing, its accession number, the section and
chunk the signature is in, the quoted sentence, the fiscal year and the period
of report.

Writes data/metadata/auditors.json; --write-graph also writes
  (:Company {ticker})-[:AUDITED_BY {fiscal_year, period, source_document_id,
                                     accession_number, section, quote, …}]->(:Company {name: firm})
and removes the AUDITED_BY edges of the old generic extraction, which carry no
source and were mostly wrong ("Not Explicitly Stated", "Auditors").

Usage (from backend/):
    poetry run python ../scripts/build_auditors.py
    poetry run python ../scripts/build_auditors.py --write-graph
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.graph.auditors import find_auditor  # noqa: E402

MANIFEST = ROOT / "data" / "metadata" / "manifest.json"
CHUNKS = ROOT / "backend" / "data" / "chunks"
OUT = ROOT / "data" / "metadata" / "auditors.json"
FINANCIAL_FACTS = ROOT / "data" / "metadata" / "financial_facts.json"


def fiscal_years_by_accession() -> Dict[str, int]:
    """10-K accession number → the fiscal year that filing declares (from the SEC XBRL facts, when built)."""
    try:
        facts = json.loads(FINANCIAL_FACTS.read_text(encoding="utf-8"))["facts"]
    except (OSError, ValueError, KeyError):
        return {}
    return {f["accession_number"]: f["fiscal_year"] for f in facts if not f.get("amended")}


def build() -> List[Dict[str, Any]]:
    facts = []
    declared = fiscal_years_by_accession()
    for rec in sorted(json.loads(MANIFEST.read_text(encoding="utf-8")), key=lambda r: (r["ticker"], r["filing_date"])):
        if rec["filing_type"] != "10-K":
            continue
        chunks = json.loads((CHUNKS / rec["document_id"] / "chunks.json").read_text(encoding="utf-8"))
        found = find_auditor(chunks)
        period = rec.get("period_of_report") or ""
        fact = {
            "ticker": rec["ticker"], "company": rec["company"],
            "source_document_id": rec["document_id"], "accession_number": rec["accession_number"],
            "filing_date": rec["filing_date"],
            # the company's own fiscal year, as its 10-K declares it; else the year the period ends in
            "fiscal_year": declared.get(rec["accession_number"]) or (int(period[:4]) if period else None),
            "period": period or None,
        }
        if found:
            fact.update(auditor=found["name"], auditor_since=found["auditor_since"], pcaob_id=found["pcaob_id"],
                        former_auditors=found["former"], section=found["section"],
                        source_chunk_id=found["chunk_id"], quote=found["quote"])
        else:
            fact["auditor"] = None
        facts.append(fact)
        print(f"{rec['document_id']:20} FY{fact['fiscal_year']} {fact.get('auditor') or 'NOT FOUND':28} "
              f"since {fact.get('auditor_since')} PCAOB {fact.get('pcaob_id')}"
              + (f" former: {', '.join(fact['former_auditors'])}" if fact.get("former_auditors") else ""), flush=True)
    return facts


async def write_graph(facts: List[Dict[str, Any]]) -> None:
    from app.graph.neo4j_client import neo4j_client

    await neo4j_client.connect()
    try:
        # every AUDITED_BY edge comes from this script: replace them all
        removed = await neo4j_client.execute_write("MATCH ()-[r:AUDITED_BY]->() DELETE r RETURN count(r) AS n")
        print(f"graph: replaced {removed[0]['n'] if removed else 0} earlier AUDITED_BY edges", flush=True)
        for f in facts:
            if not f.get("auditor"):
                continue
            await neo4j_client.execute_write(
                """
                MATCH (c:Company {ticker: $ticker})
                MERGE (a:Company {name: $auditor})
                  ON CREATE SET a.id = $auditor_id, a.external = true
                SET a.entity_kind = 'audit firm'
                MERGE (c)-[r:AUDITED_BY {fiscal_year: $fiscal_year}]->(a)
                SET r.period = $period, r.filing_date = $filing_date, r.source_document_id = $doc,
                    r.accession_number = $accession, r.section = $section, r.source_chunk_id = $chunk,
                    r.quote = $quote, r.auditor_since = $since, r.pcaob_id = $pcaob
                """,
                {"ticker": f["ticker"], "auditor": f["auditor"],
                 "auditor_id": "ORG-" + re.sub(r"[^A-Z0-9]+", "-", f["auditor"].upper()).strip("-"),
                 "fiscal_year": f["fiscal_year"], "period": f["period"], "filing_date": f["filing_date"],
                 "doc": f["source_document_id"], "accession": f["accession_number"], "section": f.get("section"),
                 "chunk": f.get("source_chunk_id"), "quote": f.get("quote"), "since": f.get("auditor_since"),
                 "pcaob": f.get("pcaob_id")})
        print(f"graph: {sum(1 for f in facts if f.get('auditor'))} AUDITED_BY edges written", flush=True)
    finally:
        await neo4j_client.close()


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write-graph", action="store_true")
    args = parser.parse_args()
    facts = build()
    OUT.write_text(json.dumps(facts, indent=1, ensure_ascii=False), encoding="utf-8")
    missing = [f["source_document_id"] for f in facts if not f.get("auditor")]
    print(f"Wrote {OUT}: {len(facts) - len(missing)} of {len(facts)} 10-Ks with an auditor; missing: {missing}")
    if args.write_graph:
        await write_graph(facts)


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())
