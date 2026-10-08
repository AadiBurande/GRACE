"""
Evaluation dataset — the 50-question multi-hop set (data/evaluation/eval_set.json).

Schema per the Master Build Prompt (Phase 8): question, expected_answer,
required_tools, ideal_path, difficulty, source_documents — plus a category
(the 8 required question types) and key_terms used for deterministic scoring.
"""

from __future__ import annotations

import hashlib
import json
import re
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
# Frozen held-out set v3 (backend/eval/heldout_v3.jsonl) — the final comparison (Phase 4)
HELDOUT_V3_CATEGORIES = ("role_wording", "strategy_text", "chart", "board_comparison", "change_over_time")
# Frozen held-out set v4 (backend/eval/heldout_v4.jsonl) — company knowledge beyond leadership (Phase 6)
HELDOUT_V4_CATEGORIES = ("revenue_growth", "rd_spending", "profitability", "segment_revenue", "customers",
                         "suppliers", "competitors", "products", "strategy")
CATEGORIES = CORE_CATEGORIES + HELDOUT_CATEGORIES + HELDOUT_V3_CATEGORIES + HELDOUT_V4_CATEGORIES

_EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"
HELDOUT_V3 = _EVAL_DIR / "heldout_v3.jsonl"
HELDOUT_V4 = _EVAL_DIR / "heldout_v4.jsonl"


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


def frozen_hash(path: Path = HELDOUT_V3) -> Optional[str]:
    """The SHA-256 recorded for a frozen set in backend/eval/ANALYSIS.md (None if not listed)."""
    m = re.search(rf"`backend/eval/{re.escape(path.name)}` \| `([0-9a-f]{{64}})`",
                  (_EVAL_DIR / "ANALYSIS.md").read_text(encoding="utf-8"))
    return m.group(1) if m else None


def verify_frozen(path: Path = HELDOUT_V3) -> str:
    """Raise unless the frozen file is byte-identical to the version recorded in ANALYSIS.md."""
    actual, recorded = hashlib.sha256(path.read_bytes()).hexdigest(), frozen_hash(path)
    if recorded is None or actual != recorded:
        raise ValueError(f"{path.name}: SHA-256 {actual} does not match the frozen hash {recorded} in ANALYSIS.md")
    return actual


def _load_jsonl(path: Path) -> List[EvalItem]:
    """Held-out v3 format: one JSON object per line, with reference_answer / ideal_tools / source_citations."""
    items = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        items.append(EvalItem(
            id=row["id"], category=row["category"], difficulty=row.get("difficulty", "medium"),
            question=row["question"], expected_answer=row["reference_answer"], key_terms=row.get("key_terms", []),
            required_tools=sorted(set(row["ideal_tools"])), ideal_path=row["ideal_tools"],
            source_documents=sorted({c["document_id"] for c in row.get("source_citations", [])}),
        ))
    return items


def load_eval_set(path: Optional[Path] = None, ids: Optional[List[str]] = None,
                  categories: Optional[List[str]] = None, limit: Optional[int] = None) -> List[EvalItem]:
    path = path or default_path()
    if path.suffix == ".jsonl":
        items = _load_jsonl(path)
    else:
        items = EvalSet.model_validate(json.loads(path.read_text(encoding="utf-8"))).items
    if ids:
        items = [i for i in items if i.id in set(ids)]
    if categories:
        items = [i for i in items if i.category in set(categories)]
    return items[:limit] if limit else items
