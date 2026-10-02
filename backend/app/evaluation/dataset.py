"""
Evaluation dataset — the 50-question multi-hop set (data/evaluation/eval_set.json).

Schema per the Master Build Prompt (Phase 8): question, expected_answer,
required_tools, ideal_path, difficulty, source_documents — plus a category
(the 8 required question types) and key_terms used for deterministic scoring.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from app.config.settings import settings

Tool = Literal["vector", "graph", "vision"]
# The spec's 8 question types — the 50-question eval set covers every one
CORE_CATEGORIES = (
    "direct_factual", "multi_hop_graph", "cross_company", "financial_metric",
    "temporal", "chart_interpretation", "mixed_text_graph", "mixed_text_visual",
)
# Held-out set v1 only (data/evaluation/heldout_set.json): questions phrased unlike the eval set
HELDOUT_CATEGORIES = ("implicit_company", "strategy_narrative")
CATEGORIES = CORE_CATEGORIES + HELDOUT_CATEGORIES


class EvalItem(BaseModel):
    id: str
    category: str
    difficulty: Literal["easy", "medium", "hard"]
    question: str
    expected_answer: str
    key_terms: List[str] = Field(default_factory=list, description="Terms a correct answer must contain")
    required_tools: List[Tool]
    ideal_path: List[Tool] = Field(..., min_length=1, description="Tool per sub-question, in order")
    source_documents: List[str] = Field(default_factory=list)

    @field_validator("category")
    @classmethod
    def _known_category(cls, v: str) -> str:
        if v not in CATEGORIES:
            raise ValueError(f"unknown category {v!r}")
        return v


class EvalSet(BaseModel):
    version: str
    description: str = ""
    review_status: str = "draft"
    items: List[EvalItem]


def default_path() -> Path:
    return settings.data_path / "evaluation" / "eval_set.json"


def load_eval_set(path: Optional[Path] = None, ids: Optional[List[str]] = None,
                  categories: Optional[List[str]] = None, limit: Optional[int] = None) -> List[EvalItem]:
    data = EvalSet.model_validate(json.loads((path or default_path()).read_text(encoding="utf-8")))
    items = data.items
    if ids:
        items = [i for i in items if i.id in set(ids)]
    if categories:
        items = [i for i in items if i.category in set(categories)]
    return items[:limit] if limit else items
