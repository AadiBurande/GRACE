"""
LangGraph orchestrator — the main agentic execution graph.

Manages the full query lifecycle with explicit, serializable state
(AgentState). Nodes: schema_fetch → decomposition → tool_execution → synthesis.

The state machine processes each sub-question in dependency order,
routes to the appropriate tool, and aggregates evidence for synthesis.
Phase 5 adds confidence-scored escalation: after every tool call,
the agent self-critiques the result and may escalate to an alternate tool.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

from langgraph.graph import END, StateGraph

from app.agents.confidence import score_confidence
from app.agents.decomposition import decompose_question, graph_can_answer, plain_text_question
from app.agents.escalation import get_next_tool, log_escalation_event
from app.agents.events import confidence_state, emit
from app.agents.router import route_and_execute
from app.agents.synthesis import EvidenceItem, synthesize_answer
from app.config.settings import settings
from app.evaluation.baseline import answer_baseline
from app.models.retrieval import (
    AgentState,
    EscalationEvent,
    SourceReference,
    SubQuestion,
    ToolName,
    ToolResult,
)
from app.tools.company_status import with_coverage_note
from app.tools.company_resolver import (
    Resolution, clarification_answer, resolve_implicit_company, rewrite_question,
)
from app.tools.schema_tool import fetch_live_schema, format_schema_for_prompt
from app.tools.vision_analysis_tool import is_chart_question, vision_assets_available
from app.utils.logging import get_logger

logger = get_logger(__name__)

# Relationship properties that carry temporal validity (hidden in the no-temporal ablation)
TEMPORAL_PROPERTIES = {"valid_from", "valid_to", "closed_by", "confirmed_by", "temporal"}


# ── LangGraph State Type ─────────────────────────────────────────────────────
# LangGraph requires a TypedDict-like state. We use a plain dict and
# convert to/from AgentState at the boundaries.

def _state_to_dict(state: AgentState) -> Dict[str, Any]:
    """Convert AgentState to dict for LangGraph processing."""
    return state.model_dump()


def _dict_to_state(d: Dict[str, Any]) -> AgentState:
    """Convert LangGraph dict state back to AgentState."""
    return AgentState.model_validate(d)


# ── Node Functions ───────────────────────────────────────────────────────────

async def fetch_schema_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Node 1: Fetch live Neo4j schema for decomposition context.

    Populates state['graph_schema'] with the live schema.
    """
    logger.info("node_fetch_schema_start")
    state["status"] = "fetching_schema"
    emit(state.get("query_id"), {"type": "status", "status": "fetching_schema"})

    try:
        schema = await fetch_live_schema()
        if not settings.temporal_graph:
            # Ablation (no temporal versioning): hide validity properties, so Cypher
            # generation treats every leadership edge as current, as a timeless graph would
            # (a copy: the fetched schema may be cached and shared across runs)
            schema = schema.model_copy(update={"relationship_properties": {
                rel: [p for p in props if p not in TEMPORAL_PROPERTIES]
                for rel, props in (schema.relationship_properties or {}).items()
            }})
        state["graph_schema"] = {
            "node_labels": schema.node_labels,
            "relationship_types": schema.relationship_types,
            "node_properties": schema.node_properties,
            "relationship_properties": schema.relationship_properties,
            "connection_patterns": schema.connection_patterns,
        }
        state["_schema_text"] = format_schema_for_prompt(schema)

        logger.info(
            "node_fetch_schema_complete",
            labels=len(schema.node_labels),
            rel_types=len(schema.relationship_types),
        )

    except Exception as e:
        logger.error("node_fetch_schema_error", error=str(e))
        state["error"] = f"Schema fetch failed: {e}"
        state["status"] = "error"

    return state


async def decompose_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Node 2: Decompose the user question into ordered sub-questions.

    Uses the live schema and tool capabilities to produce
    dependency-aware sub-questions.
    """
    if state.get("status") == "error":
        return state

    logger.info("node_decompose_start", question=state["user_question"][:80])
    state["status"] = "decomposing"
    emit(state.get("query_id"), {"type": "status", "status": "decomposing"})

    try:
        # An unnamed "the company" is resolved first, so every later step works
        # on a question that names it
        question = state["user_question"]
        resolution = await resolve_implicit_company(question)
        if resolution.triggered:
            state["resolved_company"] = {
                "ticker": resolution.ticker, "name": resolution.name,
                "candidates": resolution.candidates, "reason": resolution.reason, "kind": resolution.kind,
            }
            emit(state.get("query_id"), {"type": "entity_resolution", **state["resolved_company"]})
            if not resolution.resolved:
                # Ambiguous: answer with a clarification instead of guessing
                state["sub_questions"] = []
                return state
            question = rewrite_question(question, resolution)
        state["working_question"] = question

        if settings.baseline_for_plain_text and plain_text_question(question, state.get("_schema_text", "")):
            # One named company, text only: GRACE's structure adds nothing — plain retrieve-and-answer
            state["answer_path"] = "baseline"
            state["fallback_reason"] = "a text question about one company: answered by the plain retrieval path"
            state["sub_questions"] = []
            emit(state.get("query_id"), {"type": "answer_path", "path": "baseline",
                                         "reason": state["fallback_reason"]})
            return state

        schema_text = state.get("_schema_text", "")
        if not settings.schema_guided_decomposition:
            # Ablation (no schema guidance): decompose blind — no live schema in the
            # prompt and no schema grounding of the routing
            schema_text = "(Knowledge graph schema not provided.)"
        sub_questions = await decompose_question(
            question=question,
            schema_text=schema_text,
        )

        # Serialize sub-questions into state
        state["sub_questions"] = [sq.model_dump() for sq in sub_questions]
        emit(state.get("query_id"), {
            "type": "decomposition",
            "sub_questions": [sq.model_dump(mode="json", exclude={"result"}) for sq in sub_questions],
        })

        logger.info(
            "node_decompose_complete",
            sub_question_count=len(sub_questions),
        )

    except Exception as e:
        logger.error("node_decompose_error", error=str(e))
        state["error"] = f"Decomposition failed: {e}"
        state["status"] = "error"

    return state


async def execute_subquestions_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Node 3: Execute sub-questions in dependency order with confidence-scored escalation.

    For each sub-question:
    1. Wait for dependencies to complete
    2. Build context from dependency results
    3. Route to the appropriate tool
    4. Score confidence via LLM self-critique
    5. If below threshold, escalate to alternate tool (up to max_escalations)
    6. Record the best result, escalation events, and provenance

    Every step is also published as a live event (app.agents.events) so the
    UI can render the cascade as it happens.
    """
    if state.get("status") == "error":
        return state

    logger.info("node_execute_start")
    state["status"] = "executing"
    query_id = state.get("query_id")
    emit(query_id, {"type": "status", "status": "executing"})

    schema_text = state.get("_schema_text", "")
    sub_questions = [SubQuestion.model_validate(sq) for sq in state.get("sub_questions", [])]
    threshold = settings.confidence_threshold
    max_escalations = settings.max_escalations_per_sq
    # Never escalate into the vision tool when there are no charts to analyse
    vision_available = settings.vision_enabled and vision_assets_available()

    # Track completed results: sq_id → ToolResult
    completed: Dict[str, ToolResult] = {}
    evidence_list: List[Dict[str, Any]] = []
    evidence_sq_ids: List[str] = []
    tool_history: List[Dict[str, Any]] = []
    escalation_events: List[Dict[str, Any]] = state.get("escalation_events", [])

    def _record_escalation(event: EscalationEvent) -> None:
        """Persist an escalation once its outcome (new_confidence) is known."""
        log_escalation_event(event)
        escalation_events.append(event.model_dump())

    # Process in order (sub-questions are already ordered by decomposition)
    for sq in sub_questions:
        state["current_sub_question_id"] = sq.id

        # Update sub-question status
        for sq_dict in state["sub_questions"]:
            if sq_dict["id"] == sq.id:
                sq_dict["status"] = "running"
        emit(query_id, {"type": "sub_question_status", "sub_question_id": sq.id, "status": "running"})

        logger.info(
            "executing_sub_question",
            sq_id=sq.id,
            order=sq.order,
            tool=sq.preferred_tool.value,
            question=sq.question[:80],
        )

        # ── Confidence-scored escalation loop ──────────────────────────
        tried_tools: List[ToolName] = []
        current_tool: Optional[ToolName] = None  # None = use preferred_tool
        # Which tools could answer this sub-question at all — escalation skips the rest
        graph_relevant = graph_can_answer(sq.question, schema_text)
        vision_relevant = is_chart_question(sq.question)
        best_result: Optional[ToolResult] = None
        best_confidence: float = 0.0
        all_results: List[ToolResult] = []  # Track ALL results for merging on exhaustion
        # Escalation waiting for the escalated tool's score before it is logged
        pending_escalation: Optional[EscalationEvent] = None

        for attempt in range(1 + max_escalations):
            start_time = time.time()
            active_tool = current_tool or sq.preferred_tool
            can_escalate = attempt < max_escalations

            emit(query_id, {
                "type": "tool_call",
                "sub_question_id": sq.id,
                "tool": active_tool.value,
                "status": "running",
                "attempt": attempt + 1,
            })

            try:
                result = await route_and_execute(
                    sub_question=sq,
                    completed_results=completed,
                    schema_text=schema_text,
                    tool_override=current_tool,
                )

                tried_tools.append(active_tool)

                # Record this attempt in tool history
                tool_history.append({
                    "sub_question_id": sq.id,
                    "question": sq.question,
                    "tool": result.tool_name.value,
                    "raw_confidence": result.raw_confidence,
                    "latency_ms": result.latency_ms,
                    "source_refs_count": len(result.source_refs),
                    "attempt": attempt + 1,
                    "status": "completed",
                })
                emit(query_id, {
                    "type": "tool_call",
                    "sub_question_id": sq.id,
                    "tool": result.tool_name.value,
                    "status": "done",
                    "latency_ms": round(result.latency_ms, 1),
                    "raw_confidence": result.raw_confidence,
                    "source_count": len(result.source_refs),
                    "attempt": attempt + 1,
                })

                # ── LLM self-critique confidence scoring ──────────────
                if settings.skip_llm_confidence:
                    # Phase 6: fast path — skip LLM scorer, use tool's raw confidence
                    from app.models.retrieval import ConfidenceScore as _CS
                    conf = _CS(
                        score=result.raw_confidence,
                        justification="LLM confidence scoring skipped (skip_llm_confidence=True)",
                        suggested_tool=None,
                    )
                else:
                    conf = await score_confidence(sq, result)

                tool_history[-1]["llm_confidence"] = conf.score
                tool_history[-1]["confidence_justification"] = conf.justification
                emit(query_id, {
                    "type": "confidence",
                    "sub_question_id": sq.id,
                    "score": conf.score,
                    "state": confidence_state(conf.score),
                    "justification": conf.justification,
                })

                # The escalation that led here now has an outcome — log it
                if pending_escalation is not None:
                    pending_escalation.new_confidence = conf.score
                    _record_escalation(pending_escalation)
                    pending_escalation = None

                # Track best result across all attempts
                if conf.score > best_confidence:
                    best_confidence = conf.score
                    best_result = result

                # Track the result for merging
                if result.raw_confidence > 0.0 and result.source_refs:
                    all_results.append(result)

                # Check against threshold
                if conf.score >= threshold:
                    logger.info(
                        "confidence_accepted",
                        sq_id=sq.id,
                        tool=active_tool.value,
                        score=conf.score,
                        attempt=attempt + 1,
                        suggested_tool=conf.suggested_tool,
                    )

                    # If the scorer suggested a different tool AND the score
                    # is below a "high confidence" bar (0.85), run a supplementary
                    # query to enrich evidence with entity data from the graph.
                    if (
                        conf.suggested_tool
                        and conf.score < 0.85
                        and conf.suggested_tool not in [t.value for t in tried_tools]
                    ):
                        try:
                            supp_tool = ToolName(conf.suggested_tool)
                            logger.info(
                                "supplementary_tool_query",
                                sq_id=sq.id,
                                tool=supp_tool.value,
                                reason="accepted_but_suggested_tool_set",
                            )
                            # Phase 4: Rewrite the question to explicitly target the missing entities
                            # so the graph tool doesn't try to answer a narrative risk question.
                            supp_sq = sq.model_copy()
                            if hasattr(conf, "missing") and conf.missing:
                                supp_sq.question = (
                                    f"Identify the specific entities related to this context: "
                                    f"{', '.join(conf.missing)}. Original context: {sq.question}"
                                )

                            emit(query_id, {
                                "type": "tool_call",
                                "sub_question_id": sq.id,
                                "tool": supp_tool.value,
                                "status": "running",
                                "supplementary": True,
                            })
                            supp_result = await route_and_execute(
                                sub_question=supp_sq,
                                completed_results=completed,
                                schema_text=schema_text,
                                tool_override=supp_tool,
                            )
                            emit(query_id, {
                                "type": "tool_call",
                                "sub_question_id": sq.id,
                                "tool": supp_result.tool_name.value,
                                "status": "done",
                                "latency_ms": round(supp_result.latency_ms, 1),
                                "raw_confidence": supp_result.raw_confidence,
                                "source_count": len(supp_result.source_refs),
                                "supplementary": True,
                            })
                            # Supplementary evidence isn't self-scored; show the tool's own confidence
                            emit(query_id, {
                                "type": "confidence",
                                "sub_question_id": sq.id,
                                "score": supp_result.raw_confidence,
                                "state": confidence_state(supp_result.raw_confidence),
                                "justification": (
                                    f"Supplementary {supp_result.tool_name.value} evidence "
                                    f"(the tool's own confidence, not self-scored)."
                                ),
                            })
                            if supp_result.raw_confidence > 0.0 and supp_result.source_refs:
                                all_results.append(supp_result)
                                tool_history.append({
                                    "sub_question_id": sq.id,
                                    "question": sq.question,
                                    "tool": supp_result.tool_name.value,
                                    "raw_confidence": supp_result.raw_confidence,
                                    "latency_ms": supp_result.latency_ms,
                                    "source_refs_count": len(supp_result.source_refs),
                                    "attempt": "supplementary",
                                    "status": "completed",
                                })
                                logger.info(
                                    "supplementary_tool_complete",
                                    sq_id=sq.id,
                                    tool=supp_tool.value,
                                    sources=len(supp_result.source_refs),
                                    confidence=supp_result.raw_confidence,
                                )
                        except Exception as supp_err:
                            logger.warning(
                                "supplementary_tool_failed",
                                sq_id=sq.id,
                                tool=conf.suggested_tool,
                                error=str(supp_err),
                            )
                            emit(query_id, {
                                "type": "tool_call",
                                "sub_question_id": sq.id,
                                "tool": conf.suggested_tool,
                                "status": "error",
                                "message": str(supp_err),
                                "supplementary": True,
                            })

                    break

                # Below threshold — attempt escalation
                logger.info(
                    "confidence_below_threshold",
                    sq_id=sq.id,
                    tool=active_tool.value,
                    score=conf.score,
                    threshold=threshold,
                    attempt=attempt + 1,
                )

                next_tool = (
                    get_next_tool(
                        current_tool=active_tool,
                        tried_tools=tried_tools,
                        suggested_tool=conf.suggested_tool,
                        vision_available=vision_available,
                        graph_relevant=graph_relevant,
                        vision_relevant=vision_relevant,
                    )
                    if can_escalate
                    else None
                )
                # No vector → vector re-search: it recovered nothing in the held-out
                # evaluation (0 of 8) and only added passages; low evidence goes to the
                # baseline fallback instead (baseline_answer_node)
                if next_tool is None:
                    logger.info(
                        "escalation_exhausted",
                        sq_id=sq.id,
                        tried=[t.value for t in tried_tools],
                    )
                    break

                # Escalate — logged once the next tool has been scored
                pending_escalation = EscalationEvent(
                    sub_question_id=sq.id,
                    from_tool=active_tool.value,
                    to_tool=next_tool.value,
                    old_confidence=conf.score,
                    reason=conf.justification,
                    query_id=query_id or "",
                )
                emit(query_id, {"type": "escalation", **pending_escalation.model_dump()})

                tool_history[-1]["escalated_to"] = next_tool.value
                current_tool = next_tool

            except Exception as e:
                logger.error(
                    "sub_question_execution_error",
                    sq_id=sq.id,
                    tool=active_tool.value,
                    attempt=attempt + 1,
                    error=str(e),
                )
                emit(query_id, {
                    "type": "tool_call",
                    "sub_question_id": sq.id,
                    "tool": active_tool.value,
                    "status": "error",
                    "message": str(e),
                    "attempt": attempt + 1,
                })

                # The escalated tool itself failed — log the escalation with no gain
                if pending_escalation is not None:
                    _record_escalation(pending_escalation)
                    pending_escalation = None

                tried_tools.append(active_tool)
                tool_history.append({
                    "sub_question_id": sq.id,
                    "question": sq.question,
                    "tool": active_tool.value,
                    "attempt": attempt + 1,
                    "status": "failed",
                    "error": str(e),
                    "latency_ms": (time.time() - start_time) * 1000,
                })

                # Try next tool on failure too
                next_tool = (
                    get_next_tool(
                        current_tool=active_tool,
                        tried_tools=tried_tools,
                        vision_available=vision_available,
                        graph_relevant=graph_relevant,
                        vision_relevant=vision_relevant,
                    )
                    if can_escalate
                    else None
                )
                if next_tool is None:
                    break
                pending_escalation = EscalationEvent(
                    sub_question_id=sq.id,
                    from_tool=active_tool.value,
                    to_tool=next_tool.value,
                    old_confidence=0.0,
                    reason=f"The {active_tool.value} tool failed: {e}",
                    query_id=query_id or "",
                )
                emit(query_id, {"type": "escalation", **pending_escalation.model_dump()})
                current_tool = next_tool

        # Defensive: an escalation that never got to run is still recorded
        if pending_escalation is not None:
            _record_escalation(pending_escalation)

        # ── Record the best result for this sub-question ────────────
        if best_result is not None:
            # Merge all non-empty results into the best result so synthesis
            # gets evidence from ALL tools (primary + supplementary/escalation).
            if len(all_results) > 1:
                # Sort results: put higher-confidence results FIRST (graph=0.95 before vector=0.68)
                # This ensures high-precision entity data from graph isn't truncated by synthesis
                sorted_results = sorted(all_results, key=lambda r: r.raw_confidence, reverse=True)

                merged_content_parts = []
                merged_source_refs = []
                seen_chunk_ids = set()

                # Balanced source ref cap: each tool gets at least half the budget
                max_refs_per_tool = max(8, 15 // len(sorted_results))

                for r in sorted_results:
                    if r.content and r.raw_confidence > 0:
                        merged_content_parts.append(
                            f"--- Evidence from {r.tool_name.value} (confidence={r.raw_confidence:.2f}) ---\n"
                            f"{r.content}"
                        )
                    # Cap refs per tool for balanced representation
                    tool_ref_count = 0
                    for ref in r.source_refs:
                        ref_key = ref.chunk_id or f"{ref.document_id}_{ref.page}"
                        if ref_key not in seen_chunk_ids and tool_ref_count < max_refs_per_tool:
                            merged_source_refs.append(ref)
                            seen_chunk_ids.add(ref_key)
                            tool_ref_count += 1

                if len(merged_content_parts) > 1:
                    best_result = ToolResult(
                        content="\n\n".join(merged_content_parts),
                        source_refs=merged_source_refs,
                        raw_confidence=max(r.raw_confidence for r in sorted_results),
                        latency_ms=sum(r.latency_ms for r in sorted_results),
                        tool_name=best_result.tool_name,
                        metadata={
                            "merged_tools": [r.tool_name.value for r in sorted_results],
                            # Keep per-tool details (e.g. the Cypher) for the evidence view
                            "tool_metadata": [r.metadata for r in sorted_results],
                        },
                    )
                    # best_confidence stays the self-critique (LLM) score: a tool's raw
                    # confidence (e.g. graph row count) is not a judgement of the answer.
                    logger.info(
                        "evidence_merged",
                        sq_id=sq.id,
                        tools=[r.tool_name.value for r in sorted_results],
                        total_sources=len(merged_source_refs),
                        refs_per_tool={r.tool_name.value: sum(1 for ref in merged_source_refs) for r in sorted_results},
                    )


            completed[sq.id] = best_result
            evidence_list.append(best_result.model_dump())
            evidence_sq_ids.append(sq.id)

            # Update sub-question status and result
            for sq_dict in state["sub_questions"]:
                if sq_dict["id"] == sq.id:
                    sq_dict["status"] = "completed"
                    sq_dict["result"] = best_result.model_dump()

            # Update confidence scores (use LLM score, not raw)
            confidence_scores = state.get("confidence_scores", {})
            confidence_scores[sq.id] = best_confidence
            state["confidence_scores"] = confidence_scores

            # Collect provenance
            provenance_records = state.get("provenance_records", [])
            for ref in best_result.source_refs:
                provenance_records.append(ref.model_dump())
            state["provenance_records"] = provenance_records
            emit(query_id, {
                "type": "sub_question_status",
                "sub_question_id": sq.id,
                "status": "completed",
                "confidence": best_confidence,
                "state": confidence_state(best_confidence),
            })
        else:
            for sq_dict in state["sub_questions"]:
                if sq_dict["id"] == sq.id:
                    sq_dict["status"] = "failed"
            emit(query_id, {"type": "sub_question_status", "sub_question_id": sq.id, "status": "failed"})

    state["evidence"] = evidence_list
    state["_evidence_sq_ids"] = evidence_sq_ids
    state["tool_history"] = tool_history

    state["escalation_events"] = escalation_events
    state["current_sub_question_id"] = None

    logger.info(
        "node_execute_complete",
        total_executed=len(completed),
        total_failed=len(sub_questions) - len(completed),
        total_escalations=len(escalation_events),
    )

    return state


async def synthesize_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Node 4: Synthesize evidence into a final, sourced answer.

    Aggregates all tool results and produces claim-level output
    with provenance linking.
    """
    if state.get("status") == "error":
        return state

    logger.info("node_synthesize_start")
    state["status"] = "synthesizing"
    emit(state.get("query_id"), {"type": "status", "status": "synthesizing"})

    try:
        resolved = state.get("resolved_company")
        if resolved and not resolved.get("ticker"):
            state["final_answer"] = clarification_answer(Resolution(
                triggered=True, candidates=resolved.get("candidates") or [], reason=resolved.get("reason", ""),
                kind=resolved.get("kind") or "ambiguous"))
            state["claims"] = []
            state["status"] = "done"
            return state

        sub_questions = [SubQuestion.model_validate(sq) for sq in state.get("sub_questions", [])]
        evidence = [ToolResult.model_validate(ev) for ev in state.get("evidence", [])]

        synthesis_result = await synthesize_answer(
            question=state.get("working_question") or state["user_question"],
            sub_questions=sub_questions,
            evidence=evidence,
            confidence_scores=state.get("confidence_scores", {}),
            evidence_sub_question_ids=state.get("_evidence_sq_ids"),
        )

        state["final_answer"] = synthesis_result["final_answer"]
        if resolved:
            # Say which company the answer assumed, and why
            why = f" — {resolved['reason'].rstrip('.')}" if resolved.get("reason") else ""
            state["final_answer"] = (
                f"Interpreting \"the company\" as {resolved['name']}{why}.\n\n{state['final_answer']}"
            )
        state["claims"] = synthesis_result.get("claims", [])
        state["evidence_registry"] = synthesis_result.get("evidence_registry", [])
        state["status"] = "done"
        if settings.baseline_on_weak_evidence and sub_questions and not any(
                c.get("verified") for c in state["claims"]):
            # GRACE's evidence yielded no verifiable answer: the plain retrieve-and-answer path answers
            state["answer_path"] = "baseline_fallback"
            state["fallback_reason"] = "GRACE's evidence yielded no verified claim"
            emit(state.get("query_id"), {"type": "answer_path", "path": "baseline_fallback",
                                         "reason": state["fallback_reason"]})
            return state
        # A company whose filings stop at a known event (a merger): say through when it is covered
        state["final_answer"] = with_coverage_note(
            state["final_answer"], state.get("working_question") or state["user_question"],
            [e.get("document_id") for e in state["evidence_registry"]])
        for claim in state["claims"]:
            emit(state.get("query_id"), {"type": "claim", "claim": claim})

        logger.info(
            "node_synthesize_complete",
            answer_length=len(state["final_answer"]),
            claims_count=len(state.get("claims", [])),
        )

    except Exception as e:
        logger.error("node_synthesize_error", error=str(e))
        state["error"] = f"Synthesis failed: {e}"
        state["status"] = "error"

    return state


async def baseline_answer_node(state: Dict[str, Any]) -> Dict[str, Any]:
    """Node 4b: the baseline fallback — mode A's retrieve-rerank-answer path, logged as such."""
    if state.get("status") == "error":
        return state
    question = state.get("working_question") or state["user_question"]
    emit(state.get("query_id"), {"type": "status", "status": "synthesizing"})
    try:
        result = await answer_baseline(question)
        answer = result.answer
        resolved = state.get("resolved_company")
        if resolved and resolved.get("ticker"):
            why = f" — {resolved['reason'].rstrip('.')}" if resolved.get("reason") else ""
            answer = f"Interpreting \"the company\" as {resolved['name']}{why}.\n\n{answer}"
        state["final_answer"] = with_coverage_note(answer, question, [m.get("document_id") for m in result.context_meta])
        state["claims"] = []
        state["evidence_registry"] = [
            EvidenceItem(evidence_id=f"E{i + 1}", document_id=m.get("document_id") or "",
                         section=m.get("section") or "", text=text, tool="vector",
                         sub_question_id="baseline").model_dump(exclude={"source_ref"})
            for i, (text, m) in enumerate(zip(result.contexts, result.context_meta))
        ]
        state["provenance_records"] = [
            SourceReference(source_type="text_chunk", document_id=m.get("document_id") or "").model_dump()
            for m in result.context_meta
        ]
        state.setdefault("tool_history", []).append({
            "sub_question_id": "SQ-baseline", "question": question, "tool": ToolName.VECTOR_SEARCH.value,
            # a first choice only when it replaced decomposition; after GRACE ran it is a fallback
            "attempt": 1 if state.get("answer_path") == "baseline" else "baseline_fallback",
            "status": "completed", "path": state.get("answer_path"),
            "source_refs_count": len(result.contexts), "latency_ms": result.latency_s * 1000,
        })
        state["status"] = "done"
        logger.info("baseline_answer_complete", path=state.get("answer_path"), reason=state.get("fallback_reason"),
                    contexts=len(result.contexts))
    except Exception as e:
        logger.error("baseline_answer_error", error=str(e))
        state["error"] = f"Baseline answer failed: {e}"
        state["status"] = "error"
    return state


def _after_decompose(state: Dict[str, Any]) -> str:
    return "baseline" if state.get("answer_path") == "baseline" and state.get("status") != "error" else "execute"


def _after_synthesize(state: Dict[str, Any]) -> str:
    return "baseline" if state.get("answer_path") == "baseline_fallback" and state.get("status") != "error" \
        else "end"


# ── Build the LangGraph ──────────────────────────────────────────────────────

def build_orchestrator_graph() -> StateGraph:
    """Build the LangGraph StateGraph for query orchestration.

    Graph structure:
        fetch_schema → decompose → execute → synthesize → END
                          │                         └─(no verified claim)─→ baseline_answer → END
                          └─(single-company text question, if enabled)─→ baseline_answer → END
    """
    graph = StateGraph(dict)

    # Add nodes
    graph.add_node("fetch_schema", fetch_schema_node)
    graph.add_node("decompose", decompose_node)
    graph.add_node("execute", execute_subquestions_node)
    graph.add_node("synthesize", synthesize_node)
    graph.add_node("baseline_answer", baseline_answer_node)

    graph.set_entry_point("fetch_schema")
    graph.add_edge("fetch_schema", "decompose")
    graph.add_conditional_edges("decompose", _after_decompose, {"baseline": "baseline_answer", "execute": "execute"})
    graph.add_edge("execute", "synthesize")
    graph.add_conditional_edges("synthesize", _after_synthesize, {"baseline": "baseline_answer", "end": END})
    graph.add_edge("baseline_answer", END)

    return graph


def compile_orchestrator():
    """Compile the orchestrator graph into a runnable."""
    graph = build_orchestrator_graph()
    return graph.compile()


# ── High-Level API ───────────────────────────────────────────────────────────

async def run_agent(question: str, query_id: Optional[str] = None) -> AgentState:
    """Run the full agentic pipeline for a user question.

    This is the main entry point. Creates initial state, runs
    the LangGraph, and returns the final AgentState.

    Args:
        question: The user's question
        query_id: Optional pre-assigned ID (the API assigns one up front so
            live events can be routed before the run finishes)

    Returns:
        Final AgentState with answer, evidence, and provenance
    """
    logger.info("agent_run_start", question=question[:100])

    # Create initial state
    initial_state = (
        AgentState(user_question=question, query_id=query_id)
        if query_id
        else AgentState(user_question=question)
    )
    state_dict = _state_to_dict(initial_state)

    # Compile and run the graph
    app = compile_orchestrator()
    final_state_dict = await app.ainvoke(state_dict)

    # Convert back to AgentState
    # Clean up internal keys
    final_state_dict.pop("_schema_text", None)
    final_state_dict.pop("_evidence_sq_ids", None)
    final_state = _dict_to_state(final_state_dict)

    logger.info(
        "agent_run_complete",
        query_id=final_state.query_id,
        status=final_state.status,
        sub_questions=len(final_state.sub_questions),
        evidence_items=len(final_state.evidence),
        answer_length=len(final_state.final_answer),
    )

    return final_state
