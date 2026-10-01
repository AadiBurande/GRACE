"""
Evaluation models — eval questions, results, and ablation configs.

Used by the evaluation harness (Phase 8) to run the 50-question
benchmark and compare agentic vs baseline performance.
"""

from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


class Difficulty(str, Enum):
    """Question difficulty levels."""
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class QuestionCategory(str, Enum):
    """Evaluation question categories."""
    DIRECT_FACTUAL = "direct_factual"
    MULTI_HOP_GRAPH = "multi_hop_graph"
    CROSS_COMPANY = "cross_company"
    FINANCIAL_METRIC = "financial_metric"
    TEMPORAL = "temporal"
    CHART_INTERPRETATION = "chart_interpretation"
    MIXED_TEXT_GRAPH = "mixed_text_graph"
    MIXED_TEXT_VISUAL = "mixed_text_visual"


class AblationMode(str, Enum):
    """Ablation experiment configurations."""
    VECTOR_ONLY = "A"              # Vector-only baseline
    GRAPHRAG_NO_ESCALATION = "B"   # GraphRAG without escalation
    AGENTIC_NO_VISION = "C"        # Full agent, no vision tool
    FULL_SYSTEM = "D"              # Complete system
    NO_TEMPORAL = "E"              # Full system, no temporal versioning
    FULL_WITH_HOSTED_LLM = "F"     # Full system with hosted LLM


class EvalQuestion(BaseModel):
    """A single question in the 50-question evaluation set.

    Schema per Phase 8: question, expected_answer, required_tools,
    ideal_path, difficulty, source_documents.
    """
    id: str = Field(...)
    question: str = Field(...)
    expected_answer: str = Field(...)
    required_tools: List[str] = Field(default_factory=list)
    ideal_path: List[str] = Field(
        default_factory=list,
        description="Expected tool execution sequence"
    )
    difficulty: Difficulty = Field(default=Difficulty.MEDIUM)
    category: QuestionCategory = Field(default=QuestionCategory.DIRECT_FACTUAL)
    source_documents: List[str] = Field(default_factory=list)
    num_hops: int = Field(default=2, ge=2, description="Minimum retrieval hops required")


class EvalResult(BaseModel):
    """Results for a single evaluation question."""
    question_id: str = Field(...)
    question: str = Field(default="")
    generated_answer: str = Field(default="")
    expected_answer: str = Field(default="")

    # RAGAS / TruLens metrics
    faithfulness: Optional[float] = Field(default=None)
    answer_relevancy: Optional[float] = Field(default=None)
    context_precision: Optional[float] = Field(default=None)

    # Custom metrics
    tool_selection_accuracy: Optional[float] = Field(default=None)
    escalation_catch_rate: Optional[float] = Field(default=None)

    # Trace data
    actual_path: List[str] = Field(default_factory=list)
    ideal_path: List[str] = Field(default_factory=list)
    escalation_events: int = Field(default=0)
    total_latency_ms: float = Field(default=0.0)

    ablation_mode: str = Field(default="D", description="Which ablation mode this ran under")


class EvalSummary(BaseModel):
    """Aggregated evaluation summary across all questions."""
    total_questions: int = Field(default=0)
    ablation_mode: str = Field(default="D")

    # Averages
    avg_faithfulness: float = Field(default=0.0)
    avg_answer_relevancy: float = Field(default=0.0)
    avg_context_precision: float = Field(default=0.0)
    avg_tool_selection_accuracy: float = Field(default=0.0)
    avg_escalation_catch_rate: float = Field(default=0.0)
    avg_latency_ms: float = Field(default=0.0)

    # Breakdowns
    results_by_category: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    results_by_difficulty: Dict[str, Dict[str, float]] = Field(default_factory=dict)
