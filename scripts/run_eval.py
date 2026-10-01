"""
Phase 7: Evaluation Harness for the GRACE GraphRAG pipeline.

Runs a batch of queries from eval/golden.jsonl and evaluates:
  - Retrieval quality (entity and topic recall from evidence)
  - Answer quality (via LLM-as-a-judge using local Ollama model)
  - Latency, token usage, and tool utilization metrics

Usage:
    # Full evaluation (retrieval + synthesis + LLM judge):
    poetry run python ../scripts/run_eval.py

    # Retrieval-only (fast, no synthesis LLM call):
    poetry run python ../scripts/run_eval.py --retrieval-only

    # Limit to first N questions:
    poetry run python ../scripts/run_eval.py --limit 5

    # Filter by query type:
    poetry run python ../scripts/run_eval.py --type narrative_risk

    # Save results to a custom output file:
    poetry run python ../scripts/run_eval.py --output my_eval.json

    # Verbose mode (shows per-question details):
    poetry run python ../scripts/run_eval.py --verbose

Outputs:
    - Console summary with per-category metrics table
    - JSON report saved to backend/eval/results/<timestamp>_eval.json
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# ── Path setup ────────────────────────────────────────────────────────────────
_SCRIPTS_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPTS_DIR.parent
_BACKEND_DIR = _REPO_ROOT / "backend"
sys.path.insert(0, str(_BACKEND_DIR))

from app.agents.orchestrator import run_agent
from app.graph.neo4j_client import neo4j_client
from app.llm.provider import get_llm_provider
from app.models.retrieval import AgentState
from app.utils.logging import setup_logging
from app.vector.chroma_client import chroma_client


# ── Constants ─────────────────────────────────────────────────────────────────
_GOLDEN_PATH = _BACKEND_DIR / "eval" / "golden.jsonl"
_RESULTS_DIR = _BACKEND_DIR / "eval" / "results"
_JUDGE_MAX_TOKENS = 256
_JUDGE_TEMPERATURE = 0.0

_JUDGE_SYSTEM_PROMPT = (
    "You are a strict, impartial evaluator of AI-generated answers to financial research questions. "
    "Your job is to score the answer on three dimensions. "
    "Be calibrated — a truly excellent, complete, specific answer earns 1.0. A vague or only partially "
    "correct answer earns 0.4-0.6. An irrelevant or empty answer earns 0.0-0.2."
)


# ── Argument parsing ──────────────────────────────────────────────────────────

def _parse_args() -> Dict[str, Any]:
    args = sys.argv[1:]
    result: Dict[str, Any] = {
        "retrieval_only": "--retrieval-only" in args,
        "verbose": "--verbose" in args or "-v" in args,
        "limit": None,
        "query_type": None,
        "output": None,
    }
    for i, arg in enumerate(args):
        if arg == "--limit" and i + 1 < len(args):
            result["limit"] = int(args[i + 1])
        elif arg.startswith("--limit="):
            result["limit"] = int(arg.split("=", 1)[1])
        elif arg == "--type" and i + 1 < len(args):
            result["query_type"] = args[i + 1]
        elif arg.startswith("--type="):
            result["query_type"] = arg.split("=", 1)[1]
        elif arg == "--output" and i + 1 < len(args):
            result["output"] = args[i + 1]
        elif arg.startswith("--output="):
            result["output"] = arg.split("=", 1)[1]
    return result


# ── Golden dataset loading ────────────────────────────────────────────────────

def load_golden(
    limit: Optional[int] = None,
    query_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Load and optionally filter the golden.jsonl dataset."""
    if not _GOLDEN_PATH.exists():
        raise FileNotFoundError(f"Golden dataset not found at {_GOLDEN_PATH}")

    entries = []
    with _GOLDEN_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                entry = json.loads(line)
                if query_type and entry.get("query_type") != query_type:
                    continue
                entries.append(entry)
                if limit and len(entries) >= limit:
                    break
    return entries


# ── Retrieval evaluation ──────────────────────────────────────────────────────

def _extract_all_text(state: AgentState) -> str:
    """Concatenate all evidence content for keyword search."""
    parts = []
    for ev in state.evidence:
        parts.append(ev.content or "")
    parts.append(state.final_answer or "")
    return "\n".join(parts).lower()


def _compute_retrieval_recall(
    state: AgentState,
    expected_topics: List[str],
    expected_entities: List[str],
) -> Dict[str, Any]:
    """Check how many expected topics and entities appear in retrieved evidence."""
    all_text = _extract_all_text(state)

    found_topics = [t for t in expected_topics if t.lower() in all_text]
    found_entities = [e for e in expected_entities if e.lower() in all_text]

    topic_recall = len(found_topics) / len(expected_topics) if expected_topics else 1.0
    entity_recall = len(found_entities) / len(expected_entities) if expected_entities else 1.0

    return {
        "topic_recall": round(topic_recall, 3),
        "entity_recall": round(entity_recall, 3),
        "found_topics": found_topics,
        "missing_topics": [t for t in expected_topics if t not in found_topics],
        "found_entities": found_entities,
        "missing_entities": [e for e in expected_entities if e not in found_entities],
    }


def _compute_tool_utilization(state: AgentState) -> Dict[str, Any]:
    """Count how many tool calls went to vector vs graph vs vision."""
    counts: Dict[str, int] = {"vector": 0, "graph": 0, "vision": 0, "other": 0}
    for call in state.tool_history:
        tool = call.get("tool", "other")
        counts[tool] = counts.get(tool, 0) + 1

    total = sum(counts.values()) or 1
    return {
        "tool_counts": dict(counts),
        "graph_utilization": round(counts.get("graph", 0) / total, 3),
        "vector_utilization": round(counts.get("vector", 0) / total, 3),
        "total_tool_calls": total,
        "escalations": len(state.escalation_events),
    }


# ── LLM-as-a-judge evaluation ─────────────────────────────────────────────────

async def _judge_answer(
    query: str,
    answer: str,
    expected_topics: List[str],
    expected_entities: List[str],
) -> Dict[str, Any]:
    """Use the local Ollama model to judge answer quality on 3 dimensions."""
    if not answer or answer.strip() == "":
        return {
            "completeness": 0.0,
            "accuracy": 0.0,
            "hallucination_risk": 1.0,
            "overall": 0.0,
            "justification": "Answer is empty.",
            "judge_error": None,
        }

    topics_str = ", ".join(expected_topics) if expected_topics else "N/A"
    entities_str = ", ".join(expected_entities) if expected_entities else "N/A"

    prompt = f"""Evaluate this answer to a financial research question.

Question: {query}
Expected topics to cover: {topics_str}
Expected named entities to mention: {entities_str}

Answer:
{answer[:1500]}

Score 0.0-1.0 on each dimension:
- completeness: Does the answer address all key aspects of the question?
- accuracy: Are the stated facts plausible and consistent with the question domain?
- hallucination_risk: 0.0 = clearly grounded with citations, 1.0 = unsupported fabrications.

Also write one sentence justification.

Respond with ONLY valid JSON:
```json
{{
  "completeness": 0.75,
  "accuracy": 0.80,
  "hallucination_risk": 0.15,
  "overall": 0.78,
  "justification": "The answer covers supply chain risks but omits specific supplier names."
}}
```"""

    try:
        from pydantic import BaseModel, Field as PField

        class _JudgeScore(BaseModel):
            completeness: float = PField(ge=0.0, le=1.0)
            accuracy: float = PField(ge=0.0, le=1.0)
            hallucination_risk: float = PField(ge=0.0, le=1.0)
            overall: float = PField(ge=0.0, le=1.0)
            justification: str

        llm = get_llm_provider()
        result = await llm.generate_structured(
            prompt=prompt,
            output_model=_JudgeScore,
            system_prompt=_JUDGE_SYSTEM_PROMPT,
            temperature=_JUDGE_TEMPERATURE,
            max_tokens=_JUDGE_MAX_TOKENS,
        )
        return {
            "completeness": result.completeness,
            "accuracy": result.accuracy,
            "hallucination_risk": result.hallucination_risk,
            "overall": result.overall,
            "justification": result.justification,
            "judge_error": None,
        }
    except Exception as e:
        return {
            "completeness": 0.0,
            "accuracy": 0.0,
            "hallucination_risk": 0.5,
            "overall": 0.0,
            "justification": f"Judge failed: {e}",
            "judge_error": str(e),
        }


# ── Per-question evaluation ───────────────────────────────────────────────────

async def evaluate_question(
    entry: Dict[str, Any],
    retrieval_only: bool = False,
    verbose: bool = False,
) -> Dict[str, Any]:
    """Run the pipeline on one golden question and compute metrics."""
    query = entry["query"]
    expected_topics = entry.get("expected_topics", [])
    expected_entities = entry.get("expected_entities", [])
    query_type = entry.get("query_type", "unknown")
    difficulty = entry.get("difficulty", "unknown")

    if verbose:
        print(f"\n  [Q] {query[:80]}...")

    start_time = time.time()
    error_msg = None
    state: Optional[AgentState] = None

    try:
        state = await run_agent(query)
    except Exception as e:
        error_msg = str(e)
        if verbose:
            print(f"  [ERROR] {e}")

    elapsed = time.time() - start_time

    if state is None:
        return {
            "query": query,
            "query_type": query_type,
            "difficulty": difficulty,
            "status": "error",
            "error": error_msg,
            "latency_s": round(elapsed, 2),
            "retrieval": {},
            "tool_utilization": {},
            "judge": {},
            "answer_length": 0,
            "claims_count": 0,
            "evidence_items": 0,
        }

    # Retrieval metrics
    retrieval = _compute_retrieval_recall(state, expected_topics, expected_entities)
    tool_util = _compute_tool_utilization(state)

    # Judge metrics (only in full mode)
    judge: Dict[str, Any] = {}
    if not retrieval_only and state.final_answer:
        judge = await _judge_answer(query, state.final_answer, expected_topics, expected_entities)

    if verbose:
        topic_r = retrieval.get("topic_recall", 0)
        entity_r = retrieval.get("entity_recall", 0)
        overall = judge.get("overall", "N/A")
        print(f"  [Topics recall={topic_r:.2f}] [Entities recall={entity_r:.2f}] "
              f"[Judge overall={overall}] [{elapsed:.1f}s]")
        if retrieval.get("missing_entities"):
            print(f"  [Missing entities] {retrieval['missing_entities']}")

    return {
        "query": query,
        "query_type": query_type,
        "difficulty": difficulty,
        "status": state.status,
        "error": state.error,
        "latency_s": round(elapsed, 2),
        "answer_length": len(state.final_answer),
        "claims_count": len(state.claims),
        "evidence_items": len(state.evidence),
        "sub_questions": len(state.sub_questions),
        "retrieval": retrieval,
        "tool_utilization": tool_util,
        "judge": judge,
        "final_answer": state.final_answer[:500] if state.final_answer else "",
    }


# ── Aggregate metrics ─────────────────────────────────────────────────────────

def _aggregate_results(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute aggregate metrics across all evaluated questions."""
    successful = [r for r in results if r["status"] not in ("error",)]
    failed = [r for r in results if r["status"] == "error"]

    def avg(key_path: List[str]) -> float:
        vals = []
        for r in successful:
            obj = r
            for k in key_path:
                obj = obj.get(k, {}) if isinstance(obj, dict) else {}
            if isinstance(obj, (int, float)):
                vals.append(obj)
        return round(sum(vals) / len(vals), 3) if vals else 0.0

    # By query type
    by_type: Dict[str, Dict[str, float]] = {}
    types = {r["query_type"] for r in results}
    for qt in sorted(types):
        qt_results = [r for r in successful if r["query_type"] == qt]
        if not qt_results:
            continue
        by_type[qt] = {
            "count": len(qt_results),
            "avg_topic_recall": round(sum(r["retrieval"].get("topic_recall", 0) for r in qt_results) / len(qt_results), 3),
            "avg_entity_recall": round(sum(r["retrieval"].get("entity_recall", 0) for r in qt_results) / len(qt_results), 3),
            "avg_judge_overall": round(sum(r["judge"].get("overall", 0) for r in qt_results) / len(qt_results), 3),
            "avg_latency_s": round(sum(r["latency_s"] for r in qt_results) / len(qt_results), 2),
        }

    return {
        "total_questions": len(results),
        "successful": len(successful),
        "failed": len(failed),
        "success_rate": round(len(successful) / len(results), 3) if results else 0.0,
        "avg_latency_s": avg(["latency_s"]),
        "avg_topic_recall": avg(["retrieval", "topic_recall"]),
        "avg_entity_recall": avg(["retrieval", "entity_recall"]),
        "avg_judge_overall": avg(["judge", "overall"]),
        "avg_judge_completeness": avg(["judge", "completeness"]),
        "avg_judge_accuracy": avg(["judge", "accuracy"]),
        "avg_hallucination_risk": avg(["judge", "hallucination_risk"]),
        "avg_graph_utilization": avg(["tool_utilization", "graph_utilization"]),
        "avg_tool_calls": avg(["tool_utilization", "total_tool_calls"]),
        "avg_claims_per_answer": avg(["claims_count"]),
        "avg_evidence_items": avg(["evidence_items"]),
        "by_query_type": by_type,
    }


# ── Console reporting ─────────────────────────────────────────────────────────

def _print_summary(agg: Dict[str, Any], retrieval_only: bool, elapsed_total: float) -> None:
    """Print a formatted evaluation summary to the console."""
    print("\n" + "=" * 70)
    print("  GRACE EVALUATION REPORT")
    print("=" * 70)
    print(f"  Mode:             {'Retrieval-only' if retrieval_only else 'Full (retrieval + judge)'}")
    print(f"  Total questions:  {agg['total_questions']}")
    print(f"  Successful:       {agg['successful']} ({agg['success_rate']:.0%})")
    print(f"  Failed:           {agg['failed']}")
    print(f"  Total wall time:  {elapsed_total:.1f}s")
    print()
    print("  RETRIEVAL METRICS")
    print(f"    Avg topic recall:   {agg['avg_topic_recall']:.3f}")
    print(f"    Avg entity recall:  {agg['avg_entity_recall']:.3f}")
    print(f"    Avg evidence items: {agg['avg_evidence_items']:.1f}")
    print()
    print("  TOOL UTILIZATION")
    print(f"    Avg tool calls:      {agg['avg_tool_calls']:.1f}")
    print(f"    Graph utilization:   {agg['avg_graph_utilization']:.0%}")
    print(f"    Vector utilization:  {1.0 - agg['avg_graph_utilization']:.0%}")
    print()
    if not retrieval_only:
        print("  ANSWER QUALITY (LLM Judge)")
        print(f"    Avg overall:         {agg['avg_judge_overall']:.3f}")
        print(f"    Avg completeness:    {agg['avg_judge_completeness']:.3f}")
        print(f"    Avg accuracy:        {agg['avg_judge_accuracy']:.3f}")
        print(f"    Avg hallucination ↓: {agg['avg_hallucination_risk']:.3f}")
        print(f"    Avg claims:          {agg['avg_claims_per_answer']:.1f}")
        print()
    print("  METRICS BY QUERY TYPE")
    print(f"  {'Type':<20} {'N':>3} {'Topic↑':>8} {'Entity↑':>8} {'Judge↑':>8} {'Latency':>9}")
    print("  " + "-" * 60)
    for qt, m in agg["by_query_type"].items():
        judge_str = f"{m['avg_judge_overall']:.3f}" if not retrieval_only else "N/A"
        print(f"  {qt:<20} {m['count']:>3} {m['avg_topic_recall']:>8.3f} "
              f"{m['avg_entity_recall']:>8.3f} {judge_str:>8} {m['avg_latency_s']:>8.1f}s")
    print("=" * 70)


# ── Main ──────────────────────────────────────────────────────────────────────

async def main() -> None:
    parsed = _parse_args()
    retrieval_only: bool = parsed["retrieval_only"]
    verbose: bool = parsed["verbose"]
    limit: Optional[int] = parsed["limit"]
    query_type: Optional[str] = parsed["query_type"]
    output_path_arg: Optional[str] = parsed["output"]

    setup_logging()

    print("\n" + "=" * 70)
    print("  GRACE — Phase 7 Evaluation Harness")
    print("=" * 70)

    # Connect to services
    print("\n[Setup] Connecting to Neo4j and ChromaDB...")
    try:
        await neo4j_client.connect()
        print("  Neo4j: connected")
    except Exception as e:
        print(f"  Neo4j: FAILED ({e})")
        print("  [WARNING] Graph tool will be unavailable for this evaluation.")

    try:
        chroma_client.connect()
        print("  ChromaDB: connected")
    except Exception as e:
        print(f"  ChromaDB: FAILED ({e})")
        print("  [WARNING] Vector tool will be unavailable. Aborting.")
        return

    # Load golden dataset
    entries = load_golden(limit=limit, query_type=query_type)
    print(f"\n[Dataset] Loaded {len(entries)} question(s) from {_GOLDEN_PATH.name}")
    if query_type:
        print(f"  Filtered to type: {query_type}")
    print(f"  Mode: {'Retrieval-only' if retrieval_only else 'Full evaluation (retrieval + LLM judge)'}")

    # Run evaluations
    results: List[Dict[str, Any]] = []
    total_start = time.time()

    for i, entry in enumerate(entries):
        print(f"\n[{i+1}/{len(entries)}] {entry['query'][:70]}...")
        result = await evaluate_question(entry, retrieval_only=retrieval_only, verbose=verbose)
        results.append(result)

        # Print per-question quick stats
        r = result.get("retrieval", {})
        t = result.get("tool_utilization", {})
        j = result.get("judge", {})
        status_icon = "✓" if result["status"] not in ("error",) else "✗"
        judge_str = f" judge={j.get('overall', 'N/A'):.3f}" if not retrieval_only and j else ""
        print(f"  {status_icon} topic_recall={r.get('topic_recall', 0):.2f} "
              f"entity_recall={r.get('entity_recall', 0):.2f}{judge_str} "
              f"latency={result['latency_s']:.1f}s "
              f"graph={t.get('graph_utilization', 0):.0%}")

    total_elapsed = time.time() - total_start

    # Aggregate and report
    agg = _aggregate_results(results)
    _print_summary(agg, retrieval_only, total_elapsed)

    # Save results
    _RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if output_path_arg:
        out_file = Path(output_path_arg)
    else:
        mode_tag = "retrieval_only" if retrieval_only else "full"
        out_file = _RESULTS_DIR / f"{timestamp}_{mode_tag}_eval.json"

    report = {
        "timestamp": timestamp,
        "mode": "retrieval_only" if retrieval_only else "full",
        "config": {
            "limit": limit,
            "query_type_filter": query_type,
            "golden_path": str(_GOLDEN_PATH),
        },
        "summary": agg,
        "results": results,
    }
    out_file.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print(f"\n[Output] Report saved to: {out_file}")

    # Cleanup
    await neo4j_client.close()


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())
