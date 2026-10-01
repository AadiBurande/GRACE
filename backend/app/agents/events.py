"""
Agent event bus — live progress events for a running query.

The orchestrator calls emit(query_id, event) at each step (decomposition,
tool call, confidence score, escalation, claim). Whoever started the run
(the API's background runner) registers a sink for that query_id and
fans events out to SSE subscribers. With no sink registered (CLI, eval
scripts) emit() is a no-op, so the agent runs exactly as before.

Event shapes mirror the frontend's AgentStreamEvent union
(frontend/src/api/types.ts) — keep the two in sync.
"""

from __future__ import annotations

from typing import Any, Callable, Dict

from app.config.settings import settings
from app.utils.logging import get_logger

logger = get_logger(__name__)

EventSink = Callable[[Dict[str, Any]], None]

_sinks: Dict[str, EventSink] = {}

# Below this, a scored result is shown as flagged (red); between this and the
# acceptance threshold it is shown as escalate/mid-confidence (amber).
FLAGGED_BELOW = 0.40


def register_sink(query_id: str, sink: EventSink) -> None:
    """Route events for query_id to sink."""
    _sinks[query_id] = sink


def unregister_sink(query_id: str) -> None:
    """Stop routing events for query_id."""
    _sinks.pop(query_id, None)


def emit(query_id: str | None, event: Dict[str, Any]) -> None:
    """Publish an event for a query. Never raises into the agent."""
    if not query_id:
        return
    sink = _sinks.get(query_id)
    if sink is None:
        return
    try:
        sink(event)
    except Exception as e:  # a broken subscriber must not break the agent run
        logger.warning("event_sink_error", query_id=query_id, error=str(e))


def confidence_state(score: float) -> str:
    """Map a confidence score to the UI's three-state vocabulary."""
    if score >= settings.confidence_threshold:
        return "verified"
    if score >= FLAGGED_BELOW:
        return "escalate"
    return "flagged"
