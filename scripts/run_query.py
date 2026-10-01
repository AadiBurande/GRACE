"""
CLI query runner — execute multi-hop queries from the terminal.

Usage:
    poetry run python ../scripts/run_query.py "Who is the CEO of NVIDIA?"
    poetry run python ../scripts/run_query.py --interactive
    poetry run python ../scripts/run_query.py --debug "What risk factors did NVIDIA disclose?"

Displays live schema, decomposed sub-questions, tool execution trace,
and final synthesized answer with cited sources.

Phase 0: Added --debug flag that writes a JSON diagnostic file
under backend/debug_runs/<query_id>.json with full chunk data,
LLM prompts/responses, and per-call timing.
"""

import asyncio
import json
import os
import sys
import time
from pathlib import Path

# Add backend to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))

from app.agents.orchestrator import run_agent
from app.graph.neo4j_client import neo4j_client
from app.tools.schema_tool import fetch_live_schema, format_schema_for_prompt
from app.utils.logging import setup_logging
from app.vector.chroma_client import chroma_client


# ── Debug mode detection ─────────────────────────────────────────────────────

def _is_debug_mode() -> bool:
    """Check if debug mode is enabled via --debug flag or GRACE_DEBUG=1."""
    return "--debug" in sys.argv or os.environ.get("GRACE_DEBUG") == "1"


DEBUG_MODE = False  # Set at startup


def print_header(text: str, char: str = "=") -> None:
    """Print a formatted header."""
    print(f"\n{char * 60}")
    print(f"  {text}")
    print(f"{char * 60}")


def print_sub_questions(sub_questions: list) -> None:
    """Print decomposed sub-questions with tool assignments."""
    print(f"\n[Decomposition] {len(sub_questions)} sub-question(s):")
    for i, sq in enumerate(sub_questions):
        deps = sq.get("dependencies", [])
        dep_str = f" (depends on: {', '.join(deps)})" if deps else ""
        tool = sq.get("preferred_tool", "?")
        status = sq.get("status", "?")
        icon = {"completed": "[OK]", "failed": "[FAIL]", "pending": "[...]", "running": "[>>]"}.get(status, "[?]")
        print(f"  {icon} SQ-{i}: [{tool}] {sq.get('question', '')}{dep_str}")


def print_tool_history(tool_history: list) -> None:
    """Print tool execution trace with correct confidence values."""
    print(f"\n[Tools] Execution Trace ({len(tool_history)} call(s)):")
    for entry in tool_history:
        status = entry.get("status", "?")
        icon = "[OK]" if status == "completed" else "[FAIL]"
        latency = entry.get("latency_ms", 0)
        # Phase 0 fix: use the right confidence keys
        # Priority: llm_confidence (Phase 5 scorer) > raw_confidence (tool) > 0
        confidence = entry.get("llm_confidence",
                      entry.get("raw_confidence", 0))
        tool = entry.get("tool", "?")
        question = entry.get("question", "?")[:60]
        attempt = entry.get("attempt", 1)
        print(f"  {icon} [{tool}] {question}")
        print(f"     confidence={confidence:.2f}, latency={latency:.0f}ms, "
              f"sources={entry.get('source_refs_count', 0)}, attempt={attempt}")
        if entry.get("escalated_to"):
            print(f"     → escalated to: {entry['escalated_to']}")
        if entry.get("confidence_justification"):
            print(f"     reason: {entry['confidence_justification'][:100]}")
        if entry.get("error"):
            print(f"     [!] Error: {entry['error']}")


def print_evidence(evidence: list) -> None:
    """Print gathered evidence summaries — show ALL items with detail."""
    print(f"\n[Evidence] ({len(evidence)} item(s)):")
    for i, ev in enumerate(evidence):
        tool = ev.get("tool_name", "?")
        confidence = ev.get("raw_confidence", 0)
        content = ev.get("content", "")
        source_refs = ev.get("source_refs", [])

        print(f"  [{i}] ({tool}, confidence={confidence:.2f}, sources={len(source_refs)})")

        # Show individual source references with metadata
        for j, ref in enumerate(source_refs[:5]):  # Show first 5 refs
            doc_id = ref.get("document_id", "?")
            page = ref.get("page", 0)
            chunk_id = ref.get("chunk_id", "?")
            src_id = ref.get("source_id", "?")
            print(f"      [{src_id}] {doc_id} p.{page} chunk={chunk_id}")
        if len(source_refs) > 5:
            print(f"      ... and {len(source_refs) - 5} more")

        # Show content preview
        content_preview = content[:500] + "..." if len(content) > 500 else content
        # Show just the first few lines
        preview_lines = content_preview.split("\n")[:5]
        for line in preview_lines:
            if line.strip():
                print(f"      {line.strip()[:120]}")


def print_answer(final_answer: str, claims: list) -> None:
    """Print the final synthesized answer."""
    print_header("ANSWER", "-")
    print(f"\n{final_answer}")
    if claims:
        print(f"\n[Claims] ({len(claims)}):")
        for i, claim in enumerate(claims):
            source_ids = claim.get("source_ids", claim.get("evidence_ids", []))
            conf = claim.get("confidence", 0)
            print(f"  {i+1}. {claim.get('claim', '')} (confidence={conf:.2f}, sources={len(source_ids)})")
            if source_ids:
                # Show resolved source IDs
                for sid in source_ids[:3]:
                    print(f"      -> {sid}")
                if len(source_ids) > 3:
                    print(f"      ... and {len(source_ids) - 3} more")


def _save_debug_output(result, elapsed: float) -> None:
    """Save detailed debug output as JSON when --debug is active."""
    debug_dir = Path(__file__).resolve().parent.parent / "backend" / "debug_runs"
    debug_dir.mkdir(parents=True, exist_ok=True)

    query_id = result.query_id
    debug_data = {
        "query_id": query_id,
        "question": result.user_question,
        "elapsed_seconds": round(elapsed, 2),
        "status": result.status,
        "sub_questions": [sq.model_dump() for sq in result.sub_questions],
        "tool_history": result.tool_history,
        "evidence": [],
        "claims": result.claims,
        "final_answer": result.final_answer,
        "provenance_records": [pr.model_dump() for pr in result.provenance_records],
        "confidence_scores": getattr(result, "confidence_scores", {}),
    }

    # Detailed evidence with full chunk text
    for ev in result.evidence:
        ev_dict = ev.model_dump()
        # Include full content (not truncated)
        debug_data["evidence"].append(ev_dict)

    output_path = debug_dir / f"{query_id}.json"
    output_path.write_text(
        json.dumps(debug_data, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\n[Debug] Full diagnostic saved to: {output_path}")


async def run_single_query(question: str) -> None:
    """Run a single query through the full agentic pipeline."""
    print_header(f"QUERY: {question}")

    # Connect to services
    await neo4j_client.connect()
    chroma_client.connect()

    # Show schema summary
    print("\n[Schema] Fetching live graph schema...")
    schema = await fetch_live_schema()
    schema_text = format_schema_for_prompt(schema)
    print(f"   Nodes: {', '.join(schema.node_labels)}")
    print(f"   Relationships: {', '.join(schema.relationship_types)}")
    print(f"   Connection patterns: {len(schema.connection_patterns)}")

    # Run the agent
    print("\n[Agent] Running agentic pipeline...")
    start_time = time.time()

    result = await run_agent(question)

    elapsed = time.time() - start_time

    # Display results
    print_sub_questions([sq.model_dump() for sq in result.sub_questions])
    print_tool_history(result.tool_history)
    print_evidence([ev.model_dump() for ev in result.evidence])
    print_answer(result.final_answer, result.claims)

    # Summary
    print_header("SUMMARY", "-")
    print(f"  Query ID:       {result.query_id}")
    print(f"  Status:         {result.status}")
    print(f"  Sub-questions:  {len(result.sub_questions)}")
    print(f"  Evidence items: {len(result.evidence)}")
    print(f"  Claims:         {len(result.claims)}")
    print(f"  Provenance:     {len(result.provenance_records)} source references")
    print(f"  Total time:     {elapsed:.1f}s")

    # Debug output
    if DEBUG_MODE:
        _save_debug_output(result, elapsed)

    # Cleanup
    await neo4j_client.close()


async def interactive_mode() -> None:
    """Run queries interactively in a loop."""
    print_header("GRACE -- Interactive Query Mode")
    print("Type your question and press Enter. Type 'quit' to exit.\n")

    # Connect once
    await neo4j_client.connect()
    chroma_client.connect()

    while True:
        try:
            question = input("\n[?] Question: ").strip()
            if not question:
                continue
            if question.lower() in ("quit", "exit", "q"):
                print("Goodbye!")
                break

            start_time = time.time()
            result = await run_agent(question)
            elapsed = time.time() - start_time

            print_sub_questions([sq.model_dump() for sq in result.sub_questions])
            print_tool_history(result.tool_history)
            print_evidence([ev.model_dump() for ev in result.evidence])
            print_answer(result.final_answer, result.claims)
            print(f"\n[Time] Total: {elapsed:.1f}s | "
                  f"Sub-questions: {len(result.sub_questions)} | "
                  f"Evidence: {len(result.evidence)} | "
                  f"Claims: {len(result.claims)}")

            if DEBUG_MODE:
                _save_debug_output(result, elapsed)

        except KeyboardInterrupt:
            print("\nGoodbye!")
            break
        except Exception as e:
            print(f"\n[Error] {e}")

    await neo4j_client.close()


if __name__ == "__main__":
    # Fix Windows console encoding for Unicode
    if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

    setup_logging()

    # Set debug mode globally
    DEBUG_MODE = _is_debug_mode()
    if DEBUG_MODE:
        print("[Debug] Debug mode enabled — will save diagnostic JSON after each query")

    if "--interactive" in sys.argv or "-i" in sys.argv:
        asyncio.run(interactive_mode())
    else:
        # Collect non-flag arguments as the question
        question = " ".join(
            arg for arg in sys.argv[1:]
            if not arg.startswith("-")
        )
        if question:
            asyncio.run(run_single_query(question))
        else:
            print("Usage: poetry run python scripts/run_query.py \"Your question here\"")
            print("       poetry run python scripts/run_query.py --debug \"Your question\"")
            print("       poetry run python scripts/run_query.py --interactive")
