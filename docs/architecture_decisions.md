# Architecture Decisions

This document records key architectural decisions and their rationale.

## ADR-001: LLM Provider Abstraction

**Decision:** All LLM calls go through a common `LLMProvider` abstract interface. Switching providers is a config change (`LLM_PROVIDER=ollama|openai|anthropic`), never scattered code changes.

**Rationale:** Development uses Ollama (free, local, fast iteration). Evaluation uses hosted models (GPT-4o, Claude 3.5 Sonnet) for benchmark quality. The interface ensures we can swap without touching any agent/tool code.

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
