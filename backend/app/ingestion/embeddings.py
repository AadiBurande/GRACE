"""
Embeddings — chunk embedding generation via the configured LLM provider.

Uses Ollama's nomic-embed-text model for local, free embeddings.
Batches calls to stay within VRAM limits on RTX 4050 (6GB).
Stores embeddings directly into ChromaDB with full chunk metadata.
"""

from __future__ import annotations

import asyncio
from typing import Any

from app.ingestion.sections import section_group
from app.config.settings import settings
from app.ingestion.chunker import Chunk
from app.llm.provider import get_embedder
from app.utils.logging import get_logger

logger = get_logger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────
EMBED_BATCH_SIZE = 32   # Process 32 chunks at a time to stay within VRAM
EMBED_DELAY = 0.05      # Small delay between batches to let GPU breathe


async def embed_chunks(
    chunks: list[Chunk],
    batch_size: int = EMBED_BATCH_SIZE,
) -> list[tuple[Chunk, list[float]]]:
    """Generate embeddings for a list of chunks.

    Args:
        chunks: List of Chunk objects to embed
        batch_size: Number of chunks to embed per batch

    Returns:
        List of (chunk, embedding) tuples
    """
    llm = get_embedder()
    results: list[tuple[Chunk, list[float]]] = []

    logger.info(
        "embedding_start",
        total_chunks=len(chunks),
        batch_size=batch_size,
    )

    # Only embed child chunks (parents are for context retrieval, not indexing)
    child_chunks = [c for c in chunks if not c.is_parent]
    logger.info("embedding_child_only", child_count=len(child_chunks))

    for batch_start in range(0, len(child_chunks), batch_size):
        batch = child_chunks[batch_start: batch_start + batch_size]
        texts = [settings.embed_document_prefix + c.text for c in batch]

        try:
            embeddings = await llm.embed(texts)
            for chunk, embedding in zip(batch, embeddings):
                results.append((chunk, embedding))

        except Exception as e:
            logger.error(
                "embedding_batch_error",
                batch_start=batch_start,
                error=str(e),
            )
            # Add zero vectors as fallback so pipeline doesn't crash
            for chunk in batch:
                results.append((chunk, []))

        if batch_start + batch_size < len(child_chunks):
            await asyncio.sleep(EMBED_DELAY)

    logger.info(
        "embedding_complete",
        embedded=len(results),
        failed=sum(1 for _, emb in results if not emb),
    )

    return results


def store_embeddings_in_chroma(
    embedded_chunks: list[tuple[Chunk, list[float]]],
    collection_name: str | None = None,
) -> dict[str, Any]:
    """Store embedded chunks in ChromaDB.

    Args:
        embedded_chunks: List of (chunk, embedding) from embed_chunks()
        collection_name: ChromaDB collection name (uses default if None)

    Returns:
        Summary dict with counts
    """
    from app.vector.chroma_client import chroma_client

    # Filter out failed embeddings (empty vectors)
    valid = [(chunk, emb) for chunk, emb in embedded_chunks if emb]
    logger.info(
        "chroma_store_start",
        valid_count=len(valid),
        skipped=len(embedded_chunks) - len(valid),
    )

    if not valid:
        return {"stored": 0, "skipped": len(embedded_chunks)}

    collection = chroma_client.get_or_create_collection(name=collection_name)

    # Build ChromaDB batch
    ids = [chunk.chunk_id for chunk, _ in valid]
    embeddings = [emb for _, emb in valid]
    documents = [chunk.text for chunk, _ in valid]
    metadatas = [
        {
            "document_id": chunk.metadata.document_id,
            "section": chunk.metadata.section or "",
            "section_group": section_group(chunk.metadata.section or ""),
            "filing_type": chunk.metadata.filing_type.value if chunk.metadata.filing_type else "",
            "page_start": chunk.metadata.page_start or 0,
            "page_end": chunk.metadata.page_end or 0,
            "chunk_type": chunk.metadata.chunk_type.value if chunk.metadata.chunk_type else "text",
            "parent_chunk_id": chunk.parent_chunk_id or "",
            "chunk_index": chunk.metadata.chunk_index or 0,
        }
        for chunk, _ in valid
    ]

    # Upsert (idempotent — safe to re-run)
    collection.upsert(
        ids=ids,
        embeddings=embeddings,
        documents=documents,
        metadatas=metadatas,
    )

    logger.info("chroma_store_complete", stored=len(valid))
    return {"stored": len(valid), "skipped": len(embedded_chunks) - len(valid)}
