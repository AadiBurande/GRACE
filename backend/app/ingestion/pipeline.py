"""
Ingestion pipeline — orchestrates the full document processing flow.

For each filing in the manifest:
1. Load PDF/HTM → extract text with section structure
2. Extract visual assets (charts, tables, figures) → save PNGs + sidecars
3. Chunk text → hierarchical parent-child chunks
4. Embed child chunks → store in ChromaDB
5. Write chunk metadata → JSON files for Phase 3 graph construction

Usage:
    poetry run python scripts/ingest_documents.py
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from tqdm import tqdm

from app.ingestion.chart_extractor import extract_visual_assets
from app.ingestion.chunker import chunk_document
from app.ingestion.embeddings import embed_chunks, store_embeddings_in_chroma
from app.ingestion.sections import label_filing, section_group
from app.ingestion.pdf_loader import load_filing
from app.models.document import FilingType
from app.utils.filesystem import chunks_path, metadata_path, processed_path
from app.utils.logging import get_logger, setup_logging

logger = get_logger(__name__)

# ── Paths ────────────────────────────────────────────────────────────────────
# pipeline.py lives at backend/app/ingestion/pipeline.py
# Project root is 4 parents up: pipeline.py → ingestion/ → app/ → backend/ → root/
ROOT = Path(__file__).resolve().parent.parent.parent.parent
MANIFEST_PATH = ROOT / "data" / "metadata" / "manifest.json"
INGESTION_STATE_PATH = ROOT / "data" / "metadata" / "ingestion_state.json"


@dataclass
class IngestionResult:
    """Result for a single document ingestion."""
    document_id: str
    company: str
    filing_type: str
    status: str  # "success" | "failed" | "skipped"
    total_pages: int = 0
    parent_chunks: int = 0
    child_chunks: int = 0
    visual_assets: int = 0
    embeddings_stored: int = 0
    error: str = ""


def load_manifest() -> list[dict[str, Any]]:
    """Load the filing manifest created by download_filings.py."""
    if not MANIFEST_PATH.exists():
        raise FileNotFoundError(
            f"Manifest not found at {MANIFEST_PATH}. "
            "Run scripts/download_filings.py first."
        )
    return json.loads(MANIFEST_PATH.read_text())


def load_ingestion_state() -> set[str]:
    """Load set of already-ingested document IDs."""
    if INGESTION_STATE_PATH.exists():
        data = json.loads(INGESTION_STATE_PATH.read_text())
        return set(data.get("ingested", []))
    return set()


def save_ingestion_state(ingested_ids: set[str]) -> None:
    """Save the set of ingested document IDs."""
    INGESTION_STATE_PATH.write_text(
        json.dumps({"ingested": sorted(ingested_ids)}, indent=2)
    )


def normalize_filing_type(raw: str) -> FilingType:
    """Normalize filing type string to FilingType enum."""
    if "14A" in raw.upper() or "DEF" in raw.upper():
        return FilingType.DEF_14A
    return FilingType.TEN_K


async def ingest_document(
    manifest_record: dict[str, Any],
    force: bool = False,
) -> IngestionResult:
    """Run the full ingestion pipeline for a single document.

    Args:
        manifest_record: A record from manifest.json
        force: Re-ingest even if already processed

    Returns:
        IngestionResult with counts and status
    """
    document_id = manifest_record.get("document_id", "")
    company = manifest_record.get("company", "")
    filing_type_str = manifest_record.get("filing_type", "10-K")
    local_path = manifest_record.get("local_path", "")

    logger.info(
        "ingestion_start",
        document_id=document_id,
        company=company,
        filing_type=filing_type_str,
    )

    if not Path(local_path).exists():
        return IngestionResult(
            document_id=document_id,
            company=company,
            filing_type=filing_type_str,
            status="failed",
            error=f"File not found: {local_path}",
        )

    filing_type = normalize_filing_type(filing_type_str)

    try:
        # ── 1. Load PDF/HTM ─────────────────────────────────────────────
        print(f"   📄 Loading {Path(local_path).name}...")
        document = load_filing(
            path=local_path,
            document_id=document_id,
            filing_type=filing_type_str,
            company=company,
        )

        # ── 2. Extract visual assets ─────────────────────────────────────
        assets = []
        if local_path.endswith(".pdf"):
            print(f"   🖼  Extracting visual assets...")
            assets = extract_visual_assets(
                pdf_path=local_path,
                document_id=document_id,
                filing_type=filing_type,
                company=company,
            )

        # ── 3. Chunk document ────────────────────────────────────────────
        print(f"   ✂  Chunking ({document.total_pages} pages)...")
        chunks = chunk_document(document, filing_type=filing_type)
        # Section labels read from the filing's own headings. The chunker grouped pages by the
        # first labeller's label (kept as section_v1: chunk ids are derived from it)
        first_labels = {c.chunk_id: c.metadata.section for c in chunks}
        labels = label_filing(
            [{"chunk_id": c.chunk_id, "text": c.text, "section": c.metadata.section} for c in chunks],
            document.pages, filing_type_str)["labels"]
        for c in chunks:
            c.metadata.section = labels[c.chunk_id]
        parent_chunks = [c for c in chunks if c.is_parent]
        child_chunks = [c for c in chunks if not c.is_parent]

        # Save chunk metadata to disk for Phase 3
        chunks_dir = chunks_path() / document_id
        chunks_dir.mkdir(parents=True, exist_ok=True)
        chunk_records = []
        for chunk in chunks:
            chunk_records.append({
                "chunk_id": chunk.chunk_id,
                "document_id": chunk.document_id,
                "text": chunk.text,
                "parent_chunk_id": chunk.parent_chunk_id,
                "is_parent": chunk.is_parent,
                "section": chunk.metadata.section,
                "section_group": section_group(chunk.metadata.section or ""),
                "section_v1": first_labels[chunk.chunk_id],
                "filing_type": chunk.metadata.filing_type.value if chunk.metadata.filing_type else "",
                "page_start": chunk.metadata.page_start,
                "page_end": chunk.metadata.page_end,
                "word_count": chunk.word_count,
            })
        (chunks_dir / "chunks.json").write_text(
            json.dumps(chunk_records, indent=2)
        )

        # ── 4. Embed and store in ChromaDB ───────────────────────────────
        print(f"   🔢 Embedding {len(child_chunks)} child chunks...")
        embedded = await embed_chunks(child_chunks)
        store_result = store_embeddings_in_chroma(embedded)

        # ── 5. Mark as processed ─────────────────────────────────────────
        processed_dir = processed_path() / document_id
        processed_dir.mkdir(parents=True, exist_ok=True)
        (processed_dir / "metadata.json").write_text(
            json.dumps({
                **manifest_record,
                "total_pages": document.total_pages,
                "sections": list(document.sections.keys()),
                "parent_chunks": len(parent_chunks),
                "child_chunks": len(child_chunks),
                "visual_assets": len(assets),
                "embeddings_stored": store_result.get("stored", 0),
            }, indent=2, default=str)
        )

        logger.info(
            "ingestion_complete",
            document_id=document_id,
            pages=document.total_pages,
            parent_chunks=len(parent_chunks),
            child_chunks=len(child_chunks),
            assets=len(assets),
            embeddings=store_result.get("stored", 0),
        )

        return IngestionResult(
            document_id=document_id,
            company=company,
            filing_type=filing_type_str,
            status="success",
            total_pages=document.total_pages,
            parent_chunks=len(parent_chunks),
            child_chunks=len(child_chunks),
            visual_assets=len(assets),
            embeddings_stored=store_result.get("stored", 0),
        )

    except Exception as e:
        logger.error("ingestion_error", document_id=document_id, error=str(e))
        return IngestionResult(
            document_id=document_id,
            company=company,
            filing_type=filing_type_str,
            status="failed",
            error=str(e),
        )


async def run_pipeline(force: bool = False) -> list[IngestionResult]:
    """Run the ingestion pipeline for all manifested filings.

    Args:
        force: Re-ingest already-processed documents

    Returns:
        List of IngestionResult for every document
    """
    setup_logging()

    # Connect to ChromaDB
    from app.vector.chroma_client import chroma_client
    chroma_client.connect()

    manifest = load_manifest()
    ingested_ids = load_ingestion_state()

    to_ingest = [
        rec for rec in manifest
        if force or rec.get("document_id", "") not in ingested_ids
    ]

    logger.info(
        "pipeline_start",
        total=len(manifest),
        to_ingest=len(to_ingest),
        skipped=len(manifest) - len(to_ingest),
    )

    results: list[IngestionResult] = []
    for record in tqdm(to_ingest, desc="Ingesting"):
        doc_id = record.get("company", record.get("document_id", ""))
        print(f"\n📋 {doc_id} [{record.get('filing_type')}]")
        result = await ingest_document(record, force=force)
        results.append(result)

        if result.status == "success":
            ingested_ids.add(result.document_id)
            save_ingestion_state(ingested_ids)

    return results


def print_results(results: list[IngestionResult]) -> None:
    """Print a formatted summary of ingestion results."""
    print("\n" + "=" * 60)
    print("  INGESTION SUMMARY")
    print("=" * 60)

    succeeded = [r for r in results if r.status == "success"]
    failed = [r for r in results if r.status == "failed"]

    print(f"  ✅ Succeeded: {len(succeeded)}")
    print(f"  ❌ Failed:    {len(failed)}")

    if succeeded:
        print("\n  Processed documents:")
        for r in succeeded:
            print(f"   • {r.company} [{r.filing_type}]")
            print(f"     Pages: {r.total_pages} | Chunks: {r.parent_chunks}p/{r.child_chunks}c"
                  f" | Assets: {r.visual_assets} | Embeddings: {r.embeddings_stored}")

    if failed:
        print("\n  Failed documents:")
        for r in failed:
            print(f"   • {r.company} [{r.filing_type}]: {r.error}")

    print("=" * 60)


if __name__ == "__main__":
    import sys
    force = "--force" in sys.argv
    results = asyncio.run(run_pipeline(force=force))
    print_results(results)
