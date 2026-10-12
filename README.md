# GRACE — Multimodal Agentic GraphRAG over SEC filings

> Ask a question about a company's SEC filings and watch an agent split it into parts, check its plan against the live knowledge-graph schema, send each part to the tool that can answer it (text search, graph lookup, chart reading), rate the evidence it gets back, and answer in claims that each cite their source and are checked against it.

**B.Tech capstone · research paper · patent track** — Aadi Burande

Everything runs locally on a 6 GB laptop GPU: a 4.7-billion-parameter language model, an embedding model and a reranker. No hosted model is needed.

| Document | What it is |
|---|---|
| [docs/paper_draft.md](docs/paper_draft.md) | The research paper draft, with every result table |
| [docs/patent_claim_outline.md](docs/patent_claim_outline.md) | Claim outline for a patent agent, with the measured evidence per claim |
| [backend/eval/ANALYSIS.md](backend/eval/ANALYSIS.md) | The full evaluation record, phase by phase |
| [docs/assumptions.md](docs/assumptions.md), [docs/architecture_decisions.md](docs/architecture_decisions.md) | Decisions made under ambiguity |

---

## What was measured

Two question sets were frozen (by SHA-256) before the work they test and each was run once: three runs of the vector-search baseline and three of the full system, same models, graded by a separate judge model.

| Frozen set | Questions | Baseline | GRACE | Difference (95% bootstrap interval) |
|---|---|---|---|---|
| Held-out v4: figures, segments, customers, suppliers, competitors, products, strategy (final system, 78 filings) | 30 | 0.52 | **0.79** | +0.27 (+0.17 to +0.38) |
| Held-out v3: leadership, role wording, strategy text, charts, unnamed companies (first-stage system, 42 filings) | 50 | 0.56 | 0.61 | +0.06 (−0.03 to +0.14) |

- **The gain comes from sourced structured facts.** All 27 held-out v4 answers written from figures read from SEC XBRL were graded correct, where the baseline scored 0.54 on the same questions; answers written from relationship rows scored 0.80 (baseline 0.56) and answers from text alone 0.79 (baseline 0.59).
- **The first result is not distinguishable from zero**, and removing any single mechanism (escalation, chart reading, validity dates, schema guidance) changed nothing measurable on that set.
- **Ablations on held-out v4 (one run each):** no escalation 0.70, no chart reading 0.73, timeless graph 0.78, no schema guidance 0.73, against 0.78 for the full system with the same seed. A single run varies by about 0.05 on this set, so none of these is a reliable difference in correctness. Behaviour did change: without schema guidance the planner sent 39 of 41 sub-questions to text search (tool-selection accuracy 0.25 against 0.82) and escalation had to recover them, at 30 seconds per question against 21.
- **RAGAS metrics (reimplemented, local judge) put the baseline's errors in retrieval.** On held-out v4 the two systems are about equally faithful to their evidence (0.79 and 0.83) and equally on topic (answer relevancy 0.85 and 0.83), but GRACE's evidence is useful for the reference answer much more often (context precision 0.73 against 0.50). On held-out v3 they do not differ on any of the three.
- **The evidence rating predicts which answers are right** (0.91 when every first tool was rated sufficient, 0.27 when no claim could be verified, on held-out v4), even though escalating on a low rating seldom repaired an answer.
- **Cost:** about 24 to 27 seconds per question against about 6 for the baseline.
- **Limits:** small sets written with the same AI assistant that helped build the system; one local judge model, which a hand-check disagreed with on 5 of 20 verdicts per set.

---

## How it works — and where each piece lives

| Piece | What it does | Code |
|---|---|---|
| **Schema-guided decomposition** | The live Neo4j schema goes into planning, and code then checks the routing against it: a figure, role or relationship the graph holds for the named company goes to a graph lookup; anything the graph cannot answer, and any "how / why" question, goes to text search. | `backend/app/agents/decomposition.py` (`ground_in_schema`), `app/tools/schema_tool.py` |
| **Evidence rating and escalation** | After every tool call a scorer rates the evidence on six bands (mapped to 0.10–0.92). Below 0.70 the agent tries another tool that can answer; every escalation is logged. | `app/agents/confidence.py`, `app/agents/escalation.py`, `app/agents/orchestrator.py` |
| **Time-versioned leadership graph** | Each filing is a dated snapshot. Replaying snapshots opens and closes edges (`valid_from` / `valid_to`) and deletes nothing. A proxy ends a director's tenure only when the directors extracted match the count the proxy itself states. Dates are filing dates, and answers say "reported in filings from … to …". | `app/graph/temporal.py`, `app/graph/leadership.py`, `app/graph/board_roster.py`, `app/graph/person_identity.py`, `app/tools/leadership_query.py` |
| **Financial facts from XBRL** | Annual revenue, profit, R&D, cash flow and assets with growth and margins, read from SEC XBRL and computed in code. No model reads a number. | `app/financials/xbrl.py`, `app/tools/fact_lookup.py`, `scripts/build_financial_facts.py` |
| **Business relationships** | Segment and product-line revenue and customer shares from each 10-K's inline XBRL; competitors and suppliers from the text, kept only with the sentence that names them. | `app/financials/ixbrl.py`, `app/graph/relationships.py`, `app/tools/relationship_lookup.py`, `scripts/build_relationships.py` |
| **Unnamed companies** | "The memory company headquartered in Boise" is resolved from attributes stored in the graph; no match or several matches produce a clarification, not a guess. | `app/tools/company_resolver.py`, `scripts/build_company_attributes.py` |
| **Claims, validation, fallback** | Each claim lists its evidence. A validator in code marks a claim unverified when its numbers or wording are not in that evidence. If no claim is verified, the plain retrieve-rerank-answer path answers and the trace says so. | `app/agents/synthesis.py`, `app/provenance/validator.py` |
| **Trace interface** | A React interface streams the sub-questions, tools, ratings, escalations and cited claims as they happen. | `frontend/` |

---

## Architecture

```mermaid
flowchart LR
    subgraph Build[Building the indexes]
        EDGAR[SEC EDGAR<br/>10-K and DEF 14A, HTML] --> CHUNK[chunks with<br/>section labels]
        CHUNK --> EMB[embeddinggemma] --> CHROMA[(ChromaDB<br/>35,191 passages)]
        CHUNK --> LEAD[leadership extraction,<br/>grounding, board-count check] --> REPLAY[replay in<br/>filing-date order]
        XBRL[SEC XBRL facts and<br/>inline XBRL tags] --> FACTS[figures, segments,<br/>product lines, customers]
        CHUNK --> REL[competitors, suppliers<br/>with supporting sentence]
        REPLAY & FACTS & REL --> NEO[(Neo4j<br/>every fact sourced)]
        EDGAR --> IMG[chart images]
    end
    subgraph Agent[LangGraph agent]
        Q[question] --> SCH[live schema] --> DEC[decomposition,<br/>routing checked<br/>against the schema]
        DEC --> EXE{each sub-question}
        EXE --> VEC[text search<br/>+ reranker] & GR[graph lookup<br/>fixed queries or Cypher] & VIS[chart reading]
        VEC & GR & VIS --> RATE[evidence rating]
        RATE -- "below 0.70" --> ESC[another tool] --> EXE
        RATE -- "0.70 or above" --> SYN[claims with<br/>evidence ids]
        SYN --> VAL[claim validator]
        VAL -- "no verified claim" --> FB[baseline answer]
        VAL --> ANS[cited answer]
    end
    CHROMA -.-> VEC
    NEO -.-> GR
    IMG -.-> VIS
    ANS -- SSE events --> UI[React UI<br/>trace and evidence]
```

---

## Quick start (clone → demo)

### Prerequisites
- Python 3.10+ and [Poetry](https://python-poetry.org/)
- Docker Desktop (for Neo4j)
- [Ollama](https://ollama.com/) running locally
- Node.js 18+
- About 16 GB of RAM and a GPU with 6 GB of VRAM or more (CPU works, slowly)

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
ollama pull qwen3.5:4b          # planning, rating, answers and chart reading
ollama pull embeddinggemma      # embeddings for the vector index
ollama pull qwen2.5:7b          # evaluation judge only
ollama pull nomic-embed-text    # RAGAS answer relevancy only
```
The reranker (`bge-reranker-v2-m3`) runs on the GPU behind the `llama-server` that ships with Ollama. The API and the evaluation start it themselves; `scripts/serve_reranker.py start|status|stop` does it by hand.

### Models (configurable per role)
Every model is a role set in `.env` (see `.env.example`):

| Role | Setting | Used for |
|---|---|---|
| LLM | `LLM_PROVIDER`, `LLM_MODEL`, `LLM_NUM_CTX` (8192), `LLM_THINK`, `LLM_TEMPERATURE`, `LLM_SEED` | planning, routing, evidence rating, Cypher, answers |
| Vision | `VISION_PROVIDER`, `VISION_MODEL` | reading charts |
| Embeddings | `EMBED_MODEL`, `EMBED_NUM_CTX` (2048), `EMBED_QUERY_PREFIX`, `EMBED_DOCUMENT_PREFIX` + `CHROMA_COLLECTION_NAME` | the vector index (change together, then `scripts/reembed_collection.py`) |
| Reranker | `RERANK_PROVIDER` (`none`/`local`/`llamacpp`), `RERANK_MODEL` | reordering retrieval candidates, 20 → 8 (baseline and GRACE alike) |
| Judge | `EVAL_JUDGE_MODEL` | grading in evaluation only |

Providers: `ollama`, `llamacpp` (any OpenAI-compatible server, `*_BASE_URL`), `api` (`API_VENDOR` + `API_MODEL`, needs a key) and `auto` (default for LLM and vision): the API model if an API key is set and the API answers a health check, otherwise local Ollama. The choice is made once per process, so a run never mixes models. Embeddings never switch automatically, because the index is tied to its model. Every evaluation run writes its exact models to `model_config.json` and refuses to resume with different ones. The comparison behind the current choice is in `backend/eval/PHASE2_REPORT.md`.

### 3. Start Neo4j
```bash
docker compose up -d neo4j     # browser: http://localhost:7474  (neo4j / graphrag_dev_2024)
```

### 4. Build the data (one-time; several hours on a 6 GB GPU for all 78 filings)
Run from `backend/`:
```bash
poetry run python ../scripts/download_filings.py                                   # the original ten companies → data/raw
poetry run python ../scripts/download_filings.py --group phase5 --filed-through 2026-09-24   # the twelve added later
python ../scripts/check_corpus.py --raw                                            # every filing belongs to its company?
poetry run python ../scripts/ingest_documents.py                                   # chunk, label sections, embed → ChromaDB
poetry run python ../scripts/build_leadership_graph.py                             # leadership facts → versioned edges
python ../scripts/add_period_of_report.py                                          # fiscal-year end of each 10-K → manifest
poetry run python ../scripts/build_company_profiles.py                             # one-line company profiles
poetry run python ../scripts/build_company_attributes.py --write-graph             # headquarters, industry (for unnamed companies)
poetry run python ../scripts/build_auditors.py --write-graph                       # auditor of record per 10-K
poetry run python ../scripts/build_financial_facts.py --write-graph                # SEC XBRL figures and derived metrics
poetry run python ../scripts/build_relationships.py                                # segments, customers, suppliers, competitors
poetry run python ../scripts/extract_filing_images.py                              # chart images → data/images
```
Every stage can be rerun after an interruption. The model's extractions are cached and tracked in git (`leadership_cache.json`, `roster_cache.json`, `relationships_cache.json` per filing), so `build_leadership_graph.py --replay-only` and `build_relationships.py --replay-only` rebuild the graph without any model call.

Reports on what was built: `scripts/coverage_report.py` (per company), `scripts/board_validation.py` (each proxy's board against its own count).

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
| How did ON Semiconductor's revenue change between 2024 and 2025? | XBRL figures, growth computed in code |
| Which companies name TSMC as a supplier? | relationship lookup across companies |
| Who was CEO of Intel in the earlier filing, and who is CEO now? | time-versioned leadership |
| Which director sits on the boards of both Cadence and Lam Research? | join over two proxy statements |
| What supply-chain risks did NVIDIA disclose? | text search scoped to risk factors, claim validation |
| What does NVIDIA's stock performance graph show? | chart reading (values are approximate) |

---

## Tests and evaluation

```bash
make test               # backend (pytest) + frontend (Vitest)
# backend only, from backend/:  OPENBLAS_NUM_THREADS=1 poetry run pytest tests/unit -q
```

**Question sets**

| Set | File | Questions | Role |
|---|---|---|---|
| Development set | `backend/data/evaluation/eval_set.json` | 50 | development; fixes were made while looking at it |
| Held-out v1 | `backend/data/evaluation/heldout_set.json` | 25 | inspected after its first run, so development data since |
| Held-out v3 | `backend/eval/heldout_v3.jsonl` | 50 | **frozen**; run once, on the first-stage system |
| Held-out v4 | `backend/eval/heldout_v4.jsonl` | 30 | **frozen**; run once, on the final system |

The frozen files are never edited and nothing is tuned against them. A unit test fails if either hash changes, and every run verifies the hash before it starts.

**Systems (ablation modes)**

| Mode | System | Switched off |
|---|---|---|
| A | vector-search baseline (retrieve 20 → rerank to 8 → answer) | everything else |
| B | agent without escalation | escalation |
| C | agent without chart reading | the chart tool |
| D | full system | — |
| E | full system, graph treated as timeless | validity dates |
| F | full system, decomposition without the schema | schema guidance |

```bash
# from backend/ — stop the API server first on a 16 GB machine
poetry run python ../scripts/run_evaluation.py --set heldout_v4 --modes A D --seed 42 --no-judge --no-ragas --label my-run
poetry run python ../scripts/run_evaluation.py --set heldout_v4 --judge-only eval/results/<run> --judge-model qwen2.5:7b --no-ragas
poetry run python ../scripts/aggregate_runs.py eval/results/<run_seed42> eval/results/<run_seed43> eval/results/<run_seed44> --modes A D
poetry run python ../scripts/custom_metrics.py eval/results/<run> ...      # tool selection, escalation, cost
poetry run python ../scripts/compute_ragas.py --set heldout_v4 eval/results/<run> ... --modes A D   # RAGAS from saved answers
```
Answers are generated first and graded afterwards by one fixed judge, so the judge never changes with the system under test.

Metrics: answer correctness (judge: correct / partial / incorrect), key-term recall, tool-selection accuracy, escalation-catch rate, latency, and RAGAS faithfulness / answer relevancy / context precision (reimplemented from the RAGAS definitions with the local judge; see `docs/assumptions.md`). Results live in `backend/eval/results/`; the reading of them is in `backend/eval/ANALYSIS.md`.

`scripts/run_api_eval.py` runs question lists through the live API exactly as the interface does.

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
| `GET` | `/documents`, `/documents/{id}` | Filings with index and graph status, sections, assets |

Finished runs persist to `backend/data/query_runs/`. The event contract is `backend/app/agents/events.py`, mirrored in `frontend/src/api/types.ts`.

---

## Project structure
```
backend/app/
  agents/       decomposition, orchestrator (LangGraph), evidence rating, escalation, section scope, synthesis, events
  tools/        text search, graph query, fact lookup, relationship lookup, leadership queries, company resolver, chart reading, schema
  graph/        Neo4j client, leadership extraction, board rosters, person identity, relationships, auditors, temporal replay
  financials/   SEC XBRL facts (xbrl.py) and inline XBRL breakdowns (ixbrl.py)
  provenance/   source records, claim validator
  evaluation/   question sets, baseline, metrics, RAGAS metrics, ablation modes, runner
  ingestion/    loaders, chunker, section labels, embeddings
  vector/       ChromaDB client, retrieval, reranker
backend/eval/   frozen held-out sets, ANALYSIS.md, phase reports, results/
backend/tests/  unit + integration (live Neo4j tests skip when it is down)
frontend/src/   React interface: workspace, trace ledger, evidence drawer, filings browser
scripts/        one command per pipeline stage (download, check, ingest, graph, facts, evaluate, report)
data/metadata/  manifest, facts and relationship records with their sources, identity decisions
docs/           paper draft, patent claim outline, assumptions, architecture decisions
```

---

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `pytest` or a script exits silently with code 1, or `MemoryError` | RAM exhausted. Set `OPENBLAS_NUM_THREADS=1`, stop the API server during batch jobs, run `ollama stop qwen3.5:4b` to release the model. |
| An evaluation slows to a crawl when grading starts | The answer model and the 7B judge do not fit on a 6 GB GPU together. Generate answers first (`--no-judge`), then grade (`--judge-only`). |
| Ollama's `llama-server` grows to more than 10 GB during long jobs | Known growth over many long prompts; the batch scripts unload the model between filings. Restart Ollama if it happens elsewhere. |
| `WinError 10013` / port 8000 in use when starting uvicorn | Another backend is already running: `Get-NetTCPConnection -LocalPort 8000` (PowerShell) and stop it. |
| An answer is about the wrong company | Check the log for `decomposition_leak_dropped` / `cypher_company_leak`: the guards reject sub-questions or Cypher naming a company you did not ask about. |
| A filing's answers look like another company's | Run `python scripts/check_corpus.py`; purge with `scripts/purge_documents.py --ticker X --cik N --yes` and download again. |
| Leadership answers are empty | Build the graph: `make graph-leadership` (or `--replay-only` if the caches exist). |
| A long background job stalls for hours | The PC slept. Jobs resume from their caches: rerun the same command. |

---

## Limitations

- **Small question sets, one judge.** The frozen sets have 50 and 30 questions, written with the same AI assistant that helped build the system. One local model grades them, and a hand-check disagreed with 5 of 20 of its verdicts on each set.
- **Financial figures are annual and consolidated.** Segment, product and customer figures and the names of competitors and suppliers come from each company's latest annual report only, and only as far as the filing discloses them (most filings do not name their customers).
- **Leadership dates are filing dates**, not dates of appointment or departure. Four of the 46 proxy statements do not match a board size they state, three of them because they state none (`backend/eval/results/phase6_board_validation.md`), so those four end no director's tenure.
- **Charts:** values read from chart images are approximate, and dense pay-versus-performance charts with overlapping lines are misread. Answers label chart values as approximate.
- **Skyworks and Qorvo** merged on 2026-10-05. Only their earlier filings are indexed, and answers about them say "reported in filings through …".
- **Old unsourced edges:** about 140 edges of an early generic extraction from three filings (risks, partnerships, acquisitions) remain in the graph. The fixed lookups do not use them.
- **Speed:** the full system takes about four to five times as long per question as the baseline.

MIT License
