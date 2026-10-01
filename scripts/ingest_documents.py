"""
Document ingestion pipeline runner.

Usage:
    poetry run python scripts/ingest_documents.py
    poetry run python scripts/ingest_documents.py --force  # Re-ingest all
"""

import asyncio
import sys
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.ingestion.pipeline import run_pipeline, print_results

if __name__ == "__main__":
    force = "--force" in sys.argv
    results = asyncio.run(run_pipeline(force=force))
    print_results(results)
    sys.exit(0 if all(r.status != "failed" for r in results) else 1)
