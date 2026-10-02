"""
FastAPI application — entry point for the Multimodal Agentic GraphRAG backend.

Handles:
- Application lifespan (startup/shutdown for Neo4j, ChromaDB, LLM)
- CORS configuration for the React dev server
- Router registration for all API modules
- Request ID injection for structured logging
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config.settings import settings
from app.graph.neo4j_client import neo4j_client
from app.vector.chroma_client import chroma_client
from app.utils.logging import setup_logging, get_logger, set_request_id
from app.utils.filesystem import ensure_data_directories

from app.api.routes_health import router as health_router
from app.api.routes_query import router as query_router
from app.api.routes_ingestion import router as ingestion_router
from app.api.routes_documents import router as documents_router
from app.api.routes_evaluation import router as evaluation_router

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application lifespan — startup and shutdown hooks.

    Startup:
    - Configure structured logging
    - Ensure data directories exist
    - Connect to Neo4j
    - Connect to ChromaDB

    Shutdown:
    - Close Neo4j driver
    - Close LLM client connections
    """
    # --- Startup ---
    setup_logging()
    logger.info(
        "application_starting",
        llm_provider=settings.llm_provider.value,
        neo4j_uri=settings.neo4j_uri,
        chroma_dir=settings.chroma_persist_dir,
    )

    # Create data directories
    ensure_data_directories()

    # Connect to Neo4j
    try:
        await neo4j_client.connect()
    except Exception as e:
        logger.warning(
            "neo4j_startup_failed",
            error=str(e),
            message="Neo4j unavailable — graph features will be degraded. "
            "Start Neo4j with: docker compose up -d",
        )

    # Connect to ChromaDB
    try:
        chroma_client.connect()
    except Exception as e:
        logger.warning(
            "chroma_startup_failed",
            error=str(e),
            message="ChromaDB initialization failed.",
        )

    # GPU reranker server (llama.cpp, shipped with Ollama): start it if it isn't running
    if settings.rerank_provider == "llamacpp":
        from app.vector import rerank_server
        if not rerank_server.ensure_running():
            logger.warning("rerank_server_unavailable", base_url=settings.rerank_base_url,
                           message="Retrieval reranking will fail. Start it with: python scripts/serve_reranker.py start")

    logger.info("application_started")

    yield

    # --- Shutdown ---
    logger.info("application_shutting_down")
    await neo4j_client.close()
    logger.info("application_stopped")


# --- Create FastAPI app ---

app = FastAPI(
    title="Multimodal Agentic GraphRAG",
    description=(
        "An intelligent retrieval system that decomposes queries using a live "
        "knowledge graph schema, routes to the best tool (graph/vector/vision), "
        "self-critiques with confidence scoring, and produces claim-level "
        "provenance-tagged answers from SEC filings."
    ),
    version="0.1.0",
    lifespan=lifespan,
)

# --- CORS Middleware ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Request ID Middleware ---
@app.middleware("http")
async def add_request_id(request: Request, call_next):
    """Inject a unique request ID into every request for log tracing."""
    request_id = str(uuid.uuid4())[:8]
    set_request_id(request_id)
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


# --- Register Routers ---
app.include_router(health_router)
app.include_router(query_router)
app.include_router(ingestion_router)
app.include_router(documents_router)
app.include_router(evaluation_router)

# Extracted chart/figure images, referenced by source records' image_url
app.mount("/images", StaticFiles(directory=settings.images_path, check_dir=False), name="images")


# --- Root ---
@app.get("/")
async def root():
    """Root endpoint — basic info."""
    return {
        "name": "Multimodal Agentic GraphRAG",
        "version": "0.1.0",
        "docs": "/docs",
        "health": "/health",
    }
