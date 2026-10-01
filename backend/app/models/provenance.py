"""
Provenance models — source tracking, escalation events, and claims.

Every piece of evidence in the system has a provenance record.
Every sentence in a final answer maps to a Claim with source_ids.
Escalation events are logged for the empirical evaluation chapter.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field

from app.utils.ids import generate_id


class SourceType(str, Enum):
    """Three source_type variants per Section 2 data contracts."""
    TEXT_CHUNK = "text_chunk"
    GRAPH_RELATIONSHIP = "graph_relationship"
    CHART = "chart"


class ProvenanceRecord(BaseModel):
    """A provenance record linking evidence to its origin.

    Three shapes (discriminated by source_type):
    - text_chunk: document_id + page + chunk_id
    - graph_relationship: node_ids + relationship + document_id + page
    - chart: asset_id + document_id + page
    """
    source_id: str = Field(default_factory=lambda: generate_id("SRC"))
    source_type: SourceType
    document_id: str = Field(default="")
    filing_type: str = Field(default="", description="10-K or DEF-14A")
    page: int = Field(default=0)

    # text_chunk fields
    chunk_id: Optional[str] = Field(default=None)

    # graph_relationship fields
    node_ids: Optional[List[str]] = Field(default=None)
    relationship: Optional[str] = Field(default=None)

    # chart fields
    asset_id: Optional[str] = Field(default=None)


class EscalationEvent(BaseModel):
    """Log entry for a confidence-scored escalation.

    This is the empirical backbone of the evaluation chapter —
    every escalation is logged to escalation_logs.jsonl.
    """
    event: str = Field(default="tool_escalation")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    sub_question_id: str = Field(...)
    from_tool: str = Field(..., description="Tool that produced low-confidence result")
    to_tool: str = Field(..., description="Tool escalated to")
    old_confidence: float = Field(..., ge=0.0, le=1.0)
    new_confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = Field(default="", description="Why escalation fired")
    query_id: str = Field(default="")


class Claim(BaseModel):
    """A single claim in the final synthesized answer.

    Every sentence in the answer maps to one Claim.
    The LLM produces these directly via structured output —
    the human-readable answer is rendered FROM this structure,
    never the other way around.
    """
    claim: str = Field(..., description="The claim text")
    source_ids: List[str] = Field(
        ...,
        min_length=1,
        description="Provenance source IDs supporting this claim"
    )
    evidence_ids: List[str] = Field(
        default_factory=list,
        description="Evidence registry IDs (E1, E2, …) backing this claim",
    )
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    verified: bool = Field(
        default=False,
        description="Whether the claim's citations resolve AND the cited text supports it"
    )
    validation_notes: List[str] = Field(
        default_factory=list,
        description="Why the validator could not confirm the claim against its cited text",
    )
    sub_question_id: str = Field(
        default="",
        description="Sub-question whose evidence produced this claim",
    )
