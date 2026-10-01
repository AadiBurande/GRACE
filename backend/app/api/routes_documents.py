"""
Document routes — browse the ingested SEC filings.

Reads the download manifest (data/metadata/manifest.json at the repo root),
the per-document ingestion metadata (backend data/processed/{id}/metadata.json)
and the graph build state, so the UI can show what is actually loaded:
which filings exist, which were ingested into the vector index, and which
have been extracted into the knowledge graph.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

from app.config.settings import settings
from app.utils.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

# routes_documents.py → api → app → backend → repo root (same layout ingestion uses)
_REPO_ROOT = Path(__file__).resolve().parents[3]
_METADATA_DIR = _REPO_ROOT / "data" / "metadata"


def _read_json(path: Path) -> Optional[Any]:
    try:
        data: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data


def _state_ids(filename: str, key: str) -> set[str]:
    data = _read_json(_METADATA_DIR / filename)
    return set(data.get(key, [])) if isinstance(data, dict) else set()


def _processed_meta(document_id: str) -> Dict[str, Any]:
    data = _read_json(settings.processed_data_path / document_id / "metadata.json")
    return data if isinstance(data, dict) else {}


def _summary(record: Dict[str, Any], ingested: set[str], in_graph: set[str]) -> Dict[str, Any]:
    doc_id = record.get("document_id", "")
    processed = _processed_meta(doc_id)
    return {
        "document_id": doc_id,
        "company": record.get("company", ""),
        "ticker": record.get("ticker", ""),
        "filing_type": record.get("filing_type", ""),
        "filing_date": record.get("filing_date"),
        "fiscal_year": record.get("fiscal_year", ""),
        "accession_number": record.get("accession_number", ""),
        "source_url": record.get("source_url", ""),
        "ingested": doc_id in ingested,
        "in_graph": doc_id in in_graph,
        "child_chunks": processed.get("child_chunks"),
        "parent_chunks": processed.get("parent_chunks"),
        "visual_assets": processed.get("visual_assets"),
    }


def _load_manifest() -> List[Dict[str, Any]]:
    manifest = _read_json(_METADATA_DIR / "manifest.json")
    if not isinstance(manifest, list):
        raise HTTPException(
            status_code=503,
            detail="No filing manifest found. Run scripts/download_filings.py first.",
        )
    return manifest


@router.get("")
@router.get("/")
async def list_documents() -> List[Dict[str, Any]]:
    """List all downloaded filings with their ingestion and graph status."""
    manifest = _load_manifest()
    ingested = _state_ids("ingestion_state.json", "ingested")
    in_graph = _state_ids("graph_state.json", "graph_built")
    docs = [_summary(r, ingested, in_graph) for r in manifest]
    return sorted(docs, key=lambda d: (d["company"], d["filing_type"], d["fiscal_year"]))


@router.get("/{document_id}")
async def get_document(document_id: str) -> Dict[str, Any]:
    """Metadata for one filing, its detected sections, and extracted visual assets."""
    manifest = _load_manifest()
    record = next((r for r in manifest if r.get("document_id") == document_id), None)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Document {document_id} not found.")

    ingested = _state_ids("ingestion_state.json", "ingested")
    in_graph = _state_ids("graph_state.json", "graph_built")
    processed = _processed_meta(document_id)

    assets: List[Dict[str, Any]] = []
    images_dir = settings.images_path / document_id
    if images_dir.is_dir():
        for sidecar in sorted(images_dir.glob("*.json")):
            meta = _read_json(sidecar)
            if not isinstance(meta, dict):
                continue
            image = sidecar.with_suffix(".png")
            assets.append({
                "asset_id": meta.get("asset_id", sidecar.stem),
                "asset_type": meta.get("asset_type", "figure"),
                "page_number": meta.get("page_number", 0),
                "caption": meta.get("caption", ""),
                "image_url": f"/images/{document_id}/{image.name}" if image.exists() else None,
            })

    return {
        **_summary(record, ingested, in_graph),
        "sections": processed.get("sections", []),
        "total_pages": processed.get("total_pages"),
        "assets": assets,
    }
