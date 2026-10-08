"""
GRACE evaluation — the 50-question set through ablation modes A-F.

Produces a results table comparing the agentic system with the vector-only
baseline: answer correctness (LLM judge), key-term recall, RAGAS metrics
(faithfulness, answer relevancy, context precision — reimplemented, local
judge), tool-selection accuracy and escalation-catch rate.

Resumable: records are appended per question; rerun with --resume <dir>.
Stop the API server first on low-RAM machines (this loads its own models).

Usage (from backend/):
    poetry run python ../scripts/run_evaluation.py                       # all 50 × modes A-F
    poetry run python ../scripts/run_evaluation.py --modes A D --limit 5  # quick check
    poetry run python ../scripts/run_evaluation.py --set heldout --modes A D   # held-out generalisation set
    poetry run python ../scripts/run_evaluation.py --categories temporal --no-ragas
    poetry run python ../scripts/run_evaluation.py --resume eval/results/20260930T120000Z_evaluation
    # model comparison: answer with each model (no grading), then grade all with one fixed judge
    LLM_MODEL=qwen3.5:4b poetry run python ../scripts/run_evaluation.py --set probe --modes A D --no-judge --label qwen3.5-4b
    poetry run python ../scripts/run_evaluation.py --judge-only eval/results/<run> --judge-model qwen2.5:7b
Outputs (in the run directory): model_config.json (exact models per role), resources.json (peak
VRAM/RAM), evaluation_results.json/.csv, records.jsonl, tool_trace_logs.jsonl, escalation_logs.jsonl,
provenance_logs.jsonl. A resumed run refuses to continue with a different model configuration.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.config.settings import settings  # noqa: E402
from app.evaluation.ablations import MODES  # noqa: E402
from app.evaluation.dataset import HELDOUT_V3, HELDOUT_V4, default_path, load_eval_set, verify_frozen  # noqa: E402
from app.evaluation.resources import ResourceMonitor  # noqa: E402
from app.evaluation.runner import export, format_table, judge_records, load_records, run_one  # noqa: E402
from app.llm.provider import describe_models  # noqa: E402
from app.graph.neo4j_client import neo4j_client  # noqa: E402
from app.utils.logging import setup_logging  # noqa: E402
from app.vector.chroma_client import chroma_client  # noqa: E402

RESULTS = ROOT / "backend" / "eval" / "results"
SETS = {
    "eval": (None, "_evaluation"),
    "heldout": ("heldout_set.json", "_heldout"),
    "probe": (ROOT / "backend" / "eval" / "probe_set.json", "_probe"),
    # The frozen held-out set: its hash is verified before every run (Phase 4)
    "heldout_v3": (HELDOUT_V3, "_heldout_v3"),
    "heldout_v4": (HELDOUT_V4, "_heldout_v4"),
}
FROZEN = {"heldout_v3": HELDOUT_V3, "heldout_v4": HELDOUT_V4}


def _comparable(config: dict) -> dict:
    """The parts of a model configuration that must not change within one run."""
    return {role: {k: v for k, v in info.items() if k not in ("reason", "capabilities", "details_error")}
            for role, info in config.items() if isinstance(info, dict)}


def _guard_model_config(out_dir: Path, config: dict) -> None:
    path = out_dir / "model_config.json"
    if path.exists():
        recorded = json.loads(path.read_text(encoding="utf-8"))
        if _comparable(recorded) != _comparable(config):
            sys.exit(f"Refusing to continue {out_dir.name}: it was run with a different model configuration.\n"
                     f"recorded: {json.dumps(_comparable(recorded))}\nnow:      {json.dumps(_comparable(config))}")
    else:
        path.write_text(json.dumps(config, indent=1, ensure_ascii=False), encoding="utf-8")


async def judge_only(run_dir: Path, items_by_id: dict, with_ragas: bool) -> None:
    """Grade a finished run's answers with the judge model (one model, loaded once)."""
    records_path = run_dir / "records.jsonl"
    records = load_records(records_path)
    judge = describe_models()["judge"]
    print(f"Judging {len(records)} records in {run_dir.name} with {judge.get('model')} ...", flush=True)
    records = await judge_records(records, items_by_id, with_ragas=with_ragas, only_pending=False)
    with records_path.open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    (run_dir / "judge_config.json").write_text(json.dumps(judge, indent=1), encoding="utf-8")
    config = json.loads((run_dir / "model_config.json").read_text(encoding="utf-8")) \
        if (run_dir / "model_config.json").exists() else None
    resources = json.loads((run_dir / "resources.json").read_text(encoding="utf-8")) \
        if (run_dir / "resources.json").exists() else None
    summary = export(records, run_dir, model_config=config, resources=resources)
    print("\n" + format_table(summary))


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--modes", nargs="*", default=list(MODES), choices=list(MODES))
    parser.add_argument("--ids", nargs="*")
    parser.add_argument("--categories", nargs="*")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--no-ragas", action="store_true", help="Skip the RAGAS metrics (≈3 extra LLM calls each)")
    parser.add_argument("--resume", help="Existing run directory to continue")
    parser.add_argument("--set", dest="question_set", choices=list(SETS), default="eval",
                        help="eval = 50-question set; heldout = 25-question v1 held-out set; probe = Phase 2 probe set")
    parser.add_argument("--no-judge", action="store_true", help="Answer only; grade later with --judge-only")
    parser.add_argument("--judge-only", metavar="RUN_DIR", help="Grade an existing run's answers")
    parser.add_argument("--judge-model", help="Fixed judge model (Ollama tag); default: the LLM role's model")
    parser.add_argument("--label", default="", help="Appended to the run directory name (e.g. the model)")
    parser.add_argument("--seed", type=int, help="Sampling seed of the answer model for this run (default: LLM_SEED)")
    args = parser.parse_args()
    setup_logging()
    if args.judge_model:
        settings.eval_judge_model = args.judge_model
    if args.seed is not None and not args.judge_only:
        settings.llm_seed = args.seed
    if args.question_set in FROZEN:
        try:
            print(f"{args.question_set} verified, SHA-256", verify_frozen(FROZEN[args.question_set]), flush=True)
        except ValueError as e:
            sys.exit(f"Refusing to run: {e}")

    set_file, suffix = SETS[args.question_set]
    set_path = None if set_file is None else (set_file if isinstance(set_file, Path) else default_path().with_name(set_file))
    if args.judge_only:
        all_items = {i.id: i for i in load_eval_set(path=set_path)}
        await judge_only(Path(args.judge_only), all_items, with_ragas=not args.no_ragas)
        return
    items = load_eval_set(path=set_path, ids=args.ids, categories=args.categories, limit=args.limit)
    label = f"_{args.label}" if args.label else ""
    out_dir = Path(args.resume) if args.resume else RESULTS / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + suffix + label)
    out_dir.mkdir(parents=True, exist_ok=True)
    model_config = describe_models(judge=not args.no_judge)
    _guard_model_config(out_dir, model_config)
    print("models:", json.dumps({r: (c.get("provider"), c.get("model"), c.get("quantization"))
                                 for r, c in model_config.items() if isinstance(c, dict) and "provider" in c}),
          "sampling:", json.dumps(model_config.get("sampling")), flush=True)
    records_path = out_dir / "records.jsonl"
    done = {(r["id"], r["mode"]) for r in load_records(records_path)}

    todo = [(item, MODES[m]) for m in args.modes for item in items if (item.id, m) not in done]
    print(f"{len(items)} questions × {len(args.modes)} modes; {len(done)} done, {len(todo)} to run → {out_dir}",
          flush=True)

    await neo4j_client.connect()
    # The API connects Chroma in its lifespan; here every mode needs it, not just the baseline
    chroma_client.connect()
    if settings.rerank_provider == "llamacpp":
        from app.vector import rerank_server
        if not rerank_server.ensure_running():
            sys.exit(f"The reranker server at {settings.rerank_base_url} is not up "
                     f"(see {rerank_server.LOG_PATH}); a run without it would use a different retrieval stack.")
    index_model = (chroma_client.get_or_create_collection().metadata or {}).get("embed_model")
    if index_model and index_model != settings.embed_model:
        sys.exit(f"Index {settings.chroma_collection_name} was built with {index_model}, "
                 f"but EMBED_MODEL is {settings.embed_model}: queries would be meaningless.")
    monitor = ResourceMonitor()
    try:
        with monitor:
            for n, (item, mode) in enumerate(todo, 1):
                record = await run_one(item, mode, with_ragas=not args.no_ragas, with_judge=not args.no_judge)
                with records_path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
                c = record["correctness"]
                print(f"[{n}/{len(todo)}] {mode.key} {item.id} {c.get('verdict'):9} "
                      f"terms={record['key_term_recall']} tools={record.get('tools')} "
                      f"{record['latency_s']}s :: {item.question[:60]}", flush=True)
    finally:
        await neo4j_client.close()
    # One entry per (re)started segment of the run
    res_path = out_dir / "resources.json"
    segments = json.loads(res_path.read_text(encoding="utf-8")) if res_path.exists() else []
    segments.append(monitor.report())
    res_path.write_text(json.dumps(segments, indent=1), encoding="utf-8")

    summary = export(load_records(records_path), out_dir, model_config=model_config, resources=segments)
    print("\n" + format_table(summary))
    print(f"\nResults: {out_dir}")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    asyncio.run(main())
