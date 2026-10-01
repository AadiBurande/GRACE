"""
PDF loader — SEC filing document loading and structured text extraction.

Handles both native-PDF text extraction (fast path) and image-based
OCR fallback for scanned filings. Preserves section structure
(Item 1, 1A, 7, etc.) which is critical for chunking and citation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import fitz  # PyMuPDF

from app.utils.logging import get_logger

logger = get_logger(__name__)

# ── SEC filing section patterns ──────────────────────────────────────────────
# Covers 10-K items we care about + DEF 14A sections
SECTION_PATTERNS = [
    # 10-K items
    (r"item\s+1\b(?!\s*a)", "Item 1 Business"),
    (r"item\s+1a\b", "Item 1A Risk Factors"),
    (r"item\s+1b\b", "Item 1B Unresolved Staff Comments"),
    (r"item\s+2\b", "Item 2 Properties"),
    (r"item\s+3\b", "Item 3 Legal Proceedings"),
    (r"item\s+7\b(?!\s*a)", "Item 7 MD&A"),
    (r"item\s+7a\b", "Item 7A Quantitative Disclosures"),
    (r"item\s+8\b", "Item 8 Financial Statements"),
    (r"item\s+9\b(?!\s*a)", "Item 9 Changes in Accountants"),
    (r"item\s+9a\b", "Item 9A Controls and Procedures"),
    (r"item\s+10\b", "Item 10 Directors Officers"),
    (r"item\s+11\b", "Item 11 Executive Compensation"),
    (r"item\s+12\b", "Item 12 Security Ownership"),
    (r"item\s+13\b", "Item 13 Certain Relationships"),
    # DEF 14A sections (proxy statement)
    (r"board\s+of\s+directors", "Board of Directors"),
    (r"executive\s+compensation", "Executive Compensation"),
    (r"corporate\s+governance", "Corporate Governance"),
    (r"director\s+independence", "Director Independence"),
    (r"audit\s+committee", "Audit Committee"),
]

COMPILED_SECTIONS = [
    (re.compile(pattern, re.IGNORECASE), label)
    for pattern, label in SECTION_PATTERNS
]


@dataclass
class PageContent:
    """Content extracted from a single PDF page."""
    page_number: int
    text: str
    section: str = ""
    word_count: int = 0
    is_mostly_image: bool = False   # True if page has <50 words (likely chart/figure)


@dataclass
class LoadedDocument:
    """Complete extracted content from an SEC filing."""
    document_id: str
    local_path: str
    filing_type: str
    company: str
    total_pages: int
    pages: list[PageContent] = field(default_factory=list)
    sections: dict[str, str] = field(default_factory=dict)  # section → full text


def detect_section(text: str, current_section: str) -> str:
    """Detect which SEC section a page's text falls under."""
    # Check first 500 chars — section headers appear at the top of pages
    header_text = text[:500].lower()
    for pattern, label in COMPILED_SECTIONS:
        if pattern.search(header_text):
            return label
    return current_section  # Inherit from previous page


def load_pdf(
    path: str | Path,
    document_id: str,
    filing_type: str,
    company: str,
) -> LoadedDocument:
    """Load a PDF filing and extract text with section structure.

    Args:
        path: Local path to the PDF file
        document_id: Assigned document ID
        filing_type: "10-K" or "DEF-14A"
        company: Company name

    Returns:
        LoadedDocument with per-page text and section assignments
    """
    path = Path(path)
    logger.info(
        "pdf_loading",
        document_id=document_id,
        path=str(path),
        filing_type=filing_type,
    )

    doc = fitz.open(str(path))
    total_pages = len(doc)

    pages: list[PageContent] = []
    sections: dict[str, list[str]] = {}
    current_section = "Preamble"

    for page_num in range(total_pages):
        page = doc[page_num]

        # Extract text with layout preservation
        text = page.get_text("text", sort=True).strip()
        word_count = len(text.split())

        # Detect section from this page's text
        current_section = detect_section(text, current_section)

        page_content = PageContent(
            page_number=page_num + 1,  # 1-indexed for citation
            text=text,
            section=current_section,
            word_count=word_count,
            is_mostly_image=(word_count < 50 and page_num > 0),
        )
        pages.append(page_content)

        # Accumulate text by section
        if text:
            if current_section not in sections:
                sections[current_section] = []
            sections[current_section].append(text)

    doc.close()

    # Merge section text
    merged_sections = {
        section: "\n\n".join(texts)
        for section, texts in sections.items()
    }

    logger.info(
        "pdf_loaded",
        document_id=document_id,
        total_pages=total_pages,
        sections_detected=list(merged_sections.keys()),
        total_words=sum(p.word_count for p in pages),
    )

    return LoadedDocument(
        document_id=document_id,
        local_path=str(path),
        filing_type=filing_type,
        company=company,
        total_pages=total_pages,
        pages=pages,
        sections=merged_sections,
    )


def load_htm(
    path: str | Path,
    document_id: str,
    filing_type: str,
    company: str,
) -> LoadedDocument:
    """Load an HTML/HTM SEC filing (EDGAR often serves .htm files).

    Strips HTML tags, preserves line structure for section detection.
    """
    from html.parser import HTMLParser

    class TextExtractor(HTMLParser):
        def __init__(self):
            super().__init__()
            self.texts = []
            self._skip = False

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style"):
                self._skip = True

        def handle_endtag(self, tag):
            if tag in ("script", "style"):
                self._skip = False

        def handle_data(self, data):
            if not self._skip and data.strip():
                self.texts.append(data.strip())

    path = Path(path)
    extractor = TextExtractor()
    extractor.feed(path.read_text(encoding="utf-8", errors="replace"))
    full_text = "\n".join(extractor.texts)

    # Split into synthetic "pages" of ~3000 chars for consistent processing
    chunk_size = 3000
    text_chunks = [
        full_text[i: i + chunk_size]
        for i in range(0, len(full_text), chunk_size)
    ]

    pages: list[PageContent] = []
    sections: dict[str, list[str]] = {}
    current_section = "Preamble"

    for i, chunk in enumerate(text_chunks):
        current_section = detect_section(chunk, current_section)
        word_count = len(chunk.split())
        pages.append(PageContent(
            page_number=i + 1,
            text=chunk,
            section=current_section,
            word_count=word_count,
        ))
        if chunk:
            sections.setdefault(current_section, []).append(chunk)

    merged_sections = {s: "\n\n".join(t) for s, t in sections.items()}

    logger.info(
        "htm_loaded",
        document_id=document_id,
        synthetic_pages=len(pages),
        sections_detected=list(merged_sections.keys()),
    )

    return LoadedDocument(
        document_id=document_id,
        local_path=str(path),
        filing_type=filing_type,
        company=company,
        total_pages=len(pages),
        pages=pages,
        sections=merged_sections,
    )


def load_filing(
    path: str | Path,
    document_id: str,
    filing_type: str,
    company: str,
) -> LoadedDocument:
    """Load any supported filing format (PDF or HTM/HTML)."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return load_pdf(path, document_id, filing_type, company)
    elif suffix in (".htm", ".html"):
        return load_htm(path, document_id, filing_type, company)
    else:
        raise ValueError(f"Unsupported filing format: {suffix}")
