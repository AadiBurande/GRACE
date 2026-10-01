"""
Document models — metadata for documents, chunks, and visual assets.

These are the foundational data contracts that every stage of the
ingestion pipeline produces and every retrieval tool consumes.
Every chunk and asset traces back to a document_id — provenance
starts here.
"""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field

from app.utils.ids import generate_id


class FilingType(str, Enum):
    """SEC filing types supported by the system."""
    TEN_K = "10-K"
    DEF_14A = "DEF-14A"


class ChunkType(str, Enum):
    """Types of content chunks extracted from documents."""
    TEXT = "text"
    TABLE = "table"
    HEADER = "header"
    LIST = "list"


class AssetType(str, Enum):
    """Types of visual assets extracted from documents."""
    CHART = "chart"
    TABLE = "table"
    FIGURE = "figure"
    DIAGRAM = "diagram"


class DocumentMetadata(BaseModel):
    """Full metadata for an ingested SEC filing.

    Every document (10-K or DEF-14A) gets a unique document_id and
    full provenance metadata — never discard this.
    """
    document_id: str = Field(default_factory=lambda: generate_id("DOC"))
    company: str = Field(..., description="Company name (e.g., 'NVIDIA Corporation')")
    ticker: str = Field(default="", description="Stock ticker (e.g., 'NVDA')")
    cik: str = Field(default="", description="SEC CIK number")
    filing_type: FilingType = Field(..., description="10-K or DEF-14A")
    filing_date: Optional[date] = Field(default=None, description="Date filed with SEC")
    fiscal_year: str = Field(default="", description="Fiscal year covered")
    accession_number: str = Field(default="", description="EDGAR accession number")
    source_url: str = Field(default="", description="EDGAR source URL")
    local_path: str = Field(default="", description="Local filesystem path to raw filing")
    total_pages: int = Field(default=0, description="Total pages in the document")


class ChunkMetadata(BaseModel):
    """Metadata for a single text chunk — the unit of vector retrieval.

    Implements hierarchical parent-child chunking: child chunks (~200-400
    tokens) carry their parent_chunk_id for context expansion on retrieval.
    """
    chunk_id: str = Field(default_factory=lambda: generate_id("CH"))
    parent_chunk_id: Optional[str] = Field(
        default=None,
        description="Parent chunk ID for hierarchical retrieval"
    )
    document_id: str = Field(..., description="Source document ID")
    company: str = Field(default="", description="Company name")
    filing_type: FilingType = Field(default=FilingType.TEN_K)
    # Single page (backward compat)
    page_number: int = Field(default=0, description="Source page number")
    # Page range (preferred — chunks can span multiple pages)
    page_start: Optional[int] = Field(default=None, description="First page of this chunk")
    page_end: Optional[int] = Field(default=None, description="Last page of this chunk")
    section: str = Field(default="", description="SEC filing section (e.g., 'Item 7 MD&A')")
    chunk_type: ChunkType = Field(default=ChunkType.TEXT)
    chunk_index: Optional[int] = Field(default=None, description="Index within the section")
    source_file: str = Field(default="", description="Original source file path")
    token_count: int = Field(default=0, description="Approximate token count")
    text: str = Field(default="", description="The chunk text content")


class VisualAssetMetadata(BaseModel):
    """Metadata for a cropped chart, table, or figure.

    Visual assets are detected by the layout parser, cropped, and stored
    as standalone images for the VisionAnalysisTool.
    """
    asset_id: str = Field(default_factory=lambda: generate_id("IMG"))
    document_id: str = Field(..., description="Source document ID")
    company: str = Field(default="", description="Company name")
    filing_type: FilingType = Field(default=FilingType.TEN_K)
    page_number: int = Field(..., description="Source page number")
    asset_type: AssetType = Field(..., description="Type of visual asset")
    caption: str = Field(default="", description="Detected or extracted caption")
    image_path: str = Field(default="", description="Path to cropped image file")
    # Support both width/height and width_px/height_px naming
    width: int = Field(default=0, description="Image width in pixels")
    height: int = Field(default=0, description="Image height in pixels")
    width_px: int = Field(default=0, description="Image width in pixels (alias)")
    height_px: int = Field(default=0, description="Image height in pixels (alias)")
