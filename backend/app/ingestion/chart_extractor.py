"""
Chart extractor — visual asset detection and cropping from PDF pages.

Identifies pages that contain charts, tables, and figures using two strategies:
1. PyMuPDF image detection — finds embedded raster/vector graphics
2. Low-word-count heuristic — pages with < 50 words are likely visual

Extracts visual assets as:
- Cropped PNG images saved to data/images/
- Metadata sidecar (VisualAssetMetadata) for ChromaDB and graph storage

Chart metadata includes page number, bounding box, and caption (extracted
from nearby text).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF
from PIL import Image
import io

from app.models.document import AssetType, FilingType, VisualAssetMetadata
from app.utils.filesystem import images_path
from app.utils.ids import generate_id
from app.utils.logging import get_logger

logger = get_logger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────
MIN_IMAGE_WIDTH = 100   # Ignore tiny images (icons, logos < 100px)
MIN_IMAGE_HEIGHT = 100
IMAGE_DPI = 150         # Render at 150 DPI for balance of quality/size


@dataclass
class ExtractedAsset:
    """A visual asset extracted from a PDF."""
    asset_id: str
    document_id: str
    page_number: int
    asset_type: AssetType
    image_path: str
    caption: str
    width: int
    height: int
    metadata: VisualAssetMetadata


def extract_caption_near_page(page: fitz.Page) -> str:
    """Extract caption text near the bottom of a figure/chart page.

    Looks for text blocks starting with "Figure", "Chart", "Table",
    "Exhibit", "Graph" or ending with years, percentages.
    """
    blocks = page.get_text("blocks")  # (x0, y0, x1, y1, text, block_no, block_type)
    page_height = page.rect.height

    # Look in bottom 30% of page for caption text
    caption_candidates = []
    for block in blocks:
        x0, y0, x1, y1, text, *_ = block
        if y0 > page_height * 0.6:  # bottom 40%
            text = text.strip()
            if text and any(
                text.lower().startswith(kw)
                for kw in ["figure", "chart", "table", "exhibit", "graph", "note"]
            ):
                caption_candidates.append(text)

    return caption_candidates[0] if caption_candidates else ""


def render_page_as_image(page: fitz.Page, dpi: int = IMAGE_DPI) -> Image.Image:
    """Render a PDF page to PIL Image at the given DPI."""
    zoom = dpi / 72
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    img_bytes = pix.tobytes("png")
    return Image.open(io.BytesIO(img_bytes))


def classify_page_asset_type(page: fitz.Page, text: str) -> Optional[AssetType]:
    """Classify what kind of visual asset a page contains.

    Returns None if the page is primarily text with no significant visuals.
    """
    word_count = len(text.split())
    images = page.get_images(full=True)
    drawings = page.get_drawings()

    has_images = len(images) > 0
    has_drawings = len(drawings) > 5  # Multiple vector drawing elements

    if word_count < 30 and (has_images or has_drawings):
        # Almost no text — likely a full-page chart or figure
        caption = extract_caption_near_page(page).lower()
        if "table" in caption:
            return AssetType.TABLE
        if any(k in caption for k in ["figure", "chart", "graph", "exhibit"]):
            return AssetType.CHART
        if has_drawings:
            return AssetType.CHART
        return AssetType.FIGURE

    if word_count < 100 and len(images) > 0:
        return AssetType.FIGURE

    # Check for table-like structure: many short text blocks arranged in grid
    blocks = page.get_text("blocks")
    if len(blocks) > 20 and word_count < 200:
        return AssetType.TABLE

    return None  # Primarily a text page


def extract_visual_assets(
    pdf_path: str | Path,
    document_id: str,
    filing_type: FilingType = FilingType.TEN_K,
    company: str = "",
) -> list[ExtractedAsset]:
    """Extract all visual assets from a PDF filing.

    Args:
        pdf_path: Path to the PDF file
        document_id: Parent document ID
        filing_type: The SEC filing type
        company: Company name for metadata

    Returns:
        List of extracted assets with saved image files
    """
    pdf_path = Path(pdf_path)
    images_dir = images_path() / document_id
    images_dir.mkdir(parents=True, exist_ok=True)

    logger.info(
        "chart_extraction_start",
        document_id=document_id,
        path=str(pdf_path),
    )

    doc = fitz.open(str(pdf_path))
    assets: list[ExtractedAsset] = []

    for page_num in range(len(doc)):
        page = doc[page_num]
        text = page.get_text("text").strip()

        asset_type = classify_page_asset_type(page, text)
        if asset_type is None:
            continue  # Text page, skip

        # Extract caption
        caption = extract_caption_near_page(page)

        # Render page to image
        img = render_page_as_image(page)
        width, height = img.size

        # Save image
        asset_id = generate_id("IMG")
        image_filename = f"{asset_id}_p{page_num + 1}.png"
        image_path = images_dir / image_filename
        img.save(str(image_path), "PNG", optimize=True)

        # Build metadata
        asset_meta = VisualAssetMetadata(
            asset_id=asset_id,
            document_id=document_id,
            page_number=page_num + 1,
            asset_type=asset_type,
            caption=caption,
            image_path=str(image_path),
            width_px=width,
            height_px=height,
            filing_type=filing_type,
            company=company,
        )

        # Write sidecar JSON
        sidecar_path = image_path.with_suffix(".json")
        sidecar_path.write_text(
            json.dumps(asset_meta.model_dump(mode="json"), indent=2)
        )

        assets.append(ExtractedAsset(
            asset_id=asset_id,
            document_id=document_id,
            page_number=page_num + 1,
            asset_type=asset_type,
            image_path=str(image_path),
            caption=caption,
            width=width,
            height=height,
            metadata=asset_meta,
        ))

    doc.close()

    logger.info(
        "chart_extraction_complete",
        document_id=document_id,
        assets_extracted=len(assets),
        by_type={
            t.value: sum(1 for a in assets if a.asset_type == t)
            for t in AssetType
        },
    )

    return assets
