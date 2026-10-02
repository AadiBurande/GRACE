# Assumptions

This document records assumptions and decisions made under ambiguity that affect the system's behavior.

## Data

1. **Corpus.** 42 SEC filings from 10 semiconductor companies (AMAT, AMD, AVGO, INTC, KLAC, LRCX, MU, NVDA, QCOM, TXN): two 10-Ks and two DEF 14A proxy statements per company, plus a later proxy for KLAC and LRCX. This exceeds the spec's 15-20 10-Ks, deliberately: proxies are the authoritative source for board composition (board-overlap demo), and paired filings per company give the temporal graph something to version.
2. **Filing format.** All filings were downloaded as HTML from EDGAR, so the spec's PDF layout pipeline (YOLO + Tesseract chart cropping) has no input. Charts are instead the images the HTML references, downloaded from the EDGAR accession folder (`scripts/extract_filing_images.py`, 129 charts) and read by Qwen2.5-VL-3B; its values are approximate.
3. **Corpus integrity.** `scripts/check_corpus.py` verifies every filing belongs to the company it is filed under. It exists because the downloader originally had Adobe's CIK for Applied Materials, so four "AMAT" filings were Adobe's; they were purged (`scripts/purge_documents.py`) and re-downloaded.
4. **Language.** All filings are in English.
5. **Fiscal years.** "Revenue in 2025" means the fiscal year ending in 2025, reported in the 10-K whose period of report ends that year (`period_of_report`, `scripts/add_period_of_report.py`) — e.g. Intel's 10-K filed January 2026. "The 2026 proxy" / "2025 10-K" name the filing year.

## Knowledge graph

1. **Leadership facts come from targeted extraction.** CEO, executive and board relationships are extracted only from chunks with leadership cues (≈6 per 10-K, ≈18 per proxy) with a closed role vocabulary, then grounded: a person must appear in the chunk text, and each role needs supporting words near a mention. Generic whole-document extraction (≈2,750 chunks, 14-28 h on the local model) was out of budget and mislabelled people.
2. **Authority per filing type.** Proxies are the authoritative source for directors; 10-Ks ("Information About Our Executive Officers") for executives; either names the CEO. A filing only ends relationships it is authoritative for, and a sitting CEO keeps their board seat when a proxy's director list misses them.
3. **Validity dates are filing dates.** `valid_from` is the date of the first filing that reported a fact; `valid_to` the date of the first filing that no longer did. They bound, not equal, the legal appointment/departure dates.
4. **Other relationship types** (suppliers, competitors, customers, auditors) exist only from the original generic extraction of three 2026 10-Ks (NVIDIA, AMD, Intel) and are noisy; they are not time-versioned. All 42 filings are in the leadership graph. Routing uses the schema's per-company coverage, so questions about these relationships for other companies go to text search.
5. **Name variants.** One person may appear as "Abhi" and "Abhijit Y. Talwalkar", or "Kian Low" and "Check Kian Low"; nickname forms, degree suffixes and same-filing short forms are merged (`app/graph/entity_resolution.py`).

## Models and hardware

1. **Hardware.** RTX 4050 (6 GB VRAM, ~1.1 GB of it taken by the desktop), ~16 GB RAM. The context window is set explicitly (`LLM_NUM_CTX`, 8192 tokens since Phase 2; 4096 before); prompts are fitted to it (Ollama silently truncates the start of an oversized prompt). At 8192 tokens `qwen2.5:7b` needs 5.4 GB and runs 24% on the CPU.
2. **Models are roles.** LLM (planning, routing, scoring, answers), vision, embeddings and reranker are each configured in `.env` with a provider (`ollama`, `llamacpp` = any OpenAI-compatible server, `api`, or `auto`). `auto` uses the API model only when a key is set **and** the API answers a health check, decided once per process; otherwise local Ollama. Embeddings never switch automatically: the index is tied to its embedding model, and runs refuse an index built with another one. Results up to v2 and held-out v1 used `qwen2.5:7b`, `qwen2.5vl:3b` and `nomic-embed-text` for everything, including the judge.
3. **Fixed judge for model comparisons.** Answers are generated first (`--no-judge`), then every run is graded by the same judge model (`--judge-only --judge-model`), so the judge never changes with the model under test. Each run records its exact models in `model_config.json` and cannot be resumed with different ones.
4. **Memory.** The Ollama runner's memory grows over long batch runs; batch scripts unload the model between filings. Python processes set `OPENBLAS_NUM_THREADS=1` (OpenBLAS thread start-up otherwise fails on this machine when memory is tight).

## Evaluation

1. **Eval set.** 50 questions in `backend/data/evaluation/eval_set.json`, covering the spec's 8 categories. Expected answers were checked against the filing text (scripted phrase checks) or the leadership graph. Status: draft, pending author review.
2. **Ablation F.** The spec lists modes D and F both as "full system". F is used instead to ablate schema-guided decomposition, so each research contribution has its own ablation: B (no escalation, #2), E (no temporal graph, #3), F (no schema guidance, #1).
3. **RAGAS.** Faithfulness, answer relevancy and context precision are implemented in `app/evaluation/ragas_eval.py` following the RAGAS definitions, not through the `ragas` package: ragas 0.3.1 fails to import against the installed langchain-community 0.4, and downgrading langchain risked the LangGraph orchestrator. The judge is the local model; report them as "RAGAS metrics (reimplemented, local judge)".
4. **Answer correctness** is an LLM verdict (correct / partial / incorrect against the reference answer), complemented by deterministic key-term recall.
5. **Held-out set.** 25 questions (`backend/data/evaluation/heldout_set.json`) phrased unlike the eval set, checked against the filings like the eval set, and never used for tuning. Fixes are judged on the eval set and confirmed on the held-out set. After its first run these 25 questions count as seen.
6. **Frozen held-out set v3.** 50 questions (`backend/eval/heldout_v3.jsonl`) written from the filings before any Phase 2-5 change; its SHA-256 is recorded in `backend/eval/ANALYSIS.md` and checked by a unit test. Nothing is tuned against it.
7. **Phase 2 probe set.** Model and retrieval choices are made on `backend/eval/probe_set.json`, 27 questions copied from the old sets only. The chart-reading benchmark (`scripts/eval_vision.py`) uses the previous year's charts of the same kind (2025 10-K stock graphs, 2025 proxies' pay-versus-performance charts), because the 2026 ones are cited by held-out v3.

## Design decisions

1. **React over Streamlit.** The frontend is React + Vite + TypeScript (the Implementation Plan mentions Streamlit; the Master Build Prompt specifies React).
2. **ChromaDB over Qdrant** for simpler local setup.
3. **No fine-tuning.** All contributions are in the retrieval and reasoning architecture around pretrained models.
4. **Deterministic guards around the 7B model.** Where the local model proved unreliable, deterministic code constrains it: categorical confidence ratings (not free-form scores), schema-grounded routing, leadership Cypher from templates, claim validation against cited text, and leak guards that reject sub-questions or Cypher naming a company the user never asked about.
5. **Unnamed companies.** A question saying "the company" without naming one is resolved before decomposition. The model may use general knowledge to *identify* the company from its description ("the dominant supplier for data centers"); the corpus must contain matching text for it, and the answer is built only from that company's filings and says which company it assumed. If the model can't decide, the answer asks which company is meant instead of guessing.
