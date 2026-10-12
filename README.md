# GRACE — Multimodal Agentic GraphRAG

> Ask questions about SEC filings and watch an agent decompose them against a live knowledge-graph schema, route each part to the best tool (graph / vector / vision), score its own evidence and escalate when it is weak, and answer with claims that each cite — and are checked against — their source.

**B.Tech capstone · research paper · patent track** — Aadi Burande

---

## Three research contributions — and where they live

| # | Contribution | What it does | Code |
|---|---|---|---|
| 1 | **Schema-guided decomposition** | The live Neo4j schema goes into decomposition, and routing is then *bound* to it: a sub-question the graph cannot answer is rerouted to text search; a "who is the CEO / on the board" lookup is sent to the graph when the schema holds that relationship. Change the schema and the plan changes (tested). | `backend/app/agents/decomposition.py` (`ground_in_schema`), `app/tools/schema_tool.py` |
| 2 | **Confidence-scored escalation cascade** | After every tool call the agent rates whether the evidence answers the sub-question (categorical rubric → score). Below 0.70 it escalates (vector → graph → vision, or the tool the scorer suggests); every escalation is logged. | `app/agents/confidence.py`, `app/agents/escalation.py`, `app/agents/orchestrator.py` |
| 3 | **Temporally-versioned incremental graph** | Each filing is a dated snapshot of leadership. Replaying filings in date order opens and closes edges (`valid_from` / `valid_to`) — nothing is overwritten. The dates are **filing dates**: a fact is "reported in filings from … to …" (the first filing that reported it and the first that no longer did), not the day a person started or left, and answers word it that way. Intel's CEO change (interim co-CEOs → Lip-Bu Tan) is answerable "then vs. now". | `app/graph/temporal.py`, `app/graph/leadership.py`, `app/graph/entity_resolution.py`, `app/tools/leadership_query.py` |

Questions that don't follow the eval set's pattern: a question that says "the company" without naming one is resolved to a company first (`app/tools/company_resolver.py`: the model identifies it from one-line company profiles, the corpus confirms there is matching filing text, ambiguous questions get a clarification instead of a guess). "Why / how / strategy" questions are also searched with a passage written in filing language, kept as one step, and escalate to a re-search rather than to the graph or vision.

Supporting pieces: claim-level provenance with a validator that checks each claim's figures and wording against the text it cites (`app/provenance/validator.py`, `app/agents/synthesis.py`), and a live React trace UI (`frontend/`).

---

## Architecture

```mermaid
flowchart LR
    subgraph Ingestion
        EDGAR[SEC EDGAR<br/>10-K + DEF 14A] --> DL[download_filings.py] --> CHK[check_corpus.py]
        CHK --> CHUNK[section-aware<br/>parent/child chunks]
        CHUNK --> EMB[nomic-embed-text] --> CHROMA[(ChromaDB)]
        CHUNK --> LEAD[leadership extraction<br/>+ grounding] --> TEMP[temporal replay] --> NEO[(Neo4j<br/>versioned edges)]
    end
    subgraph Agent[LangGraph agent]
        Q[question] --> SCH[live schema] --> DEC[schema-guided<br/>decomposition]
        DEC --> EXE{per sub-question}
        EXE --> VEC[vector tool] & GR[graph tool<br/>templates / Cypher] & VIS[vision tool]
        VEC & GR & VIS --> CONF[confidence<br/>self-critique]
        CONF -- "< 0.70" --> ESC[escalate to<br/>next tool] --> EXE
        CONF -- "≥ 0.70" --> SYN[per-sub-question<br/>synthesis]
        SYN --> VAL[claim validator] --> ANS[cited answer]
    end
    CHROMA -.-> VEC
    NEO -.-> GR
    ANS -- SSE events --> UI[React UI<br/>trace · evidence]
```

---

## Quick start (clone → demo)

### Prerequisites
- Python 3.10+ and [Poetry](https://python-poetry.org/)
- Docker Desktop (for Neo4j)
- [Ollama](https://ollama.com/) running locally
- Node.js 18+
- ~16 GB RAM and a GPU with ≥ 6 GB VRAM recommended (CPU works, slowly)

### 1. Configure
```bash
git clone <repo-url>
cd multimodal-agentic-graphrag
cp .env.example .env          # set SEC_USER_AGENT to "Your Name your@email" (SEC requires it)
```

### 2. Install
```bash
cd backend && poetry install && cd ..
cd frontend && npm install && cd ..
ollama pull qwen2.5:7b
ollama pull nomic-embed-text
ollama pull qwen2.5vl:3b        # vision model for charts
```

### Models (configurable per role)
Every model GRACE uses is a role set in `.env` (see `.env.example`):

| Role | Setting | Used for |
|---|---|---|
| LLM | `LLM_PROVIDER`, `LLM_MODEL`, `LLM_NUM_CTX` (8192), `LLM_THINK` | planning, routing, confidence scoring, Cypher, answers |
| Vision | `VISION_PROVIDER`, `VISION_MODEL` | reading charts |
| Embeddings | `EMBED_MODEL`, `EMBED_NUM_CTX` (2048), `EMBED_QUERY_PREFIX`, `EMBED_DOCUMENT_PREFIX` + `CHROMA_COLLECTION_NAME` | the vector index (change together, then `scripts/reembed_collection.py`) |
| Reranker | `RERANK_PROVIDER` (`none`/`local`/`llamacpp`), `RERANK_MODEL` | reordering retrieval candidates (baseline and GRACE alike) |

Providers: `ollama`, `llamacpp` (any OpenAI-compatible server, `*_BASE_URL`), `api` (`API_VENDOR` + `API_MODEL`, needs a key) and `auto` (default for LLM and vision): the API model if an API key is set and the API answers a health check, otherwise local Ollama — decided once per process so a run never mixes models. Embeddings never switch automatically (the index is tied to its model). Every evaluation run writes the exact models (name, quantisation, provider, context size) to `model_config.json` and refuses to resume with different ones. The model comparison behind the current choice is in `backend/eval/PHASE2_REPORT.md`.

### 3. Start Neo4j
```bash
docker compose up -d neo4j     # browser: http://localhost:7474  (neo4j / graphrag_dev_2024)
```

### 4. Build the data (one-time, ~1–2 h on a 6 GB GPU)
Run from `backend/`:
```bash
poetry run python ../scripts/download_filings.py          # 10 companies × 10-K + DEF 14A → data/raw
python ../scripts/check_corpus.py --raw                   # every filing belongs to its company?
poetry run python ../scripts/ingest_documents.py          # chunk + embed → ChromaDB
poetry run python ../scripts/build_leadership_graph.py    # leadership facts → versioned Neo4j edges
python ../scripts/add_period_of_report.py                 # fiscal-year end of each 10-K → manifest
poetry run python ../scripts/build_company_profiles.py    # one-line company profiles (for "the company" questions)
poetry run python ../scripts/extract_filing_images.py     # charts referenced by the filings → data/images
```
Chunks are embedded with nomic-embed-text's task prefixes (`search_document:` / `search_query:`) into the collection `graphrag_chunks_v2`. An index built before this change can be converted without re-chunking: `poetry run python ../scripts/reembed_collection.py` (about 4 min).
Every stage is resumable: rerun the same command after an interruption. `build_leadership_graph.py --replay-only` rebuilds the graph from cached extractions without any LLM calls.

### 5. Run
```bash
# terminal 1 (backend/)
poetry run uvicorn app.main:app --reload --port 8000
# terminal 2 (frontend/)
npm run dev                    # http://localhost:5173
```
Open http://localhost:5173 and ask a question. `http://localhost:5173/query/fixture` shows a saved example run without any backend.

### Demo questions
| Question | Exercises |
|---|---|
| Who was CEO of Intel in the earlier filing, and who is CEO now? | temporal graph (#3) |
| Is there any overlap between the board members of NVIDIA and Intel? | graph multi-hop over proxies |
| What supply-chain risks did NVIDIA disclose? | text retrieval, claim validation |
| Who is AMD's CEO, and which third-party foundries does AMD rely on? | mixed graph + text, escalation |
| What does NVIDIA's stock performance graph show? | vision (Qwen2.5-VL reads the chart) |

---

## Tests and evaluation

```bash
make test               # backend (pytest) + frontend (Vitest)
# backend only, from backend/:  OPENBLAS_NUM_THREADS=1 poetry run pytest
```

**Evaluation** (Master Build Prompt Phase 8) — 50 hand-checked multi-hop questions over 8 categories (`backend/data/evaluation/eval_set.json`), run through six ablation modes:

| Mode | System | Ablates |
|---|---|---|
| A | vector-only RAG baseline (retrieve top-k → answer) | everything |
| B | agent without escalation | contribution #2 |
| C | agent without vision | vision |
| D | full system | — |
| E | full system, graph treated as timeless | contribution #3 |
| F | full system, decomposition without the schema | contribution #1 |

```bash
# from backend/ — stop the API server first on a 16 GB machine
poetry run python ../scripts/run_evaluation.py                          # 50 × A–F, ~5–6 h, resumable
poetry run python ../scripts/run_evaluation.py --modes A D --limit 5    # quick check
poetry run python ../scripts/run_evaluation.py --resume eval/results/<run>_evaluation
poetry run python ../scripts/run_evaluation.py --set heldout --modes A D  # 25 held-out questions, ~30 min
```
The **held-out set** (`backend/data/evaluation/heldout_set.json`) has 25 questions phrased unlike the eval set — company implied rather than named, paraphrased leadership, "why/how" strategy, new comparisons — with answers checked against the filings. It is never used for tuning; it measures whether fixes generalise.
Metrics: answer correctness (LLM judge), key-term recall, RAGAS faithfulness / answer relevancy / context precision (reimplemented per the RAGAS definitions, local judge — see `docs/assumptions.md`), tool-selection accuracy, escalation-catch rate, latency. Outputs: `evaluation_results.json/.csv`, `tool_trace_logs.jsonl`, `escalation_logs.jsonl`, `provenance_logs.jsonl`.

`scripts/run_api_eval.py` runs question lists through the live API exactly as the UI does.

---

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Component health (API, Neo4j, Chroma, Ollama) |
| `POST` | `/query` | Start a question → `query_id` (202); runs in the background, one at a time |
| `GET` | `/query/{id}/stream` | SSE stream of agent events; resumes via `Last-Event-ID` |
| `GET` | `/query/{id}/events?after=N` | Polling fallback for the same events |
| `GET` | `/query/{id}` | Result when finished, progress while running |
| `GET` | `/query/{id}/trace` | Raw execution trace |
| `GET` | `/query/{id}/sources` | Source records that claims' `evidence_ids` resolve to |
| `GET` | `/documents`, `/documents/{id}` | Filings with index / graph status, sections, assets |

Finished runs persist to `backend/data/query_runs/`. The event contract is `backend/app/agents/events.py`, mirrored in `frontend/src/api/types.ts`.

---

## Project structure
```
backend/app/
  agents/       decomposition, orchestrator (LangGraph), confidence, escalation, synthesis, events
  tools/        vector search, graph query (+ leadership templates), vision, schema
  graph/        Neo4j client, leadership extraction, entity resolution, temporal versioning
  provenance/   source records, claim validator
  evaluation/   dataset, baseline, metrics, RAGAS metrics, ablations, runner
  ingestion/    loaders, chunker, embeddings, generic entity extractor
backend/tests/  unit + integration (live Neo4j tests skip when it is down)
frontend/src/   React UI: workspace, trace ledger, evidence drawer, filings browser
scripts/        one CLI per pipeline stage (download, check, ingest, graph, evaluate)
docs/           assumptions.md, architecture_decisions.md
```

---

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `pytest` or a script exits silently with code 1, or `MemoryError` | RAM exhausted. Set `OPENBLAS_NUM_THREADS=1`, stop the API server during batch jobs, run `ollama stop qwen2.5:7b` to release the model. |
| Ollama's `llama-server` grows to >10 GB during long jobs | Known growth over many long prompts; the batch scripts unload the model between filings. Restart Ollama if it happens elsewhere. |
| `WinError 10013` / port 8000 in use when starting uvicorn | Another backend is already running: `Get-NetTCPConnection -LocalPort 8000` (PowerShell) and stop it. |
| An answer is about the wrong company | Check the log for `decomposition_leak_dropped` / `cypher_company_leak`: the guards reject sub-questions or Cypher naming a company you didn't ask about. |
| A filing's answers look like another company's | Run `python scripts/check_corpus.py`; purge with `scripts/purge_documents.py --ticker X --cik N --yes` and re-download. |
| Leadership answers are empty | Build the graph: `make graph-leadership` (or `--replay-only` if the caches exist). |
| A long background job stalls for hours | The PC slept. Jobs resume from their caches — rerun the same command. |

---

## Limitations (current)
- **Vision:** charts are the images the HTML filings embed (129 across 38 filings). A 3B vision model picks up series names and the dominant line reliably, but its values are approximate: it misreads overlapping lines and dense pay-versus-performance charts. Answers label chart values as approximate, and pay charts escalate to the proxy's text table.
- **Held-out v4 (Phase 6 result):** full system 0.79 against the vector baseline's 0.52 on 30 frozen questions about figures, segments, customers, suppliers, competitors, products and strategy (three runs each; `backend/eval/ANALYSIS.md`, Phase 6 Step 5).
- **Business relationships:** segments and product-line revenue, major customers with their share, suppliers and named competitors of every company, from its latest annual report — figures from the filing's inline XBRL, names from the text with the sentence they rest on (`scripts/build_relationships.py`, `backend/eval/results/phase6_relationships_coverage.md`; `backend/eval/ANALYSIS.md`, Phase 6 Step 4).
- **Leadership checks:** a proxy ends a director's tenure only when the directors extracted match the count the proxy itself states (42 of 46 proxies do; `backend/eval/results/phase6_board_validation.md`), and people who share a name across companies are one person only when a filing says so (`backend/eval/ANALYSIS.md`, Phase 6 Step 3).
- **Section labels:** every chunk carries the 10-K item or proxy section it belongs to, read from the filing's own headings (`scripts/relabel_sections.py`); the planner scopes text searches by section (`backend/eval/ANALYSIS.md`, Phase 6 Step 2).
- **Financial facts:** annual revenue, gross profit, operating income, net income, R&D, operating cash flow and total assets come from SEC XBRL (`scripts/build_financial_facts.py`), each with its tag, fiscal year, period and accession number; growth and margins are computed in code and figure questions are answered from these facts (`backend/eval/ANALYSIS.md`, Phase 6 Step 1). Auditors of record come from each 10-K's audit report.
- **Graph coverage:** leadership (CEO, executives, directors) is versioned for all 78 filings (22 companies since Phase 5; every reported evaluation ran on the earlier 42-filing corpus, tag `v2-phase4-corpus`). Per-company coverage and thin extractions: `backend/eval/PHASE5_REPORT.md`. Skyworks and Qorvo merged on 2026-10-05: only their earlier filings are indexed, and answers about them say "reported in filings through …"; supplier / competitor / customer relationships come from an early generic extraction of three 10-Ks and are sparse.
- **Local 7B model:** summaries occasionally overstate ("does not disclose" vs. "not found in the retrieved evidence"); the claims underneath are validated against their sources.

MIT License
