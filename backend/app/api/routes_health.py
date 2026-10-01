"""
Health check routes — service status for all components.

GET /health returns a comprehensive status report for the API,
Neo4j, ChromaDB, and Ollama — used for infrastructure verification
and monitoring.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter

from app.graph.neo4j_client import neo4j_client
from app.vector.chroma_client import chroma_client
from app.llm.provider import get_llm_provider
from app.utils.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> Dict[str, Any]:
    """Comprehensive health check for all system components.

    Returns status for:
    - API server
    - Neo4j graph database
    - ChromaDB vector store
    - LLM provider (Ollama)
    """
    logger.info("health_check_requested")

    # Neo4j health
    neo4j_status = await neo4j_client.health_check()

    # ChromaDB health
    chroma_status = chroma_client.health_check()

    # LLM provider health
    try:
        llm = get_llm_provider()
        llm_status = await llm.health_check()
    except Exception as e:
        llm_status = {"status": "error", "error": str(e)}

    # Overall status — healthy only if all components are healthy
    all_healthy = all(
        s.get("status") == "healthy"
        for s in [neo4j_status, chroma_status, llm_status]
    )

    return {
        "status": "healthy" if all_healthy else "degraded",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "components": {
            "api": {"status": "healthy"},
            "neo4j": neo4j_status,
            "chromadb": chroma_status,
            "llm": llm_status,
        },
    }
