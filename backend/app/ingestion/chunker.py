"""
Chunker — hierarchical parent-child text chunking.

Implements the parent-child retrieval pattern:
- Parent chunks (large, ~1000 tokens) provide full context for synthesis
- Child chunks (small, ~200 tokens) are indexed in ChromaDB for precision

Every child knows its parent_chunk_id. Retrieval fetches children for
scoring, then expands to parents for the LLM context window.

Section metadata is preserved on every chunk for citation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from app.ingestion.pdf_loader import LoadedDocument, PageContent
from app.models.document import ChunkMetadata, ChunkType, FilingType
from app.utils.ids import deterministic_id
from app.utils.logging import get_logger

logger = get_logger(__name__)

# ── Chunk size configuration ────────────────────────────────────────────────
PARENT_CHUNK_SIZE = 1000     # ~1000 tokens (~750 words)
PARENT_CHUNK_OVERLAP = 150   # Overlap between parent chunks
CHILD_CHUNK_SIZE = 200       # ~200 tokens (~150 words) — for precision retrieval
CHILD_CHUNK_OVERLAP = 50     # Overlap between child chunks


@dataclass
class Chunk:
    """A text chunk with full metadata and optional parent reference."""
    chunk_id: str
    document_id: str
    text: str
    metadata: ChunkMetadata
    parent_chunk_id: Optional[str] = None
    children: list["Chunk"] = None  # type: ignore

    def __post_init__(self):
        if self.children is None:
            self.children = []

    @property
    def is_parent(self) -> bool:
        return self.parent_chunk_id is None

    @property
    def word_count(self) -> int:
        return len(self.text.split())


def split_into_words(text: str) -> list[str]:
    """Split text into words, preserving punctuation."""
    return text.split()


def create_chunks_from_text(
    text: str,
    chunk_size_words: int,
    overlap_words: int,
) -> list[str]:
    """Split text into overlapping word-bounded chunks.

    Args:
        text: Text to chunk
        chunk_size_words: Target chunk size in words
        overlap_words: Word overlap between consecutive chunks

    Returns:
        List of text chunks
    """
    words = split_into_words(text)
    if not words:
        return []

    chunks = []
    start = 0
    while start < len(words):
        end = min(start + chunk_size_words, len(words))
        chunk_words = words[start:end]
        chunks.append(" ".join(chunk_words))
        if end >= len(words):
            break
        start = end - overlap_words

    return chunks


def chunk_document(
    document: LoadedDocument,
    filing_type: FilingType = FilingType.TEN_K,
) -> list[Chunk]:
    """Chunk a loaded document into hierarchical parent-child chunks.

    Args:
        document: Loaded document from pdf_loader
        filing_type: The SEC filing type for metadata

    Returns:
        List of all chunks (parents and children interleaved, parents first)
    """
    all_chunks: list[Chunk] = []

    # Group pages by section
    sections_pages: dict[str, list[PageContent]] = {}
    for page in document.pages:
        section = page.section or "Unknown"
        sections_pages.setdefault(section, []).append(page)

    for section, pages in sections_pages.items():
        # Join all page text for this section
        section_text = "\n\n".join(
            p.text for p in pages if p.text and not p.is_mostly_image
        )
        if not section_text.strip():
            continue

        # Get page range for citation
        page_numbers = sorted(p.page_number for p in pages if p.text)
        start_page = page_numbers[0] if page_numbers else 1
        end_page = page_numbers[-1] if page_numbers else 1

        # ── Create parent chunks ─────────────────────────────────────────
        parent_texts = create_chunks_from_text(
            section_text, PARENT_CHUNK_SIZE, PARENT_CHUNK_OVERLAP
        )

        for parent_idx, parent_text in enumerate(parent_texts):
            parent_id = deterministic_id(
                "CH", document.document_id, section, "parent", str(parent_idx)
            )

            parent_meta = ChunkMetadata(
                chunk_id=parent_id,
                document_id=document.document_id,
                section=section,
                filing_type=filing_type,
                chunk_type=ChunkType.TEXT,
                page_start=start_page,
                page_end=end_page,
                chunk_index=parent_idx,
                parent_chunk_id=None,
            )

            parent_chunk = Chunk(
                chunk_id=parent_id,
                document_id=document.document_id,
                text=parent_text,
                metadata=parent_meta,
                parent_chunk_id=None,
            )

            # ── Create child chunks from this parent ─────────────────────
            child_texts = create_chunks_from_text(
                parent_text, CHILD_CHUNK_SIZE, CHILD_CHUNK_OVERLAP
            )

            for child_idx, child_text in enumerate(child_texts):
                child_id = deterministic_id(
                    "CH", document.document_id, section, "child", str(parent_idx), str(child_idx)
                )

                child_meta = ChunkMetadata(
                    chunk_id=child_id,
                    document_id=document.document_id,
                    section=section,
                    filing_type=filing_type,
                    chunk_type=ChunkType.TEXT,
                    page_start=start_page,
                    page_end=end_page,
                    chunk_index=child_idx,
                    parent_chunk_id=parent_id,
                )

                child_chunk = Chunk(
                    chunk_id=child_id,
                    document_id=document.document_id,
                    text=child_text,
                    metadata=child_meta,
                    parent_chunk_id=parent_id,
                )
                parent_chunk.children.append(child_chunk)

            all_chunks.append(parent_chunk)
            all_chunks.extend(parent_chunk.children)

    logger.info(
        "document_chunked",
        document_id=document.document_id,
        total_chunks=len(all_chunks),
        parent_chunks=sum(1 for c in all_chunks if c.is_parent),
        child_chunks=sum(1 for c in all_chunks if not c.is_parent),
    )

    return all_chunks
