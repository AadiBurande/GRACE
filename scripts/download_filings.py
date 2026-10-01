"""
EDGAR filing downloader — SEC EDGAR EFTS & EDGAR full-text search APIs.

Downloads 10-K and DEF-14A filings for a set of semiconductor companies.
Respects SEC rate limits (10 req/s max), uses proper User-Agent header,
and writes full document metadata on every downloaded file.

Usage:
    poetry run python scripts/download_filings.py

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
    max_per_type: int = 2,
) -> list[dict[str, Any]]:
    """Extract the most recent filings of each type from submission data."""
    filings = []
    recent = submissions.get("filings", {}).get("recent", {})

    forms = recent.get("form", [])
    dates = recent.get("filingDate", [])
    accessions = recent.get("accessionNumber", [])
    primary_docs = recent.get("primaryDocument", [])

    counts: dict[str, int] = {}

    for i, form in enumerate(forms):
        # Normalize "DEF 14A" variants
        normalized = form.strip().upper()
        if normalized not in [ft.upper() for ft in filing_types]:
            continue

        filing_type_key = normalized
        if counts.get(filing_type_key, 0) >= max_per_type:
            continue

        accession = accessions[i].replace("-", "")
        cik = submissions.get("cik", "")

        filings.append({
            "form": normalized,
            "filing_date": dates[i] if i < len(dates) else "",
            "accession_number": accessions[i],
            "accession_clean": accession,
            "primary_document": primary_docs[i] if i < len(primary_docs) else "",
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


async def download_all() -> None:
    """Download 10-K and DEF-14A filings for all target companies."""
    manifest = load_manifest()
    existing_accessions = {m["accession_number"] for m in manifest}

    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
        for company in tqdm(SEMICONDUCTOR_COMPANIES, desc="Companies"):
            print(f"\n📋 {company['name']} (CIK: {company['cik']})")

            try:
                # Rate limit
                await asyncio.sleep(SEC_RATE_LIMIT_DELAY)
                submissions = await get_company_submissions(client, company["cik"])
                filings = extract_recent_filings(submissions, FILING_TYPES, max_per_type=2)

                if not filings:
                    print(f"   ⚠ No filings found for {company['name']}")
                    continue

                for filing in filings:
                    acc = filing["accession_number"]
                    if acc in existing_accessions:
                        print(f"   ✓ Already have {filing['form']} {acc}")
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
    print(f"  User-Agent: {USER_AGENT}")
    print(f"  Output:     {RAW_DIR}")
    print(f"  Manifest:   {MANIFEST_PATH}")
    print("=" * 60)

    asyncio.run(download_all())
    print_manifest_summary()
