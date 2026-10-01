"""
ChromaDB client — real connection to the vector store.

Provides persistent local storage for chunk embeddings with
full metadata filtering. Supports hierarchical parent-child
retrieval — child chunks for precision, parent expansion for
context.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import chromadb
from chromadb.config import Settings as ChromaSettings

from app.config.settings import settings
from app.utils.logging import get_logger

logger = get_logger(__name__)


class ChromaClient:
    """ChromaDB client with persistent storage and collection management."""

    def __init__(self) -> None:
        self._client: Optional[chromadb.ClientAPI] = None
        self.persist_dir = str(settings.chroma_persist_path)
        self.collection_name = settings.chroma_collection_name

    def connect(self) -> None:
        """Initialize the ChromaDB persistent client."""
        logger.info("chroma_connecting", persist_dir=self.persist_dir)
        try:
            self._client = chromadb.PersistentClient(
                path=self.persist_dir,
                settings=ChromaSettings(
                    anonymized_telemetry=False,
                    allow_reset=True,
                ),
            )
            logger.info("chroma_connected", persist_dir=self.persist_dir)
        except Exception as e:
            logger.error("chroma_connection_error", error=str(e))
            raise

    @property
    def client(self) -> chromadb.ClientAPI:
        if self._client is None:
            raise RuntimeError(
                "ChromaDB client not initialized. Call connect() first "
                "or ensure FastAPI lifespan has started."
            )
        return self._client

    def get_or_create_collection(
        self,
        name: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> chromadb.Collection:
        """Get an existing collection or create a new one.

        Args:
            name: Collection name (defaults to configured name)
            metadata: Optional collection metadata

        Returns:
            ChromaDB Collection instance
        """
        collection_name = name or self.collection_name
        return self.client.get_or_create_collection(
            name=collection_name,
            metadata=metadata or {"hnsw:space": "cosine"},
        )

    def health_check(self) -> Dict[str, Any]:
        """Check ChromaDB connectivity and return status."""
        try:
            if self._client is None:
                return {
                    "status": "disconnected",
                    "persist_dir": self.persist_dir,
                    "error": "Client not initialized",
                }

            # List collections to verify connectivity
            collections = self.client.list_collections()
            collection_info = []
            for col in collections:
                collection_info.append({
                    "name": col.name,
                    "count": col.count(),
                })

            return {
                "status": "healthy",
                "persist_dir": self.persist_dir,
                "collection_count": len(collections),
                "collections": collection_info,
            }

        except Exception as e:
            return {
                "status": "error",
                "persist_dir": self.persist_dir,
                "error": str(e),
            }

    def reset(self) -> None:
        """Reset the entire ChromaDB store. USE WITH CAUTION."""
        logger.warning("chroma_reset", persist_dir=self.persist_dir)
        self.client.reset()


# Module-level singleton
chroma_client = ChromaClient()
