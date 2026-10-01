"""
Graph construction pipeline — runs entity extraction + Neo4j population.

Processes all ingested documents:
1. Reads chunk data from data/chunks/{document_id}/chunks.json
2. Sends parent chunks through LLM entity extraction
3. Writes extracted entities/relationships to Neo4j
4. Saves extraction outputs to data/extractions/{document_id}/

Usage:
    poetry run python scripts/build_graph.py
    poetry run python scripts/build_graph.py --force    # Re-extract all
    poetry run python scripts/build_graph.py --doc DOC-NVDA-10-K-2026  # Single doc
"""

from __future__ import annotations

import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from tqdm import tqdm

from app.graph.builder import build_graph_for_document, get_graph_stats, setup_schema
from app.graph.neo4j_client import neo4j_client
from app.ingestion.entity_extractor import extract_from_document
from app.utils.logging import get_logger, setup_logging

logger = get_logger(__name__)

# ── Paths ────────────────────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parent.parent
CHUNKS_DIR = ROOT / "backend" / "data" / "chunks"
EXTRACTIONS_DIR = ROOT / "data" / "extractions"
INGESTION_STATE = ROOT / "data" / "metadata" / "ingestion_state.json"
GRAPH_STATE_PATH = ROOT / "data" / "metadata" / "graph_state.json"


@dataclass
class GraphBuildResult:
    """Result for a single document's graph construction."""
    document_id: str
    company: str
    filing_type: str
    status: str  # "success" | "failed" | "skipped"
    chunks_processed: int = 0
    entities_extracted: int = 0
    relationships_extracted: int = 0
    entities_written: int = 0
    relationships_written: int = 0
    error: str = ""


def load_ingested_documents() -> list[dict]:
    """Load the list of ingested documents from metadata."""
    processed_dir = ROOT / "backend" / "data" / "processed"
    documents = []

    for doc_dir in sorted(processed_dir.iterdir()):
        if doc_dir.is_dir() and doc_dir.name.startswith("DOC-"):
            metadata_file = doc_dir / "metadata.json"
            if metadata_file.exists():
                meta = json.loads(metadata_file.read_text())
                documents.append(meta)

    return documents


def load_graph_state() -> set[str]:
    """Load set of documents already processed for graph construction."""
    if GRAPH_STATE_PATH.exists():
        data = json.loads(GRAPH_STATE_PATH.read_text())
        return set(data.get("graph_built", []))
    return set()


def save_graph_state(built_ids: set[str]) -> None:
    """Save the set of graph-built document IDs."""
    GRAPH_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    GRAPH_STATE_PATH.write_text(
        json.dumps({"graph_built": sorted(built_ids)}, indent=2)
    )


async def process_document(
    doc_meta: dict,
    force: bool = False,
) -> GraphBuildResult:
    """Run entity extraction + graph population for one document."""
    document_id = doc_meta.get("document_id", "")
    company = doc_meta.get("company", "")
    filing_type = doc_meta.get("filing_type", "10-K")

    chunks_dir = CHUNKS_DIR / document_id

    if not chunks_dir.exists():
        return GraphBuildResult(
            document_id=document_id, company=company,
            filing_type=filing_type, status="failed",
            error=f"Chunks directory not found: {chunks_dir}",
        )

    try:
        # 1. Extract entities from chunks
        print(f"   🧠 Extracting entities from {doc_meta.get('parent_chunks', '?')} parent chunks...")
        extractions = await extract_from_document(
            chunks_dir=chunks_dir,
            document_id=document_id,
            company=company,
            filing_type=filing_type,
            force=force,
        )

        total_entities = sum(len(e.entities) for e in extractions)
        total_rels = sum(len(e.relationships) for e in extractions)

        # 2. Save extractions to disk (for debugging and Phase 5 eval)
        extraction_dir = EXTRACTIONS_DIR / document_id
        extraction_dir.mkdir(parents=True, exist_ok=True)
        extraction_records = []
        for ext in extractions:
            extraction_records.append({
                "document_id": ext.document_id,
                "section": ext.section,
                "entities": [
                    {"id": e.id, "type": e.type.value, "name": e.name, "properties": e.properties}
                    for e in ext.entities
                ],
                "relationships": [
                    {
                        "source": r.source, "relationship": r.relationship.value,
                        "target": r.target, "confidence": r.confidence,
                        "source_document": r.source_document,
                    }
                    for r in ext.relationships
                ],
            })
        (extraction_dir / "extractions.json").write_text(
            json.dumps(extraction_records, indent=2, default=str)
        )

        # 3. Write to Neo4j
        print(f"   📊 Writing {total_entities} entities, {total_rels} relationships to Neo4j...")
        write_result = await build_graph_for_document(
            extractions=extractions,
            document_id=document_id,
        )

        return GraphBuildResult(
            document_id=document_id,
            company=company,
            filing_type=filing_type,
            status="success",
            chunks_processed=len(extractions),
            entities_extracted=total_entities,
            relationships_extracted=total_rels,
            entities_written=write_result["entities"],
            relationships_written=write_result["relationships"],
        )

    except Exception as e:
        logger.error("document_graph_error", document_id=document_id, error=str(e))
        return GraphBuildResult(
            document_id=document_id, company=company,
            filing_type=filing_type, status="failed",
            error=str(e),
        )


async def run_graph_pipeline(
    force: bool = False,
    single_doc: str | None = None,
) -> list[GraphBuildResult]:
    """Run the full graph construction pipeline.

    Args:
        force: Re-process already-built documents
        single_doc: Process only this document ID (for testing)
    """
    setup_logging()

    # Connect to Neo4j
    await neo4j_client.connect()

    # Setup schema (constraints, indexes)
    await setup_schema()

    # Load documents to process
    documents = load_ingested_documents()
    built_ids = load_graph_state()

    if single_doc:
        documents = [d for d in documents if d.get("document_id") == single_doc]
        if not documents:
            print(f"❌ Document {single_doc} not found in processed data.")
            return []

    to_process = [
        d for d in documents
        if force or d.get("document_id", "") not in built_ids
    ]

    print(f"\n📋 Graph construction: {len(to_process)} documents to process "
          f"({len(documents)} total, {len(built_ids)} already built)")
    print("=" * 60)

    results: list[GraphBuildResult] = []
    for doc in tqdm(to_process, desc="Building graph"):
        doc_id = doc.get("document_id", "")
        company = doc.get("company", "")
        print(f"\n📋 {company} [{doc.get('filing_type')}] ({doc_id})")

        result = await process_document(doc, force=force)
        results.append(result)

        if result.status == "success":
            print(f"   ✅ Extracted: {result.entities_extracted} entities, "
                  f"{result.relationships_extracted} rels")
            print(f"   ✅ Written:   {result.entities_written} entities, "
                  f"{result.relationships_written} rels")
            built_ids.add(doc_id)
            save_graph_state(built_ids)

    # Print graph stats
    try:
        stats = await get_graph_stats()
        print("\n" + "=" * 60)
        print("  NEO4J GRAPH STATISTICS")
        print("=" * 60)
        for key, value in sorted(stats.items()):
            print(f"  {key}: {value}")
        print("=" * 60)
    except Exception:
        pass

    # Cleanup
    await neo4j_client.close()

    return results


def print_results(results: list[GraphBuildResult]) -> None:
    """Print formatted summary of graph construction results."""
    print("\n" + "=" * 60)
    print("  GRAPH CONSTRUCTION SUMMARY")
    print("=" * 60)

    succeeded = [r for r in results if r.status == "success"]
    failed = [r for r in results if r.status == "failed"]

    print(f"  ✅ Succeeded: {len(succeeded)}")
    print(f"  ❌ Failed:    {len(failed)}")

    total_entities = sum(r.entities_extracted for r in succeeded)
    total_rels = sum(r.relationships_extracted for r in succeeded)

    print(f"\n  Total entities extracted:      {total_entities}")
    print(f"  Total relationships extracted: {total_rels}")

    if succeeded:
        print("\n  Processed documents:")
        for r in succeeded:
            print(f"   • {r.company} [{r.filing_type}]: "
                  f"{r.entities_extracted} entities, {r.relationships_extracted} rels")

    if failed:
        print("\n  Failed documents:")
        for r in failed:
            print(f"   • {r.company} [{r.filing_type}]: {r.error}")

    print("=" * 60)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Build Neo4j knowledge graph from extracted chunks")
    parser.add_argument("--force", action="store_true", help="Re-process all documents")
    parser.add_argument("--doc", type=str, default=None, help="Process single document ID")
    parser.add_argument("--model", type=str, default=None, help="LLM model to use (e.g. qwen2.5:7b)")
    args = parser.parse_args()

    if args.model:
        from app.config.settings import settings
        settings.ollama_model = args.model
        print(f"🤖 Using model: {args.model}")

    results = asyncio.run(run_graph_pipeline(force=args.force, single_doc=args.doc))
    print_results(results)
    sys.exit(0 if all(r.status != "failed" for r in results) else 1)
