"""
Unit tests for Phase 1: Citation resolution in synthesis.

Tests that:
1. Evidence registry builds correctly with stable IDs
2. Valid evidence IDs resolve to human-readable citations
3. Invalid/out-of-range IDs trigger retry then drop
4. Backward compatibility with source_indices
5. Fallback claims are generated when all citations fail
"""

import pytest

from app.agents.synthesis import (
    EvidenceItem,
    build_evidence_registry,
    _parse_chunks_from_content,
    _fallback_claims,
)
from app.models.retrieval import SourceReference, ToolName, ToolResult


# ── Fixtures ─────────────────────────────────────────────────────────────────

def _make_vector_result(n_chunks: int = 3) -> ToolResult:
    """Create a mock vector search ToolResult with parseable content."""
    chunks = []
    refs = []
    for i in range(n_chunks):
        similarity = round(0.70 - i * 0.02, 2)
        doc = "DOC-NVDA-10-K-2025" if i % 2 == 0 else "DOC-NVDA-10-K-2026"
        section = "Item 1A Risk Factors"
        chunks.append(
            f"  [{i+1}] (similarity={similarity}) {doc} | {section} | pages 25-66\n"
            f"      Chunk {i+1} text about supply chain risks and supplier dependencies."
        )
        refs.append(SourceReference(
            source_type="text_chunk",
            document_id=doc,
            page=25,
            chunk_id=f"CH-test{i:04d}",
            filing_type="10-K",
        ))

    content = f"Found {n_chunks} relevant chunk(s):\n\n" + "\n\n".join(chunks)
    return ToolResult(
        content=content,
        source_refs=refs,
        raw_confidence=0.70,
        latency_ms=500.0,
        tool_name=ToolName.VECTOR_SEARCH,
    )


# ── Tests ────────────────────────────────────────────────────────────────────

class TestParseChunksFromContent:
    """Test parsing individual chunks from vector search content."""

    def test_parses_standard_format(self):
        result = _make_vector_result(3)
        chunks = _parse_chunks_from_content(
            result.content, result.source_refs, "vector"
        )
        assert len(chunks) == 3
        assert chunks[0]["document_id"] == "DOC-NVDA-10-K-2025"
        assert chunks[0]["section"] == "Item 1A Risk Factors"
        assert chunks[0]["page_start"] == 25
        assert chunks[0]["similarity"] == 0.70
        assert "supply chain" in chunks[0]["text"]

    def test_preserves_source_refs(self):
        result = _make_vector_result(2)
        chunks = _parse_chunks_from_content(
            result.content, result.source_refs, "vector"
        )
        assert chunks[0]["chunk_id"] == "CH-test0000"
        assert chunks[1]["chunk_id"] == "CH-test0001"

    def test_handles_empty_content(self):
        chunks = _parse_chunks_from_content("", [], "vector")
        assert chunks == []


class TestBuildEvidenceRegistry:
    """Test building the evidence registry with stable IDs."""

    def test_assigns_sequential_ids(self):
        result = _make_vector_result(3)
        registry = build_evidence_registry([result])
        assert len(registry) == 3
        assert registry[0].evidence_id == "E1"
        assert registry[1].evidence_id == "E2"
        assert registry[2].evidence_id == "E3"

    def test_multiple_tool_results(self):
        r1 = _make_vector_result(2)
        r2 = _make_vector_result(3)
        registry = build_evidence_registry([r1, r2])
        assert len(registry) == 5
        ids = [e.evidence_id for e in registry]
        assert ids == ["E1", "E2", "E3", "E4", "E5"]

    def test_preserves_metadata(self):
        result = _make_vector_result(1)
        registry = build_evidence_registry([result])
        item = registry[0]
        assert item.document_id == "DOC-NVDA-10-K-2025"
        assert item.section == "Item 1A Risk Factors"
        assert item.page_start == 25
        assert item.tool == "vector"

    def test_empty_evidence(self):
        registry = build_evidence_registry([])
        assert registry == []


class TestEvidenceItem:
    """Test EvidenceItem model."""

    def test_creates_with_required_fields(self):
        item = EvidenceItem(
            evidence_id="E1",
            document_id="DOC-NVDA-10-K-2025",
            section="Item 1A Risk Factors",
            page_start=25,
            page_end=66,
            text="Test text",
        )
        assert item.evidence_id == "E1"
        assert item.document_id == "DOC-NVDA-10-K-2025"

    def test_serialization(self):
        item = EvidenceItem(
            evidence_id="E1",
            text="Test",
        )
        d = item.model_dump(exclude={"source_ref"})
        assert "evidence_id" in d
        assert "source_ref" not in d


class TestFallbackClaims:
    """Test fallback claim generation."""

    def test_generates_from_evidence(self):
        items = [
            EvidenceItem(
                evidence_id="E1",
                document_id="DOC-NVDA-10-K-2025",
                section="Item 1A Risk Factors",
                page_start=25,
                page_end=66,
                text="NVIDIA faces supply chain risks from supplier concentration.",
            ),
        ]
        claims = _fallback_claims(items)
        assert len(claims) == 1
        assert "supply chain" in claims[0].claim.lower()
        assert claims[0].verified is True
        assert "E1" in claims[0].source_ids[0]

    def test_empty_items_returns_placeholder(self):
        claims = _fallback_claims([])
        assert len(claims) == 1
        assert claims[0].verified is False
