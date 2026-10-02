# Phase 2 — model and retrieval upgrade: results and recommendation

2026-10-02. All numbers below come from logged run files; each run records its exact models
(provider, name, quantisation, parameter count, context size) in `model_config.json` and in its
`evaluation_results.json`. The frozen held-out set v3 was not used or opened: every choice here is
made on the **probe set** `backend/eval/probe_set.json` (27 questions copied from the old eval sets)
and on benchmarks built outside held-out v3.

Hardware: RTX 4050 Laptop (6 GB VRAM, 0.7–1.1 GB of it held by the desktop), 16 GB RAM, Windows 11,
Ollama 0.35, Neo4j in Docker (WSL2 VM capped at 2 GB).

## 1. Configurable models (steps 1–2)

| Role | Settings | Providers |
|---|---|---|
| LLM (planner, router, scorer, Cypher, answers) | `LLM_PROVIDER`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_NUM_CTX`, `LLM_THINK`, `LLM_OPTIONS` | `auto`, `api`, `ollama`, `llamacpp` |
| Vision (charts) | `VISION_PROVIDER`, `VISION_MODEL`, `VISION_BASE_URL`, `VISION_NUM_CTX` | `auto`, `api`, `ollama`, `llamacpp` |
| Embeddings | `EMBED_PROVIDER`, `EMBED_MODEL`, `EMBED_NUM_CTX`, `EMBED_QUERY_PREFIX`, `EMBED_DOCUMENT_PREFIX` (+ `CHROMA_COLLECTION_NAME`) | `ollama`, `llamacpp`, `api` (OpenAI) |
| Reranker | `RERANK_PROVIDER`, `RERANK_MODEL`, `RERANK_CANDIDATES` (20), `RERANK_TOP_N` (8) | `none`, `local` (CPU cross-encoder), `llamacpp` |

- **Fallback rule** (`auto`, default for LLM and vision): the API model (`API_VENDOR` + `API_MODEL`) is used
  only if an API key is set **and** the API answers a health check; otherwise local Ollama. Decided once
  per process, so a run cannot switch models halfway. Embeddings never switch automatically — the index
  is tied to its embedding model, and the evaluation refuses an index built with a different one.
- **No mixing within a run:** `run_evaluation.py` writes `model_config.json` at the start and refuses to
  resume a run whose configuration differs. Grading uses one fixed judge for every run
  (`--judge-only --judge-model`), so the judge never changes with the model under test.
- `llamacpp` = any OpenAI-compatible server (`/v1/chat/completions`, `/v1/embeddings`, `/v1/rerank`).
- No API key is configured on this machine, so every run below is local (Ollama).

## 2. Memory (step 3)

| Measured | Value |
|---|---|
| GPU free for models | ≈5.0–5.4 GB of 6.1 GB (desktop holds 0.7–1.1 GB) |
| RAM free before a run (Neo4j + Docker up) | 2.5–4.9 GB of 15.3 GB |
| RAM free at the lowest point of every LLM run | 0.13–0.32 GB (Windows pages out other programs) |
| WSL2 VM (Docker: Neo4j 813 MB, 4 `pentest_*` containers ≈220 MB) | capped at 2 GB by the existing `%USERPROFILE%\.wslconfig` (`memory=2GB`, `processors=4`) |
| Largest other consumers | the IDE (≈1.2 GB) and its Python language server (up to 1.4 GB) |

- **WSL2:** already limited to 2 GB, so no `.wslconfig` change is proposed.
- **RAM is the binding constraint**, not WSL. Two optional measures for long runs:
  - stop the unrelated `pentest_*` containers: `docker stop pentest_postgres pentest_redis pentest_qdrant pentest_grafana`, ≈220 MB;
  - close the IDE's language server.
- **Context sizes are now explicit:**
  - `LLM_NUM_CTX=8192` and `VISION_NUM_CTX=8192`. Keep them equal, so one model can serve both roles from a single loaded copy.
  - `EMBED_NUM_CTX=2048`, added during this phase. Ollama had loaded `qwen3-embedding:0.6b` with its full 32 768-token window: 6.0 GB, 31% of it on the CPU. At 2048 it takes 2.1 GB and runs fully on the GPU. Every chunk fits (longest ≈1 500 tokens), so nothing is truncated.
  - The synthesis prompt budget follows `LLM_NUM_CTX`.

## 3. LLM: qwen2.5:7b (reference) vs qwen3.5:4b vs qwen3.5:9b (step 4)

**Common settings:** probe set (27 questions) in modes A (vector baseline) and D (full GRACE), with the same index (nomic, `graphrag_chunks_v2`), no reranker, vision `qwen2.5vl:3b`, `num_ctx` 8192, thinking off, and the models' default sampling. Each run started with no model loaded. All runs were graded by the same judge (`qwen2.5:7b`).

**Run directories:**
- `eval/results/20261002T134930Z_probe_llm-qwen2.5-7b`
- `eval/results/20261002T140705Z_probe_llm-qwen3.5-4b`
- `eval/results/20261002T141917Z_probe_llm-qwen3.5-9b`

Full tables: `eval/results/phase2_llm_comparison.md` (built by `scripts/compare_runs.py`).

**Answer correctness** (judge: correct 1 / partial 0.5 / incorrect 0):

| Probe group | n | 7B · A | 7B · D | 4B · A | 4B · D | 9B · A | 9B · D |
|---|---|---|---|---|---|---|---|
| company not named | 5 | 0.70 | 0.40 | 0.80 | **0.60** | 0.70 | 0.30 |
| reworded roles | 4 | 0.88 | 0.75 | 0.75 | **0.88** | 0.75 | 0.75 |
| charts | 8 | 0.88 | 0.81 | 0.88 | 0.75 | 0.88 | 0.81 |
| plain text | 10 | 0.75 | 0.65 | 0.75 | **1.00** | 0.70 | 0.75 |
| **all** | 27 | 0.80 | 0.67 | 0.80 | **0.83** | 0.76 | 0.69 |
| key-term recall (all) | 27 | 0.81 | 0.65 | 0.81 | 0.73 | 0.81 | 0.64 |

**Cost:**

| | qwen2.5:7b | qwen3.5:4b | qwen3.5:9b |
|---|---|---|---|
| parameters / quantisation | 7.6B Q4_K_M | 4.7B Q4_K_M | 9.7B Q4_K_M |
| loaded size at 8192 ctx · share on GPU | 5.4 GB · 76% | 3.3 GB · **100%** | 6.3 GB · 55% |
| valid JSON, first try (all structured calls in D) | 100% (135) | 100% (131) | 100% (116) |
| JSON repaired / retried / failed | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| output tokens/sec | 21.3 | **52.0** | 11.7 |
| seconds per question, D (mean · median) | 31.4 · 26.2 | **20.8 · 20.6** | 57.0 · 61.4 |
| seconds per question, A (mean · median) | 4.6 · 4.1 | 5.4 · 3.8 | 8.9 · 7.2 |
| time for the 54 probe answers | ≈16 min | ≈12 min | ≈30 min |
| peak GPU memory (whole GPU) | 5 410 MB | 5 409 MB | 5 539 MB |
| lowest free RAM during the run | 0.13 GB | 0.28 GB | 0.32 GB |

**Reading:**
- **Against the 7B in mode D, the 4B…**
  - …is better on 10 questions and worse on 4. Its gains are plain-text questions (it found NVIDIA's "over 7.5 million developers" and Micron's $37,378 million, where the others answered "not found"), plus "the company headquartered in Milpitas" → KLA.
  - …loses EV-38 (Lam's three indices), HO-02, EV-34 and EV-35.
- **The 9B is not more accurate here** and is 2.7× slower than the 4B: 45% of its layers run on the CPU of this machine.
- **JSON** was never a problem for any model, so no `presence_penalty` variant was needed.
- **Mode A barely depends on the answer model** (0.80 / 0.80 / 0.76): its accuracy is set by retrieval.

**Caveats:**
- n = 27 per mode; one question moves a group by 0.10–0.25.
- The judge is `qwen2.5:7b`, the same model as the reference answer model; any self-preference would favour the 7B, not the 4B.
- The 7B's GPU share was read from `ollama ps` during its run; the logging was added afterwards.

**Recommendation: `qwen3.5:4b`.**

## 4. Vision: qwen2.5vl:3b vs qwen3.5:4b vs qwen3.5:9b (step 5)

**Setup:** 11 charts and 35 values (`scripts/eval_vision.py`), run `eval/results/20261002T145442Z_vision`.
- **What is read:** 8 five-year stock-performance graphs (every legend line's last value, including lines that end close together) and 3 dense pay-versus-performance charts (CEO compensation actually paid, company TSR, peer TSR).
- **True values** come from the tables printed in the same filings.
- **Disclosed deviation:** the plan named the NVIDIA, Lam and Intel pay-versus-performance charts checked by eye earlier. Their 2026 versions are cited by held-out v3, so the **previous year's charts of the same kind** are used instead (2025 10-K graphs, 2025 proxies), plus KLA's 2026 graph, which v3 does not cite.

| | qwen2.5vl:3b (current) | qwen3.5:4b | qwen3.5:9b |
|---|---|---|---|
| values within 5% of the filing (all 35) | 63% | **89%** | 91% |
| stock graphs: within 5% · median error | 74% · 2.1% | **96% · 1.1%** | 100% · 0.5% |
| pay-vs-performance: within 5% · median error | 25% · 29% | **62% · 2.3%** | 62% · 2.4% |
| valid JSON | 100% | 100% | 100% |
| seconds per chart | 3.0 | 3.3 | 11.4 |
| loaded size · share on GPU | 3.05 GB · 100% | 3.27 GB · 100% | 6.28 GB · 55% |

Side-by-side readings against the true values: `eval/results/20261002T145442Z_vision/side_by_side.md`.

**Where every model still fails:**
- **Intel's pay-vs-performance chart:** both qwen3.5 models read the printed numbers correctly but swapped the company's and the peer group's TSR (305.5 / 38.3 instead of 38.30 / 305.54). The 3B read negative values.
- **AMD's CEO compensation actually paid** (−$18.65 M), which has no data label: the 4B estimated −15.6 (16% off); the 9B and 3B got the units wrong (−15 000, −200 000).

**The rule stays:**
- Chart readings are labelled approximate.
- Dense charts (pay versus performance, overlapping lines) escalate to the exact figures in the filing text. These charts' figures are printed in the proxy's pay-versus-performance table.

**Recommendation: `qwen3.5:4b`, the same model as the LLM.**
- It is markedly more accurate than qwen2.5vl:3b at the same speed.
- With one model serving both roles, a chart question no longer forces Ollama to unload the LLM and load a second model: 3.3 + 3.05 GB do not fit together on this GPU.

## 5. Retrieval: embeddings × reranker (step 6)

**Setup:** `scripts/eval_retrieval.py`, run `eval/results/20261002T152056Z_retrieval`.
- **Questions:** 70 from the old sets (`eval_set.json` and held-out v1); 5 questions whose answers can't be retrieved as text ("no", meta answers) are skipped.
- **Hit:** every key term of the reference answer (any of its alternatives) appears in the **final top 8 passages**.
- **Two paths:**
  - **baseline** — dense top 8 over the whole index, or top 20 → rerank → top 8. This is what mode A sees.
  - **GRACE** — its vector tool with company and year filters and per-company queries. Query expansion is off, so only the stack differs.
- **Indexes:** each embedding model has its own full re-embed of all 18 776 chunks, with the prefixes its model card prescribes.
- **Reranker:** `BAAI/bge-reranker-v2-m3`, 20 candidates → 8.

| Embedding (VRAM at 2048 ctx) | Reranker | Baseline: hit rate · term recall | GRACE: hit rate · term recall |
|---|---|---|---|
| nomic-embed-text, prefixed (current; 0.32 GB) | — | 0.743 · 0.817 | 0.814 · 0.874 |
| nomic-embed-text | bge-reranker-v2-m3 | 0.843 · 0.902 | 0.886 · 0.940 |
| qwen3-embedding:0.6b (2.1 GB) | — | 0.743 · 0.832 | 0.729 · 0.827 |
| qwen3-embedding:0.6b | bge-reranker-v2-m3 | 0.800 · 0.874 | 0.829 · 0.899 |
| embeddinggemma (0.68 GB) | — | 0.771 · 0.854 | 0.814 · 0.883 |
| **embeddinggemma** | **bge-reranker-v2-m3** | **0.886 · 0.926** | **0.914 · 0.950** |

**Per category on the GRACE path** (hits out of n):

| Category | n | nomic | nomic + rerank | qwen3 | qwen3 + rerank | gemma | **gemma + rerank** |
|---|---|---|---|---|---|---|---|
| cross-company | 6 | 1 | 4 | 3 | 4 | 3 | 4 |
| direct factual | 10 | 10 | 9 | 10 | 10 | 8 | 10 |
| financial metric | 7 | 6 | 7 | 5 | 7 | 5 | 7 |
| company not named | 5 | 4 | 4 | 3 | 4 | 4 | 5 |
| text + graph | 7 | 4 | 5 | 2 | 3 | 3 | 5 |
| text + chart | 5 | 4 | 3 | 2 | 3 | 4 | 4 |
| strategy / narrative | 6 | 5 | 6 | 5 | 5 | 6 | 6 |
| temporal | 10 | 9 | 10 | 8 | 9 | 10 | 9 |
| charts | 8 | 8 | 8 | 7 | 7 | 8 | 8 |
| multi-hop graph | 6 | 6 | 6 | 6 | 6 | 6 | 6 |

**Reading:**
- **The reranker** adds 7–10 points of hit rate on GRACE's path and 6–11.5 on the baseline's, for every embedding model. On nomic it fixed 14 misses and broke 2.
- **embeddinggemma + reranker** is best on both paths. Without the reranker, embeddinggemma ties nomic on GRACE's path and is slightly ahead on the baseline's.
- **qwen3-embedding** is the weakest on GRACE's path and needs 2.1 GB of VRAM, which would not fit next to the LLM. It is ruled out.
- **Caveat:** 70 questions, so one question is 1.4 points. gemma + rerank leads nomic + rerank by 2–3 questions per path.

**Reranker cost: where it runs decides whether it is usable.** `scripts/bench_reranker.py` → `eval/results/20261002T152056Z_retrieval/reranker_speed.json`. Same 20 real candidates for each of 6 questions; the GPU variant is called through GRACE's own provider code (`RERANK_PROVIDER=llamacpp`).

| bge-reranker-v2-m3 on… | seconds per query (20 candidates) | same top 8 as CPU fp32 | memory |
|---|---|---|---|
| CPU, fp32 (sentence-transformers; Ryzen 7 7840HS, 8 threads) | 12.0 (18–20 inside the benchmark run) | — (reference) | +1.3–1.6 GB RAM |
| CPU, bf16 | 6.9 | 6 / 6 questions | not measured |
| **GPU, Q8_0 GGUF via Ollama's bundled `llama-server --rerank`** | **0.39** | **6 / 6 questions** | **0.72 GB VRAM** |

- **On the CPU the reranker is unusable live:** GRACE runs several searches per question, so it would add about a minute to each answer.
- **On the GPU it costs 0.4 s and gives the same ranking.** The hit rates above were measured with the CPU fp32 scores.
- **It fits beside the recommended models:** qwen3.5:4b (3.3 GB) + embeddinggemma (0.68 GB) + reranker (0.72 GB) = 4.7 GB of the ≈5.0–5.4 GB free.
- **Nothing new needs installing:** the server binary and its CUDA backend ship with Ollama. Only the 636 MB model file (`gpustack/bge-reranker-v2-m3-GGUF`, Q8_0) was downloaded.

## 6. Fairness (step 7)

- **Both paths share one retrieval stack.** Baseline A (`app/evaluation/baseline.py`) and GRACE's vector tool read the same `EMBED_*`, `CHROMA_COLLECTION_NAME` and `RERANK_*` settings through the same code (`get_embedder()`, `app/vector/reranker.py`).
  - With a reranker, both over-fetch `RERANK_CANDIDATES` and keep the reranker's top results.
  - Unit tests cover both paths (`TestReranker` in `tests/unit/test_model_roles.py`).
- **Each candidate embedding model has its own full re-embed** of all 18 776 chunks (`scripts/reembed_collection.py`). The collection's metadata records the model and its document prefix.
- **The old indexes stay available**, so earlier results remain reproducible:
  - `graphrag_chunks`: original, no prefixes (v1 runs);
  - `graphrag_chunks_v2`: nomic with prefixes (v2 and held-out v1 runs).

## 7. Recommended configuration per role (step 8)

| Role | Recommended | Why | Alternative |
|---|---|---|---|
| LLM | **`qwen3.5:4b`** (Ollama, Q4_K_M, `LLM_NUM_CTX=8192`, thinking off, default sampling) | best GRACE accuracy on the probe (0.83 vs 0.67 / 0.69), 100% valid JSON, 52 tok/s, fully on the GPU | `qwen3.5:9b`: no more accurate here, 2.7× slower (45% on the CPU) |
| Vision | **`qwen3.5:4b`** (the same model, `VISION_NUM_CTX=8192`) | 89% of chart values within 5% (vs 63%); one model in VRAM for both roles; approximate labelling and dense-chart escalation kept | keep `qwen2.5vl:3b`: worse readings, and Ollama must swap models for every chart |
| Embeddings | **`embeddinggemma`** (`EMBED_NUM_CTX=2048`, prefixes `task: search result \| query: ` / `title: none \| text: `, collection `graphrag_chunks_embgemma`) | best hit rate with the reranker on both paths; 0.68 GB | keep `nomic-embed-text` (`graphrag_chunks_v2`): 2–3 questions behind with the reranker, 0.32 GB |
| Reranker | **`bge-reranker-v2-m3`**, Q8_0 GGUF on the GPU via Ollama's bundled `llama-server --rerank` (`RERANK_PROVIDER=llamacpp`), 20 → 8 | with embeddinggemma: +10 (GRACE) / +14 (baseline) points of hit rate over today's stack; 0.4 s per query; same ranking as the reference | none: zero cost, ≈10 points lower hit rate. The CPU reranker is too slow to use. |
| Judge (evaluation only) | **`qwen2.5:7b`**, fixed for all comparisons | unchanged from earlier runs, so earlier and later results stay comparable | the API model, reported separately, when a key is available |

**Applies to both A and GRACE** (section 6), so the baseline also gets the better retrieval stack. The old A results stay reproducible from the kept indexes.

**If you choose this configuration, the next step adds:**
- the five settings in `.env`;
- a one-command launcher for the reranker server (bundled `llama-server` + CUDA path);
- `ollama pull` lines in the README and `commands.txt`.

These settings then stay fixed for Phases 3–5.

**Not tested:** qwen3.5's thinking mode (it would multiply output tokens and latency) and API models (no key configured).

## Changes made in this phase
- **Model roles:** `app/config/settings.py`, `app/llm/{provider,ollama_provider,openai_compat_provider,openai_provider,anthropic_provider}.py`, `app/llm/stats.py` (JSON validity and tokens/sec accounting).
- **Reranker and stack:** `app/vector/reranker.py`, with the shared stack wired into `app/tools/vector_search_tool.py` and `app/evaluation/baseline.py`.
- **Evaluation harness:**
  - `--no-judge`, `--judge-only`, `--judge-model` and `--label`;
  - model-config guard and index guard;
  - `app/evaluation/resources.py`: peak VRAM and RAM, per-model GPU share.
- **Benchmarks:** `scripts/eval_vision.py`, `scripts/eval_retrieval.py`, `scripts/compare_runs.py`; `scripts/reembed_collection.py --model`.
- **Tests:** 380 backend unit tests and 33 frontend tests pass, including new tests for roles, fallback, the JSON accounting, provider request formats, embedding context, the reranker in both paths, the resume guard, benchmark scoring and the resource monitor.
