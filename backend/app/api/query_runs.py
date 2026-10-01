"""
Query run manager — background agent runs with a replayable event log.

POST /query creates a QueryRun and returns its ID immediately; the agent
runs as a background task. Every event the orchestrator emits is appended
to the run's log with a sequence number (seq), so:

- SSE subscribers stream events live and can resume after a drop
  (Last-Event-ID / ?after=seq),
- the polling fallback (GET /query/{id}/events?after=seq) sees the exact
  same events,
- a finished run is saved to data/query_runs/{id}.json and survives a
  backend restart.

Runs execute one at a time: a single local Ollama model on a 6 GB GPU
serves one request at a time, so parallel runs would only queue inside
Ollama and time out. Queued runs report status "queued".
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from app.agents.events import register_sink, unregister_sink
from app.agents.orchestrator import run_agent
from app.config.settings import settings
from app.utils.ids import generate_id
from app.utils.logging import get_logger

logger = get_logger(__name__)

# How long a waiting subscriber blocks before the caller sends a keep-alive
WAIT_TIMEOUT_S = 15.0


class QueryRun:
    """One query's lifecycle: status, event log, and final state."""

    def __init__(self, query_id: str, question: str) -> None:
        self.query_id = query_id
        self.question = question
        self.status = "queued"
        self.events: List[Dict[str, Any]] = []
        self.state: Optional[Dict[str, Any]] = None
        self.finished = False
        self.created_at = datetime.now(timezone.utc).isoformat()
        self._changed = asyncio.Event()

    # ── Publishing ────────────────────────────────────────────────────

    def publish(self, event: Dict[str, Any]) -> None:
        """Append an event and wake any waiting subscribers."""
        stamped = {**event, "seq": len(self.events) + 1}
        self.events.append(stamped)
        if event.get("type") == "status" and event.get("status"):
            self.status = str(event["status"])
        self._wake()

    def finish(self) -> None:
        self.finished = True
        self._wake()

    def _wake(self) -> None:
        changed, self._changed = self._changed, asyncio.Event()
        changed.set()

    # ── Subscribing ───────────────────────────────────────────────────

    async def wait_for_events(self, after: int, timeout: float = WAIT_TIMEOUT_S) -> List[Dict[str, Any]]:
        """Return events with seq > after, waiting up to timeout for new ones."""
        if len(self.events) <= after and not self.finished:
            changed = self._changed
            try:
                await asyncio.wait_for(changed.wait(), timeout)
            except asyncio.TimeoutError:
                pass
        return self.events[after:]

    # ── Serialization ─────────────────────────────────────────────────

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query_id": self.query_id,
            "question": self.question,
            "status": self.status,
            "created_at": self.created_at,
            "finished": self.finished,
            "events": self.events,
            "state": self.state,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "QueryRun":
        run = cls(data["query_id"], data.get("question", ""))
        run.status = data.get("status", "done")
        run.created_at = data.get("created_at", run.created_at)
        run.events = data.get("events", [])
        run.state = data.get("state")
        run.finished = True
        return run


# ── Registry ──────────────────────────────────────────────────────────

_runs: Dict[str, QueryRun] = {}
_tasks: Set[asyncio.Task] = set()  # strong refs so background tasks aren't GC'd
_run_lock: Optional[asyncio.Lock] = None


def _runs_dir() -> Path:
    path = settings.data_path / "query_runs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _save(run: QueryRun) -> None:
    try:
        (_runs_dir() / f"{run.query_id}.json").write_text(
            json.dumps(run.to_dict(), default=str), encoding="utf-8"
        )
    except OSError as e:
        logger.error("query_run_save_failed", query_id=run.query_id, error=str(e))


def get_run(query_id: str) -> Optional[QueryRun]:
    """Look up a run in memory, falling back to a saved run on disk."""
    run = _runs.get(query_id)
    if run is not None:
        return run
    # Only plain IDs map to files — never let a path through
    if not query_id or any(c in query_id for c in "/\\.:"):
        return None
    path = _runs_dir() / f"{query_id}.json"
    if not path.exists():
        return None
    try:
        run = QueryRun.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, KeyError) as e:
        logger.error("query_run_load_failed", query_id=query_id, error=str(e))
        return None
    _runs[query_id] = run
    return run


def start_run(question: str) -> QueryRun:
    """Create a run and schedule the agent in the background."""
    global _run_lock
    if _run_lock is None:
        _run_lock = asyncio.Lock()

    run = QueryRun(generate_id("Q"), question)
    _runs[run.query_id] = run
    run.publish({"type": "status", "status": "queued", "question": question})

    task = asyncio.create_task(_execute(run, _run_lock))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    logger.info("query_run_started", query_id=run.query_id, question=question[:80])
    return run


async def _execute(run: QueryRun, lock: asyncio.Lock) -> None:
    async with lock:
        register_sink(run.query_id, run.publish)
        try:
            state = await run_agent(run.question, query_id=run.query_id)
            run.state = state.model_dump(mode="json")
            if state.status == "error":
                run.publish({"type": "error", "message": state.error or "The agent run failed."})
                run.status = "error"
            else:
                run.publish({
                    "type": "done",
                    "final_answer": state.final_answer,
                    "claims": state.claims,
                })
                run.status = "done"
        except Exception as e:
            logger.error("query_run_failed", query_id=run.query_id, error=str(e))
            run.publish({"type": "error", "message": f"The agent run failed: {e}"})
            run.status = "error"
        finally:
            unregister_sink(run.query_id)
            run.finish()
            _save(run)
            logger.info("query_run_finished", query_id=run.query_id, status=run.status)
