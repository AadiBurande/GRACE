"""
Integration tests for the live query API (Phase 7B).

Exercises the real FastAPI routes (app.api.routes_query) and run manager
(app.api.query_runs) end to end — submit, background execution, SSE
stream, polling events, persistence, sources and trace — with the agent
replaced by a scripted stub that emits the same events the orchestrator
does. No Ollama, Neo4j or ChromaDB needed.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List, Optional

import httpx
import pytest
from fastapi import FastAPI

from app.agents.events import emit
from app.api import query_runs
from app.api.routes_query import router as query_router
from app.models.retrieval import AgentState


# ── Fixtures ─────────────────────────────────────────────────────────────────

SUB_QUESTION = {
    "id": "SQ-1",
    "question": "Who competes with NVIDIA?",
    "preferred_tool": "vector",
    "dependencies": [],
    "order": 0,
    "status": "pending",
}

EVIDENCE_REGISTRY = [
    {
        "evidence_id": "E1",
        "chunk_id": "CH-1",
        "document_id": "DOC-NVDA-10-K-2025",
        "section": "Item 1 Business",
        "page_start": 11,
        "page_end": 24,
        "filing_type": "10-K",
        "similarity": 0.71,
        "tool": "vector",
        "text": "Our competitors include AMD and Intel.",
        "sub_question_id": "SQ-1",
        "cypher": "",
        "asset_id": "",
    },
    {
        "evidence_id": "E2",
        "document_id": "Knowledge Graph",
        "section": "Knowledge graph query",
        "tool": "graph",
        "text": "1. company: NVIDIA Corporation, competitor: AMD\n2. company: NVIDIA Corporation, competitor: Intel",
        "sub_question_id": "SQ-1",
        "cypher": "MATCH (c:Company)-[:COMPETITOR_OF]->(x) RETURN c.name AS company, x.name AS competitor",
        "asset_id": "",
    },
]

CLAIM = {
    "claim": "NVIDIA names AMD and Intel as competitors.",
    "source_ids": ["E1: DOC-NVDA-10-K-2025, Item 1 Business, p.11-24"],
    "evidence_ids": ["E1", "E2"],
    "confidence": 0.71,
    "verified": True,
}


class StubAgent:
    """Scripted stand-in for run_agent that emits real-shaped events.

    If `gate` is set, the run pauses mid-execution until the test releases it.
    """

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.gate: Optional[asyncio.Event] = None
        self.started: List[str] = []

    async def __call__(self, question: str, query_id: Optional[str] = None) -> AgentState:
        self.started.append(query_id or "")
        emit(query_id, {"type": "status", "status": "decomposing"})
        emit(query_id, {"type": "decomposition", "sub_questions": [SUB_QUESTION]})
        emit(query_id, {"type": "tool_call", "sub_question_id": "SQ-1", "tool": "vector", "status": "running"})
        if self.gate is not None:
            await self.gate.wait()
        if self.fail:
            raise RuntimeError("Ollama unreachable")
        emit(query_id, {"type": "tool_call", "sub_question_id": "SQ-1", "tool": "vector",
                        "status": "done", "latency_ms": 12.0, "raw_confidence": 0.71})
        emit(query_id, {"type": "confidence", "sub_question_id": "SQ-1", "score": 0.8,
                        "state": "verified", "justification": "Names the competitors."})
        emit(query_id, {"type": "claim", "claim": CLAIM})
        return AgentState(
            query_id=query_id or "Q-x",
            user_question=question,
            status="done",
            final_answer="NVIDIA names AMD and Intel as competitors.",
            claims=[CLAIM],
            evidence_registry=EVIDENCE_REGISTRY,
            tool_history=[{"sub_question_id": "SQ-1", "tool": "vector", "latency_ms": 12.0}],
        )


@pytest.fixture
def stub_agent(monkeypatch, tmp_path) -> StubAgent:
    agent = StubAgent()
    monkeypatch.setattr(query_runs, "run_agent", agent)
    monkeypatch.setattr(query_runs.settings, "data_dir", str(tmp_path))
    # Fresh registry per test (each test runs in its own event loop)
    query_runs._runs.clear()
    monkeypatch.setattr(query_runs, "_run_lock", None)
    return agent


@pytest.fixture
async def client(stub_agent):
    app = FastAPI()
    app.include_router(query_router)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def _submit(client: httpx.AsyncClient, question: str = "Who competes with NVIDIA?") -> str:
    res = await client.post("/query", json={"question": question})
    assert res.status_code == 202, res.text
    return res.json()["query_id"]


async def _wait_finished(query_id: str, timeout: float = 5.0) -> query_runs.QueryRun:
    for _ in range(int(timeout / 0.02)):
        run = query_runs.get_run(query_id)
        if run is not None and run.finished:
            return run
        await asyncio.sleep(0.02)
    raise AssertionError(f"run {query_id} did not finish within {timeout}s")


def _parse_sse(body: str) -> List[Dict[str, Any]]:
    events = []
    for block in body.split("\n\n"):
        data_lines = [line[6:] for line in block.split("\n") if line.startswith("data: ")]
        if data_lines:
            events.append(json.loads("\n".join(data_lines)))
    return events


# ── Submit ───────────────────────────────────────────────────────────────────

class TestSubmit:
    async def test_returns_immediately_with_query_id(self, client, stub_agent):
        stub_agent.gate = asyncio.Event()  # agent never finishes during this call
        res = await client.post("/query", json={"question": "Who competes with NVIDIA?"})
        assert res.status_code == 202
        body = res.json()
        assert body["query_id"].startswith("Q-")
        assert body["status"] == "queued"
        assert body["stream_url"] == f"/query/{body['query_id']}/stream"
        stub_agent.gate.set()
        await _wait_finished(body["query_id"])

    async def test_rejects_too_short_question(self, client):
        res = await client.post("/query", json={"question": "hi"})
        assert res.status_code == 422


# ── Event log & polling fallback ─────────────────────────────────────────────

class TestEvents:
    async def test_full_event_sequence_is_numbered_and_ends_with_done(self, client):
        qid = await _submit(client)
        await _wait_finished(qid)

        res = await client.get(f"/query/{qid}/events")
        body = res.json()
        assert body["finished"] is True
        assert body["status"] == "done"
        types = [e["type"] for e in body["events"]]
        assert types[0] == "status" and body["events"][0]["status"] == "queued"
        assert types[-1] == "done"
        assert "decomposition" in types and "claim" in types
        assert [e["seq"] for e in body["events"]] == list(range(1, len(types) + 1))
        assert body["events"][-1]["claims"][0]["evidence_ids"] == ["E1", "E2"]

    async def test_after_returns_only_newer_events(self, client):
        qid = await _submit(client)
        await _wait_finished(qid)
        all_events = (await client.get(f"/query/{qid}/events")).json()["events"]
        tail = (await client.get(f"/query/{qid}/events?after=3")).json()["events"]
        assert [e["seq"] for e in tail] == [e["seq"] for e in all_events[3:]]

    async def test_in_progress_query_reports_status(self, client, stub_agent):
        stub_agent.gate = asyncio.Event()
        qid = await _submit(client)
        for _ in range(100):  # let the stub reach its gate
            await asyncio.sleep(0.01)
            if len(query_runs.get_run(qid).events) >= 4:
                break

        res = (await client.get(f"/query/{qid}")).json()
        assert res["finished"] is False
        assert res["status"] == "decomposing"
        # Trace and sources only exist once the run is finished
        assert (await client.get(f"/query/{qid}/trace")).status_code == 409
        assert (await client.get(f"/query/{qid}/sources")).status_code == 409

        stub_agent.gate.set()
        await _wait_finished(qid)
        assert (await client.get(f"/query/{qid}")).json()["finished"] is True


# ── SSE stream ───────────────────────────────────────────────────────────────

class TestStream:
    async def test_stream_delivers_every_event_with_ids(self, client):
        qid = await _submit(client)
        res = await client.get(f"/query/{qid}/stream")
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/event-stream")
        assert res.text.startswith("retry: 2000")
        events = _parse_sse(res.text)
        assert events[-1]["type"] == "done"
        # Every data line is preceded by an id line equal to its seq
        for event in events:
            assert f"id: {event['seq']}\ndata: " in res.text

    async def test_last_event_id_resumes_after_that_event(self, client):
        qid = await _submit(client)
        await _wait_finished(qid)
        res = await client.get(f"/query/{qid}/stream", headers={"Last-Event-ID": "4"})
        seqs = [e["seq"] for e in _parse_sse(res.text)]
        assert seqs and seqs[0] == 5

    async def test_stream_waits_for_live_events(self, client, stub_agent):
        """Subscribing before the run finishes still yields the complete sequence."""
        stub_agent.gate = asyncio.Event()
        qid = await _submit(client)

        async def release_later():
            await asyncio.sleep(0.2)
            stub_agent.gate.set()

        releaser = asyncio.create_task(release_later())
        res = await client.get(f"/query/{qid}/stream")
        await releaser
        types = [e["type"] for e in _parse_sse(res.text)]
        assert types[0] == "status" and types[-1] == "done"
        assert "confidence" in types


# ── Failures ─────────────────────────────────────────────────────────────────

class TestFailures:
    async def test_agent_exception_becomes_error_event(self, client, stub_agent):
        stub_agent.fail = True
        qid = await _submit(client)
        run = await _wait_finished(qid)
        assert run.status == "error"
        last = run.events[-1]
        assert last["type"] == "error"
        assert "Ollama unreachable" in last["message"]
        # No final state → no trace or sources, but the event log is still readable
        assert (await client.get(f"/query/{qid}/sources")).status_code == 409
        assert (await client.get(f"/query/{qid}/events")).json()["finished"] is True

    @pytest.mark.parametrize("path", ["", "/events", "/stream", "/trace", "/sources"])
    async def test_unknown_query_is_404(self, client, path):
        res = await client.get(f"/query/Q-doesnotexist{path}")
        assert res.status_code == 404

    def test_path_like_ids_are_never_read_from_disk(self, stub_agent):
        for bad in ["../secrets", "..\\x", "Q-1.json", "C:evil"]:
            assert query_runs.get_run(bad) is None


# ── Results ──────────────────────────────────────────────────────────────────

class TestResults:
    async def test_sources_resolve_claim_evidence_ids(self, client):
        qid = await _submit(client)
        await _wait_finished(qid)
        body = (await client.get(f"/query/{qid}/sources")).json()
        records = {r["source_id"]: r for r in body["records"]}
        assert set(CLAIM["evidence_ids"]) <= set(records)

        chunk = records["E1"]
        assert chunk["source_type"] == "text_chunk"
        assert chunk["page"] == 11 and chunk["page_end"] == 24
        assert chunk["text"].startswith("Our competitors")
        assert chunk["sub_question_id"] == "SQ-1"

        graph = records["E2"]
        assert graph["source_type"] == "graph_relationship"
        assert graph["relationship"] == "COMPETITOR_OF"
        assert graph["node_ids"] == ["NVIDIA Corporation", "AMD"]
        assert len(graph["rows"]) == 2

    async def test_trace_reports_decomposition_and_tool_history(self, client):
        qid = await _submit(client)
        await _wait_finished(qid)
        trace = (await client.get(f"/query/{qid}/trace")).json()
        assert trace["query_id"] == qid
        assert trace["tool_history"][0]["tool"] == "vector"
        assert trace["claims_count"] == 1

    async def test_finished_run_survives_restart(self, client, tmp_path):
        qid = await _submit(client)
        await _wait_finished(qid)
        assert (tmp_path / "query_runs" / f"{qid}.json").exists()

        query_runs._runs.clear()  # simulate a backend restart
        res = await client.get(f"/query/{qid}")
        assert res.status_code == 200
        assert res.json()["final_answer"].startswith("NVIDIA names")
        events = (await client.get(f"/query/{qid}/events")).json()["events"]
        assert events[-1]["type"] == "done"


# ── Scheduling ───────────────────────────────────────────────────────────────

class TestScheduling:
    async def test_runs_execute_one_at_a_time(self, client, stub_agent):
        stub_agent.gate = asyncio.Event()
        first = await _submit(client, "First question about NVIDIA?")
        second = await _submit(client, "Second question about AMD?")
        await asyncio.sleep(0.1)

        assert stub_agent.started == [first]  # second waits for the lock
        assert query_runs.get_run(second).status == "queued"

        stub_agent.gate.set()
        await _wait_finished(first)
        await _wait_finished(second)
        assert stub_agent.started == [first, second]
