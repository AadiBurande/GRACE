"""
Graph models — entities, relationships, and extraction outputs.

These models define the typed schema for the Neo4j knowledge graph.
Every LLM extraction output is Pydantic-validated BEFORE insertion
into Neo4j — malformed output never reaches the database.

Relationships carry temporal validity (valid_from/valid_to) for
the incremental versioning system (research contribution #3).
"""

from __future__ import annotations

from datetime import date
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator

from app.utils.ids import generate_id


class EntityType(str, Enum):
    """Node types in the knowledge graph."""
    COMPANY = "Company"
    PERSON = "Person"
    METRIC = "Metric"
    DATE = "Date"
    DOCUMENT = "Document"
    FILING = "Filing"
    SECTION = "Section"


class RelationshipType(str, Enum):
    """Edge types in the knowledge graph.

    Bounded but comprehensive — each type is meaningful for query
    decomposition and captures relationships the LLM commonly extracts
    from SEC filings (10-K, DEF-14A).
    """
    HAS_CEO = "HAS_CEO"
    HAS_EXECUTIVE = "HAS_EXECUTIVE"
    BOARD_MEMBER = "BOARD_MEMBER"
    COMPETITOR_OF = "COMPETITOR_OF"
    REPORTED_REVENUE = "REPORTED_REVENUE"
    REPORTED_METRIC = "REPORTED_METRIC"
    MENTIONED_IN = "MENTIONED_IN"
    FILED_ON = "FILED_ON"
    SUPPLIES = "SUPPLIES"
    CUSTOMER_OF = "CUSTOMER_OF"
    ACQUIRED = "ACQUIRED"
    PARTNER_OF = "PARTNER_OF"
    AUDITED_BY = "AUDITED_BY"
    HAS_RISK = "HAS_RISK"


class Entity(BaseModel):
    """A node in the knowledge graph."""
    id: str = Field(default_factory=lambda: generate_id("ENT"))
    type: EntityType
    name: str = Field(..., min_length=1)
    properties: dict = Field(default_factory=dict, description="Additional properties")

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        return v.strip()


class Relationship(BaseModel):
    """An edge in the knowledge graph with temporal validity.

    Every relationship carries:
    - Provenance (source_document, page, confidence)
    - Temporal validity (valid_from, valid_to) for versioning
    """
    source: str = Field(..., description="Source entity ID")
    relationship: RelationshipType
    target: str = Field(..., description="Target entity ID")
    confidence: float = Field(..., ge=0.0, le=1.0, description="Extraction confidence")
    valid_from: Optional[date] = Field(
        default=None,
        description="Start of validity period (filing date)"
    )
    valid_to: Optional[date] = Field(
        default=None,
        description="End of validity period (null = currently valid)"
    )
    source_document: str = Field(default="", description="Document ID this was extracted from")
    filing_type: str = Field(default="", description="10-K or DEF-14A")
    page: int = Field(default=0, description="Source page number")
    properties: dict = Field(default_factory=dict, description="Additional edge properties")


class ExtractionOutput(BaseModel):
    """Structured output from the LLM entity/relationship extractor.

    Pydantic-validated before Neo4j insert — malformed LLM output
    is caught here, never in the database.
    """
    entities: List[Entity] = Field(default_factory=list)
    relationships: List[Relationship] = Field(default_factory=list)
    document_id: str = Field(default="", description="Source document")
    page_number: int = Field(default=0)
    section: str = Field(default="")


class GraphSchema(BaseModel):
    """Live schema description fetched from Neo4j.

    Fed to the decomposition agent so sub-questions are grounded
    in what the graph can actually answer.
    """
    node_labels: List[str] = Field(default_factory=list)
    relationship_types: List[str] = Field(default_factory=list)
    node_properties: dict[str, List[str]] = Field(default_factory=dict)
    relationship_properties: dict[str, List[str]] = Field(default_factory=dict)
    connection_patterns: List[dict] = Field(
        default_factory=list,
        description="Actual (source_label)-[rel_type]->(target_label) patterns in the DB"
    )
    relationship_coverage: dict[str, List[str]] = Field(
        default_factory=dict,
        description="Relationship type → tickers of the canonical Company nodes that have such edges",
    )
