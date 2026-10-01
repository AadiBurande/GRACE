"""
Escalation cascade — automatic tool switching on low confidence.

Below CONFIDENCE_THRESHOLD → escalate to alternate tool in cascade order
(vector → graph → vision by default). The confidence scorer may override
this order by suggesting a specific tool it believes will work better.

Every escalation event is logged to escalation_logs.jsonl — this log
is the empirical backbone of the evaluation chapter (Research Contribution #2).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

from app.config.settings import settings
from app.models.retrieval import EscalationEvent, ToolName
from app.utils.logging import get_logger

logger = get_logger(__name__)


# Default cascade order: when a tool produces low-confidence results,
# try the next tool in this sequence. The order reflects typical
# effectiveness: vector search is the most general, graph handles
# structured relationships, vision handles charts/tables.
DEFAULT_CASCADE = [ToolName.VECTOR_SEARCH, ToolName.GRAPH_QUERY, ToolName.VISION_ANALYSIS]


def get_next_tool(
    current_tool: ToolName,
    tried_tools: List[ToolName],
    suggested_tool: Optional[str] = None,
    vision_available: bool = True,
    graph_relevant: bool = True,
    vision_relevant: bool = True,
) -> Optional[ToolName]:
    """Determine the next tool in the escalation cascade.

    If the confidence scorer suggested a specific tool AND it hasn't
    been tried yet, prefer that. Otherwise, follow the default cascade
    order, skipping any tools already tried.

    Args:
        current_tool: The tool that just produced low-confidence results
        tried_tools: List of all tools already attempted for this sub-question
        suggested_tool: Optional tool name from the confidence scorer
        vision_available: False when no visual assets exist — vision is then
            never chosen, since it could only return an empty result
        graph_relevant: False when the live graph holds no relationship the
            question needs (decomposition.graph_can_answer)
        vision_relevant: False when the question is not about a chart

    Returns:
        The next ToolName to try, or None if all tools exhausted
    """
    unusable = set(tried_tools)
    # A tool that cannot answer this kind of question is never an escalation target,
    # even when the scorer suggests it: the graph holds no strategy or revenue facts,
    # vision only reads charts
    if not vision_available or not vision_relevant:
        unusable.add(ToolName.VISION_ANALYSIS)
    if not graph_relevant:
        unusable.add(ToolName.GRAPH_QUERY)

    # If the scorer suggested a specific tool, try it first (if not already tried)
    if suggested_tool:
        try:
            suggested = ToolName(suggested_tool)
            if suggested not in unusable:
                logger.info(
                    "escalation_using_suggested_tool",
                    from_tool=current_tool.value,
                    suggested=suggested.value,
                )
                return suggested
        except ValueError:
            # Invalid tool name — ignore the suggestion
            logger.warning(
                "escalation_invalid_suggested_tool",
                suggested=suggested_tool,
            )

    # Fall back to default cascade order, skipping tried tools
    for tool in DEFAULT_CASCADE:
        if tool not in unusable:
            return tool

    # All tools exhausted
    return None


def log_escalation_event(event: EscalationEvent) -> None:
    """Persist an escalation event to the JSONL log file.

    Each event is one JSON object per line (JSONL format).
    The file is opened in append mode so events accumulate
    across queries. Also logs via structlog for real-time observability.

    Args:
        event: The escalation event to log
    """
    # Log via structlog for real-time visibility
    logger.info(
        "tool_escalation",
        sub_question_id=event.sub_question_id,
        from_tool=event.from_tool,
        to_tool=event.to_tool,
        old_confidence=event.old_confidence,
        new_confidence=event.new_confidence,
        reason=event.reason,
    )

    # Persist to JSONL file
    log_path = Path(settings.escalation_log_path)
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(event.model_dump(), ensure_ascii=False) + "\n")
    except OSError as e:
        logger.error(
            "escalation_log_write_failed",
            path=str(log_path),
            error=str(e),
        )
