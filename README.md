<div align="center">

# GRACE

### Multimodal Agentic GraphRAG over SEC filings

**Ask a question about a company's filings. Watch the agent plan against a live knowledge-graph schema, route each part of the question to the tool that can actually answer it, rate the evidence it gets back, and reply in claims that each cite — and are checked against — their source.**

[![local only](https://img.shields.io/badge/runs-100%25%20local-533afd?style=flat-square)](#tech-stack)
[![gpu](https://img.shields.io/badge/GPU-6%20GB%20laptop-533afd?style=flat-square)](#tech-stack)
[![model](https://img.shields.io/badge/model-qwen3.5%3A4b-5b5bd6?style=flat-square)](#tech-stack)
[![corpus](https://img.shields.io/badge/corpus-78%20filings%20%C2%B7%2022%20companies-5b5bd6?style=flat-square)](#the-corpus)
[![tests](https://img.shields.io/badge/tests-629%20backend%20%2B%2033%20frontend-16a34a?style=flat-square)](#tests-and-evaluation)
[![license](https://img.shields.io/badge/license-MIT-64748b?style=flat-square)](#license)

[Result](#the-result) · [How it works](#how-it-works) · [Architecture](#architecture) · [Quick start](#quick-start) · [Evaluation](#tests-and-evaluation) · [Limitations](#limitations) · [Paper](docs/paper_draft.md)

**B.Tech capstone · research paper · patent track** — Aadi Burande

</div>

---

## Why an agent, and not just retrieval

Questions about filings do not all have the same shape of answer. That is the whole premise.

| A question like this… | …needs | GRACE sends it to |
|---|---|---|
| *Which outside foundries make AMD's wafers?* | a paragraph of the annual report | text search, reranked |
| *What share of revenue did Analog Devices spend on R&D?* | two tagged numbers and a division | an XBRL fact lookup, divided **in code** |
| *Do NVIDIA and Qualcomm rely on any of the same foundries?* | a join across two filings | a graph lookup, intersected **in code** |
| *Who was Intel's CEO in the earlier filing, and who is it now?* | facts carrying a validity period | the time-versioned graph |
| *What does NVIDIA's stock-performance graph show?* | a chart image | a vision read (values approximate) |

Plain retrieval does the first row well. For the rest, a 4-billion-parameter model has to find a figure in a table that was flattened into text, compute with it, or reconcile two filings — and it does that unreliably. So GRACE takes the arithmetic away from the model and gives it sourced facts instead.

---

## What it looks like

A real run from the frozen evaluation set (`H4-21`, seed 42). The routing, rating, timing and verification are exactly as logged; the claim text is shortened for width, and the full record is in [`eval/results/`](backend/eval/results/):

```
?  Do NVIDIA and Qualcomm rely on any of the same foundries?
│
├─ plan      one sub-question, kept whole · routed to the graph
│            (the schema holds supplier facts for both companies)
├─ lookup    fixed query, no generated Cypher · the overlap is computed in code
├─ rating    "complete" → 0.92 · above the 0.70 threshold, no escalation
└─ answer    2 claims, both verified against their evidence     15.9 s · 4 model calls

   Both rely on TSMC and Samsung.

   ├─ claim  NVIDIA utilizes foundries such as TSMC and Samsung to produce
   │         semiconductor wafers.
   │         ✓ verified · E1 · DOC-NVDA-10-K-2026 · business relationships
   │
   └─ claim  Qualcomm's primary foundry suppliers include TSMC, Samsung
             Electronics and Global Foundries.
             ✓ verified · E2 · DOC-QCOM-10-K-2025 · business relationships
```

Every fact behind that answer stores its filing, accession number, fiscal year and period, and either the XBRL tag it was read from or the sentence it rests on. A claim whose numbers or wording are not in its cited evidence is shown as **unverified** rather than quietly passed off as sourced.

---

## The result

Two question sets were written from the filings and **frozen by SHA-256 before the work they test existed**. Each was run once: three runs of the baseline, three of the full system, same models, graded by a separate judge.

<div align="center">

| Frozen set | Questions | Baseline | GRACE | Difference (95% bootstrap) |
|---|:---:|:---:|:---:|:---:|
| **Held-out v4** — figures, segments, customers, suppliers, competitors, products, strategy | 30 | 0.52 | **0.79** | **+0.27** (+0.17 … +0.38) |
| **Held-out v3** — leadership, role wording, strategy text, charts, unnamed companies | 50 | 0.56 | 0.61 | +0.06 (−0.03 … +0.14) |

</div>

The first row is a clear win. The second includes zero, and we report it as such.

**Where the gain comes from.** Split GRACE's 90 answers on held-out v4 by the evidence each was written from, with the baseline's score on the same questions in the same runs:

| Answer written from | Answers | GRACE | Baseline, same questions |
|---|:---:|:---:|:---:|
| Figures read from SEC XBRL | 27 | **1.00** | 0.54 |
| Relationship rows (segments, customers, suppliers, competitors) | 35 | 0.80 | 0.56 |
| Filing text only | 17 | 0.79 | 0.59 |
| No verified claim → baseline fallback | 11 | 0.27 | 0.27 |

Every single answer that rested on a tag-read figure was graded correct. The baseline scored **0.00** in every run on the R&D questions, which ask for a figure plus a ratio.

<details>
<summary><b>The honest parts — ablations, RAGAS, and what did not work</b></summary>

<br>

**Ablations on held-out v4** (one run each, same seed as the full system's 0.78):

| Switched off | Correctness |
|---|:---:|
| Escalation | 0.70 |
| Chart reading | 0.73 |
| Validity dates (timeless graph) | 0.78 |
| Schema guidance | 0.73 |
| *— nothing (full system)* | *0.78* |

**None of these is a reliable difference in correctness.** Held-out v4 contains no chart question, so removing chart reading *cannot* matter — yet it moved the score by 0.05. That is the noise floor of a single run on this set, and every ablation sits inside it.

What did change is behaviour. Without schema guidance the planner sent **39 of 41** sub-questions to text search (tool-selection accuracy 0.25 against 0.82) and escalation had to haul 11 of 19 weak sub-questions back to the graph — at 30 seconds per question instead of 21. The routing check, not the model's reading of the schema, is what connects questions to facts.

**RAGAS metrics** (reimplemented from the published definitions, local judge) locate the baseline's errors in retrieval, not generation:

| Metric | Baseline | GRACE |
|---|:---:|:---:|
| Faithfulness | 0.79 | 0.83 |
| Answer relevancy | 0.85 | 0.83 |
| **Context precision** | **0.50** | **0.73** |

The two systems are about equally faithful to what they read. The difference is whether what they read holds the answer.

**The evidence rating earns its keep as a signal, not as a trigger.** Answers whose first tools were all rated sufficient scored 0.91; answers where no claim could be verified scored 0.27. Escalating on a low rating, by contrast, seldom repaired an answer — the catch rate is 0.16 on one set and 0.37 on the other, and removing escalation altogether changed one verdict in 50 on the set where runs were exactly repeatable.

**Cost:** 24–27 seconds per question against about 6 for the baseline, and ~5 model calls against 1.

</details>

---

## How it works

| Piece | What it does | Code |
|---|---|---|
| **Schema-guided decomposition** | The live Neo4j schema goes into planning, then code checks the routing against it: a figure, role or relationship the graph holds for the named company goes to a graph lookup; anything the graph cannot answer, and any "how / why" question, goes to text search. | [`agents/decomposition.py`](backend/app/agents/decomposition.py) (`ground_in_schema`), [`tools/schema_tool.py`](backend/app/tools/schema_tool.py) |
| **Evidence rating and escalation** | After every tool call a scorer rates the evidence on six bands (mapped to 0.10–0.92). Below 0.70 the agent tries another tool that *can* answer. Every escalation is logged with its before/after score. | [`agents/confidence.py`](backend/app/agents/confidence.py), [`agents/escalation.py`](backend/app/agents/escalation.py) |
| **Time-versioned leadership graph** | Each filing is a dated snapshot. Replaying them opens and closes edges (`valid_from` / `valid_to`) and deletes nothing. A proxy ends a director's tenure **only** when the directors extracted match the count the proxy itself states — the rule that un-did five wrongly recorded departures. | [`graph/temporal.py`](backend/app/graph/temporal.py), [`graph/board_roster.py`](backend/app/graph/board_roster.py), [`graph/person_identity.py`](backend/app/graph/person_identity.py) |
| **Financial facts from XBRL** | Revenue, profit, R&D, cash flow, assets, with growth and margins — read from SEC XBRL tags and computed in code. **No model ever reads or computes a number.** | [`financials/xbrl.py`](backend/app/financials/xbrl.py), [`tools/fact_lookup.py`](backend/app/tools/fact_lookup.py) |
| **Business relationships** | Segment and product-line revenue and customer shares from each 10-K's *inline* XBRL; competitors and suppliers from the text, kept only with the sentence that names them. | [`financials/ixbrl.py`](backend/app/financials/ixbrl.py), [`graph/relationships.py`](backend/app/graph/relationships.py) |
| **Unnamed companies** | "The memory company headquartered in Boise" is resolved from attributes stored in the graph with their sources. No match, or several, produces a clarification — never a guess. | [`tools/company_resolver.py`](backend/app/tools/company_resolver.py) |
| **Claims, validation, fallback** | Each claim lists its evidence. A validator in code marks it unverified when its numbers or wording are absent from that evidence. If nothing verifies, the plain retrieve-rerank-answer path replies and the trace says so. | [`agents/synthesis.py`](backend/app/agents/synthesis.py), [`provenance/validator.py`](backend/app/provenance/validator.py) |
| **Trace interface** | A React UI streams sub-questions, tools, ratings, escalations and cited claims as they happen. | [`frontend/`](frontend/) |

### Architecture

```mermaid
flowchart LR
    subgraph Build["🏗  Building the indexes"]
        direction TB
        EDGAR["SEC EDGAR<br/>10-K · DEF 14A"] --> CHUNK["chunks with<br/>section labels"]
        CHUNK --> EMB["embeddinggemma"] --> CHROMA[("ChromaDB<br/>35,191 passages")]
        CHUNK --> LEAD["leadership extraction<br/>+ board-count check"] --> REPLAY["replay in<br/>filing-date order"]
        XBRL["SEC XBRL<br/>+ inline tags"] --> FACTS["figures · segments<br/>customers · products"]
        CHUNK --> REL["competitors · suppliers<br/>with their sentence"]
        REPLAY --> NEO[("Neo4j<br/>every fact sourced")]
        FACTS --> NEO
        REL --> NEO
        EDGAR --> IMG["chart images"]
    end

    subgraph Agent["🤖  Answering a question"]
        direction TB
        Q(["question"]) --> SCH["live schema"] --> DEC["decomposition<br/>routing checked in code"]
        DEC --> EXE{"each<br/>sub-question"}
        EXE --> VEC["text search<br/>+ reranker"]
        EXE --> GR["graph lookup<br/>fixed queries"]
        EXE --> VIS["chart reading"]
        VEC --> RATE["evidence rating"]
        GR --> RATE
        VIS --> RATE
        RATE -. "below 0.70" .-> ESC["another tool"] -.-> EXE
        RATE == "0.70 or above" ==> SYN["claims with<br/>evidence ids"]
        SYN --> VAL{"claim<br/>validator"}
        VAL -- "nothing verified" --> FB["baseline answer"]
        VAL == verified ==> ANS(["cited answer"])
    end

    CHROMA -.-> VEC
    NEO -.-> GR
    IMG -.-> VIS
    ANS -- "SSE" --> UI["React UI<br/>trace · evidence"]
    FB -- "SSE" --> UI

    classDef source fill:#fef3c7,stroke:#b45309,color:#451a03
    classDef store fill:#ede9fe,stroke:#5b21b6,color:#2e1065
    classDef tool fill:#dbeafe,stroke:#1d4ed8,color:#172554
    classDef gate fill:#fee2e2,stroke:#b91c1c,color:#450a0a
    classDef out fill:#dcfce7,stroke:#15803d,color:#052e16
    class EDGAR,XBRL source
    class CHROMA,NEO,IMG store
    class VEC,GR,VIS,SCH,DEC tool
    class RATE,VAL,EXE,ESC gate
    class ANS,UI,SYN,FB out jdfsjvasgj
```

### Tech stack

| Layer | Choice | Note |
|---|---|---|
| **LLM** | `qwen3.5:4b` (Q4_K_M, Ollama) | 4.7 B params · 8192 ctx · thinking off · plans, rates, answers, reads charts |
| **Embeddings** | `embeddinggemma` | 307 M params, task prefixes |
| **Reranker** | `bge-reranker-v2-m3` | on the GPU behind Ollama's `llama-server`, 20 → 8 |
| **Judge** *(eval only)* | `qwen2.5:7b`, temperature 0 | never the system under test |
| **Vector store** | ChromaDB | 35,191 section-labelled passages |
| **Graph** | Neo4j 5 (Docker) | leadership, figures, relationships, auditors — all sourced |
| **Agent** | Python · LangGraph · FastAPI + SSE | one node per stage, every step streamed |
| **UI** | React · Vite · TypeScript | live trace ledger and evidence drawer |
| **Hardware** | RTX 4050 (6 GB) · 16 GB RAM | no hosted model, no API key, nothing leaves the machine |

### The corpus

78 filings from **22 US-listed semiconductor, semiconductor-equipment and EDA companies**, downloaded from EDGAR as HTML (10-K and DEF 14A, filed Sept 2024 – Sept 2026):

```
AMAT · AMD · AVGO · INTC · KLAC · LRCX · MU · NVDA · QCOM · TXN
ADI · MCHP · ON · MRVL · MPWR · TER · ENTG · MKSI · SNPS · CDNS · SWKS · QRVO
```

What the graph holds: **1,417** financial facts from XBRL · **766** relationship edges · **369** leadership edges (39 closed) · **32** auditors of record · **259** chart images. Every one carries its filing, accession number, fiscal year and period.

---

## Quick start

> **Prerequisites** — Python 3.10+ with [Poetry](https://python-poetry.org/), Docker Desktop, [Ollama](https://ollama.com/), Node 18+, ~16 GB RAM, GPU with ≥ 6 GB VRAM (CPU works, slowly).

```bash
# 1 · configure
git clone <repo-url> && cd multimodal-agentic-graphrag
cp .env.example .env          # set SEC_USER_AGENT to "Your Name your@email" (the SEC requires it)

# 2 · install
cd backend && poetry install && cd ..
cd frontend && npm install && cd ..
ollama pull qwen3.5:4b        # planning, rating, answers, charts
ollama pull embeddinggemma    # the vector index
ollama pull qwen2.5:7b        # evaluation judge only
ollama pull nomic-embed-text  # RAGAS answer relevancy only

# 3 · infrastructure
docker compose up -d neo4j    # browser at http://localhost:7474

# 4 · run (after building the data, below)
cd backend && poetry run uvicorn app.main:app --reload --port 8000
cd frontend && npm run dev    # http://localhost:5173
```

`http://localhost:5173/query/fixture` shows a saved example run **with no backend at all** — the fastest way to see the trace UI.

The reranker starts itself; `scripts/serve_reranker.py start|status|stop` does it by hand.

<details>
<summary><b>Building the data from scratch</b> (one-time, several hours on a 6 GB GPU)</summary>

<br>

Run from `backend/`:

```bash
poetry run python ../scripts/download_filings.py                     # the original ten companies → data/raw
poetry run python ../scripts/download_filings.py --group phase5 --filed-through 2026-09-24
python ../scripts/check_corpus.py --raw                              # does every filing belong to its company?
poetry run python ../scripts/ingest_documents.py                     # chunk, label sections, embed → ChromaDB
poetry run python ../scripts/build_leadership_graph.py               # leadership → versioned edges
python ../scripts/add_period_of_report.py                            # fiscal-year end of each 10-K → manifest
poetry run python ../scripts/build_company_profiles.py               # one-line company profiles
poetry run python ../scripts/build_company_attributes.py --write-graph   # HQ, industry (for unnamed companies)
poetry run python ../scripts/build_auditors.py --write-graph         # auditor of record per 10-K
poetry run python ../scripts/build_financial_facts.py --write-graph  # SEC XBRL figures + derived metrics
poetry run python ../scripts/build_relationships.py                  # segments, customers, suppliers, competitors
poetry run python ../scripts/extract_filing_images.py                # chart images → data/images
```

Every stage resumes after an interruption. Model extractions are cached **and tracked in git** (`leadership_cache.json`, `roster_cache.json`, `relationships_cache.json` per filing), so `build_leadership_graph.py --replay-only` and `build_relationships.py --replay-only` rebuild the whole graph with **zero** model calls.

Audit what was built: `scripts/coverage_report.py` (per company), `scripts/board_validation.py` (each proxy's board against its own stated count).

</details>

<details>
<summary><b>Models are roles</b> — swap any one of them from <code>.env</code></summary>

<br>

| Role | Settings | Used for |
|---|---|---|
| LLM | `LLM_PROVIDER`, `LLM_MODEL`, `LLM_NUM_CTX` (8192), `LLM_THINK`, `LLM_TEMPERATURE`, `LLM_SEED` | planning, routing, evidence rating, Cypher, answers |
| Vision | `VISION_PROVIDER`, `VISION_MODEL` | reading charts |
| Embeddings | `EMBED_MODEL`, `EMBED_NUM_CTX`, `EMBED_QUERY_PREFIX`, `EMBED_DOCUMENT_PREFIX`, `CHROMA_COLLECTION_NAME` | the vector index — change together, then `scripts/reembed_collection.py` |
| Reranker | `RERANK_PROVIDER` (`none`/`local`/`llamacpp`), `RERANK_MODEL` | 20 → 8 candidates, for the baseline and GRACE alike |
| Judge | `EVAL_JUDGE_MODEL` | grading only |

Providers: `ollama`, `llamacpp` (any OpenAI-compatible server), `api` (needs a key), and `auto` — the API model if a key is set *and* a health check passes, otherwise local Ollama. **Resolved once per process, so a run can never mix models.** Embeddings never switch automatically, because the index is tied to its model. Every evaluation run writes its exact models to `model_config.json` and refuses to resume with different ones. The comparison behind the current choice is in [`PHASE2_REPORT.md`](backend/eval/PHASE2_REPORT.md).

</details>

### Demo questions

| Question | Exercises |
|---|---|
| How did ON Semiconductor's revenue change between 2024 and 2025? | XBRL figures, growth computed in code |
| Which companies name TSMC as a supplier? | reverse relationship lookup across the corpus |
| Who was CEO of Intel in the earlier filing, and who is CEO now? | time-versioned leadership |
| Which director sits on the boards of both Cadence and Lam Research? | join over two proxy statements |
| What supply-chain risks did NVIDIA disclose? | text search scoped to risk factors, claim validation |
| What does NVIDIA's stock performance graph show? | chart reading (values approximate) |

---

## Tests and evaluation

```bash
make test       # 629 backend (pytest) + 33 frontend (Vitest)
# backend only, from backend/:  OPENBLAS_NUM_THREADS=1 poetry run pytest tests/unit -q
```

**Question sets.** The two frozen files are never edited and nothing is tuned against them. A unit test fails if either hash changes, and every run verifies the hash before it starts.

| Set | File | n | Role |
|---|---|:---:|---|
| Development | `backend/data/evaluation/eval_set.json` | 50 | fixes were made while looking at it |
| Held-out v1 | `backend/data/evaluation/heldout_set.json` | 25 | inspected after its first run → development data since |
| **Held-out v3** 🔒 | `backend/eval/heldout_v3.jsonl` | 50 | **frozen** · run once, on the first-stage system |
| **Held-out v4** 🔒 | `backend/eval/heldout_v4.jsonl` | 30 | **frozen** · run once, on the final system |

**Ablation modes.** `A` vector-search baseline · `B` no escalation · `C` no chart reading · `D` full system · `E` timeless graph · `F` no schema guidance.

**Metrics.** Answer correctness (judge: correct / partial / incorrect), key-term recall (no judge), tool-selection accuracy, escalation-catch rate, latency, and RAGAS faithfulness / answer relevancy / context precision — reimplemented from the published definitions with the local judge, so the absolute values are not comparable with GPT-4-class RAGAS numbers (see [`assumptions.md`](docs/assumptions.md)).

<details>
<summary><b>Running an evaluation</b></summary>

<br>

```bash
# from backend/ — stop the API server first on a 16 GB machine
poetry run python ../scripts/run_evaluation.py --set heldout_v4 --modes A D --seed 42 --no-judge --no-ragas --label my-run
poetry run python ../scripts/run_evaluation.py --set heldout_v4 --judge-only eval/results/<run> --judge-model qwen2.5:7b --no-ragas
poetry run python ../scripts/aggregate_runs.py eval/results/<seed42> eval/results/<seed43> eval/results/<seed44> --modes A D
poetry run python ../scripts/custom_metrics.py  eval/results/<run> ...                       # tool selection, escalation, cost
poetry run python ../scripts/compute_ragas.py   --set heldout_v4 eval/results/<run> ... --modes A D
```

Answers are generated first and graded afterwards by one fixed judge, so the judge never changes with the system under test. `scripts/run_api_eval.py` runs question lists through the live API exactly as the UI does.

Results land in `backend/eval/results/`; the reading of them is in [`ANALYSIS.md`](backend/eval/ANALYSIS.md).

</details>

### How the graph facts were checked

| Facts | Check | Result |
|---|---|---|
| Financial figures | every value whose 10-K is in the corpus, searched for in that filing's text | **217 / 217** found |
| Boards | directors extracted vs. the count each proxy itself states | **42 / 46** proxies match (3 of the rest state no count) |
| Person identity | 15 same-name pairs across companies, read against the filings | **15 / 15** decisions right |
| Business relationships | 20 records drawn at random, read against the filings | **19 / 20** right |
| Section labels | 40 passages drawn at random | 10-K **19/20** exact · proxies **18/20** at group level |

---

## Documentation

| Document | What it is |
|---|---|
| [docs/paper_draft.md](docs/paper_draft.md) | The research paper draft, with every result table filled |
| [docs/patent_claim_outline.md](docs/patent_claim_outline.md) | Claim outline for a patent agent, with the measured evidence per claim |
| [backend/eval/ANALYSIS.md](backend/eval/ANALYSIS.md) | The full evaluation record, phase by phase |
| [docs/assumptions.md](docs/assumptions.md) · [docs/architecture_decisions.md](docs/architecture_decisions.md) | Decisions made under ambiguity, and why |
| [backend/eval/PHASE2_REPORT.md](backend/eval/PHASE2_REPORT.md) … [PHASE5_REPORT.md](backend/eval/PHASE5_REPORT.md) | Per-phase reports: model choice, fixes, held-out runs, corpus growth |

<details>
<summary><b>API surface</b></summary>

<br>

| Method | Path | Description |
|---|---|---|
| `GET` | `/health` | Component health (API, Neo4j, Chroma, Ollama) |
| `POST` | `/query` | Start a question → `query_id` (202); runs in the background, one at a time |
| `GET` | `/query/{id}/stream` | SSE stream of agent events; resumes via `Last-Event-ID` |
| `GET` | `/query/{id}/events?after=N` | Polling fallback for the same events |
| `GET` | `/query/{id}` | Result when finished, progress while running |
| `GET` | `/query/{id}/trace` | Raw execution trace |
| `GET` | `/query/{id}/sources` | Source records that a claim's `evidence_ids` resolve to |
| `GET` | `/documents`, `/documents/{id}` | Filings with index and graph status, sections, assets |

Finished runs persist to `backend/data/query_runs/`. The event contract is `backend/app/agents/events.py`, mirrored in `frontend/src/api/types.ts`.

</details>

<details>
<summary><b>Project structure</b></summary>

<br>

```
backend/app/
  agents/       decomposition · orchestrator (LangGraph) · evidence rating · escalation · section scope · synthesis · events
  tools/        text search · graph query · fact lookup · relationship lookup · leadership · company resolver · charts · schema
  graph/        Neo4j client · leadership extraction · board rosters · person identity · relationships · auditors · temporal replay
  financials/   SEC XBRL facts (xbrl.py) · inline-XBRL breakdowns (ixbrl.py)
  provenance/   source records · claim validator
  evaluation/   question sets · baseline · metrics · RAGAS · ablation modes · runner
  ingestion/    loaders · chunker · section labels · embeddings
  vector/       ChromaDB client · retrieval · reranker
backend/eval/   frozen held-out sets · ANALYSIS.md · phase reports · results/
backend/tests/  unit + integration (live Neo4j tests skip when it is down)
frontend/src/   React UI: workspace · trace ledger · evidence drawer · filings browser
scripts/        one command per pipeline stage (download · check · ingest · graph · facts · evaluate · report)
data/metadata/  manifest · facts and relationship records with their sources · identity decisions
docs/           paper draft · patent claim outline · assumptions · architecture decisions
```

</details>

<details>
<summary><b>Troubleshooting</b></summary>

<br>

| Symptom | Cause / fix |
|---|---|
| `pytest` or a script exits silently with code 1, or `MemoryError` | RAM exhausted. Set `OPENBLAS_NUM_THREADS=1`, stop the API server during batch jobs, `ollama stop qwen3.5:4b` to release the model. |
| An evaluation crawls once grading starts | The answer model and the 7B judge do not fit on a 6 GB GPU together. Generate answers first (`--no-judge`), then grade (`--judge-only`). |
| Ollama's `llama-server` grows past 10 GB on long jobs | Known growth over many long prompts; the batch scripts unload the model between filings. Restart Ollama if it happens elsewhere. |
| `WinError 10013` / port 8000 in use | Another backend is running: `Get-NetTCPConnection -LocalPort 8000` (PowerShell), then stop it. |
| An answer is about the wrong company | Check the log for `decomposition_leak_dropped` / `cypher_company_leak` — the guards reject sub-questions or Cypher naming a company you never asked about. |
| A filing's answers look like another company's | `python scripts/check_corpus.py`; purge with `scripts/purge_documents.py --ticker X --cik N --yes` and download again. |
| Leadership answers are empty | Build the graph: `make graph-leadership` (or `--replay-only` if the caches exist). |
| A long background job stalls for hours | The PC slept. Jobs resume from their caches — rerun the same command. |

</details>

---

## Limitations

These are stated here because they bound every number above.

- **Small question sets, one judge.** The frozen sets hold 50 and 30 questions, written with the same AI assistant that helped build the system; no independent annotator wrote or reviewed them. One local 7B model grades everything, and a hand-check disagreed with **5 of 20** of its verdicts on each set. The hand-checks were made by an AI assistant too, not by human annotators.
- **Two system states.** The two held-out results come from different versions of the system and different corpus sizes, so they cannot be subtracted to isolate the second stage.
- **Ablations run once**, and on held-out v4 same-seed runs were no longer word-for-word repeatable, which is why the 0.05 noise floor matters.
- **Financial figures are annual and consolidated.** Segment, product and customer figures, and the names of competitors and suppliers, come from each company's latest annual report only — and only as far as the filing discloses them (most filings never name their customers).
- **Leadership dates are filing dates**, not dates of appointment or departure. Four of 46 proxies do not match a board size they state, three because they state none, so those four end no tenure ([table](backend/eval/results/phase6_board_validation.md)).
- **Charts** are read approximately; dense pay-versus-performance charts with overlapping lines are misread. Answers label chart values as approximate.
- **Skyworks and Qorvo** merged on 2026-10-05. Only their pre-merger filings are indexed, and answers about them say "reported in filings through …".
- **Old unsourced edges:** ~140 edges from an early generic extraction of three filings (risks, partnerships, acquisitions) remain in the graph. The fixed lookups never touch them.
- **One model, one domain.** Everything here is one 4.7 B model on semiconductor filings. A stronger model may read figures from text reliably and narrow the gap; we did not test one.

---

## License

MIT. *(No `LICENSE` file is committed yet — add one before the repository is made public.)*

<div align="center">
<br>
<sub>Built on a laptop. No API keys, no hosted models, no data leaving the machine.</sub>
</div>
