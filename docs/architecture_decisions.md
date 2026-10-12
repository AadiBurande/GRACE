# Architecture Decisions

This document records key architectural decisions and their rationale.

## ADR-001: LLM Provider Abstraction

**Decision:** All LLM calls go through a common `LLMProvider` abstract interface. Switching providers is a config change per role (`LLM_PROVIDER=ollama|llamacpp|api|auto`, likewise for vision, embeddings and the reranker), never scattered code changes.

**Rationale:** Development uses Ollama (free, local, fast iteration), and the interface keeps a hosted model one setting away without touching any agent or tool code. In the end every reported evaluation ran on local models only (answer model `qwen3.5:4b`, judge `qwen2.5:7b`); no hosted model was configured. A run records its exact models and refuses to resume with different ones, so one run never mixes models.

## ADR-002: Pydantic Data Contracts First

**Decision:** All data contracts (Section 2 of the Master Build Prompt) are implemented as Pydantic models before any functional code. Every component depends on these typed interfaces.

**Rationale:** This prevents the "untyped dict" antipattern where data shapes drift across modules. Malformed LLM output is caught at the Pydantic validation boundary, never in the database.

## ADR-003: Structured JSON Logging

**Decision:** All logging uses `structlog` for JSON output, with request-ID tracking. No `print()` statements anywhere.

**Rationale:** Machine-parseable logs are essential for the evaluation chapter (escalation events, tool traces, provenance validation) and for debugging the agentic pipeline where multiple async operations interleave.

## ADR-004: Temporal Versioning Built In From Phase 1

**Decision:** The `Relationship` model includes `valid_from` and `valid_to` fields from the start, even though temporal upsert logic is Phase 3.

**Rationale:** Retrofitting temporal fields onto an existing schema is error-prone. The data model carries the temporal contract from day one.

## ADR-005: DEF-14A Proxy Statements in Core Corpus

**Decision:** Every company's DEF-14A proxy statement is ingested alongside 10-Ks. All models carry a `filing_type` field.

**Rationale:** Board-overlap questions (the flagship multi-hop demo) are unreliable when extracted from 10-Ks where board data is inconsistent. Proxy statements are the authoritative source for governance data.

## ADR-006: A Model Never Reads or Computes a Number (Phase 6)

**Decision:** Financial figures come from SEC XBRL tags, selected and computed in code (`app/financials/xbrl.py`, `app/financials/ixbrl.py`). Questions about a figure are answered by fixed queries whose rows are formatted in code (`app/tools/fact_lookup.py`, `app/tools/relationship_lookup.py`). The model recognises what is asked and words the rows.

**Rationale:** The first generic extraction recorded NVIDIA's fiscal 2026 revenue as $31.0 billion where the filing says $215.9 billion, and a retrieval baseline scored 0.00 on questions asking for an R&D figure and its share of revenue. On held-out v4 every answer that rested on tag-read figures was graded correct.

## ADR-007: A Missing Name Ends a Tenure Only When the Extraction Is Shown Complete (Phase 6)

**Decision:** A proxy statement ends a director's tenure only when the directors extracted from it are exactly as many as the proxy itself states (`app/graph/board_roster.py`). An incomplete extraction can open edges and closes none.

**Rationale:** Closing an edge on absence alone had recorded five sitting directors as departed. The filing's own count is evidence that does not depend on the model's confidence.

## ADR-008: Every Fact Stores Its Source

**Decision:** Each graph fact stores the filing, the accession number, the fiscal year and period, and either the XBRL tag or the section and quoted sentence it rests on. Unsourced facts from the first extraction were removed wherever a sourced replacement exists.

**Rationale:** An answer can only cite what the graph can attribute, and a wrong fact can only be traced and corrected if its origin is recorded.

## ADR-009: Question Sets Are Frozen Before the Work They Test

**Decision:** A held-out set is written from the filings, hashed and committed before the features it tests are built; a unit test fails if the hash changes; each set is run once and nothing is tuned afterwards (`backend/eval/ANALYSIS.md`).

**Rationale:** Scores on questions looked at during development did not carry over to new questions (graph categories at 1.00 on an early set, no gain on held-out v3).
