"""
Ablation modes (Master Build Prompt Phase 8).

The spec lists A-F with D and F both "full system"; here F instead ablates
schema-guided decomposition, so each research contribution has its own
ablation (documented in docs/assumptions.md):

  A  vector-only baseline              — evaluation/baseline.py (no agent at all)
  B  GraphRAG, no escalation           — contribution #2 off (max_escalations = 0)
  C  agentic, no vision                — vision tool unavailable
  D  full system                       — everything on
  E  full system, no temporal graph    — contribution #3 off (validity hidden, graph timeless)
  F  full system, no schema guidance   — contribution #1 off (blind decomposition)
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator

from app.config.settings import settings


@dataclass(frozen=True)
class Mode:
    key: str
    name: str
    overrides: Dict[str, Any] = field(default_factory=dict)
    baseline: bool = False


MODES: Dict[str, Mode] = {
    "A": Mode("A", "vector-only baseline", baseline=True),
    "B": Mode("B", "GraphRAG, no escalation", {"max_escalations_per_sq": 0}),
    "C": Mode("C", "agentic, no vision", {"vision_enabled": False}),
    "D": Mode("D", "full system"),
    "E": Mode("E", "full system, no temporal graph", {"temporal_graph": False}),
    "F": Mode("F", "full system, no schema-guided decomposition", {"schema_guided_decomposition": False}),
}


@contextmanager
def mode_settings(mode: Mode) -> Iterator[None]:
    """Apply a mode's setting overrides for the duration of one run, then restore them."""
    saved = {k: getattr(settings, k) for k in mode.overrides}
    try:
        for k, v in mode.overrides.items():
            setattr(settings, k, v)
        yield
    finally:
        for k, v in saved.items():
            setattr(settings, k, v)
