"""
Unit tests for entity extraction conversion and graph building logic.

Tests the pure-Python parts: type normalization, entity-to-graph conversion,
deterministic ID generation, and relationship mapping. No LLM calls needed.
"""

import pytest

from app.ingestion.entity_extractor import (
    ExtractionResult,
    ExtractedEntity,
    ExtractedRelationship,
    convert_to_graph_models,
    normalize_entity_type,
    normalize_relationship_type,
)
from app.models.graph import EntityType, RelationshipType


# ── Type normalization ───────────────────────────────────────────────────────

class TestNormalizeEntityType:
    def test_company(self):
        assert normalize_entity_type("Company") == EntityType.COMPANY
        assert normalize_entity_type("company") == EntityType.COMPANY
        assert normalize_entity_type("COMPANY") == EntityType.COMPANY

    def test_person(self):
        assert normalize_entity_type("Person") == EntityType.PERSON

    def test_metric(self):
        assert normalize_entity_type("Metric") == EntityType.METRIC

    def test_date(self):
        assert normalize_entity_type("Date") == EntityType.DATE

    def test_unknown_defaults_to_company(self):
        assert normalize_entity_type("Widget") == EntityType.COMPANY


class TestNormalizeRelationshipType:
    def test_has_ceo(self):
        assert normalize_relationship_type("HAS_CEO") == RelationshipType.HAS_CEO

    def test_board_member(self):
        assert normalize_relationship_type("BOARD_MEMBER") == RelationshipType.BOARD_MEMBER

    def test_competitor(self):
        assert normalize_relationship_type("COMPETITOR_OF") == RelationshipType.COMPETITOR_OF

    def test_revenue(self):
        assert normalize_relationship_type("REPORTED_REVENUE") == RelationshipType.REPORTED_REVENUE

    def test_case_insensitive(self):
        assert normalize_relationship_type("has_ceo") == RelationshipType.HAS_CEO

    def test_unknown_returns_none(self):
        assert normalize_relationship_type("INVENTED_BY") is None

    # ── New relationship type tests ──────────────────────────────────
    def test_acquired(self):
        assert normalize_relationship_type("ACQUIRED") == RelationshipType.ACQUIRED
        assert normalize_relationship_type("acquired_by") == RelationshipType.ACQUIRED

    def test_has_executive_aliases(self):
        """HAS_CFO, HAS_CTO etc. should map to HAS_EXECUTIVE."""
        assert normalize_relationship_type("HAS_CFO") == RelationshipType.HAS_EXECUTIVE
        assert normalize_relationship_type("HAS_CTO") == RelationshipType.HAS_EXECUTIVE
        assert normalize_relationship_type("HAS_COO") == RelationshipType.HAS_EXECUTIVE

    def test_audited_by_aliases(self):
        """AUDITED_FINANCIAL_STATEMENTS etc. should map to AUDITED_BY."""
        assert normalize_relationship_type("AUDITED_BY") == RelationshipType.AUDITED_BY
        assert normalize_relationship_type("AUDITED_FINANCIAL_STATEMENTS") == RelationshipType.AUDITED_BY
        assert normalize_relationship_type("AUDITED_INTERNAL_CONTROL") == RelationshipType.AUDITED_BY

    def test_has_risk(self):
        assert normalize_relationship_type("HAS_RISK") == RelationshipType.HAS_RISK
        assert normalize_relationship_type("AFFECTS") == RelationshipType.HAS_RISK

    def test_partner_of(self):
        assert normalize_relationship_type("PARTNER_OF") == RelationshipType.PARTNER_OF
        assert normalize_relationship_type("JOINT_VENTURE_WITH") == RelationshipType.PARTNER_OF

    def test_customer_aliases(self):
        """SOLD, DELIVERS, OFFERS should map to CUSTOMER_OF."""
        assert normalize_relationship_type("SOLD") == RelationshipType.CUSTOMER_OF
        assert normalize_relationship_type("DELIVERS") == RelationshipType.CUSTOMER_OF
        assert normalize_relationship_type("OFFERS") == RelationshipType.CUSTOMER_OF


# ── Conversion to graph models ───────────────────────────────────────────────

class TestConvertToGraphModels:
    def test_basic_conversion(self):
        result = ExtractionResult(
            entities=[
                ExtractedEntity(name="NVIDIA Corporation", type="Company"),
                ExtractedEntity(name="Jensen Huang", type="Person", properties={"title": "CEO"}),
            ],
            relationships=[
                ExtractedRelationship(
                    source_name="NVIDIA Corporation",
                    relationship="HAS_CEO",
                    target_name="Jensen Huang",
                    confidence=0.95,
                ),
            ],
        )

        output = convert_to_graph_models(result, "DOC-1", "Item 10", "10-K")

        assert len(output.entities) == 2
        assert len(output.relationships) == 1
        assert output.document_id == "DOC-1"

    def test_deterministic_entity_ids(self):
        """Same entity name always produces same ID."""
        result1 = ExtractionResult(
            entities=[ExtractedEntity(name="NVIDIA Corporation", type="Company")],
        )
        result2 = ExtractionResult(
            entities=[ExtractedEntity(name="NVIDIA Corporation", type="Company")],
        )

        out1 = convert_to_graph_models(result1, "DOC-1", "s1", "10-K")
        out2 = convert_to_graph_models(result2, "DOC-2", "s2", "DEF-14A")

        assert out1.entities[0].id == out2.entities[0].id

    def test_relationship_references_valid_entities(self):
        result = ExtractionResult(
            entities=[
                ExtractedEntity(name="AMD", type="Company"),
                ExtractedEntity(name="Lisa Su", type="Person"),
            ],
            relationships=[
                ExtractedRelationship(
                    source_name="AMD",
                    relationship="HAS_CEO",
                    target_name="Lisa Su",
                    confidence=0.9,
                ),
            ],
        )

        output = convert_to_graph_models(result, "DOC-1", "s1", "10-K")

        # Relationship source/target should be entity IDs, not names
        rel = output.relationships[0]
        entity_ids = {e.id for e in output.entities}
        assert rel.source in entity_ids
        assert rel.target in entity_ids

    def test_unknown_relationship_type_skipped(self):
        result = ExtractionResult(
            entities=[
                ExtractedEntity(name="A Corp", type="Company"),
                ExtractedEntity(name="B Corp", type="Company"),
            ],
            relationships=[
                ExtractedRelationship(
                    source_name="A Corp",
                    relationship="INVENTED_BY",  # Not in our schema
                    target_name="B Corp",
                    confidence=0.5,
                ),
            ],
        )

        output = convert_to_graph_models(result, "DOC-1", "s1", "10-K")
        assert len(output.relationships) == 0  # Skipped unknown type

    def test_missing_entity_auto_created(self):
        """Entities referenced in relationships but not in entities list are auto-created."""
        result = ExtractionResult(
            entities=[],  # No explicit entities
            relationships=[
                ExtractedRelationship(
                    source_name="Intel",
                    relationship="COMPETITOR_OF",
                    target_name="AMD",
                    confidence=0.8,
                ),
            ],
        )

        output = convert_to_graph_models(result, "DOC-1", "s1", "10-K")
        assert len(output.entities) == 2  # Auto-created
        assert len(output.relationships) == 1

    def test_empty_extraction(self):
        result = ExtractionResult(entities=[], relationships=[])
        output = convert_to_graph_models(result, "DOC-1", "s1", "10-K")
        assert len(output.entities) == 0
        assert len(output.relationships) == 0

    def test_entity_name_stripped(self):
        result = ExtractionResult(
            entities=[ExtractedEntity(name="  NVIDIA Corporation  ", type="Company")],
        )
        output = convert_to_graph_models(result, "DOC-1", "s1", "10-K")
        assert output.entities[0].name == "NVIDIA Corporation"

    def test_provenance_preserved(self):
        result = ExtractionResult(
            entities=[
                ExtractedEntity(name="NVIDIA", type="Company"),
                ExtractedEntity(name="Revenue $26B", type="Metric"),
            ],
            relationships=[
                ExtractedRelationship(
                    source_name="NVIDIA",
                    relationship="REPORTED_REVENUE",
                    target_name="Revenue $26B",
                    confidence=0.92,
                ),
            ],
        )

        output = convert_to_graph_models(result, "DOC-NVDA-10K", "Item 7", "10-K")
        rel = output.relationships[0]
        assert rel.source_document == "DOC-NVDA-10K"
        assert rel.filing_type == "10-K"
        assert rel.confidence == 0.92


# ── Cross-document deduplication ─────────────────────────────────────────────

class TestCrossDocumentDedup:
    def test_same_person_different_documents_same_id(self):
        """Jensen Huang from NVIDIA 10-K and DEF-14A should get the same entity ID."""
        result_10k = ExtractionResult(
            entities=[ExtractedEntity(name="Jensen Huang", type="Person")],
        )
        result_def14a = ExtractionResult(
            entities=[ExtractedEntity(name="Jensen Huang", type="Person")],
        )

        out_10k = convert_to_graph_models(result_10k, "DOC-NVDA-10K-2024", "Item 10", "10-K")
        out_def14a = convert_to_graph_models(result_def14a, "DOC-NVDA-DEF14A-2024", "Board", "DEF-14A")

        assert out_10k.entities[0].id == out_def14a.entities[0].id

    def test_different_people_different_ids(self):
        result = ExtractionResult(
            entities=[
                ExtractedEntity(name="Jensen Huang", type="Person"),
                ExtractedEntity(name="Lisa Su", type="Person"),
            ],
        )

        output = convert_to_graph_models(result, "DOC-1", "s1", "10-K")
        assert output.entities[0].id != output.entities[1].id


# ── Chunk filtering ─────────────────────────────────────────────────────────

from app.ingestion.entity_extractor import is_informative_chunk


class TestInformativeChunkFilter:
    def test_skips_xbrl_tag_soup(self):
        raw_xbrl = (
            "nvda-20260125 0001045810 2026 FY false 362 460 P1Y P2Y P1Y P3Y "
            "http://fasb.org/us-gaap/2025#AccruedLiabilitiesCurrent iso4217:USD "
            "xbrli:shares iso4217:USD xbrli:shares xbrli:pure nvda:period nvda:segment "
            "us-gaap:CommonStockMember us-gaap:AdditionalPaidInCapitalMember"
        )
        assert is_informative_chunk(raw_xbrl) is False

    def test_accepts_narrative_text(self):
        narrative = (
            "Our Company NVIDIA pioneered accelerated computing to help solve the most "
            "challenging computational problems. NVIDIA is now a data center scale AI "
            "infrastructure company reshaping all industries. Jensen Huang serves as President "
            "and Chief Executive Officer, leading over 42,000 employees globally."
        )
        assert is_informative_chunk(narrative) is True

    def test_skips_short_or_empty_text(self):
        assert is_informative_chunk("") is False
        assert is_informative_chunk("Short text here.") is False
