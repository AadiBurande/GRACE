"""
Tool-selection accuracy, escalation-catch rate and cost for finished runs, from the saved records.

Nothing is re-answered or re-judged: every figure is read from each run's records.jsonl.

  tool-selection accuracy  overlap of the first tool chosen for each sub-question with the
                           question's ideal tools, divided by the longer list (app/evaluation/metrics.py)
  weak first tool          sub-questions whose first tool's evidence scored below the threshold
  recovered                of those, the ones whose final evidence score reached the threshold
  escalation-catch rate    recovered / weak first tool

Usage (from backend/):
    poetry run python ../scripts/custom_metrics.py eval/results/*_heldout_v4_step5-* --out eval/results/custom_metrics_heldout_v4.md
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

THRESHOLD = 0.70

# How graph evidence starts in the saved contexts (app/tools/fact_lookup.py, relationship_lookup.py):
# one row per item when the lookup was the first tool, one block under a note when it was reached by escalation
_FIGURE_ROW = re.compile(r"^\s*(?:(?:\d+\.\s*)?company: [^,]+, metric: |Note: annual figures from SEC XBRL)")
_RELATIONSHIP_ROW = re.compile(
    r"^\s*(?:(?:\d+\.\s*)?(?:company: [^,]+, (?:supplier|competitor|customer|segment|product_line)\b|comparison: |product_line_name: )"
    r"|Note: as reported in each company's own annual report)")
EVIDENCE_KINDS = {
    "figures": "figures from SEC XBRL",
    "relationships": "relationship rows, no figure rows",
    "text": "filing text only",
    "fallback": "no verified claim: the baseline's passages",
}


def _mean(values: List[Optional[float]]) -> Optional[float]:
    kept = [v for v in values if v is not None]
    return sum(kept) / len(kept) if kept else None


def _fmt(value: Optional[float], digits: int = 2) -> str:
    return "—" if value is None else f"{value:.{digits}f}"


def _spread(run_values: List[Optional[float]], digits: int = 2) -> str:
    kept = [v for v in run_values if v is not None]
    if not kept:
        return "—"
    mean = sum(kept) / len(kept)
    if len(kept) == 1:
        return f"{mean:.{digits}f}"
    return f"{mean:.{digits}f} ({min(kept):.{digits}f}–{max(kept):.{digits}f})"


def _score(record: Dict[str, Any]) -> Optional[float]:
    return (record.get("correctness") or {}).get("score")


def load(runs: List[Path]) -> Dict[str, Dict[str, List[Dict[str, Any]]]]:
    """mode → run name → records."""
    by_mode: Dict[str, Dict[str, List[Dict[str, Any]]]] = defaultdict(dict)
    for run in runs:
        records = [json.loads(line) for line in (run / "records.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
        for mode in sorted({r["mode"] for r in records}):
            by_mode[mode][run.name] = [r for r in records if r["mode"] == mode]
    return by_mode


def overview(by_mode: Dict[str, Dict[str, List[Dict[str, Any]]]]) -> str:
    lines = ["| Mode | Runs | Answers | Correctness | Tool-selection accuracy | Sub-questions | Weak first tool | Recovered | "
             "Escalation-catch rate | Baseline fallback | Latency, s | Model calls per question |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for mode, runs in sorted(by_mode.items()):
        rows = [r for records in runs.values() for r in records]
        weak = sum(r["escalation"]["weak_first_tool"] for r in rows)
        recovered = sum(r["escalation"]["recovered"] for r in rows)
        sub_questions = sum(r["escalation"]["sub_questions"] for r in rows)
        fallback = sum(1 for r in rows if r.get("answer_path") == "baseline_fallback")
        agentic = mode != "A"
        lines.append(
            f"| {mode} {rows[0].get('mode_name', '')} | {len(runs)} | {len(rows)} | "
            f"{_spread([_mean([_score(r) for r in records]) for records in runs.values()])} | "
            + (f"{_spread([_mean([r.get('tool_selection_accuracy') for r in records]) for records in runs.values()])} | "
               f"{sub_questions} | {weak} | {recovered} | {_fmt(recovered / weak if weak else None)} | {fallback} | "
               if agentic else "— | — | — | — | — | — | ")
            + f"{_spread([_mean([r.get('latency_s') for r in records]) for records in runs.values()], 1)} | "
            f"{_fmt(_mean([(r.get('llm_stats') or {}).get('generate_calls') for r in rows]), 1)} |")
    return "\n".join(lines)


def transitions(by_mode: Dict[str, Dict[str, List[Dict[str, Any]]]]) -> str:
    lines = ["| Mode | From → to | Escalations | Reached the threshold | Mean score before → after |", "|---|---|---|---|---|"]
    for mode, runs in sorted(by_mode.items()):
        events = [e for records in runs.values() for r in records for e in (r.get("escalations") or [])]
        groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for e in events:
            groups[f"{e.get('from_tool')} → {e.get('to_tool')}"].append(e)
        for name, group in sorted(groups.items()):
            reached = sum(1 for e in group if (e.get("new_confidence") or 0) >= THRESHOLD)
            lines.append(f"| {mode} | {name} | {len(group)} | {reached} | "
                         f"{_fmt(_mean([e.get('old_confidence') for e in group]))} → {_fmt(_mean([e.get('new_confidence') for e in group]))} |")
    return "\n".join(lines)


def by_outcome(by_mode: Dict[str, Dict[str, List[Dict[str, Any]]]]) -> str:
    """Correctness of the answers, split by what happened to their evidence."""
    lines = ["| Mode | Answers whose … | Answers | Mean correctness |", "|---|---|---|---|"]
    for mode, runs in sorted(by_mode.items()):
        if mode == "A":
            continue
        rows = [r for records in runs.values() for r in records]
        groups = {
            "first tools were all strong": [r for r in rows if r["escalation"]["weak_first_tool"] == 0 and r.get("answer_path") != "baseline_fallback"],
            "weak first tool was recovered": [r for r in rows if r["escalation"]["weak_first_tool"] > 0
                                             and r["escalation"]["recovered"] == r["escalation"]["weak_first_tool"]
                                             and r.get("answer_path") != "baseline_fallback"],
            "weak first tool stayed weak": [r for r in rows if r["escalation"]["recovered"] < r["escalation"]["weak_first_tool"]
                                           and r.get("answer_path") != "baseline_fallback"],
            "answer fell back to the baseline": [r for r in rows if r.get("answer_path") == "baseline_fallback"],
        }
        for name, group in groups.items():
            lines.append(f"| {mode} | {name} | {len(group)} | {_fmt(_mean([_score(r) for r in group]))} |")
    return "\n".join(lines)


def evidence_kind(record: Dict[str, Any]) -> str:
    """What an answer was written from, read off the evidence saved with it."""
    if record.get("answer_path") == "baseline_fallback":
        return "fallback"
    contexts = record.get("contexts") or []
    if any(_FIGURE_ROW.match(c) for c in contexts):
        return "figures"
    if any(_RELATIONSHIP_ROW.match(c) for c in contexts):
        return "relationships"
    return "text"


def by_evidence(by_mode: Dict[str, Dict[str, List[Dict[str, Any]]]]) -> str:
    """Correctness by kind of evidence, next to the baseline's score on the same questions in the same runs."""
    baseline = {(run, r["id"]): _score(r) for run, records in by_mode.get("A", {}).items() for r in records}
    lines = ["| Mode | Answer written from | Answers | Mean correctness | Baseline on the same questions and runs |", "|---|---|---|---|---|"]
    found = False
    for mode, runs in sorted(by_mode.items()):
        if mode == "A":
            continue
        groups: Dict[str, List[Any]] = defaultdict(list)
        for run, records in runs.items():
            for r in records:
                groups[evidence_kind(r)].append((_score(r), baseline.get((run, r["id"]))))
        found = found or bool(groups.get("figures") or groups.get("relationships"))
        for kind, label in EVIDENCE_KINDS.items():
            group = groups.get(kind, [])
            lines.append(f"| {mode} | {label} | {len(group)} | {_fmt(_mean([g[0] for g in group]))} | {_fmt(_mean([g[1] for g in group]))} |")
    return "\n".join(lines) if found else ""


def first_tools(by_mode: Dict[str, Dict[str, List[Dict[str, Any]]]]) -> str:
    lines = ["| Mode | First tool chosen (per sub-question) |", "|---|---|"]
    for mode, runs in sorted(by_mode.items()):
        if mode == "A":
            continue
        counts: Counter = Counter()
        for records in runs.values():
            for r in records:
                seen = set()
                for entry in r.get("tool_history") or []:
                    if entry.get("attempt") == 1 and entry.get("sub_question_id") not in seen:
                        seen.add(entry.get("sub_question_id"))
                        counts[entry.get("tool", "")] += 1
        lines.append(f"| {mode} | " + ", ".join(f"{tool} {n}" for tool, n in counts.most_common()) + " |")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--title", default="Tool selection, escalation and cost")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    by_mode = load(args.runs)
    evidence = by_evidence(by_mode)
    text = (
        f"# {args.title}\n\n"
        "Computed by `scripts/custom_metrics.py` from the saved records of: " + ", ".join(f"`{run.name}`" for run in args.runs) + ".\n\n"
        "Where a mode has several runs, a cell is the mean over runs of each run's mean (lowest–highest run); counts are totals over the runs.\n\n"
        "## Per mode\n\n" + overview(by_mode) + "\n\n"
        f"A first tool is weak when its evidence scored below {THRESHOLD:.2f}; it is recovered when the sub-question's final score reached {THRESHOLD:.2f}.\n\n"
        "## Escalations by route\n\n" + transitions(by_mode) + "\n\n"
        "## Correctness by what happened to the evidence\n\n" + by_outcome(by_mode) + "\n\n"
        + ("## Correctness by kind of evidence\n\n" + evidence + "\n\n" if evidence else "")
        + "## First tool chosen\n\n" + first_tools(by_mode) + "\n"
    )
    print(text)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"→ {args.out}")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    main()
