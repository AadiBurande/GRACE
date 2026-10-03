"""
Compare evaluation runs of different models side by side (Phase 2 model choice).

Reads only what each run logged — model_config.json, judge_config.json,
records.jsonl, resources.json — and prints a markdown report:
  1. the exact models of each run (name, size, quantisation, context, provider)
  2. answer correctness (fixed judge) and key-term recall per probe group and mode
  3. valid-JSON rates, tokens/sec, seconds per question, LLM calls per question
  4. peak VRAM / RAM and how much of each Ollama model sat on the GPU

Usage (from backend/):
    poetry run python ../scripts/compare_runs.py eval/results/<run_7b> eval/results/<run_4b> eval/results/<run_9b>
    ... --out eval/results/phase2_llm_comparison.md
    # per-question verdict changes between the first two runs (improvements and regressions)
    poetry run python ../scripts/compare_runs.py eval/results/<before> eval/results/<after> --changes D
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.evaluation.metrics import is_clarification_request  # noqa: E402
from app.evaluation.runner import load_records  # noqa: E402
from app.llm import stats as llm_stats  # noqa: E402

PROBE_SET = ROOT / "backend" / "eval" / "probe_set.json"
GROUP_ORDER = ["company_identification", "role_wording", "chart", "plain_text"]


def _json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def _avg(values: List[Optional[float]]) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 2) if vals else None


def _fmt(v: Any, pct: bool = False) -> str:
    if v is None:
        return "—"
    if pct:
        return f"{100 * v:.0f}%"
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


def repetitive(answer: str, times: int = 3) -> bool:
    """A degenerate loop: the same 4-12 word phrase repeated back to back `times` times.

    Parallel sentences ("X is a director of …. Y is a director of ….") and repeated
    citations are GRACE's normal answer format and do not count: the words between
    the repeats differ.
    """
    words = answer.lower().split()
    for size in range(4, 13):
        for i in range(len(words) - size * times + 1):
            chunk = words[i:i + size]
            if all(words[i + k * size:i + (k + 1) * size] == chunk for k in range(1, times)):
                return True
    return False


def probe_groups() -> Dict[str, str]:
    data = _json(PROBE_SET) or {}
    return {i["id"]: i.get("probe_group", i.get("category", "?")) for i in data.get("items", [])}


def load_run(run_dir: Path) -> Dict[str, Any]:
    segments = _json(run_dir / "resources.json") or []
    if isinstance(segments, dict):
        segments = [segments]
    return {
        "dir": run_dir,
        "label": run_dir.name.split("_", 2)[-1],
        "config": _json(run_dir / "model_config.json") or {},
        "judge": _json(run_dir / "judge_config.json") or {},
        "records": load_records(run_dir / "records.jsonl"),
        "resources": segments,
    }


def mode_stats(rows: List[Dict[str, Any]], groups: Dict[str, str]) -> Dict[str, Any]:
    """Correctness and key-term recall overall and per probe group; model-call totals."""
    by_group: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        by_group.setdefault(groups.get(r["id"], r.get("category", "?")), []).append(r)
    totals: Dict[str, float] = {}
    for r in rows:
        for k, v in (r.get("llm_stats") or {}).items():
            totals[k] = totals.get(k, 0) + v
    lat = [r["latency_s"] for r in rows]
    return {
        "n": len(rows),
        "errors": sum(1 for r in rows if r.get("status") == "error"),
        "correctness": _avg([r["correctness"].get("score") for r in rows]),
        "key_terms": _avg([r["key_term_recall"] for r in rows]),
        "groups": {g: {"n": len(rs), "correctness": _avg([r["correctness"].get("score") for r in rs]),
                       "key_terms": _avg([r["key_term_recall"] for r in rs])} for g, rs in by_group.items()},
        "llm": {**llm_stats.summarize(totals), "json_calls": totals.get("json_calls", 0),
                "json_repaired": totals.get("json_repaired", 0), "json_retried_ok": totals.get("json_retried_ok", 0),
                "json_failed": totals.get("json_failed", 0),
                "calls_per_question": round(totals.get("generate_calls", 0) / len(rows), 1) if rows else None},
        "mean_s": round(statistics.mean(lat), 1) if lat else None,
        "median_s": round(statistics.median(lat), 1) if lat else None,
    }


def peaks(segments: List[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    models: Dict[str, Dict[str, Any]] = {}
    for seg in segments:
        p = seg.get("peak") or {}
        for k in ("gpu_used_mb", "ram_used_gb", "ollama_rss_gb", "python_rss_gb"):
            if p.get(k) is not None:
                out[k] = max(out.get(k, p[k]), p[k])
        if p.get("min_ram_available_gb") is not None:
            out["min_ram_available_gb"] = min(out.get("min_ram_available_gb", 1e9), p["min_ram_available_gb"])
        if seg.get("peak_gpu_above_baseline_mb") is not None:
            out["gpu_above_baseline_mb"] = max(out.get("gpu_above_baseline_mb", 0), seg["peak_gpu_above_baseline_mb"])
        base = (seg.get("before_run") or {}).get("gpu_used_mb")
        if base is not None:
            out["gpu_before_run_mb"] = base
        for name, m in (seg.get("ollama_models") or {}).items():
            seen = models.setdefault(name, dict(m))
            seen["gpu_share"] = min(seen["gpu_share"], m["gpu_share"])
            seen["size_gb"] = max(seen["size_gb"], m["size_gb"])
    out["ollama_models"] = models
    return out


def report(runs: List[Dict[str, Any]], by_category: bool = False) -> str:
    groups = {} if by_category else probe_groups()
    modes = sorted({r["mode"] for run in runs for r in run["records"]})
    stats = {run["label"]: {m: mode_stats([r for r in run["records"] if r["mode"] == m], groups) for m in modes}
             for run in runs}
    labels = [run["label"] for run in runs]
    lines: List[str] = []

    lines += ["## Models per run", "", "| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |",
              "|---|---|---|---|---|---|---|---|---|"]
    for run in runs:
        c = run["config"]
        llm, vis, emb = c.get("llm", {}), c.get("vision", {}), c.get("embed", {})
        judge = run["judge"].get("model") or (c.get("judge") or {}).get("model") or "not judged yet"
        lines.append(f"| {run['label']} | {llm.get('provider')}:{llm.get('model')} | {llm.get('parameter_size', '?')} "
                     f"{llm.get('quantization', '')} | {llm.get('num_ctx')} | {llm.get('think', '—')} | "
                     f"{llm.get('options', '—')} | {vis.get('model')} | {emb.get('model')} ({emb.get('collection', '')}) "
                     f"| {judge} |")

    lines += ["", "## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall", ""]
    header = "| Group | n | " + " | ".join(f"{lab} {m}" for lab in labels for m in modes) + " |"
    lines += [header, "|---|---|" + "---|" * (len(labels) * len(modes))]
    present = [g for g in GROUP_ORDER if any(g in stats[lab][m]["groups"] for lab in labels for m in modes)]
    present += sorted({g for lab in labels for m in modes for g in stats[lab][m]["groups"]} - set(present))
    for g in present + ["all"]:
        cells, n = [], None
        for lab in labels:
            for m in modes:
                s = stats[lab][m] if g == "all" else stats[lab][m]["groups"].get(g)
                if not s:
                    cells.append("—")
                    continue
                n = s["n"]
                cells.append(f"{_fmt(s['correctness'])} · terms {_fmt(s['key_terms'])}")
        lines.append(f"| {g} | {n} | " + " | ".join(cells) + " |")

    lines += ["", "## Efficiency", "", "| Metric | " + " | ".join(labels) + " |", "|---|" + "---|" * len(labels)]
    gpm = "D" if "D" in modes else modes[-1]

    def row(name: str, fn: Any) -> None:
        lines.append(f"| {name} | " + " | ".join(fn(lab, run) for lab, run in zip(labels, runs)) + " |")

    row(f"valid JSON, first try ({gpm})", lambda lab, run: _fmt(stats[lab][gpm]["llm"].get("json_valid_first_try_rate"), True))
    row(f"valid JSON, after repair/retry ({gpm})", lambda lab, run: _fmt(stats[lab][gpm]["llm"].get("json_valid_eventually_rate"), True))
    row(f"JSON requests: repaired / retried / failed ({gpm})", lambda lab, run: "{json_repaired:g} / {json_retried_ok:g} / {json_failed:g} of {json_calls:g}".format(**stats[lab][gpm]["llm"]))
    row("output tokens/sec (all modes)", lambda lab, run: _fmt(mode_stats(run["records"], groups)["llm"].get("output_tokens_per_s")))
    row("prompt tokens/sec (all modes)", lambda lab, run: _fmt(mode_stats(run["records"], groups)["llm"].get("prompt_tokens_per_s")))
    for m in modes:
        row(f"seconds/question {m} (mean · median)", lambda lab, run, m=m: f"{_fmt(stats[lab][m]['mean_s'])} · {_fmt(stats[lab][m]['median_s'])}")
    row(f"LLM calls/question ({gpm})", lambda lab, run: _fmt(stats[lab][gpm]["llm"].get("calls_per_question")))
    row("errors", lambda lab, run: str(sum(stats[lab][m]["errors"] for m in modes)))
    # Reported separately from accuracy (scoring rule in backend/eval/ANALYSIS.md)
    row("clarification requests (" + " · ".join(modes) + ")", lambda lab, run: " · ".join(
        str(sum(1 for r in run["records"] if r["mode"] == m and is_clarification_request(r.get("answer") or "")))
        for m in modes))
    row("generations cut at the token limit (all modes)", lambda lab, run: _fmt(
        sum((r.get("llm_stats") or {}).get("truncated", 0) for r in run["records"])))
    row("answers with looping text (" + " · ".join(modes) + ")", lambda lab, run: " · ".join(
        str(sum(1 for r in run["records"] if r["mode"] == m and repetitive(r.get("answer") or ""))) for m in modes))
    pk ={run["label"]: peaks(run["resources"]) for run in runs}
    row("GPU memory before run (MB)", lambda lab, run: _fmt(pk[lab].get("gpu_before_run_mb")))
    row("peak GPU memory (MB, whole GPU)", lambda lab, run: _fmt(pk[lab].get("gpu_used_mb")))
    row("peak GPU memory above baseline (MB)", lambda lab, run: _fmt(pk[lab].get("gpu_above_baseline_mb")))
    row("peak system RAM in use (GB)", lambda lab, run: _fmt(pk[lab].get("ram_used_gb")))
    row("lowest free RAM (GB)", lambda lab, run: _fmt(pk[lab].get("min_ram_available_gb")))
    row("peak Ollama RSS (GB)", lambda lab, run: _fmt(pk[lab].get("ollama_rss_gb")))
    row("models loaded: size GB, share on GPU", lambda lab, run: "<br>".join(
        f"{n} {m['size_gb']} GB, {100 * m['gpu_share']:.0f}% GPU" for n, m in pk[lab]["ollama_models"].items()) or "not recorded")
    return "\n".join(lines) + "\n"


_VERDICT = {"correct": 1.0, "partial": 0.5, "incorrect": 0.0}


def changes(before: Dict[str, Any], after: Dict[str, Any], mode: str) -> str:
    """Questions whose verdict changed between two runs in one mode, regressions first."""
    old = {r["id"]: r for r in before["records"] if r["mode"] == mode}
    new = {r["id"]: r for r in after["records"] if r["mode"] == mode}
    rows = []
    for qid in sorted(old.keys() & new.keys()):
        a, b = old[qid]["correctness"].get("verdict"), new[qid]["correctness"].get("verdict")
        if a != b and a in _VERDICT and b in _VERDICT:
            rows.append((_VERDICT[b] - _VERDICT[a], qid, new[qid].get("category", ""), a, b,
                         new[qid].get("answer_path", ""), new[qid]["question"][:80]))
    rows.sort()
    lines = [f"## Verdict changes in mode {mode}: {before['label']} → {after['label']}", "",
             f"{sum(1 for r in rows if r[0] > 0)} improved, {sum(1 for r in rows if r[0] < 0)} regressed "
             f"(of {len(old.keys() & new.keys())} questions in both runs)", "",
             "| Change | Question | Category | Before | After | Answer path | Text |", "|---|---|---|---|---|---|---|"]
    lines += [f"| {'+' if d > 0 else '−'}{abs(d):g} | {qid} | {cat} | {a} | {b} | {path or '—'} | {q} |"
              for d, qid, cat, a, b, path, q in rows]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--changes", metavar="MODE", help="List verdict changes between the first two runs")
    parser.add_argument("--by-category", action="store_true",
                        help="Group by each question's own category (default: probe groups for probe questions)")
    args = parser.parse_args()
    runs = [load_run(p) for p in args.runs]
    text = report(runs, by_category=args.by_category)
    if args.changes and len(runs) >= 2:
        text += "\n" + changes(runs[0], runs[1], args.changes)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    main()
