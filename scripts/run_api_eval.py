"""
Live API evaluation — runs questions through the running backend exactly as
the UI does (POST /query → event log → /sources) and checks each answer.

Unlike scripts/run_eval.py (which calls run_agent in-process), this needs no
second copy of the models in memory: it only talks HTTP to the backend you
already have running.

For every question it records:
  - status, latency, sub-questions, tool calls per tool, escalations
  - claims, verified claims, and whether every claim's evidence_ids resolve
    to a source record (provenance integrity)
  - topic / entity recall over the answer + cited source text (golden set)
  - template-echo claims (claims copied from prompt examples)

Usage (backend running on :8000):
    python scripts/run_api_eval.py                 # golden set + demo questions
    python scripts/run_api_eval.py --limit 5
    python scripts/run_api_eval.py --only demo
    python scripts/run_api_eval.py --base http://localhost:8000

Output: backend/eval/results/<timestamp>_api_eval.json + a console table.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx

ROOT = Path(__file__).resolve().parent.parent
GOLDEN_PATH = ROOT / "backend" / "eval" / "golden.jsonl"
RESULTS_DIR = ROOT / "backend" / "eval" / "results"

# The master prompt's five required demo questions, instantiated for this corpus.
DEMO_QUESTIONS: List[Dict[str, Any]] = [
    {"query": "Is there any overlap between the board members of NVIDIA and Intel?",
     "query_type": "demo_graph_multihop", "expected_topics": ["board", "director"],
     "expected_entities": ["NVIDIA", "Intel"], "difficulty": "hard"},
    {"query": "What supply-chain risks did NVIDIA disclose?",
     "query_type": "demo_text_retrieval", "expected_topics": ["supply", "manufactur"],
     "expected_entities": ["NVIDIA"], "difficulty": "medium"},
    {"query": "What revenue growth does the revenue chart in NVIDIA's 10-K show?",
     "query_type": "demo_visual", "expected_topics": ["revenue"],
     "expected_entities": ["NVIDIA"], "difficulty": "hard"},
    {"query": "How did NVIDIA's data center revenue compare with the growth its CEO described?",
     "query_type": "demo_mixed", "expected_topics": ["data center", "revenue"],
     "expected_entities": ["NVIDIA", "Huang"], "difficulty": "hard"},
    {"query": "Who was CEO of Intel in the earlier filing, and who is CEO now?",
     "query_type": "demo_temporal", "expected_topics": ["CEO"],
     "expected_entities": ["Intel", "Gelsinger", "Tan"], "difficulty": "hard"},
]

TEMPLATE_MARKERS = ("<specific", "<Company>", "<ID", "lack of guaranteed supply of wafer, component and capacity")


def load_questions(only: str | None, limit: int | None, questions_file: str | None = None) -> List[Dict[str, Any]]:
    if questions_file:
        # One question per line (plain text), or golden-style JSON lines
        qs = []
        for line in Path(questions_file).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            qs.append(json.loads(line) if line.startswith("{") else {"query": line, "query_type": "custom"})
        return qs[:limit] if limit else qs
    golden = [json.loads(l) for l in GOLDEN_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    if only == "golden":
        qs = golden
    elif only == "demo":
        qs = DEMO_QUESTIONS
    else:
        qs = golden + DEMO_QUESTIONS
    return qs[:limit] if limit else qs


def run_one(client: httpx.Client, entry: Dict[str, Any], timeout_s: float) -> Dict[str, Any]:
    started = time.time()
    res = client.post("/query", json={"question": entry["query"]})
    res.raise_for_status()
    qid = res.json()["query_id"]

    events: List[Dict[str, Any]] = []
    finished = False
    while time.time() - started < timeout_s:
        page = client.get(f"/query/{qid}/events", params={"after": len(events)}).json()
        events.extend(page["events"])
        if page["finished"]:
            finished = True
            break
        time.sleep(2)
    latency = time.time() - started

    result: Dict[str, Any] = {
        "query": entry["query"], "query_type": entry.get("query_type", "unknown"),
        "difficulty": entry.get("difficulty", ""), "query_id": qid,
        "latency_s": round(latency, 1), "finished": finished,
    }
    if not finished:
        result["status"] = "timeout"
        return result

    last = events[-1]
    result["status"] = "done" if last["type"] == "done" else "error"
    if last["type"] == "error":
        result["error"] = last.get("message")
        return result

    tool_calls: Dict[str, int] = {}
    for e in events:
        if e["type"] == "tool_call" and e["status"] == "running":
            tool_calls[e["tool"]] = tool_calls.get(e["tool"], 0) + 1
    decomposition = next((e for e in events if e["type"] == "decomposition"), {"sub_questions": []})
    sq_states = [e.get("state") for e in events if e["type"] == "sub_question_status" and e["status"] != "running"]
    escalations = [e for e in events if e["type"] == "escalation"]
    # Live escalation events carry new_confidence=0 (not known yet); the outcome is the
    # next confidence score for the same sub-question.
    gains = []
    for i, e in enumerate(events):
        if e["type"] != "escalation":
            continue
        nxt = next((c for c in events[i + 1:] if c["type"] == "confidence"
                    and c["sub_question_id"] == e["sub_question_id"]), None)
        if nxt is not None:
            gains.append(round(nxt["score"] - e["old_confidence"], 2))
    confidence_scores = [e["score"] for e in events if e["type"] == "confidence"]
    claims = last.get("claims", [])

    sources = client.get(f"/query/{qid}/sources").json()
    records = {r["source_id"]: r for r in sources["records"]}
    unresolved = [eid for c in claims for eid in c.get("evidence_ids", []) if eid not in records]
    cited_text = " ".join(
        records[eid].get("text", "") for c in claims for eid in c.get("evidence_ids", []) if eid in records
    )

    answer_text = (last.get("final_answer", "") + " " + " ".join(c["claim"] for c in claims)).lower()
    haystack = f"{answer_text} {cited_text.lower()}"
    topics = entry.get("expected_topics", [])
    entities = entry.get("expected_entities", [])
    found_topics = [t for t in topics if t.lower() in haystack]
    found_entities = [e for e in entities if e.lower() in haystack]

    result.update({
        "sub_questions": [
            {"question": sq["question"], "tool": sq["preferred_tool"]} for sq in decomposition["sub_questions"]
        ],
        "sub_question_states": sq_states,
        "tool_calls": tool_calls,
        "escalations": len(escalations),
        "escalation_gains": gains,
        "confidence_scores": confidence_scores,
        "claims": len(claims),
        "verified_claims": sum(1 for c in claims if c.get("verified")),
        "claims_detail": [
            {"claim": c["claim"], "verified": c.get("verified"), "sub_question_id": c.get("sub_question_id"),
             "notes": c.get("validation_notes", [])}
            for c in claims
        ],
        "vision_calls": tool_calls.get("vision", 0),
        "unresolved_evidence_ids": unresolved,
        "template_echo_claims": [c["claim"] for c in claims if any(m in c["claim"] for m in TEMPLATE_MARKERS)],
        "topic_recall": round(len(found_topics) / len(topics), 2) if topics else None,
        "entity_recall": round(len(found_entities) / len(entities), 2) if entities else None,
        "missing_entities": [e for e in entities if e not in found_entities],
        "final_answer": last.get("final_answer", "")[:600],
    })
    return result


def summarize(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    done = [r for r in results if r.get("status") == "done"]

    def avg(key: str) -> float | None:
        vals = [r[key] for r in done if isinstance(r.get(key), (int, float))]
        return round(sum(vals) / len(vals), 3) if vals else None

    return {
        "total": len(results),
        "done": len(done),
        "errors": sum(1 for r in results if r.get("status") == "error"),
        "timeouts": sum(1 for r in results if r.get("status") == "timeout"),
        "avg_latency_s": avg("latency_s"),
        "avg_topic_recall": avg("topic_recall"),
        "avg_entity_recall": avg("entity_recall"),
        "avg_claims": avg("claims"),
        "answers_with_no_claims": sum(1 for r in done if r.get("claims") == 0),
        "unresolved_citation_answers": sum(1 for r in done if r.get("unresolved_evidence_ids")),
        "template_echo_answers": sum(1 for r in done if r.get("template_echo_claims")),
        "questions_with_escalation": sum(1 for r in done if r.get("escalations")),
        "escalations_that_improved": sum(1 for r in done for g in r.get("escalation_gains", []) if g > 0),
        "escalations_total": sum(len(r.get("escalation_gains", [])) for r in done),
        "graph_used": sum(1 for r in done if r.get("tool_calls", {}).get("graph")),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--only", choices=["golden", "demo"], default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--questions", default=None, help="File of questions to run instead (one per line, or JSON lines)")
    parser.add_argument("--timeout", type=float, default=420.0, help="Per-question timeout in seconds")
    args = parser.parse_args()

    questions = load_questions(args.only, args.limit, args.questions)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = RESULTS_DIR / f"{stamp}_api_eval.json"

    results: List[Dict[str, Any]] = []
    with httpx.Client(base_url=args.base, timeout=30) as client:
        for i, entry in enumerate(questions, 1):
            try:
                r = run_one(client, entry, args.timeout)
            except Exception as e:  # keep going; record the failure
                r = {"query": entry["query"], "query_type": entry.get("query_type"), "status": "error", "error": str(e)}
            results.append(r)
            print(
                f"[{i}/{len(questions)}] {r.get('status'):7} {r.get('latency_s', 0):>6}s "
                f"claims={r.get('claims', '-')} esc={r.get('escalations', '-')} "
                f"topic={r.get('topic_recall')} ent={r.get('entity_recall')} :: {entry['query'][:70]}",
                flush=True,
            )
            # Save after every question so a long run is never lost
            out.write_text(json.dumps({"summary": summarize(results), "results": results}, indent=2), encoding="utf-8")

    print("\nSUMMARY", json.dumps(summarize(results), indent=2))
    print(f"Saved to {out}")


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    main()
