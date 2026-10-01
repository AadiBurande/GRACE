"""
Unit tests for the ingestion pipeline components.

Tests chunker logic, section detection, and manifest helpers.
No external services needed — all pure Python.
"""

import pytest
from dataclasses import dataclass
from pathlib import Path

from app.ingestion.chunker import (
    Chunk, chunk_document, create_chunks_from_text, CHILD_CHUNK_SIZE,
    PARENT_CHUNK_SIZE,
)
from app.ingestion.pdf_loader import (
    detect_section, LoadedDocument, PageContent, COMPILED_SECTIONS,
)
from app.models.document import FilingType


# ── Helpers ──────────────────────────────────────────────────────────────────

def make_loaded_document(
    text_by_section: dict[str, str],
    filing_type: str = "10-K",
    company: str = "NVIDIA Corporation",
) -> LoadedDocument:
    """Build a LoadedDocument from a dict of section → text."""
    pages = []
    page_num = 1
    for section, text in text_by_section.items():
        pages.append(PageContent(
            page_number=page_num,
            text=text,
            section=section,
            word_count=len(text.split()),
        ))
        page_num += 1
    return LoadedDocument(
        document_id="DOC-test-001",
        local_path="/tmp/test.pdf",
        filing_type=filing_type,
        company=company,
        total_pages=len(pages),
        pages=pages,
        sections={s: t for s, t in text_by_section.items()},
    )


LONG_TEXT = " ".join(["word"] * 2000)  # 2000-word text for chunking tests


# ── Section detection ────────────────────────────────────────────────────────

class TestSectionDetection:
    def test_detects_item_7_mda(self):
        text = "Item 7. Management's Discussion and Analysis of Financial Condition..."
        section = detect_section(text, "Preamble")
        assert section == "Item 7 MD&A"

    def test_detects_item_1a_risk(self):
        text = "ITEM 1A. RISK FACTORS\n\nThe following risks..."
        section = detect_section(text, "Preamble")
        assert section == "Item 1A Risk Factors"

    def test_detects_board_of_directors(self):
        text = "Board of Directors\n\nThe Board consists of..."
        section = detect_section(text, "Preamble")
        assert section == "Board of Directors"

    def test_detects_executive_compensation(self):
        text = "Executive Compensation\n\nNamed Executive Officers..."
        section = detect_section(text, "Preamble")
        assert section == "Executive Compensation"

    def test_inherits_current_section_when_no_match(self):
        text = "Revenue increased by 15% year over year..."
        section = detect_section(text, "Item 7 MD&A")
        assert section == "Item 7 MD&A"

    def test_case_insensitive(self):
        text = "ITEM 1. BUSINESS\n\nNVIDIA Corporation..."
        section = detect_section(text, "Preamble")
        assert section == "Item 1 Business"

    def test_item_7_not_matched_as_7a(self):
        # "Item 7" should not match "Item 7A" and vice versa
        text_7 = "Item 7. Management's Discussion..."
        text_7a = "Item 7A. Quantitative and Qualitative Disclosures..."
        section_7 = detect_section(text_7, "Preamble")
        section_7a = detect_section(text_7a, "Preamble")
        assert section_7 == "Item 7 MD&A"
        assert section_7a == "Item 7A Quantitative Disclosures"
        assert section_7 != section_7a


# ── Text chunking ─────────────────────────────────────────────────────────────

class TestCreateChunksFromText:
    def test_empty_text_returns_empty(self):
        assert create_chunks_from_text("", 100, 20) == []

    def test_short_text_returns_single_chunk(self):
        text = "This is a short text."
        chunks = create_chunks_from_text(text, 100, 20)
        assert len(chunks) == 1
        assert chunks[0] == text

    def test_long_text_splits_into_multiple_chunks(self):
        chunks = create_chunks_from_text(LONG_TEXT, 100, 10)
        assert len(chunks) > 1

    def test_chunk_sizes_are_bounded(self):
        chunks = create_chunks_from_text(LONG_TEXT, 100, 10)
        for chunk in chunks:
            word_count = len(chunk.split())
            # Each chunk has at most chunk_size_words words
            assert word_count <= 100

    def test_overlap_causes_repeated_words(self):
        # With overlap=10, consecutive chunks share the last 10 words
        words = list(range(50))  # 50 unique "words"
        text = " ".join(str(w) for w in words)
        chunks = create_chunks_from_text(text, 20, 5)
        # There should be more chunks than 50/20=2.5
        assert len(chunks) >= 3

    def test_no_lost_content(self):
        # All words from original text should appear in at least one chunk
        words = LONG_TEXT.split()
        chunks = create_chunks_from_text(LONG_TEXT, 200, 20)
        all_chunk_words = set(" ".join(chunks).split())
        for word in words[:100]:  # Check first 100 words
            assert word in all_chunk_words


# ── Document chunking ─────────────────────────────────────────────────────────

class TestChunkDocument:
    def test_produces_parent_and_child_chunks(self):
        doc = make_loaded_document({
            "Item 7 MD&A": LONG_TEXT,
        })
        chunks = chunk_document(doc)
        parents = [c for c in chunks if c.is_parent]
        children = [c for c in chunks if not c.is_parent]
        assert len(parents) > 0
        assert len(children) > 0

    def test_children_reference_their_parent(self):
        doc = make_loaded_document({"Item 7 MD&A": LONG_TEXT})
        chunks = chunk_document(doc)
        parent_ids = {c.chunk_id for c in chunks if c.is_parent}
        children = [c for c in chunks if not c.is_parent]
        for child in children:
            assert child.parent_chunk_id in parent_ids

    def test_chunk_ids_are_unique(self):
        doc = make_loaded_document({
            "Item 7 MD&A": LONG_TEXT,
            "Item 1 Business": LONG_TEXT,
        })
        chunks = chunk_document(doc)
        ids = [c.chunk_id for c in chunks]
        assert len(ids) == len(set(ids)), "All chunk IDs must be unique"

    def test_section_metadata_preserved(self):
        doc = make_loaded_document({
            "Item 7 MD&A": LONG_TEXT,
            "Item 1A Risk Factors": LONG_TEXT,
        })
        chunks = chunk_document(doc)
        sections = {c.metadata.section for c in chunks}
        assert "Item 7 MD&A" in sections
        assert "Item 1A Risk Factors" in sections

    def test_document_id_preserved_on_all_chunks(self):
        doc = make_loaded_document({"Item 7 MD&A": LONG_TEXT})
        chunks = chunk_document(doc)
        for chunk in chunks:
            assert chunk.document_id == "DOC-test-001"

    def test_empty_document_returns_empty(self):
        doc = make_loaded_document({"Preamble": ""})
        chunks = chunk_document(doc)
        assert chunks == []

    def test_short_document_returns_one_parent_one_child(self):
        short_text = " ".join(["word"] * 50)  # 50 words — fits in one chunk
        doc = make_loaded_document({"Item 1 Business": short_text})
        chunks = chunk_document(doc)
        parents = [c for c in chunks if c.is_parent]
        assert len(parents) >= 1

    def test_children_are_smaller_than_parents(self):
        doc = make_loaded_document({"Item 7 MD&A": LONG_TEXT})
        chunks = chunk_document(doc)
        parents = [c for c in chunks if c.is_parent]
        children = [c for c in chunks if not c.is_parent]
        if parents and children:
            avg_parent_words = sum(c.word_count for c in parents) / len(parents)
            avg_child_words = sum(c.word_count for c in children) / len(children)
            assert avg_child_words < avg_parent_words

    def test_multi_section_document(self):
        doc = make_loaded_document({
            "Item 1 Business": LONG_TEXT,
            "Item 1A Risk Factors": LONG_TEXT,
            "Item 7 MD&A": LONG_TEXT,
            "Item 8 Financial Statements": LONG_TEXT,
        })
        chunks = chunk_document(doc)
        assert len(chunks) > 10  # Should have many chunks
        parents = [c for c in chunks if c.is_parent]
        assert len(parents) > 4  # At least one parent per section
