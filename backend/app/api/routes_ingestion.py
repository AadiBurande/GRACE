"""
Ingestion routes — document upload and pipeline management.

(Full implementation in Phase 2)
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/ingestion", tags=["ingestion"])


@router.post("/upload")
async def upload_document() -> Dict[str, Any]:
    """Upload a document for ingestion.

    (Full implementation in Phase 2)
    """
    raise HTTPException(
        status_code=501,
        detail="Document upload will be implemented in Phase 2.",
    )


@router.post("/run-pipeline")
async def run_ingestion_pipeline() -> Dict[str, Any]:
    """Trigger the full ingestion pipeline.

    (Full implementation in Phase 2)
    """
    raise HTTPException(
        status_code=501,
        detail="Ingestion pipeline endpoint will be implemented in Phase 2.",
    )


@router.get("/status")
async def ingestion_status() -> Dict[str, Any]:
    """Check the status of ingestion jobs.

    (Full implementation in Phase 2)
    """
    raise HTTPException(
        status_code=501,
        detail="Ingestion status will be implemented in Phase 2.",
    )
