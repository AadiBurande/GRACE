"""
Unit tests for Pydantic data contracts.

These run with no external services — pure model validation.
They verify all the data contracts from Section 2 of the
Master Build Prompt are correctly defined and behave as expected.
"""

import pytest
from datetime import date

from app.models.document import (
    ChunkMetadata, ChunkType, DocumentMetadata, FilingType, VisualAssetMetadata, AssetType
)
from app.models.graph import (
    Entity, EntityType, ExtractionOutput, GraphSchema,
    Relationship, RelationshipType
)
from app.models.retrieval import (
    AgentState, SourceReference, SubQuestion, ToolName, ToolResult
)
from app.models.provenance import Claim, EscalationEvent, ProvenanceRecord, SourceType
from app.models.evaluation import AblationMode, Difficulty, EvalQuestion, QuestionCategory


# ===========================================================================
# DocumentMetadata
# ===========================================================================

class TestDocumentMetadata:
    def test_creates_with_required_fields(self):
        doc = DocumentMetadata(company="NVIDIA Corporation", filing_type=FilingType.TEN_K)
        assert doc.company == "NVIDIA Corporation"
        assert doc.filing_type == FilingType.TEN_K
        assert doc.document_id.startswith("DOC-")

    def test_def14a_filing_type(self):
        doc = DocumentMetadata(company="NVIDIA Corporation", filing_type=FilingType.DEF_14A)
        assert doc.filing_type == FilingType.DEF_14A

    def test_document_id_auto_generated(self):
        doc1 = DocumentMetadata(company="A", filing_type=FilingType.TEN_K)
        doc2 = DocumentMetadata(company="A", filing_type=FilingType.TEN_K)
        assert doc1.document_id != doc2.document_id  # each gets a unique ID


# ===========================================================================
# ChunkMetadata
# ===========================================================================

class TestChunkMetadata:
    def test_creates_with_document_id(self):
        chunk = ChunkMetadata(document_id="DOC-abc123")
        assert chunk.document_id == "DOC-abc123"
        assert chunk.chunk_id.startswith("CH-")
        assert chunk.parent_chunk_id is None

    def test_parent_child_relationship(self):
        parent = ChunkMetadata(document_id="DOC-abc", section="Item 7 MD&A")
        child = ChunkMetadata(
            document_id="DOC-abc",
            parent_chunk_id=parent.chunk_id,
            section="Item 7 MD&A",
            chunk_type=ChunkType.TEXT,
        )
        assert child.parent_chunk_id == parent.chunk_id

    def test_section_preserved(self):
        chunk = ChunkMetadata(document_id="DOC-1", section="Item 1A Risk Factors")
        assert chunk.section == "Item 1A Risk Factors"

    def test_filing_type_field(self):
        chunk = ChunkMetadata(document_id="DOC-1", filing_type=FilingType.DEF_14A)
        assert chunk.filing_type == FilingType.DEF_14A


# ===========================================================================
# VisualAssetMetadata
# ===========================================================================

class TestVisualAssetMetadata:
    def test_creates_chart_asset(self):
        asset = VisualAssetMetadata(
            document_id="DOC-abc",
            page_number=17,
            asset_type=AssetType.CHART,
            caption="Revenue growth Q3 2024",
        )
        assert asset.asset_id.startswith("IMG-")
        assert asset.asset_type == AssetType.CHART
        assert asset.page_number == 17


# ===========================================================================
# Graph models
# ===========================================================================

class TestEntity:
    def test_creates_company_entity(self):
        entity = Entity(type=EntityType.COMPANY, name="NVIDIA Corporation")
        assert entity.type == EntityType.COMPANY
        assert entity.name == "NVIDIA Corporation"
        assert entity.id.startswith("ENT-")

    def test_name_is_stripped(self):
        entity = Entity(type=EntityType.PERSON, name="  Jensen Huang  ")
        assert entity.name == "Jensen Huang"

    def test_empty_name_raises(self):
        with pytest.raises(Exception):
            Entity(type=EntityType.COMPANY, name="")


class TestRelationship:
    def test_creates_with_required_fields(self):
        rel = Relationship(
            source="ENT-abc",
            relationship=RelationshipType.HAS_CEO,
            target="ENT-xyz",
            confidence=0.95,
        )
        assert rel.relationship == RelationshipType.HAS_CEO
        assert rel.confidence == 0.95
        assert rel.valid_to is None  # Currently valid

    def test_temporal_fields(self):
        rel = Relationship(
            source="ENT-abc",
            relationship=RelationshipType.BOARD_MEMBER,
            target="ENT-xyz",
            confidence=0.90,
            valid_from=date(2020, 1, 1),
            valid_to=date(2023, 12, 31),
        )
        assert rel.valid_from == date(2020, 1, 1)
        assert rel.valid_to == date(2023, 12, 31)

    def test_confidence_bounds(self):
        with pytest.raises(Exception):
            Relationship(
                source="a", relationship=RelationshipType.HAS_CEO,
                target="b", confidence=1.5  # > 1.0, invalid
            )


class TestExtractionOutput:
    def test_validates_entities_and_relationships(self):
        entity = Entity(type=EntityType.COMPANY, name="NVIDIA")
        rel = Relationship(
            source=entity.id,
            relationship=RelationshipType.REPORTED_REVENUE,
            target="ENT-metric",
            confidence=0.88,
        )
        output = ExtractionOutput(
            entities=[entity],
            relationships=[rel],
            document_id="DOC-1",
            page_number=42,
        )
        assert len(output.entities) == 1
        assert len(output.relationships) == 1


# ===========================================================================
# Retrieval models
# ===========================================================================

class TestToolResult:
    def test_creates_vector_result(self):
        result = ToolResult(
            content="NVIDIA reported $26B revenue in Q3 2024.",
            tool_name=ToolName.VECTOR_SEARCH,
            raw_confidence=0.85,
            latency_ms=120.5,
        )
        assert result.tool_name == ToolName.VECTOR_SEARCH
        assert result.raw_confidence == 0.85
        assert result.source_refs == []

    def test_confidence_bounds(self):
        with pytest.raises(Exception):
            ToolResult(content="x", tool_name=ToolName.GRAPH_QUERY, raw_confidence=1.5)


class TestSubQuestion:
    def test_creates_with_defaults(self):
        sq = SubQuestion(question="Who is the CEO of NVIDIA?")
        assert sq.id.startswith("SQ-")
        assert sq.status == "pending"
        assert sq.preferred_tool == ToolName.VECTOR_SEARCH
        assert sq.dependencies == []

    def test_with_dependency(self):
        sq1 = SubQuestion(question="List NVIDIA board members.")
        sq2 = SubQuestion(
            question="List AMD board members.",
            dependencies=[sq1.id],
            preferred_tool=ToolName.GRAPH_QUERY,
        )
        assert sq1.id in sq2.dependencies


class TestAgentState:
    def test_initial_state(self):
        state = AgentState(user_question="Who is the CEO of NVIDIA?")
        assert state.query_id.startswith("Q-")
        assert state.status == "pending"
        assert state.sub_questions == []
        assert state.escalation_events == []

    def test_full_state_serialization(self):
        state = AgentState(user_question="What revenue did NVIDIA report?")
        # Must be JSON-serializable (for SSE streaming)
        data = state.model_dump()
        assert "query_id" in data
        assert "user_question" in data


# ===========================================================================
# Provenance models
# ===========================================================================

class TestProvenanceRecord:
    def test_text_chunk_provenance(self):
        record = ProvenanceRecord(
            source_type=SourceType.TEXT_CHUNK,
            document_id="DOC-12",
            page=47,
            chunk_id="CH-938",
        )
        assert record.source_id.startswith("SRC-")
        assert record.source_type == SourceType.TEXT_CHUNK
        assert record.chunk_id == "CH-938"

    def test_graph_relationship_provenance(self):
        record = ProvenanceRecord(
            source_type=SourceType.GRAPH_RELATIONSHIP,
            node_ids=["ENT-P1", "ENT-C2"],
            relationship="HAS_CEO",
            document_id="DOC-12",
            page=8,
        )
        assert record.node_ids == ["ENT-P1", "ENT-C2"]
        assert record.relationship == "HAS_CEO"

    def test_chart_provenance(self):
        record = ProvenanceRecord(
            source_type=SourceType.CHART,
            asset_id="IMG-91",
            document_id="DOC-12",
            page=63,
        )
        assert record.asset_id == "IMG-91"


class TestEscalationEvent:
    def test_creates_escalation_log(self):
        event = EscalationEvent(
            sub_question_id="SQ-abc",
            from_tool="vector",
            to_tool="graph",
            old_confidence=0.42,
            new_confidence=0.87,
            reason="Insufficient relationship evidence",
        )
        assert event.event == "tool_escalation"
        assert event.old_confidence == 0.42
        assert event.new_confidence == 0.87


class TestClaim:
    def test_creates_claim_with_sources(self):
        claim = Claim(
            claim="Company A and Company B share two board members.",
            source_ids=["SRC-101", "SRC-102"],
        )
        assert len(claim.source_ids) == 2
        assert claim.verified is False

    def test_requires_at_least_one_source(self):
        with pytest.raises(Exception):
            Claim(claim="Some claim.", source_ids=[])


# ===========================================================================
# Evaluation models
# ===========================================================================

class TestEvalQuestion:
    def test_creates_eval_question(self):
        q = EvalQuestion(
            id="Q-001",
            question="Is there board overlap between NVIDIA and AMD?",
            expected_answer="Yes, both companies share...",
            required_tools=["graph", "graph"],
            ideal_path=["graph", "graph"],
            difficulty=Difficulty.HARD,
            category=QuestionCategory.MULTI_HOP_GRAPH,
            source_documents=["DOC-1", "DOC-2"],
        )
        assert q.num_hops == 2
        assert q.category == QuestionCategory.MULTI_HOP_GRAPH

    def test_ablation_modes_defined(self):
        modes = [m.value for m in AblationMode]
        assert "A" in modes  # Vector-only baseline
        assert "D" in modes  # Full system
        assert len(modes) == 6


# ===========================================================================
# ID generation
# ===========================================================================

class TestIDGeneration:
    def test_prefixed_ids(self):
        from app.utils.ids import (
            generate_id, generate_document_id, generate_chunk_id,
            generate_entity_id, generate_source_id, generate_query_id
        )
        assert generate_id("DOC").startswith("DOC-")
        assert generate_document_id("NVDA", "10-K", "2024").startswith("DOC-")
        assert generate_chunk_id("DOC-1", "Item 7", 0).startswith("CH-")
        assert generate_entity_id("Company", "NVIDIA").startswith("ENT-")
        assert generate_source_id().startswith("SRC-")
        assert generate_query_id().startswith("Q-")

    def test_deterministic_ids_are_stable(self):
        from app.utils.ids import deterministic_id
        id1 = deterministic_id("DOC", "NVDA", "10-K", "2024")
        id2 = deterministic_id("DOC", "NVDA", "10-K", "2024")
        assert id1 == id2

    def test_different_inputs_produce_different_ids(self):
        from app.utils.ids import deterministic_id
        id1 = deterministic_id("DOC", "NVDA", "10-K", "2024")
        id2 = deterministic_id("DOC", "AMD", "10-K", "2024")
        assert id1 != id2
