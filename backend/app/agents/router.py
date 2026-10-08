"""
Tool router — routes sub-questions to the appropriate retrieval tool.

Decides whether a sub-question should go to the graph, vector, or
vision tool based on the question type and available evidence.
Substitutes resolved context from dependent sub-questions into
the current query.
"""

from __future__ import annotations

from typing import Dict, Optional

from app.models.retrieval import SubQuestion, ToolName, ToolResult
from app.tools.graph_query_tool import run_graph_query
from app.tools.vector_search_tool import run_vector_search
from app.tools.vision_analysis_tool import run_vision_analysis
from app.utils.logging import get_logger

logger = get_logger(__name__)


def _build_context_from_dependencies(
    sub_question: SubQuestion,
    completed_results: Dict[str, ToolResult],
) -> str:
    """Build context string from completed dependent sub-questions.

    Gathers the content from all sub-questions listed in the
    current sub-question's dependencies and concatenates them.

    Args:
        sub_question: Current sub-question being executed
        completed_results: Dict mapping sub-question ID → ToolResult

    Returns:
        Context string (empty if no dependencies or none completed)
    """
    if not sub_question.dependencies:
        return ""

    context_parts = []
    for dep_id in sub_question.dependencies:
        if dep_id in completed_results:
            result = completed_results[dep_id]
            context_parts.append(
                f"[Prior finding]: {result.content[:1000]}"
            )

    if context_parts:
        return "\n\n".join(context_parts)
    return ""


async def route_and_execute(
    sub_question: SubQuestion,
    completed_results: Dict[str, ToolResult],
    schema_text: Optional[str] = None,
    tool_override: Optional[ToolName] = None,
    expand_query: Optional[bool] = None,
) -> ToolResult:
    """Route a sub-question to its designated tool and execute.

    Builds context from dependent sub-questions, dispatches to the
    appropriate tool, and returns the ToolResult.

    Args:
        sub_question: The sub-question to execute
        completed_results: Results from already-completed sub-questions
        schema_text: Pre-formatted schema (passed to graph tool)
        tool_override: If set, use this tool instead of sub_question.preferred_tool
                       (used by the escalation cascade to force an alternate tool)
        expand_query: Vector search only — force (True) or skip (False) the
                      filing-language query expansion; None decides automatically

    Returns:
        ToolResult from the executed tool
    """
    context = _build_context_from_dependencies(sub_question, completed_results)
    active_tool = tool_override or sub_question.preferred_tool

    logger.info(
        "routing_sub_question",
        sq_id=sub_question.id,
        tool=active_tool.value,
        question=sub_question.question[:80],
        dependencies_count=len(sub_question.dependencies),
        has_context=bool(context),
        is_escalation=tool_override is not None,
    )

    if active_tool == ToolName.GRAPH_QUERY:
        result = await run_graph_query(
            question=sub_question.question,
            context=context,
            schema_text=schema_text,
        )

    elif active_tool == ToolName.VECTOR_SEARCH:
        result = await run_vector_search(
            question=sub_question.question,
            context=context,
            expand_query=expand_query,
            sections=sub_question.sections or None,
        )

    elif active_tool == ToolName.VISION_ANALYSIS:
        result = await run_vision_analysis(
            question=sub_question.question,
            context=context,
        )

    else:
        # Fallback to vector search for unknown tool types
        logger.warning(
            "unknown_tool_type_fallback",
            tool=active_tool,
        )
        result = await run_vector_search(
            question=sub_question.question,
            context=context,
        )

    logger.info(
        "tool_execution_complete",
        sq_id=sub_question.id,
        tool=result.tool_name.value,
        confidence=result.raw_confidence,
        latency_ms=round(result.latency_ms, 1),
        source_refs_count=len(result.source_refs),
    )

    return result
