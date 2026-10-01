"""
Purge a company's filings from every store, so they can be downloaded and ingested again.

Written after the corpus check found that all four "Applied Materials"
filings were Adobe's (the downloader used Adobe's CIK). Ingestion skips any
document_id already recorded as ingested, and a re-download reuses the same
IDs, so every trace has to go first:

  - manifest records            data/metadata/manifest.json  (backed up first)
  - raw downloads               data/raw/<cik>/
  - chunks + extraction caches  backend/data/chunks/<doc>/
  - processed metadata          backend/data/processed/<doc>/
  - vectors                     Chroma collection (by document_id)
  - ingestion / graph state     data/metadata/ingestion_state.json, graph_state.json

Dry run by default; pass --yes to delete.

Usage (from backend/):
    poetry run python ../scripts/purge_documents.py --ticker AMAT --cik 796343
    poetry run python ../scripts/purge_documents.py --ticker AMAT --cik 796343 --yes
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

METADATA = ROOT / "data" / "metadata"
MANIFEST = METADATA / "manifest.json"
RAW = ROOT / "data" / "raw"
CHUNKS = ROOT / "backend" / "data" / "chunks"
PROCESSED = ROOT / "backend" / "data" / "processed"


def _remove_from_state(filename: str, key: str, doc_ids: set[str], apply: bool) -> int:
    path = METADATA / filename
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    before = state.get(key, [])
    after = [d for d in before if d not in doc_ids]
    if apply and len(after) != len(before):
        state[key] = after
        path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return len(before) - len(after)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ticker", required=True)
    parser.add_argument("--cik", required=True, help="Only purge records downloaded under this CIK")
    parser.add_argument("--yes", action="store_true", help="Actually delete (default: dry run)")
    args = parser.parse_args()
    ticker, cik = args.ticker.upper(), str(args.cik).lstrip("0")

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    targets = [m for m in manifest if m["ticker"].upper() == ticker and str(m["cik"]).lstrip("0") == cik]
    doc_ids = {m["document_id"] for m in targets}
    if not targets:
        print(f"No manifest records for {ticker} with CIK {cik}. Nothing to do.")
        return

    mode = "DELETING" if args.yes else "DRY RUN — would delete"
    print(f"{mode}: {len(targets)} filings of {ticker} (CIK {cik}): {sorted(doc_ids)}")

    raw_dir = RAW / str(args.cik)
    dirs = [raw_dir] + [CHUNKS / d for d in doc_ids] + [PROCESSED / d for d in doc_ids]
    for d in dirs:
        if d.exists():
            print(f"  dir  {d}")
            if args.yes:
                shutil.rmtree(d)

    from app.vector.chroma_client import chroma_client

    chroma_client.connect()
    collection = chroma_client.get_or_create_collection()
    found = collection.get(where={"document_id": {"$in": sorted(doc_ids)}}, include=[])
    print(f"  chroma  {len(found['ids'])} vectors in '{collection.name}'")
    if args.yes and found["ids"]:
        for start in range(0, len(found["ids"]), 1000):
            collection.delete(ids=found["ids"][start:start + 1000])

    n_ingested = _remove_from_state("ingestion_state.json", "ingested", doc_ids, args.yes)
    n_graph = _remove_from_state("graph_state.json", "graph_built", doc_ids, args.yes)
    print(f"  state   {n_ingested} ingestion entries, {n_graph} graph entries")

    if args.yes:
        backup = METADATA / "manifest.backup.json"
        backup.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        kept = [m for m in manifest if m["document_id"] not in doc_ids]
        MANIFEST.write_text(json.dumps(kept, indent=2), encoding="utf-8")
        print(f"  manifest {len(manifest)} → {len(kept)} records (backup: {backup.name})")
        print("Done. Now run scripts/download_filings.py and scripts/ingest_documents.py.")
    else:
        print("Dry run only — rerun with --yes to delete.")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    main()
