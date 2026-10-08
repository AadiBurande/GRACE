"""
EDGAR filing downloader — SEC EDGAR EFTS & EDGAR full-text search APIs.

Downloads 10-K and DEF-14A filings for a set of semiconductor companies.
Respects SEC rate limits (10 req/s max), uses proper User-Agent header,
and writes full document metadata on every downloaded file.

Usage:
    poetry run python scripts/download_filings.py                       # the original ten companies
    poetry run python scripts/download_filings.py --group phase5 --filed-through 2026-09-24
    poetry run python scripts/download_filings.py --tickers ADI ON --dry-run
    poetry run python scripts/download_filings.py --backfill-periods    # period_of_report for older records

Selection rule for the Phase 5 companies (backend/eval/ANALYSIS.md): US-listed
semiconductor, semiconductor-equipment or EDA companies that file both a 10-K
and a DEF 14A; per company the latest 10-K, the latest DEF 14A and the previous
year's DEF 14A, inside the filing-date window of the existing corpus.

Output:
    data/raw/{CIK}/{accession_number}/{document.pdf or .htm}
    data/metadata/manifest.json   — full provenance for every file
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
from tqdm import tqdm

# ── paths ──────────────────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "data" / "raw"
METADATA_DIR = ROOT / "data" / "metadata"
MANIFEST_PATH = METADATA_DIR / "manifest.json"

RAW_DIR.mkdir(parents=True, exist_ok=True)
METADATA_DIR.mkdir(parents=True, exist_ok=True)

# ── SEC configuration ───────────────────────────────────────────────────────
# Read from .env / settings if available, else use placeholder
try:
    import sys
    sys.path.insert(0, str(ROOT / "backend"))
    from app.config.settings import settings
    USER_AGENT = settings.sec_user_agent
except Exception:
    USER_AGENT = "Aadi Burande aadi@example.com"

EDGAR_BASE = "https://data.sec.gov"
EDGAR_SUBMISSIONS = f"{EDGAR_BASE}/submissions"
EDGAR_ARCHIVES = "https://www.sec.gov/Archives/edgar/full-index"
SEC_RATE_LIMIT_DELAY = 0.12  # ~8 req/s (under 10 req/s limit)

# ── Target companies: Semiconductors sector ─────────────────────────────────
# Selected so entities naturally cross-reference:
# shared board members, competitors, customers/suppliers
SEMICONDUCTOR_COMPANIES = [
    {"name": "NVIDIA Corporation",        "ticker": "NVDA", "cik": "1045810"},
    {"name": "Advanced Micro Devices",    "ticker": "AMD",  "cik": "2488"},
    {"name": "Intel Corporation",         "ticker": "INTC", "cik": "50863"},
    {"name": "Qualcomm Incorporated",     "ticker": "QCOM", "cik": "804328"},
    {"name": "Broadcom Inc.",             "ticker": "AVGO", "cik": "1730168"},
    {"name": "Texas Instruments",         "ticker": "TXN",  "cik": "97476"},
    {"name": "Micron Technology",         "ticker": "MU",   "cik": "723125"},
    # CIK 6951 — the previous value 796343 is Adobe's, which put Adobe's filings under AMAT
    {"name": "Applied Materials",         "ticker": "AMAT", "cik": "6951"},
    {"name": "Lam Research",              "ticker": "LRCX", "cik": "707549"},
    {"name": "KLA Corporation",           "ticker": "KLAC", "cik": "319201"},
]

# ── Phase 5 additions (CIKs verified on EDGAR, 2026-10-08) ───────────────────
# Per company: the latest 10-K, the latest DEF 14A and the previous year's DEF 14A.
PHASE5_FILINGS = {"10-K": 1, "DEF 14A": 2}
PHASE5_COMPANIES = [
    {"name": "Analog Devices",            "ticker": "ADI",  "cik": "6281"},
    {"name": "Microchip Technology",      "ticker": "MCHP", "cik": "827054"},
    {"name": "ON Semiconductor",          "ticker": "ON",   "cik": "1097864"},
    {"name": "Marvell Technology",        "ticker": "MRVL", "cik": "1835632"},
    {"name": "Monolithic Power Systems",  "ticker": "MPWR", "cik": "1280452"},
    {"name": "Teradyne",                  "ticker": "TER",  "cik": "97210"},
    {"name": "Entegris",                  "ticker": "ENTG", "cik": "1101302"},
    {"name": "MKS Inc.",                  "ticker": "MKSI", "cik": "1049502"},
    {"name": "Synopsys",                  "ticker": "SNPS", "cik": "883241"},
    {"name": "Cadence Design Systems",    "ticker": "CDNS", "cik": "813672"},
    # Skyworks and Qorvo merged on 2026-10-05 (Qorvo is now a Skyworks subsidiary):
    # pre-merger filings only — see data/metadata/company_status.json
    {"name": "Skyworks Solutions",        "ticker": "SWKS", "cik": "4127"},
    {"name": "Qorvo",                     "ticker": "QRVO", "cik": "1604778"},
]
for _c in PHASE5_COMPANIES:
    _c["filings"] = PHASE5_FILINGS
GROUPS = {"original": SEMICONDUCTOR_COMPANIES, "phase5": PHASE5_COMPANIES}

# ── Filing types to download ─────────────────────────────────────────────────
FILING_TYPES = ["10-K", "DEF 14A"]


def make_headers() -> dict[str, str]:
    return {
        "User-Agent": USER_AGENT,
        "Accept-Encoding": "gzip, deflate",
        "Host": "data.sec.gov",
    }


def make_www_headers() -> dict[str, str]:
    return {
        "User-Agent": USER_AGENT,
        "Accept-Encoding": "gzip, deflate",
        "Host": "www.sec.gov",
    }


async def get_company_submissions(
    client: httpx.AsyncClient, cik: str
) -> dict[str, Any]:
    """Fetch submission history for a CIK from EDGAR."""
    padded_cik = cik.zfill(10)
    url = f"{EDGAR_SUBMISSIONS}/CIK{padded_cik}.json"
    resp = await client.get(url, headers=make_headers())
    resp.raise_for_status()
    return resp.json()


def extract_recent_filings(
    submissions: dict[str, Any],
    filing_types: list[str],
    max_per_type: int | dict[str, int] = 2,
    filed_through: str | None = None,
) -> list[dict[str, Any]]:
    """Extract the most recent filings of each type from submission data.

    max_per_type may give a number per form ({"10-K": 1, "DEF 14A": 2});
    filed_through (ISO date) ignores anything filed later. Amendments (10-K/A)
    are never matched.
    """
    filings = []
    recent = submissions.get("filings", {}).get("recent", {})

    forms = recent.get("form", [])
    dates = recent.get("filingDate", [])
    accessions = recent.get("accessionNumber", [])
    primary_docs = recent.get("primaryDocument", [])
    report_dates = recent.get("reportDate", [])

    counts: dict[str, int] = {}

    for i, form in enumerate(forms):
        # Normalize "DEF 14A" variants
        normalized = form.strip().upper()
        if normalized not in [ft.upper() for ft in filing_types]:
            continue

        filing_type_key = normalized
        limit = max_per_type.get(filing_type_key, 0) if isinstance(max_per_type, dict) else max_per_type
        if counts.get(filing_type_key, 0) >= limit:
            continue
        if filed_through and i < len(dates) and dates[i] > filed_through:
            continue

        accession = accessions[i].replace("-", "")
        cik = submissions.get("cik", "")

        filings.append({
            "form": normalized,
            "filing_date": dates[i] if i < len(dates) else "",
            "accession_number": accessions[i],
            "accession_clean": accession,
            "primary_document": primary_docs[i] if i < len(primary_docs) else "",
            # EDGAR's "period of report": the fiscal-period end for a 10-K, the meeting date for a DEF 14A
            "report_date": report_dates[i] if i < len(report_dates) else "",
            "cik": cik,
        })
        counts[filing_type_key] = counts.get(filing_type_key, 0) + 1

    return filings


async def get_filing_index(
    client: httpx.AsyncClient, cik: str, accession_clean: str
) -> list[dict[str, Any]]:
    """Fetch the filing index to find all documents in a filing."""
    padded_cik = cik.zfill(10)
    url = (
        f"https://www.sec.gov/cgi-bin/browse-edgar?"
        f"action=getcompany&CIK={padded_cik}&type=10-K&dateb=&owner=include&count=10"
    )
    # Use the EDGAR archives index
    idx_url = (
        f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession_clean}/"
        f"{accession_clean}-index.json"
    )
    try:
        resp = await client.get(idx_url, headers=make_www_headers())
        resp.raise_for_status()
        data = resp.json()
        return data.get("directory", {}).get("item", [])
    except Exception:
        return []


async def download_document(
    client: httpx.AsyncClient,
    cik: str,
    accession_clean: str,
    filename: str,
    dest_path: Path,
) -> bool:
    """Download a single document from EDGAR archives."""
    if dest_path.exists():
        return True  # Already downloaded

    url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession_clean}/{filename}"
    try:
        resp = await client.get(url, headers=make_www_headers())
        resp.raise_for_status()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(resp.content)
        return True
    except Exception as e:
        print(f"      ⚠ Download failed: {filename}: {e}")
        return False


def load_manifest() -> list[dict[str, Any]]:
    """Load existing manifest or return empty list."""
    if MANIFEST_PATH.exists():
        return json.loads(MANIFEST_PATH.read_text())
    return []


def save_manifest(manifest: list[dict[str, Any]]) -> None:
    """Save manifest to JSON."""
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, default=str))


async def backfill_periods() -> None:
    """Add EDGAR's period of report to manifest records that lack it (metadata only)."""
    manifest = load_manifest()
    todo = [m for m in manifest if not m.get("period_of_report")]
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        for cik in sorted({m["cik"] for m in todo}):
            await asyncio.sleep(SEC_RATE_LIMIT_DELAY)
            recent = (await get_company_submissions(client, cik)).get("filings", {}).get("recent", {})
            by_accession = dict(zip(recent.get("accessionNumber", []), recent.get("reportDate", [])))
            for m in todo:
                if m["cik"] == cik and by_accession.get(m["accession_number"]):
                    m["period_of_report"] = by_accession[m["accession_number"]]
                    print(f"   {m['document_id']}: period of report {m['period_of_report']}")
    save_manifest(manifest)
    missing = [m["document_id"] for m in manifest if not m.get("period_of_report")]
    print(f"period_of_report present on {len(manifest) - len(missing)} of {len(manifest)} records; missing: {missing}")


async def download_all(companies: list[dict[str, Any]] | None = None, filed_through: str | None = None,
                       dry_run: bool = False) -> None:
    """Download 10-K and DEF-14A filings for the given companies (default: the original ten)."""
    manifest = load_manifest()
    existing_accessions = {m["accession_number"] for m in manifest}

    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        for company in tqdm(companies or SEMICONDUCTOR_COMPANIES, desc="Companies"):
            print(f"\n📋 {company['name']} (CIK: {company['cik']})")

            try:
                # Rate limit
                await asyncio.sleep(SEC_RATE_LIMIT_DELAY)
                submissions = await get_company_submissions(client, company["cik"])
                filings = extract_recent_filings(submissions, FILING_TYPES,
                                                 max_per_type=company.get("filings", 2),
                                                 filed_through=filed_through)

                if not filings:
                    print(f"   ⚠ No filings found for {company['name']}")
                    continue

                for filing in filings:
                    acc = filing["accession_number"]
                    if acc in existing_accessions:
                        print(f"   ✓ Already have {filing['form']} {acc}")
                        continue

                    if dry_run:
                        print(f"   would download {filing['form']} filed {filing['filing_date']} "
                              f"(period {filing['report_date']}) {acc} {filing['primary_document']}")
                        continue
                    print(f"   → Downloading {filing['form']} ({filing['filing_date']})...")

                    # Determine destination
                    dest_dir = RAW_DIR / company["cik"] / filing["accession_clean"]
                    dest_dir.mkdir(parents=True, exist_ok=True)

                    # Download primary document
                    primary = filing["primary_document"]
                    if primary:
                        await asyncio.sleep(SEC_RATE_LIMIT_DELAY)
                        dest_file = dest_dir / primary
                        success = await download_document(
                            client, company["cik"],
                            filing["accession_clean"], primary, dest_file
                        )

                        if success:
                            # Record in manifest
                            record = {
                                "document_id": f"DOC-{company['ticker']}-{filing['form'].replace(' ', '')}-{filing['filing_date'][:4]}",
                                "company": company["name"],
                                "ticker": company["ticker"],
                                "cik": company["cik"],
                                "filing_type": "DEF-14A" if "DEF" in filing["form"] else "10-K",
                                "filing_date": filing["filing_date"],
                                "fiscal_year": filing["filing_date"][:4],
                                "accession_number": acc,
                                "period_of_report": filing["report_date"],
                                "source_url": f"https://www.sec.gov/Archives/edgar/data/{company['cik']}/{filing['accession_clean']}/{primary}",
                                "local_path": str(dest_file),
                                "downloaded_at": datetime.utcnow().isoformat(),
                            }
                            manifest.append(record)
                            existing_accessions.add(acc)
                            save_manifest(manifest)
                            print(f"   ✅ Saved: {dest_file.name} ({dest_file.stat().st_size // 1024}KB)")

            except Exception as e:
                print(f"   ❌ Error processing {company['name']}: {e}")
                continue

    print(f"\n✅ Done. Manifest has {len(manifest)} filings → {MANIFEST_PATH}")


def print_manifest_summary() -> None:
    """Print a summary of downloaded filings."""
    manifest = load_manifest()
    if not manifest:
        print("No filings downloaded yet.")
        return

    by_type: dict[str, int] = {}
    by_company: dict[str, list[str]] = {}
    for rec in manifest:
        ft = rec.get("filing_type", "unknown")
        by_type[ft] = by_type.get(ft, 0) + 1
        company = rec.get("company", "unknown")
        if company not in by_company:
            by_company[company] = []
        by_company[company].append(rec.get("filing_type", ""))

    print(f"\n📊 Manifest Summary ({len(manifest)} total filings)")
    print(f"   By type: {by_type}")
    print("\n   By company:")
    for company, types in by_company.items():
        print(f"   • {company}: {', '.join(types)}")


if __name__ == "__main__":
    print("=" * 60)
    print("  EDGAR Filing Downloader — Semiconductor Sector")
    print("=" * 60)
    print(f"  Output:     {RAW_DIR}")
    print(f"  Manifest:   {MANIFEST_PATH}")
    print("=" * 60)

    import argparse
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--group", choices=list(GROUPS), default="original")
    parser.add_argument("--tickers", nargs="*", help="Only these tickers (from either group)")
    parser.add_argument("--filed-through", help="Ignore filings filed after this ISO date")
    parser.add_argument("--dry-run", action="store_true", help="List what would be downloaded")
    parser.add_argument("--backfill-periods", action="store_true",
                        help="Only add period_of_report to records that lack it")
    args = parser.parse_args()
    if args.backfill_periods:
        asyncio.run(backfill_periods())
    else:
        selected = GROUPS[args.group]
        if args.tickers:
            wanted = {t.upper() for t in args.tickers}
            selected = [c for g in GROUPS.values() for c in g if c["ticker"] in wanted]
        asyncio.run(download_all(selected, filed_through=args.filed_through, dry_run=args.dry_run))
        print_manifest_summary()
