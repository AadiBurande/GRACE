"""
Query routes — query submission, live streaming, and results.

Phase 1: /test-llm endpoint for Ollama round-trip verification.
Phase 7B: POST /query returns a query_id immediately and the agent runs in
the background (app.api.query_runs). Progress streams live over SSE
(GET /query/{id}/stream); GET /query/{id}/events is the polling fallback
over the same event log.
"""

from __future__ import annotations

import json
from typing import Any, AsyncGenerator, Dict

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.query_runs import QueryRun, get_run, start_run
from app.llm.provider import get_llm_provider
from app.provenance.tracker import build_source_records
from app.utils.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(tags=["query"])


# --- Phase 1: LLM test endpoint ---

class TestLLMRequest(BaseModel):
    """Request body for the /test-llm endpoint."""
    prompt: str = Field(
        default="What is Retrieval-Augmented Generation? Answer in one sentence.",
        description="Prompt to send to the LLM",
    )
    system_prompt: str = Field(
        default="You are a helpful AI assistant. Be concise.",
        description="Optional system prompt",
    )


class TestLLMResponse(BaseModel):
    """Response from the /test-llm endpoint."""
    provider: str
    model: str
    prompt: str
    response: str
    status: str = "success"


@router.post("/test-llm", response_model=TestLLMResponse)
async def test_llm(request: TestLLMRequest) -> TestLLMResponse:
    """Round-trip a real LLM completion for infrastructure verification.

    This endpoint exists for Phase 1 acceptance testing — it confirms
    the configured LLM provider is reachable and generating real
    completions, not just returning a health status.
    """
    logger.info("test_llm_requested", prompt_length=len(request.prompt))

    try:
        llm = get_llm_provider()
        response_text = await llm.generate(
            prompt=request.prompt,
            system_prompt=request.system_prompt,
        )

        return TestLLMResponse(
            provider=llm.provider_name,
            model=getattr(llm, "model", "unknown"),
            prompt=request.prompt,
            response=response_text,
        )

    except ConnectionError as e:
        logger.error("test_llm_connection_error", error=str(e))
        raise HTTPException(
            status_code=503,
            detail=str(e),
        )
    except Exception as e:
        logger.error("test_llm_error", error=str(e))
        raise HTTPException(
            status_code=500,
            detail=f"LLM generation failed: {e}",
        )


# --- Phase 7B: Query endpoints ---

class QueryRequest(BaseModel):
    """Request body for submitting a query."""
    question: str = Field(..., min_length=5, description="The user's question")


class QuerySubmitResponse(BaseModel):
    """Returned immediately — the agent keeps running in the background."""
    query_id: str
    status: str
    stream_url: str


def _require_run(query_id: str) -> QueryRun:
    run = get_run(query_id)
    if run is None:
        raise HTTPException(
            status_code=404,
            detail=f"Query {query_id} not found. Submit a query first via POST /query.",
        )
    return run


def _require_finished_state(query_id: str) -> Dict[str, Any]:
    run = _require_run(query_id)
    if not run.finished:
        raise HTTPException(status_code=409, detail=f"Query {query_id} is still running.")
    if run.state is None:
        raise HTTPException(status_code=409, detail=f"Query {query_id} failed before producing a result.")
    return run.state


@router.post("/query", response_model=QuerySubmitResponse, status_code=202)
async def submit_query(request: QueryRequest) -> QuerySubmitResponse:
    """Start an agentic query and return its ID immediately.

    The pipeline (schema fetch → decomposition → tool execution with
    escalation → synthesis) runs in the background. Follow it live on
    GET /query/{id}/stream.
    """
    logger.info("query_submitted", question=request.question[:80])
    run = start_run(request.question)
    return QuerySubmitResponse(
        query_id=run.query_id,
        status=run.status,
        stream_url=f"/query/{run.query_id}/stream",
    )


@router.get("/query/{query_id}")
async def get_query_result(query_id: str) -> Dict[str, Any]:
    """Full result for a finished query, or its progress while running."""
    run = _require_run(query_id)
    if run.finished and run.state is not None:
        return {**run.state, "status": run.status, "finished": True}
    return {
        "query_id": run.query_id,
        "user_question": run.question,
        "status": run.status,
        "finished": run.finished,
        "events_count": len(run.events),
    }


@router.get("/query/{query_id}/events")
async def get_query_events(
    query_id: str,
    after: int = Query(0, ge=0, description="Return events with seq greater than this"),
) -> Dict[str, Any]:
    """Polling fallback: the same events the SSE stream carries, from seq > after."""
    run = _require_run(query_id)
    return {
        "query_id": query_id,
        "status": run.status,
        "finished": run.finished,
        "events": run.events[after:],
    }


@router.get("/query/{query_id}/stream")
async def stream_query(
    query_id: str,
    request: Request,
    after: int = Query(0, ge=0, description="Resume after this event seq"),
) -> StreamingResponse:
    """SSE stream of live agent events as the graph executes.

    Each message is one JSON event (see app/agents/events.py) with an
    `id:` line equal to its seq, so a reconnecting EventSource resumes
    via Last-Event-ID. The stream ends after the final done/error event.
    """
    run = _require_run(query_id)
    last_event_id = request.headers.get("last-event-id")
    start = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    async def event_generator() -> AsyncGenerator[str, None]:
        cursor = start
        # Ask the browser to wait 2s before any automatic reconnect
        yield "retry: 2000\n\n"
        while True:
            if await request.is_disconnected():
                break
            events = await run.wait_for_events(cursor)
            if not events:
                if run.finished:
                    break
                yield ": keep-alive\n\n"
                continue
            for event in events:
                cursor = event["seq"]
                yield f"id: {cursor}\ndata: {json.dumps(event, default=str)}\n\n"
            if run.finished and cursor >= len(run.events):
                break

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/query/{query_id}/trace")
async def get_query_trace(query_id: str) -> Dict[str, Any]:
    """Raw trace log for a finished query (ground truth, not UI-shaped).

    Shows the schema used, the decomposition, every tool call with
    latencies and confidence, and the escalation events.
    """
    state = _require_finished_state(query_id)
    schema = state.get("graph_schema") or {}

    return {
        "query_id": query_id,
        "user_question": state.get("user_question", ""),
        "status": state.get("status", ""),
        "graph_schema_summary": {
            "node_labels": schema.get("node_labels", []),
            "relationship_types": schema.get("relationship_types", []),
            "connection_patterns_count": len(schema.get("connection_patterns", [])),
        },
        "decomposition": [
            {
                "id": sq.get("id"),
                "question": sq.get("question"),
                "preferred_tool": sq.get("preferred_tool"),
                "dependencies": sq.get("dependencies", []),
                "order": sq.get("order"),
                "status": sq.get("status"),
            }
            for sq in state.get("sub_questions", [])
        ],
        "tool_history": state.get("tool_history", []),
        "confidence_scores": state.get("confidence_scores", {}),
        "escalation_events": state.get("escalation_events", []),
        "provenance_records_count": len(state.get("provenance_records", [])),
        "claims_count": len(state.get("claims", [])),
    }


@router.get("/query/{query_id}/sources")
async def get_query_sources(query_id: str) -> Dict[str, Any]:
    """Resolved source records for the Evidence Drawer.

    One record per citable evidence item (E1, E2, …); claims reference
    them through their evidence_ids.
    """
    state = _require_finished_state(query_id)
    records = build_source_records(state.get("evidence_registry", []))
    return {
        "query_id": query_id,
        "records": records,
        "claims": state.get("claims", []),
        "total_sources": len(records),
    }
