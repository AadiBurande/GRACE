"""
Evaluation runner — runs the eval set through the ablation modes and scores it.

Runs in-process (the agent's run_agent, not the HTTP API) so each mode's
setting overrides apply cleanly. Results are appended to records.jsonl after
every question, so a long run (≈ 50 questions × 6 modes) can be stopped and
resumed. The summary table and exports are rebuilt from records.jsonl.
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from statistics import mean, median
from typing import Any, Dict, Iterable, List, Optional

from app.agents.orchestrator import run_agent
from app.evaluation.ablations import MODES, Mode, mode_settings
from app.evaluation.baseline import answer_baseline
from app.evaluation.dataset import EvalItem
from app.evaluation.metrics import (
    answer_correctness,
    escalation_outcomes,
    first_choice_tools,
    is_clarification_request,
    key_term_recall,
    rate,
    tool_selection_accuracy,
)
from app.evaluation.ragas_eval import ragas_scores
from app.llm import stats as llm_stats
from app.utils.logging import get_logger

logger = get_logger(__name__)


PENDING = {"verdict": "pending", "score": None, "reason": "not judged yet"}


async def run_one(item: EvalItem, mode: Mode, with_ragas: bool = True, with_judge: bool = True) -> Dict[str, Any]:
    """Run one question in one mode and score it.

    llm_stats (model calls, tokens, timings, JSON validity) cover answering
    only — they are taken before the judge runs. with_judge=False leaves
    grading to a later judge_records() pass (one judge model loaded once).
    """
    record: Dict[str, Any] = {
        "id": item.id, "mode": mode.key, "mode_name": mode.name, "category": item.category,
        "difficulty": item.difficulty, "question": item.question,
    }
    before = llm_stats.snapshot()
    started = time.time()
    try:
        if mode.baseline:
            result = await answer_baseline(item.question)
            answer, contexts = result.answer, result.contexts
            record.update({"tools": ["vector"], "claims": [], "escalations": [], "tool_history": []})
            weak = {"weak_first_tool": 0, "recovered": 0, "sub_questions": 1}
        else:
            with mode_settings(mode):
                state = await run_agent(item.question)
            answer = state.final_answer or ""
            contexts = [e.get("text", "") for e in state.evidence_registry if e.get("text")]
            tools = first_choice_tools(state.tool_history)
            weak = escalation_outcomes(state.tool_history, state.confidence_scores)
            record.update({
                "status": state.status,
                "error": state.error,
                "tools": tools,
                "sub_questions": [sq.question for sq in state.sub_questions],
                "tool_history": state.tool_history,
                "escalations": state.escalation_events,
                "claims": state.claims,
                "confidence_scores": state.confidence_scores,
                "answer_path": state.answer_path,
                "fallback_reason": state.fallback_reason,
            })
    except Exception as e:
        logger.error("eval_run_failed", id=item.id, mode=mode.key, error=str(e))
        answer, contexts, weak = "", [], {"weak_first_tool": 0, "recovered": 0, "sub_questions": 0}
        record.update({"status": "error", "error": str(e), "tools": []})
    record["latency_s"] = round(time.time() - started, 1)
    record["llm_stats"] = llm_stats.diff(before, llm_stats.snapshot())
    record["answer"] = answer
    record["n_contexts"] = len(contexts)
    record["contexts"] = [c[:1500] for c in contexts[:8]]

    record["key_term_recall"] = key_term_recall(answer, item.key_terms)
    record["clarification_request"] = is_clarification_request(answer)
    record["tool_selection_accuracy"] = (
        None if mode.baseline else tool_selection_accuracy(record.get("tools", []), item.ideal_path)
    )
    record["escalation"] = weak
    if with_judge:
        record["correctness"] = await answer_correctness(item.question, item.expected_answer, answer)
        if with_ragas:
            record["ragas"] = await ragas_scores(item.question, answer, contexts, item.expected_answer)
    else:
        record["correctness"] = dict(PENDING)
    return record


def flag_clarifications(records: List[Dict[str, Any]]) -> None:
    """(Re)compute each record's clarification flag from its answer, with the current rule."""
    for r in records:
        r["clarification_request"] = is_clarification_request(r.get("answer") or "")


async def judge_records(records: List[Dict[str, Any]], items: Dict[str, EvalItem],
                        with_ragas: bool = False, only_pending: bool = True) -> List[Dict[str, Any]]:
    """Grade stored answers with the judge (separate pass, so one judge model serves every system)."""
    flag_clarifications(records)
    for r in records:
        if only_pending and (r.get("correctness") or {}).get("verdict") not in ("pending", None):
            continue
        item = items.get(r["id"])
        if item is None:
            continue
        r["correctness"] = await answer_correctness(item.question, item.expected_answer, r.get("answer", ""))
        if with_ragas:
            r["ragas"] = await ragas_scores(item.question, r.get("answer", ""), r.get("contexts") or [],
                                            item.expected_answer)
    return records


def load_records(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _avg(values: Iterable[Optional[float]]) -> Optional[float]:
    vals = [v for v in values if isinstance(v, (int, float))]
    return round(mean(vals), 3) if vals else None


def summarize(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Per-mode summary (and per-category correctness) from the records."""
    summary: Dict[str, Any] = {}
    for key, mode in MODES.items():
        rows = [r for r in records if r["mode"] == key]
        if not rows:
            continue
        weak = sum(r["escalation"]["weak_first_tool"] for r in rows)
        recovered = sum(r["escalation"]["recovered"] for r in rows)
        categories = sorted({r["category"] for r in rows})
        summary[key] = {
            "mode": mode.name,
            "questions": len(rows),
            "errors": sum(1 for r in rows if r.get("status") == "error"),
            "answer_correctness": _avg(r["correctness"].get("score") for r in rows),
            "key_term_recall": _avg(r["key_term_recall"] for r in rows),
            "faithfulness": _avg((r.get("ragas") or {}).get("faithfulness") for r in rows),
            "answer_relevancy": _avg((r.get("ragas") or {}).get("answer_relevancy") for r in rows),
            "context_precision": _avg((r.get("ragas") or {}).get("context_precision") for r in rows),
            "tool_selection_accuracy": _avg(r.get("tool_selection_accuracy") for r in rows),
            "escalation_catch_rate": rate(recovered, weak),
            "weak_first_tool_subquestions": weak,
            "avg_latency_s": _avg(r["latency_s"] for r in rows),
            "median_latency_s": round(median(r["latency_s"] for r in rows), 1),
            **_llm_summary(rows),
            "correctness_by_category": {
                c: _avg(r["correctness"].get("score") for r in rows if r["category"] == c) for c in categories
            },
        }
    return summary


def _llm_summary(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Model-call totals over a mode's questions: valid-JSON rates, tokens/sec, calls per question."""
    totals: Dict[str, float] = {}
    for r in rows:
        for k, v in (r.get("llm_stats") or {}).items():
            totals[k] = totals.get(k, 0) + v
    if not totals:
        return {}
    out = llm_stats.summarize(totals)
    out["llm_calls_per_question"] = round(totals.get("generate_calls", 0) / len(rows), 1)
    out["json_calls"] = totals.get("json_calls", 0)
    out["json_failed"] = totals.get("json_failed", 0)
    out["clarification_requests"] = sum(1 for r in rows if is_clarification_request(r.get("answer") or ""))
    return out


def export(records: List[Dict[str, Any]], out_dir: Path, model_config: Optional[Dict[str, Any]] = None,
           resources: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Write evaluation_results.json/.csv plus the trace, escalation and provenance logs."""
    summary = summarize(records)
    (out_dir / "evaluation_results.json").write_text(
        json.dumps({"model_config": model_config, "resources": resources, "summary": summary,
                    "records": records}, indent=1, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    columns = ["mode", "questions", "errors", "answer_correctness", "key_term_recall", "faithfulness",
               "answer_relevancy", "context_precision", "tool_selection_accuracy",
               "escalation_catch_rate", "avg_latency_s", "median_latency_s", "json_valid_first_try_rate",
               "json_valid_eventually_rate", "output_tokens_per_s", "llm_calls_per_question"]
    with (out_dir / "evaluation_results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["key", *columns])
        for key, s in summary.items():
            w.writerow([key, *[s.get(c) for c in columns]])

    with (out_dir / "tool_trace_logs.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            for step in r.get("tool_history") or []:
                f.write(json.dumps({"id": r["id"], "mode": r["mode"], **step}, default=str) + "\n")
    with (out_dir / "escalation_logs.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            for ev in r.get("escalations") or []:
                f.write(json.dumps({"id": r["id"], "mode": r["mode"], **ev}, default=str) + "\n")
    with (out_dir / "provenance_logs.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            for c in r.get("claims") or []:
                f.write(json.dumps({"id": r["id"], "mode": r["mode"], "claim": c.get("claim"),
                                    "evidence_ids": c.get("evidence_ids"), "verified": c.get("verified"),
                                    "validation_notes": c.get("validation_notes")}, default=str) + "\n")
    return summary


def format_table(summary: Dict[str, Any]) -> str:
    cols = [("correct", "answer_correctness"), ("terms", "key_term_recall"), ("faith", "faithfulness"),
            ("relev", "answer_relevancy"), ("ctxP", "context_precision"), ("toolAcc", "tool_selection_accuracy"),
            ("escCatch", "escalation_catch_rate"), ("lat_s", "avg_latency_s"),
            ("json1st", "json_valid_first_try_rate"), ("tok/s", "output_tokens_per_s")]
    head = f"{'mode':<48}" + "".join(f"{c:>9}" for c, _ in cols)
    lines = [head, "-" * len(head)]
    for key, s in summary.items():
        cells = "".join(f"{('-' if s.get(k) is None else s.get(k)):>9}" for _, k in cols)
        lines.append(f"{key + ' ' + s['mode']:<48}{cells}")
    return "\n".join(lines)
