# GRACE evaluation — analysis log

Run-by-run analyses live next to their results (`backend/eval/results/<run>/ANALYSIS.md`). This file records the evaluation sets, the frozen held-out set, and the cross-run conclusions.

## Evaluation sets

| Set | File | Items | Role |
|---|---|---|---|
| Eval set | `backend/data/evaluation/eval_set.json` | 50 | Development set; fixes were made while looking at it |
| Held-out v1 | `backend/data/evaluation/heldout_set.json` | 25 | Written 2026-10-02 after the generalisation fixes. Inspected after its run (D 0.68 vs A 0.70), so it now counts as development data |
| **Held-out v3** | `backend/eval/heldout_v3.jsonl` | 50 | **Frozen.** Used once, for the Phase 4 comparison; seen since then, so it now counts as development data |
| **Held-out v4** | `backend/eval/heldout_v4.jsonl` | 30 | **Frozen 2026-10-08, before Phase 6 Step 1.** Company knowledge beyond leadership, on the 78-filing corpus; the only set used for the Phase 6 comparison (Step 5) |

## Fixed configuration (chosen in Phase 2, used for every later run)

Recorded here so the final comparison names its exact models. Every run also logs them itself in `model_config.json`; evidence for the choice is in `PHASE2_REPORT.md`.

| Role | Model | Details |
|---|---|---|
| LLM (planning, routing, scoring, Cypher, answers) | `qwen3.5:4b` via Ollama | 4.7B parameters, Q4_K_M (GGUF); context 8192 tokens; **thinking mode off**; runs fully on the GPU |
| Vision (charts) | `qwen3.5:4b` (the same loaded model) | context 8192 tokens; thinking off |
| Embeddings | `embeddinggemma` via Ollama | 307.58M parameters, BF16; context 2048 tokens; query prefix `task: search result \| query: `, document prefix `title: none \| text: `; index `graphrag_chunks_embgemma` (18 776 chunks) |
| Reranker | `BAAI/bge-reranker-v2-m3` | Q8_0 GGUF (`gpustack/bge-reranker-v2-m3-GGUF`) on the GPU behind Ollama's bundled `llama-server --rerank`; top 20 candidates → top 8; the same for baseline A and GRACE |
| Judge (evaluation only) | `qwen2.5:7b` via Ollama | 7.6B parameters, Q4_K_M; context 8192 tokens; the same judge for every system and run |
| Sampling, answer model (`qwen3.5:4b`: answers and charts) | temperature 0.7, top_p 0.8, top_k 20, min_p 0, presence_penalty 1.5, repetition_penalty 1.0; **seed 42** (a retry uses seed 42 + its attempt number, so it can differ and stays repeatable) | Qwen's recommended settings for Qwen3.5 without thinking (model card, instruct mode, general tasks). Temperature 0 was tried first and rejected — see below |
| Sampling, judge (`qwen2.5:7b`) | temperature 0, seed 42 | greedy: the same answer always gets the same verdict |

Hardware: RTX 4050 Laptop (6 GB VRAM), 16 GB RAM. No API model is configured; if one is added, its runs are reported separately.

**Runtime.** Phases 2 and 3 ran on Ollama 0.35.0. Ollama updated itself to **0.40.0** on 2026-10-07 and repackaged `qwen3.5:4b` and `embeddinggemma` (same parameters and quantisation; the judge model was untouched). Before the held-out run this was checked on the old sets only (runs `*_ollama040-check`, 2026-10-08): fresh embeddings equal the stored index vectors (cosine 1.0000 on 40 chunks), and every verdict on the 75 old questions equals the Ollama 0.35 check run except EV-07, which the retry fix corrected (eval D 0.91, A 0.73; held-out v1 D 0.90, A 0.82). Phase 4 runs entirely on Ollama 0.40.0.

**Why not temperature 0 for the answer model.** Phase 3 showed 10–20% of verdicts changing between runs of unchanged code at temperature 0.1, so temperature 0 was tried (run `*_phase3-check`, 2026-10-03). Thinking mode is off, but greedy decoding still produced truncated output: 3 of 291 model calls on the eval set ran to the 512-token limit and 2 decompositions failed, against 0 of 904 calls in the four earlier runs at temperature 0.1; a retry at temperature 0 repeats the same output, so it cannot recover. As agreed in advance for that case, the answer model uses Qwen's recommended sampling with a fixed seed instead. No looping text was found in any run.

## Scoring rule for clarification requests (fixed 2026-10-03, before held-out v3 was opened)

GRACE asks which company is meant when a question names none and the data cannot identify one. How that is scored is fixed here, in advance:

- **A question whose reference marks it as ambiguous:** asking for clarification counts as **correct**.
- **Any other question:** asking for clarification counts as **wrong** — the question was answerable.
- **The number of clarification requests is reported separately**, per mode, next to the accuracy figures.

How the rule is applied (`app/evaluation/metrics.py`, the same for every mode and run):

- **Clarification request:** an answer of at most 80 words that asks the user which company is meant ("Which company do you mean?", "please specify the company", "could you clarify which company…" and close variants). A statement is not a request: "the evidence does not identify which company…" in a partial answer is graded by the judge as usual (found on the old sets, EV-11, and corrected before any held-out run). Nor is an answer that goes on to answer the question.
- **Reference marks ambiguity:** the reference answer says the question is ambiguous or that the right answer is to ask (the words "ambiguous", "clarif…", "ask which", "which company is meant").
- **Verdict:** set by this rule, not by the judge model, and labelled `judged_by: clarification rule` in the records.
- **Checked on the old sets only:** exactly one of their 75 references is marked ambiguous (HO-06). Held-out v3 was not opened to write or test the rule.

## Phase 4 protocol (fixed before the run)

1. Verify the SHA-256 of `heldout_v3.jsonl` against the table below; abort on mismatch.
2. Run modes **A and D three times each** on held-out v3 with the fixed configuration above, with answer-model **seeds 42, 43 and 44** (one per run; with a single seed the three runs would repeat nearly the same answers and the range would understate variation). Run the other ablations (B, C, E, F) once, with seed 42, if time allows. RAGAS metrics are not part of this run; they can be computed later from the saved answers.
3. Report, per category **with n**, the **mean and the range** over the three runs; apply the clarification rule above and report clarification requests separately.
4. Hand-check 20 judge verdicts and report the disagreement rate: drawn with seed 2026 from the judge-graded A and D records of the three runs (`scripts/aggregate_runs.py --sample 20 --sample-seed 2026`); rule-graded clarification requests are not judge verdicts and are excluded.
5. Nothing is tuned after the held-out set has been run.

## Phase 4 result (2026-10-08) — the final comparison

Full report: `PHASE4_REPORT.md`. Held-out v3, 50 questions, hash verified before every run; the fixed configuration above, local models only, Ollama 0.40.0, code at commit `71f292c`. Runs: `*_heldout_v3_phase4-seed42`, `-seed43`, `-seed44` (A and D) and `*_heldout_v3_phase4-ablations` (B, C, E, F, seed 42).

Answer correctness, mean over three runs (lowest – highest run):

| Category | n | A (baseline) | D (GRACE) |
|---|---|---|---|
| implicit_company | 10 | 0.32 (0.30–0.35) | 0.55 (0.50–0.60) |
| role_wording | 10 | 0.68 (0.65–0.70) | 0.65 (0.60–0.70) |
| strategy_text | 12 | 0.72 (0.71–0.75) | 0.78 (0.75–0.79) |
| chart | 8 | 0.56 (0.38–0.69) | 0.54 (0.38–0.69) |
| board_comparison | 5 | 0.43 (0.40–0.50) | 0.50 (0.50–0.50) |
| change_over_time | 5 | 0.50 (0.40–0.60) | 0.50 (0.40–0.60) |
| **all** | **50** | **0.56 (0.52–0.59)** | **0.61 (0.60–0.62)** |

- **Significance:** D − A = +0.06, 95% bootstrap interval −0.03 to +0.14 over the 50 questions (D better on 14, worse on 11, equal on 25). The overall difference is not reliable; only the implicit-company category shows a clear gain.
- **Clarification requests (reported separately):** A 0 in every run; D 2 in every run (H3-05, H3-10), 1 of them correct by the rule each time (H3-10).
- **Ablations, one run each (all 50):** B no escalation 0.61 · C no vision 0.62 · E no temporal graph 0.60 · F no schema guidance 0.62, against D 0.62 and A 0.52 with the same seed. No component shows a measurable contribution on this set.
- **Judge hand-check:** 5 of 20 sampled verdicts disagreed with (25%), all one step apart; 4 were lenient verdicts on D answers. Checked by an AI assistant, not a second human reader (`results/phase4_handcheck_sample.md`).
- **Main failures of D:** graph lookups that found nothing and fell back to the baseline (30 of 150 answers took the fallback and scored 0.18); one wrong name from an extraction error in the graph (H3-16); company identification on H3-02, H3-03, H3-05, H3-09; dense pay-versus-performance charts.
- **Regressions against A:** H3-03, H3-17, H3-21, H3-30, H3-37, H3-38.
- **Cost:** 22.8–28.5 s per question for D against 5.0–8.0 s for A.
- **Not run:** an API configuration (none is configured) and RAGAS metrics.
- **Nothing was tuned after these runs.** Held-out v3 has now been seen and counts as development data for any later change.

## Corpus snapshot `v2-phase4-corpus` (2026-10-08)

The state every Phase 4 result was produced on: 10 companies, 42 filings. The code is the git tag `v2-phase4-corpus`. The vector index and the graph are not in git, so they were saved next to the repository in `../snapshots/v2-phase4-corpus/` (outside the repo, local only):

| File | Content | SHA-256 |
|---|---|---|
| `chroma.tar` | `backend/data/chroma` (all collections, including `graphrag_chunks_embgemma`, 18 776 chunks) | `a4b7ac39e5b6f9177a6e89aa9c22b295831df7cfc1f0fb21cb7be51ab246bb80` |
| `neo4j.dump` | `neo4j-admin database dump neo4j` (Neo4j 5 community; 1 286 nodes, 898 relationships) | `5805d5d8f84c8da62ec1c8f241048ec189a96dc5b1dd8aedf29ce988a9384cac` |
| `manifest.json` | the 42-filing manifest | `4d58e8aff9b6679b26c1a9dc048a900c2d54f8478bd885a0f56416886c931fed` |

To reproduce Phase 4 after the corpus grows: check out the tag, unpack `chroma.tar` over `backend/data/chroma`, and load the dump with `neo4j-admin database load neo4j --from-stdin --overwrite-destination` while the database is stopped.

## Phase 5 selection rule for new companies (fixed 2026-10-08, before any download)

- **Rule:** US-listed semiconductor, semiconductor-equipment or EDA companies that file both a 10-K and a DEF 14A, excluding companies already in the corpus. Selection is by line of business, not by SIC code. 20-F filers are excluded.
- **Filings per company:** the latest 10-K, the latest DEF 14A and the previous year's DEF 14A, within the filing-date window of the existing corpus (2024-09-24 to 2026-09-24).
- **Skyworks and Qorvo:** their merger closed on 2026-10-05 and Qorvo is now a Skyworks subsidiary. Only pre-merger filings are ingested, and answers about either company are worded "reported in filings through …".

## Phase 5 (2026-10-08): 36 filings from 12 new companies

Full report: `PHASE5_REPORT.md`; per-company coverage: `results/phase5_coverage.md`.

- **Corpus now:** 22 companies, 78 filings, 35 191 indexed chunks (was 10, 42 and 18 776). Added by the rule above: ADI, MCHP, ON, MRVL, MPWR, TER, ENTG, MKSI, SNPS, CDNS, SWKS, QRVO. Skipped as already present: Intel, Broadcom, Micron, Applied Materials.
- **Every evaluation result in this file was measured on the 42-filing corpus** (snapshot `v2-phase4-corpus`). No evaluation has been run on the enlarged corpus; old questions now retrieve from an index nearly twice the size, so their scores may differ.
- **Extraction model:** the new filings' leadership facts were extracted with the fixed configuration (`qwen3.5:4b`). The original 42 filings' cached extractions are older and were not redone.
- **Skyworks and Qorvo:** graph facts read "reported in filings from … through 2026-04-03" (Skyworks) or "… through 2026-06-26" (Qorvo), and answers about either carry a note with that date (`app/tools/company_status.py`, `data/metadata/company_status.json`).

## Before Phase 6 (2026-10-08): the old sets on the 78-filing corpus, and three repairs

Done at the user's request before Phase 6 started. The graph state the re-run measured is saved as `../snapshots/v3-phase5-corpus/neo4j.dump` (SHA-256 `4c16780ca099367462aa052db9d42fb3c367b0a0f4c491e1b17cc594526fbccd`); the code is commit `0c6fed5`.

### Old question sets on the enlarged corpus

Same questions, settings, seed (42) and judge as the `*_ollama040-check` runs on the 42-filing corpus; runs `*_evaluation_corpus78` and `*_heldout_corpus78`, tables in `results/corpus78_eval_comparison.md` and `results/corpus78_heldout_comparison.md`. One run each, so single-question changes are within run-to-run noise.

| Set (n) | A, 42 filings | A, 78 filings | D, 42 filings | D, 78 filings |
|---|---|---|---|---|
| eval (50) | 0.73 | 0.70 | 0.91 | 0.85 |
| held-out v1 (25) | 0.82 | 0.74 | 0.90 | 0.96 |
| both (75) | 0.76 | 0.71 | 0.91 | 0.89 |

- **GRACE roughly holds on the larger corpus; the baseline loses more.** On the eval set 6 D verdicts fell and 2 rose; on held-out v1 none fell and 2 rose. 47 of the 100 eval answers are word-for-word the same as before.
- **Two D regressions are effects of the new companies:** EV-11 answered a question about Applied Materials' CFO with Synopsys's CFO, and EV-32 named PricewaterhouseCoopers as Lam Research's new auditor (it is KPMG).
- **Two are the judge marking down a correct figure given with extra detail** (EV-20, EV-22). EV-31 and EV-43 changed with the retrieved passages.
- Held-out v3 was not re-run.

### Repairs to the Phase 5 extractions

- **Headquarters.** The cover-page parser missed three layouts (a longer marker with the telephone number, the ZIP flattened before the city, an all-capitals page). Fixed and tested; all 22 companies now have a headquarters (ON Scottsdale, Synopsys Sunnyvale, Skyworks Irvine, Teradyne North Reading added; the other 18 unchanged).
- **Boards and officers of the 12 Phase 5 companies** (`app/graph/board_roster.py`, `build_leadership_graph.py --rosters`). The cause of the thin boards was the general leadership prompt, not the model: on a table of nine directors it returned one name, while the question "who is on the board here?" returns all nine from every roster passage tried. The roster pass asks that narrower question, and checks the board against the number of nominees the proxy itself states:

  | Proxy | Stated | Extracted | Complete |
  |---|---|---|---|
  | ADI 2025 / 2026 | 11 / 10 | 11 / 10 | yes / yes |
  | CDNS 2025 / 2026 | 10 / 11 | 10 / 11 | yes / yes |
  | ENTG 2025 / 2026 | 8 / 8 | 8 / 8 | yes / yes |
  | MCHP 2025 / 2026 | 6 / 7 | 5 / 7 | **no** / yes |
  | MKSI 2025 / 2026 | none (classified board) | 8 / 8 | **no** / **no** |
  | MPWR 2025 / 2026 | 7 / 7 | 7 / 7 | yes / yes |
  | MRVL 2025 / 2026 | 8 / 8 | 8 / 8 | yes / yes |
  | ON 2025 / 2026 | 8 / 7 | 9 / 7 | **no** / yes |
  | QRVO 2025 / 2026 | 10 / 10 | 10 / 10 | yes / yes |
  | SNPS 2025 / 2026 | 9 / 10 | 10 / 10 | **no** / yes |
  | SWKS 2025 / 2026 | 9 / 9 | 9 / 9 | yes / yes |
  | TER 2025 / 2026 | 7 / 9 | 7 / 9 | yes / yes |

  20 of 24 proxies are complete, and the latest proxy of 11 of the 12 companies. **Only a complete board ends a director's tenure**; an incomplete one may add seats. Skyworks now has its 9 directors (was 3), Entegris 8 and Cadence 11, with none closed wrongly. The four incomplete proxies are listed, not forced: MKS states no board size, and in the other three a person outside the nominee list is named as often as a nominee (typically a director not standing again).
- **Officers** come from the filing's own executive-officer table: the 10-K's, or the proxy's where the 10-K incorporates it by reference (Teradyne, Qorvo). MKS has no such table in either filing; its officers come from the proxy's list of named executive officers, which can add officers but ends no tenure. Monolithic Power now has 5 officers (was 1), ON 4 (was 2), Teradyne 6 (was 1), MKS 7 (was 1).
- **The 42 older filings were not re-read**; their snapshots keep the earlier rule. Phase 6 Step 3 extends the roster check to them and addresses person matching.
- **Cadence's industry attribute** is now filled, but weakly: the label ("semiconductor and systems companies developing products") describes Cadence's customers.

### Auditor facts; the old revenue extraction was not run

- **Auditors** (`app/graph/auditors.py`, `scripts/build_auditors.py`): read from the signature of each 10-K's audit report by patterns, no model. All 32 annual reports yield an auditor, with the "auditor since" year, the filing, accession number, fiscal year, period and the quoted sentence; where the filing prints a PCAOB firm ID (28 of 32) it matches the firm. 32 `AUDITED_BY` edges for 22 companies replace 5 unsourced edges of the old generic extraction, 4 of which were wrong. Lam Research's change from Ernst & Young (fiscal 2025) to KPMG (fiscal 2026) is recorded.
- **Not yet used in answers:** a live check answered "Who audits Qorvo?" from text, and did not name KPMG for Lam Research. Auditor questions are still planned as text searches; routing them to these facts belongs with the structured-fact lookup of Step 1.
- **Revenue:** the old generic extractor (`scripts/build_graph.py`) was not run on more filings. Its facts for the three filings it covered are wrong (NVIDIA fiscal 2026 revenue recorded as $31.0B; the filing says $215.9 billion), and Step 1 replaces text-extracted revenue with SEC XBRL values.

## Phase 6 Step 1 (2026-10-08): financial facts from SEC XBRL

Coverage report: `results/phase6_financial_coverage.md` (generated). Facts: `data/metadata/financial_facts.json`. Held-out v4 was not run or looked at; the step was checked on the old sets and on practice questions that are not in v4.

### What was loaded

- **Source:** the SEC Company Facts API (`data.sec.gov/api/xbrl/companyfacts`), fetched with the `SEC_USER_AGENT` contact header at 5 requests a second and cached locally (`data/xbrl/`, not committed). Selection and every calculation are in code (`app/financials/xbrl.py`, `scripts/build_financial_facts.py`); no model reads or computes a figure.
- **Facts:** 1,417 for the 22 companies — annual 10-K values of revenue, gross profit, operating income, net income, R&D expense, operating cash flow and total assets for 6 fiscal years each (5 for Marvell), plus the derived metrics. Facts stop at each company's latest 10-K in the corpus, so figures and indexed text describe the same filings (and Skyworks and Qorvo stay pre-merger).
- **Each fact stores** its XBRL tag, unit, fiscal year, period start and end, accession number, form and filing date, and the corpus document when that 10-K is indexed.
- **Fiscal year:** the company's own — the fiscal year declared by the 10-K whose period it is (NVIDIA's fiscal 2026 ends 2026-01-25; Micron's fiscal 2025 ends 2025-08-28). A period seen again as a comparative in a later 10-K is not a second fact.
- **Original values:** taken from the original 10-K for the period. No value was changed by a 10-K/A. **13 values were restated in a later 10-K** (Synopsys fiscal 2022–2023 after a divestiture, Monolithic Power fiscal 2024 net income and assets, Entegris and Intel operating cash flow); the original is kept and the restated value stored next to it. Differences under $1 million are treated as rounding (MKS moved from thousands to millions).
- **Tag variations:** revenue is `RevenueFromContractWithCustomerExcludingAssessedTax` for 17 companies and `Revenues` for 5 (NVIDIA, Qualcomm, Qorvo, Skyworks, Teradyne); net income is `ProfitLoss` for Broadcom; R&D uses three tags (Cadence: `ResearchAndDevelopmentExpenseSoftwareExcludingAcquiredInProcessCost`).
- **Derived metrics, computed in code and stored with formula and inputs:** year-over-year change of every concept; gross, operating and net margin and R&D as a share of revenue, with their change in percentage points. Growth compares against the prior year **as the same 10-K reports it** (like-for-like after a restatement — Synopsys's fiscal 2024 growth is measured against the recast fiscal 2023, as its own filing does), otherwise against the prior year's original value.

### Coverage and missing tags

| | Companies with a value in every fiscal year kept |
|---|---|
| Revenue, net income, R&D expense, operating cash flow, total assets | 22 of 22 |
| Gross profit | 21 of 22 — **Cadence tags neither gross profit nor a single cost of revenue**; KLA and Qualcomm tag no gross profit and it is derived as revenue − cost of revenue (marked derived) |
| Operating income | 21 of 22 — **KLA tags no operating income** (its income statement has no such subtotal) |

- **Cross-check:** every value whose 10-K is in the corpus (217 values) is also printed in that filing's own text, in thousands or millions.

### How questions use the facts

- A question or sub-question that asks for one of these figures about named companies is answered by a **fixed query** over the facts (`app/tools/fact_lookup.py`), inside the graph tool: no generated Cypher, and every number in the evidence — value in millions and billions, change from the prior year, margin — is formatted in code. The planner routes such questions there (`keep_fact_lookup_whole`, `ground_in_schema`); a comparison of several companies gets a ranking made in code.
- **Left to the filing text:** questions that ask why, and figures for part of the business (a segment, a customer, a region) — the XBRL facts loaded are consolidated.
- **Auditor questions** use the same lookup over the `AUDITED_BY` facts, and state a change of auditor.
- **Removed:** the 322 `REPORTED_REVENUE` / `REPORTED_METRIC` edges of the old generic text extraction (with 498 orphaned metric nodes), which had no source and wrong values. Graph backup before the change: `../snapshots/v4-before-step1/neo4j.dump`.
- Each fact row is its own evidence item citing its own filing, so a two-company answer cites both filings.

### Check on the old sets (mode D, seed 42, one run each)

Compared with the run on the same 78-filing corpus before the repairs and this step (`*_corpus78`); runs `*_evaluation_step1`, `*_heldout_step1`, tables in `results/step1_eval_comparison.md` and `results/step1_heldout_comparison.md`. Mode A does not use the graph and was not re-run.

| Set (n) | D before | D after Step 1 | Verdicts improved / regressed |
|---|---|---|---|
| eval (50) | 0.85 | 0.94 | 7 / 0 |
| held-out v1 (25) | 0.96 | 0.96 | 0 / 0 |

- **financial_metric (n = 7): 0.79 → 1.00.** The fact lookup answered 18 sub-questions on the eval set.
- **Fixed by the facts:** EV-20 and EV-22 (revenue), EV-32 (Lam Research's change of auditor, wrong on the larger corpus before), EV-17 (auditors of Micron and Texas Instruments).
- **Not attributable to this step:** EV-35 and EV-43 also improved; they do not use the facts, and one run cannot separate that from run-to-run variation (the synthesis system prompt changed by one sentence).
- **Still partial:** EV-11 (the CFO of the company led by Gary Dickerson).

### Limits

- Consolidated annual figures only: no segment, customer, geographic or quarterly values.
- Cadence gross profit and KLA operating income are absent; their margins cannot be computed.
- A question that names no company ("the chipmaker based in Boise") reaches the facts only after the company has been identified.
- The fiscal year is the one the filer declares in XBRL; it was not checked against wording in every older 10-K outside the corpus.

## Phase 6 Step 2 (2026-10-08): section labels for chunks, and retrieval scoped by section

Per-filing table: `results/phase6_section_labels.md` (generated). Held-out v4 was not run or looked at.

### Why the old labels were wrong

The first labeller looked at the top of each 3,000-character slice of a filing for any mention of "Item N" or "board of directors"; a cross-reference was enough to relabel everything after it (KLA's audit report sat under "Item 12 Security Ownership"; 22 chunks of one 10-K under "Item 9 Changes in Accountants"). The chunker then grouped slices by that label, so chunks were not in reading order either. **Only 21% of 10-K chunks and 5% of proxy chunks carried the label the new method gives them.**

### The new labels (`app/ingestion/sections.py`, `scripts/relabel_sections.py`)

- **Method:** each filing's text is read again in reading order, one HTML text node per line (the ingestion loader; no model, no network). Headings are located line by line, and every chunk is found again in that text by a passage from its middle and takes the label of the section it falls in. All 40,397 chunks were found.
- **10-K:** "Item N. Title" heading lines. The table of contents and any cross-reference index are set aside (many item headings close together and in order), references inside a sentence are ignored, and the longest run of items in filing order is taken, so one stray mention cannot displace the real headings. Titles split across text nodes (small capitals) are joined. Financial statements printed after the last item are Item 8.
- **Intel's 10-Ks** carry no item headings; their sections are read from the page footers ("Our Business 16", "MD&A 21", "Risk Factors 45").
- **Proxy statements:** short heading lines that start with a section title (election of directors, corporate governance, director compensation, compensation discussion and analysis, compensation tables, pay versus performance, audit matters, security ownership, stockholder proposals, other proposals, meeting information, appendix).
- **Stored on every chunk** (chunk files and the 35,191 indexed chunks): `section`, `section_group` and `section_v1` (the old label). Ids and embeddings are unchanged; index backup before the change: `../snapshots/v5-before-step2/chroma.tar` (SHA-256 `0caae51332ef32ffbdacbf6f48831e08e55c8da3b5140ed910b9ea94c621e304`). New filings are labelled the same way at ingestion.

| 10-K section group | Indexed chunks | Share |
|---|---|---|
| Item 8 Financial Statements | 5,241 | 34% |
| Item 1A Risk Factors | 4,041 | 26% |
| Other (cover, Items 1B–6, 7A, 9–16) | 2,320 | 15% |
| Item 7 MD&A | 1,847 | 12% |
| Item 1 Business | 1,824 | 11% |

Item 1, 1A, 7 and 8 were found in all 32 annual reports. Proxy chunks: Compensation 41%, Board and governance 19%, Proposals and meeting 19%, Appendix 13%, Audit 3%, Ownership 2%.

### Hand-check of the labels

Forty indexed chunks drawn at random (seed 2026), judged from their text by Claude (the assistant), not by a second reader.

| | n | Exact section right | Section group right |
|---|---|---|---|
| 10-K | 20 | 19 | 20 |
| DEF 14A | 20 | 13 | 18 |

- The one 10-K miss is a chunk that straddles Items 2 and 3.
- Proxy misses are mostly a neighbouring sub-section (compensation tables labelled as discussion and analysis; director biographies under a governance heading). Two are wrong at group level: executive-compensation text under a governance heading, and plan text under meeting information. **For proxies the group is the dependable label.**

### Retrieval scoped by section

- **Planner** (`app/agents/section_scope.py`, `decomposition.scope_by_section`): each text sub-question gets the 10-K sections that fit its topic — risks → Item 1A; products, technology, innovation, strategy, competition, operations → Item 1 and Item 7; results and what drove them → Item 7 and Item 8; accounting policies, notes and tables → Item 8 and Item 7. A sub-question on none of these is not scoped; proxy searches are not scoped.
- **Search tool:** a second query limited to those sections adds its candidates to the pool before reranking. The reranker still picks the final passages, so a better passage in another section is not lost. The Phase 3 "risk boost" is now this same mechanism on the corrected labels.
- The baseline (mode A) is not scoped; it sees the new section name next to each passage.

### Check on the old sets (seed 42, one run each)

Runs `*_evaluation_step2`, `*_heldout_step2`; mode D compared with the run after Step 1, mode A with its last run (`*_corpus78`).

| Set (n) | A before | A after | D before | D after |
|---|---|---|---|---|
| eval (50) | 0.70 | 0.78 | 0.94 | 0.95 |
| held-out v1 (25) | 0.74 | 0.68 | 0.96 | 0.96 |
| both (75) | 0.71 | 0.75 | 0.95 | 0.95 |

- **GRACE got no worse:** one D verdict changed (EV-31, partial → correct), none fell.
- **The old sets hardly exercise the scoping:** of 35 text searches in the two D passes, 9 were scoped by the planner. A benefit, if there is one, has to show on held-out v4 (Step 5), whose product and strategy questions are text questions.
- **Baseline:** 15 of its 75 verdicts changed (9 up, 6 down), although the only thing that changed for it is the section name printed next to each passage. That is the size of mode A's run-to-run variation on these sets.

### Limits

- Proxy sub-sections are approximate (13 of 20 exact in the sample).
- A chunk that straddles two sections takes the label of its middle.
- Page ranges on chunks (`page_start`, `page_end`) still come from the first chunker and span whole label groups; they were not corrected.
- Chart images keep the section recorded when they were extracted.

## Phase 6 Step 3 (2026-10-08): leadership repairs — boards checked against each proxy, people matched on evidence

Generated tables: `results/phase6_board_validation.md` (every proxy, with the sentence its count was read from) and `results/phase6_step3_coverage.md` (per company). Identity decisions with their quotes: `data/metadata/person_identities.json`. Held-out v4 was not run or looked at, and no held-out v3 question was used; the live checks below are development questions.

### When a director's tenure ends

- **Rule:** a proxy ends a director's tenure only when its board is *complete* — the directors extracted are exactly as many as the proxy itself states — and the person is not among them. An incomplete proxy can add a seat; it ends none.
- **Complete means:** exactly the stated number of people are named as directors in two or more passages of the proxy (or one passage lists exactly that many and nobody else is named twice).
- **Directors who are leaving are read from the proxy's own sentences** ("will not stand for re-election", "was not renominated", "are retiring from the Board") and set aside. A proxy counts its nominees but names every current director: Intel's 2025 proxy states 11 and names 14, three of them retiring.
- **A second look:** anyone named in a single passage is asked about again in up to three other passages that name them, so a director whose biography sits on a page of its own is not taken for a stray name.
- **An earlier proxy's word carries forward:** Intel's 2026 proxy pays part-year fees to the three directors who left in 2025 without saying again that they left; they are set aside because the 2025 proxy said so — and only if the count then matches.
- **Why the first version of the check was not enough.** It accepted "the N most-named people". Two proxies passed that way with a wrong member: Qualcomm 2025 kept a director who was leaving and dropped a new nominee; KLA 2026 kept one not standing again and dropped the chief executive. Now N + 1 people named twice means the board is not established.

### Expected vs extracted directors, per proxy

**42 of the 46 proxies match their own count.** Before this step 20 of the 24 Phase 5 proxies had been checked and the 22 older ones not at all (they used "five or more names found").

| Proxy | The proxy states | Extracted | Why it does not match |
|---|---|---|---|
| MKS 2025 | no board size (classified board) | 7 | nothing to check against |
| MKS 2026 | no board size (classified board) | 8 | nothing to check against; its pay section speaks of "seven current non-employee directors", which with the chief executive is eight |
| ON Semiconductor 2025 | 8 nominees | 9 | the board shrank from nine to eight; the proxy lists the eight by surname and never names the ninth as leaving |
| Texas Instruments 2025 | no count found | 13 | nothing to check against (the 2026 proxy states 12 and matches) |

None of the four is the latest proxy of a company with a departure left unrecorded: ON 2026 and TI 2026 are complete, and the MKS board found for 2026 is the eight the proxy describes.

What the check changed in the graph:

| | Before | After |
|---|---|---|
| Current directors, 22 companies | 210 | 201 |
| Directors whose tenure had been ended wrongly, current again | — | 5: Harry L. You (Broadcom), Barbara G. Novick (Intel), Eric K. Brandt (Lam), Jeffrey W. Henderson and Mark Fields (Qualcomm) |
| Departures now recorded | — | 12: Olson (AMD), Hartenstein (Broadcom), Yeary (Intel), Higashi (KLA), Cannon and Ahmed (Lam), McCarthy and Beyer (Micron), Ochoa and Drell (NVIDIA), Borgen (Synopsys), Templeton (TI) |
| Named by a proxy but said to be leaving, so given no seat | — | 3: Durcan (AMD), Warner (MKS), Switz (Micron) |

Boards that changed size: AMD 10 → 8, KLA 10 → 9, Lam 11 → 10, Micron 11 → 8, NVIDIA 12 → 10, Qualcomm 9 → 11, TI 13 → 12, MKS 9 → 8.

### People matched on evidence, not on name alone (`app/graph/person_identity.py`)

- **Within a company** a person is still identified by name (nicknames and middle initials folded together).
- **Across companies** two people with the same name are one person only if their middle initials do not conflict **and** a filing of one company ties the person to the other: the other company is named in the person's own passage (a biography lists the other boards served on), or a sentence about "Mr./Ms./Dr. <surname>" says where they serve or came from. Otherwise they stay two people, with two nodes.
- **13 names are held at more than one company (15 pairs). 14 pairs are the same person, each with a quoted sentence; 1 pair is two people.** All 15 were read against the filings by Claude (the assistant), not by a second reader; all 15 decisions are right.

| Asked about | Decision | Evidence |
|---|---|---|
| Gregory S. Smith (Teradyne) vs Gregory D. Smith (Intel) | **two people**, now two nodes | middle initials differ; Teradyne's proxy: "President, CEO and a director of Teradyne"; Intel's: "Former CFO & EVP, Enterprise Operations, Boeing" |
| Philip Carter (AMD, Skyworks) | **one person** | Skyworks' 2026 proxy: "Mr. Carter would surrender by leaving his role as Chief Accounting Officer of Advanced Micro Devices, Inc." |
| Richard P. Wallace (KLA, Marvell) | **one person** | KLA's 2024 proxy lists him as "President and Chief Executive Officer of KLA Corporation" with Marvell Technology as his other board |
| Kiddo / Kiddoo (ON Semiconductor) | **one person**, one node (Bruce Kiddoo) | the proxy only ever writes "Kiddoo"; the model misspelt it once and the check that a name is in the text accepted "Kiddo" as part of "Kiddoo". Names are now matched as whole words |

### Shared-director lookup (Cadence–Lam)

- **Cause:** "Cadence" was not recognised as a company — only the registered name and the ticker were — so the question was run for Lam alone and returned one of its directors. The graph held both people all along.
- **Fix:** the short names a company goes by are listed in `data/metadata/company_aliases.json` (Cadence, Lam, onsemi, Skyworks, TI, MPS, Monolithic Power). A name that is also an ordinary word ("Cadence", "Lam") is matched only as written, so "a steady cadence" is not a company.
- **Now:** "Which directors sit on the boards of both Cadence and Lam Research?" → Ita M. Brennan and Anirudh Devgan.

### Officers: side effects of the wider check, and what was done about them

Extending the proxy check to the 42 older filings also brought their officer lists under the Phase 5 rules, which exposed three faults. They are fixed, and the officer lists were compared before and after.

- **Officer tables that were not recognised** (Applied Materials, Intel, Micron and Qualcomm annual reports; AMD and KLA proxies) are now read. A table's biographies often run past the passage it starts in; the passages that continue it are read too.
- **A table ends an officer's tenure only if it names the finance chief.** KLA's proxy table lists just the officers not discussed in the compensation pages, and a table cut short stops before the end; neither is the whole officer group.
- **A name in the exhibit index holds no role.** AMD's 2026 annual report lists an offer letter to Philip Carter, who had left; he had been read as a 2026 officer.
- **Effect:** AMD officers 3 → 7, KLA 2 → 5; Intel's Christoph Schell and Justin Hotard end with the 2026 annual report as before. Five chief accounting officers who sign the annual report but are not in their company's executive-officer table (Intel, Lam, NVIDIA, Qualcomm; AMD from its 2025 proxy on) are no longer listed as executive officers.

### A fault in answers found on the way

- **"Who sits on Intel's board of directors?" answered with four of the eleven directors.** The graph returned all eleven rows, but the text handed to the answer step was cut at 900 characters — four rows. This predates Step 3 and affected any list longer than a few rows.
- **Fix:** rows from the graph are kept whole, up to 3,600 characters, and cut only between rows with a note. The question now returns all eleven; Texas Instruments' twelve likewise.

### Check on the old sets (mode D, seed 42, one run each)

Runs `*_evaluation_step3`, `*_heldout_step3` (seed 42) and `*_step3s43` (seed 43), compared with the runs after Step 2 (`*_step2`, seed 42). Per-question changes: `results/step3_eval_comparison.md`, `results/step3_heldout_comparison.md`, `results/step3_seed_comparison.md`.

| Set (n) | After Step 2, seed 42 | After Step 3, seed 42 | After Step 3, seed 43 |
|---|---|---|---|
| eval (50) | 0.95 | 0.91 | 0.94 |
| held-out v1 (25) | 0.96 | 0.94 | 0.96 |
| both (75) | 0.95 | 0.92 | 0.95 |

- **Seed 42: five verdicts fell from correct to partial** (EV-08, EV-16, EV-35, EV-42, HO-03) and none rose.
- **None of the five rests on a fact Step 3 changed.** Read one by one, the graph rows and passages behind them are the same as before. In three the planner split the question differently (EV-16 lost the sub-question that names the three companies, so the auditor lookup did not run); in two the summary left out a detail the reference asks for.
- **Why the plans changed:** the planner's prompt includes a summary of the graph's schema, and that summary changed with the graph (the prompt is 25 characters shorter). Every plan was therefore sampled afresh, as happened to the baseline in Step 2.
- **Second seed, same system:** all five are correct again; two other questions are partial (EV-21, EV-30) and one that was partial is correct (EV-26). The two Step 3 runs disagree on 8 of 75 questions.
- **Reading:** no question that was right after Step 2 is wrong in both Step 3 runs, so the 0.03 drop on seed 42 is within run-to-run variation. Step 2 was run on one seed only, so its 0.95 carries the same uncertainty.
- **These sets cannot show a gain from Step 3:** none of their questions asks for a whole board, a departure or a namesake.

### Limits

- **Four proxies cannot end a tenure** (table above). For MKS that includes its latest proxy.
- **Officers have no stated count to check against.** The finance-chief test catches a partial or cut-short table, not one that leaves out a single other officer.
- **The second look costs model calls** (up to 15 passages for a proxy with stray names); answers are cached, so a rebuild without new filings makes none.
- **Filing dates, not event dates:** Philip Carter's AMD role ends with AMD's March 2025 proxy, whose officer table does not list the chief accounting officer, although he left AMD in September 2025.
- **"Who has left Qualcomm's board?" is not answered from the graph.** The ended tenures are there, but no question template asks for them; the question falls back to text search.
- **The hand-checks** (identity decisions, the proxies that changed) were done by Claude, not by a second reader.

## Phase 6 Step 4 (2026-10-12): business relationships — segments, product lines, customers, suppliers, competitors

Per-company detail: `results/phase6_relationships_coverage.md` (generated). Every record with its source: `data/metadata/business_relationships.json`. Held-out v4 was not run or read; development questions were first passed through a blind check that prints only whether a question is close to a held-out one (`scripts/check_dev_questions.py`).

### Where the facts come from

Each company's **latest annual report**, read two ways (`app/graph/relationships.py`, `scripts/build_relationships.py`):

- **Figures from the filing's inline XBRL** (`app/financials/ixbrl.py`; no model). Every number in a 10-K's HTML is tagged with what it is. Revenue tagged by segment, revenue tagged by product or service, and each major customer's share of revenue or receivables are read exactly, for the three fiscal years the filing reports. The SEC API used in Step 1 carries only consolidated figures, not these breakdowns.
- **Names from the filing text** (Item 1, Item 1A and the notes; local model). The model is asked one narrow question per passage — who are the competitors, the suppliers, the customers, what are the product lines. Nothing it returns is kept unless the passage itself writes the name, in a sentence about that relationship (or the sentence that sentence follows on from). That sentence is stored as the quote. A customer's percentage is kept only if the passage prints it next to the name.
- **Every record stores** the filing and accession number, the fiscal year and period, and either the XBRL tag and member or the section, passage and quote.
- **Counterparties:** a name that is a company in the corpus is linked to that company's node; any other is an external organisation under one name (`data/metadata/organization_aliases.json` joins spellings such as TSMC / Taiwan Semiconductor Manufacturing Company).

Graph: 766 edges — `HAS_SEGMENT` 159, `HAS_PRODUCT_LINE` 237, `HAS_CUSTOMER` 117, `HAS_SUPPLIER` 29, `COMPETES_WITH` 224 — always from the company whose filing reports the fact. The 239 `COMPETITOR_OF` / `CUSTOMER_OF` / `SUPPLIES` edges of the first generic extraction were removed (three filings, no sources, entries such as NVIDIA's "competitor" *Gray Market*). Graph backup before the step: `../snapshots/v7-before-step4/neo4j.dump` (SHA-256 `da4b3d34854808cd799a0a6de0f3c293e04d0c7508ab61115431f2478f010b1b`).

### Coverage (latest fiscal year, 22 companies)

| Kind | Companies with any | Found | Of which |
|---|---|---|---|
| Segments | 20 | 53 | all 53 with revenue; in 18 companies the segments add up to total revenue |
| Product lines | 21 | 149 | 44 with revenue (12 companies) |
| Customers | 18 | 42 | 38 with a share of revenue or receivables; 12 named (7 companies) |
| Suppliers | 7 | 29 | each with what it supplies |
| Competitors | 16 | 224 | — |
| Linked to a corpus company | — | 47 | 169 external organisations |

- **Segments not adding up:** Applied Materials (a corporate-and-other amount outside its two segments) and Intel (sales between segments are eliminated). Monolithic Power and Skyworks tag no segments; Cadence, Lam and Marvell report a single one.
- **Customers are mostly unnamed in the filings** ("Customer One 19%"); named ones include Apple (Qorvo 50%, Skyworks 67%), Dell, Lenovo and HP (Intel), Arrow (Microchip), TSMC (Entegris 16%).
- **Where nothing was found, the text was checked:** Analog Devices, Applied Materials, Broadcom, Microchip, Synopsys and Texas Instruments name no competitor in Item 1 or 1A, and most companies name no supplier. One known miss: Microchip names SMIC as a manufacturer in a risk factor that was not among the passages read.

### Hand-check of 20 random relationships

Drawn with `scripts/sample_relationships.py` (seed 2026) from the latest-year records and read against the filings by Claude (the assistant), not by a second reader.

- **First reading: 19 of 20 right (error rate 5%).** The one error: a Synopsys revenue line with the right figure ($2,010.6 million) under the XBRL taxonomy's name "License" instead of the filing's "Upfront products".
- **Cause fixed:** a member tagged with a standard name now takes the label the filing prints beside the figure. The same 20 re-read: 20 right, one of them borderline (Micron's "LPDDR5X DRAM" is a single product rather than a line).
- **Seen outside the sample:** Entegris and MKS tag customer types and end markets on the product-or-service axis, so their "product lines" with revenue are not products; product lines taken from the text are the weakest kind (Qorvo's "filters", Texas Instruments' "power").

### How questions use the relationships

- **One lookup, fixed queries** (`app/tools/relationship_lookup.py`, through the fact lookup of Step 1): the wording says which relationship and which companies; rows come back with fiscal year, period and source, every figure formatted in code.
- **Three shapes:** what a company reports ("Who are NVIDIA's competitors?"); whose filings report an organisation ("Which companies name TSMC as a supplier?" → Broadcom, NVIDIA, AMD, Analog Devices, Qualcomm, Intel); and what two companies have in common, worked out in code.
- **Not for descriptions:** a question that asks how or why ("How does Micron's Cloud Memory Business Unit serve data center customers?") stays with the filing text, as does "What are X's main products?".
- **Only where the graph has the facts:** a relationship question about a company with no such records goes to text search as before.

### Check on the old sets (mode D, seed 42, one run each)

| Set (n) | Step 3, seed 42 / 43 | Step 4, first run | after routing fix | after shorter schema summary (final) |
|---|---|---|---|---|
| eval (50) | 0.91 / 0.94 | 0.94 | 0.91 | 0.89 |
| held-out v1 (25) | 0.94 / 0.96 | 0.90 | 0.86 | 0.92 |
| both (75) | 0.92 / 0.95 | 0.93 | 0.89 | 0.90 |

Runs `*_step4`, `*_step4b`, `*_step4c`.

- **Two causes were found and fixed.** A "how does … serve data center customers" question was sent to the relationship lookup (HO-09; fixed, correct in both later runs). The planner's prompt had grown 15% because the schema summary listed every property of the new relationship types; it now lists ten per type.
- **What remains is not tied to the new facts.** In the final run one old-set answer used relationship rows and was correct (EV-38), and one was marked partial for naming a foundry the reference does not (EV-40: Samsung, which AMD's filing does name). The other partial verdicts are the planner splitting a question differently or the judge marking extra detail.
- **Reading:** the three Step 4 runs average 0.91 on the 75 questions against 0.93 for the two Step 3 runs. Runs of the same system differ by up to 0.05, so this is inside the noise, but a small real cost of the larger schema cannot be ruled out from single runs. Step 5 runs three seeds and will show it.
- **These sets hardly ask about relationships**, so they cannot show a gain either.

### Limits

- **Latest annual report only** for names; a competitor or supplier named only in an earlier year is not recorded.
- **A list is what the filing names.** Most filings name customers and suppliers sparingly; the graph does not know more than they say.
- **Product lines are the weakest kind** (see the hand-check).
- **External organisations are joined by a short alias list**; two spellings not on it stay two organisations.
- **The other generic edges** (`HAS_RISK`, `PARTNER_OF`, `ACQUIRED`, `MENTIONED_IN`, about 140, from three filings) were left as they were; they are unsourced.

## Phase 6 Step 5 (2026-10-12): held-out v4 — the Phase 6 result

Generated tables: `results/phase6_step5_heldout_v4.md`; judge sample with hand-check notes: `results/phase6_step5_judge_sample.md`. Runs `*_heldout_v4_step5-seed42`, `-seed43`, `-seed44`.

**Protocol (as Phase 4):** the SHA-256 of `heldout_v4.jsonl` was verified by each run before it started (`760e0cb0…5940ab093`); modes A and D, three runs each, answer-model seeds 42, 43, 44; fixed configuration above; judge qwen2.5:7b at temperature 0. The set had never been run or read during Steps 1–4. Nothing was changed after the runs.

### Result

**Full system D 0.79 (0.78–0.82) against baseline A 0.52 (0.50–0.55): +0.27, 95% bootstrap interval +0.17 to +0.38** (10,000 resamples of the 30 questions). D was better on 20 questions, A on 3, equal on 7.

| Category | n | A: mean (range) | D: mean (range) |
|---|---|---|---|
| revenue_growth | 5 | 0.80 (0.70–1.00) | 1.00 (1.00–1.00) |
| segment_revenue | 4 | 0.71 (0.62–0.75) | 0.96 (0.88–1.00) |
| profitability | 3 | 0.67 (0.50–0.83) | 1.00 (1.00–1.00) |
| rd_spending | 3 | 0.00 (0.00–0.00) | 0.78 (0.67–1.00) |
| suppliers | 3 | 0.50 (0.33–0.67) | 0.83 (0.83–0.83) |
| products | 3 | 0.50 (0.50–0.50) | 0.72 (0.67–0.83) |
| strategy | 3 | 0.50 (0.33–0.67) | 0.67 (0.50–0.83) |
| customers | 3 | 0.61 (0.50–0.83) | 0.61 (0.50–0.83) |
| competitors | 3 | 0.17 (0.17–0.17) | 0.39 (0.17–0.50) |
| **all** | **30** | **0.52 (0.50–0.55)** | **0.79 (0.78–0.82)** |

Categories have 3 to 5 questions each: one question moves a category of three by 0.33, so only the overall difference is reliable.

### Where the gain comes from

| Evidence the D answer rested on | Answers (of 90) | Mean score |
|---|---|---|
| Figures from SEC XBRL (Step 1) | 26 | 1.00 |
| Relationship rows (Step 4) | 36 | 0.81 |
| Filing text only | 28 | 0.59 |

*Recount, later on 2026-10-12:* the rule behind this split was not recorded, so it was made again by a stated rule (`scripts/custom_metrics.py`: an answer on GRACE's own path whose saved evidence has a figure row counts as figures; otherwise one with a relationship row counts as relationships; otherwise text; answers that fell back to the baseline are counted apart), with the baseline's score on the same questions in the same runs:

| Answer written from | Answers (of 90) | D | A on the same |
|---|---|---|---|
| Figures from SEC XBRL | 27 | 1.00 | 0.54 |
| Relationship rows, no figure rows | 35 | 0.80 | 0.56 |
| Filing text only | 17 | 0.79 | 0.59 |
| No verified claim (baseline fallback) | 11 | 0.27 | 0.27 |

The recount differs from the table above by one answer in each of the first two rows; the 28 "text only" answers above were these 17 together with the 11 fallback answers. The later documents use the recount.

- **Figures:** every answer that rested on the XBRL facts was marked correct; the baseline scored 0.00 on R&D spending and 0.67 on profitability from text alone.
- **Relationships:** segment revenue and suppliers gained most. Customers did not gain, and competitors stayed low.
- **Text-only answers** on GRACE's own path scored 0.79 against the baseline's 0.59 on the same questions. 11 of the 90 D answers fell back to the baseline's direct answer because no claim could be verified, and scored 0.27.

### Failures (read after the runs; nothing was changed)

- **H4-23, wrong in all three runs:** "Who competes with Teradyne in semiconductor test?" The graph holds Teradyne's 25 named competitors and the question went to the graph, but no claim was verified in any run, and the fallback answer from text found no names. Why verification failed was not investigated.
- **H4-18, customers:** NVIDIA's two direct customers (22% and 14% of revenue) are tagged in the filing together with a segment, which the reader of the tags skips; the one run that used the lookup returned the receivables shares instead, and the two text-search runs scored 0 and 1.
- **H4-16, customers:** "How dependent is Skyworks on Apple?" is worded as a description, went to text search, and was answered about foundries. The graph holds the 67%.
- **A better than D on three questions:** H4-14 (segment revenue), H4-16 and H4-30 (strategy).

### Hand-check of 20 judge verdicts

Drawn with seed 2026 from the 180 graded records; read by Claude (the assistant), not by a second reader.

- **Disagreements: 5 of 20 (25%)**, the same rate as in Phase 4.
- **Direction:** two verdicts too kind to D, two too harsh on A (correct answers marked partial for true extra detail), one too kind to A. Corrected, the 9 sampled D answers lose 1.0 point in total and the 11 sampled A answers gain 0.5.
- **Reading:** the judge's errors favour D on balance in this sample, so the true difference is probably somewhat smaller than +0.27. A sample of 20 cannot say by how much; the direction of the result is not in doubt (D better on 20 questions, A on 3).

### Limits

- **30 questions, written by the same assistant that built the system** (before Steps 1–4, from the filings, without running GRACE). The categories were chosen to test what Phase 6 set out to add, so the set favours structured facts by design; Phase 4's held-out v3, which did not, showed +0.06.
- **Held-out v4 is now seen.** Any later change needs a fresh set to be tested on.
- **One judge model**, with a 25% disagreement rate against the hand-check.

## After Phase 6 (2026-10-12): ablations on held-out v4, tool-selection and escalation metrics, RAGAS

Done at the user's request to complete the planned evaluation (Week 13 of the implementation plan). No application code that answers questions was changed, and nothing was tuned: held-out v3 and v4 had both been run already. Generated tables: `results/custom_metrics_heldout_v3.md`, `results/custom_metrics_heldout_v4.md`, `results/ragas_heldout_v3.md`, `results/ragas_heldout_v4.md`.

### Ablations on held-out v4 (run `*_heldout_v4_step5-ablations`)

Modes B, C, E and F, one run each, seed 42, hash verified, graded by the same judge. Next to the seed-42 run of A and D:

| Mode | Correctness | Key-term recall | Tool-selection accuracy | Weak first tools | Recovered | Fallbacks | Seconds per question |
|---|---|---|---|---|---|---|---|
| A baseline | 0.52 | 0.51 | — | — | — | — | 5.2 |
| B no escalation | 0.70 | 0.70 | 0.80 | 9 | 0 | 6 | 21.6 |
| C no chart reading | 0.73 | 0.73 | 0.80 | 9 | 2 | 5 | 22.8 |
| **D full system** | **0.78** | 0.70 | 0.82 | 8 | 2 | 5 | 20.6 |
| E timeless graph | 0.78 | 0.74 | 0.78 | 8 | 2 | 4 | 21.7 |
| F no schema guidance | 0.73 | 0.66 | 0.25 | 19 | 11 | 4 | 30.5 |

- **A single run varies by about 0.05 on this set.** Held-out v4 has no chart question, so mode C should behave exactly as D. It gave the same answer on 3 of 30 questions and the same verdict on 23, and scored 0.73 against 0.78. D's own three seeds range from 0.78 to 0.82.
- **Same-seed runs are no longer repeatable.** In Phase 4, mode C gave the same 50 answers as D word for word and mode B the same answer on 45. Today mode B matched D on 2 of 30. The recorded model configuration of the two v4 runs is identical. Not traced further; see "Runtime" below.
- **No ablation differs reliably from D in correctness.** B is 0.08 lower: D escalated on four questions with this seed, and B lost 1.0 point on those four and 1.5 on the other 26, where escalation played no part. E equals D, as expected on a set with no leadership question.
- **Mode F changes behaviour, not the score.** Without the schema and the routing check the planner sent 39 of 41 sub-questions to text search (tool-selection accuracy 0.25). 19 first tools were rated weak, escalation took 13 of them to the graph and 11 reached the threshold. Time per question rose from 20.6 to 30.5 seconds. On the 11 questions that ask for figures F scored 0.64 against D's 0.91.
- **Not run:** a mode with both schema guidance and escalation off, which is what would show what the two contribute together.

### What the Phase 4 ablations show on a second reading (held-out v3)

Because those runs were repeatable, B against D is an exact comparison there: escalation changed one verdict in 50 (H3-44, answered from text after the graph lookup was rated weak). Chart reading was never the first tool and changed no answer. E and F changed 28 and 35 answers, with verdicts moving both ways (E better on 2 and worse on 5; F better on 7 and worse on 5).

### Tool selection and escalation (three runs of D per set)

| | Held-out v3 | Held-out v4 |
|---|---|---|
| Tool-selection accuracy | 0.66 (0.65–0.67) | 0.80 (0.78–0.82) |
| Sub-questions | 193 | 108 |
| First tool rated below 0.70 | 96 | 27 |
| … of which escalated at all | 59 | 17 |
| … of which recovered (final rating 0.70 or above) | 15 | 10 |
| Escalation-catch rate | 0.16 | 0.37 |
| Text → graph escalations that reached 0.70 | 0 of 10 | 9 of 12 |
| Graph → text escalations that reached 0.70 | 10 of 42 | 1 of 5 |

- **A weak sub-question often has no second tool:** 37 of the 96 on v3 and 10 of the 27 on v4 were text questions for which the graph held nothing relevant and no chart applied.
- **The route decides the outcome.** Text → graph recovered nothing when the graph held only leadership facts and most cases once it held figures and relationships.
- **In D's runs on v4 the routing check overrode the planner often:** 36 questions (12 per run) that asked only for figures were sent whole to a fixed lookup, 30 further sub-questions were moved from text search to the graph and 4 the other way. A model-written Cypher query was used 3 times. The guard dropped 4 planned sub-questions.

### The evidence rating as a signal (three runs of D per set)

| Answers whose … | v3: answers | mean correctness | v4: answers | mean correctness |
|---|---|---|---|---|
| first tools were all rated sufficient | 73 | 0.79 | 62 | 0.91 |
| weak first tool was recovered | 11 | 0.86 | 7 | 0.71 |
| weak first tool stayed weak | 36 | 0.53 | 10 | 0.70 |
| no claim was verified (baseline fallback) | 30 | 0.18 | 11 | 0.27 |

The split was looked at after the runs, so it is an observation to confirm on new questions, not a tested claim.

### Answers written from figure rows are not automatically graded correct

All 27 such answers in D's three runs were marked correct. Modes B, C and E use the same lookup and produced 29 more, of which 8 were marked partial (none incorrect). Read by Claude (the assistant):

- **Every figure quoted is the filing's.**
- **Four are faults of the answer.** H4-09 in B and C: the summary sentence gives the year-over-year change ($230.5 million) as the prior year's income and contains an unfilled placeholder ("reported in filings from <date> to <date>"), above a correct claim line. H4-13 in B and C: the segment's revenue is given, and the drivers are reported as not found.
- **Four are the judge.** H4-04 in B, C and E states the same figures and comparison as D's accepted answer and was marked partial for not giving a percentage; H4-09 in E states the change correctly and was marked partial.
- **Left as found:** the placeholder leak in the summary step is a real defect and was not fixed, since any change now would need a fresh held-out set to test.

### RAGAS metrics (reimplemented, judge qwen2.5:7b at temperature 0)

Computed by `scripts/compute_ragas.py` from the saved answers and contexts; nothing was answered again. Held-out v4, modes A and D, three runs each:

| Mode | Runs | Answers | faithfulness | answer relevancy | context precision |
|---|---|---|---|---|---|
| A | 3 | 90 | 0.79 (0.78–0.80), n=90 | 0.85 (0.85–0.86), n=90 | 0.50 (0.50–0.50), n=90 |
| D | 3 | 90 | 0.83 (0.82–0.83), n=90 | 0.83 (0.81–0.84), n=90 | 0.73 (0.71–0.76), n=90 |

Held-out v3, modes A and D, the seed-42 run:

| Mode | Runs | Answers | faithfulness | answer relevancy | context precision |
|---|---|---|---|---|---|
| A | 1 | 50 | 0.76, n=50 | 0.76, n=50 | 0.56, n=50 |
| D | 1 | 50 | 0.72, n=48 | 0.74, n=50 | 0.58, n=48 |

- **Held-out v4:** faithfulness is about the same for A and D (0.79 and 0.83) and so is answer relevancy (0.85 and 0.83). Context precision is 0.50 for A and 0.73 for D.
- **By kind of evidence for D on v4** (faithfulness / answer relevancy / context precision): figure rows 0.87 / 0.87 / 0.80; relationship rows 0.83 / 0.83 / 0.81; text only 0.78 / 0.77 / 0.53; fallback 0.78 / 0.83 / 0.63.
- **Reading:** the baseline reports its passages about as faithfully as GRACE reports its evidence. What differs is whether the evidence holds the answer, and that difference comes from the graph rows.
- **Held-out v3:** no difference on any metric (0.76 / 0.76 / 0.56 for A, 0.72 / 0.74 / 0.58 for D), in line with the correctness result there. Two D answers are clarification requests with no evidence (H3-05, H3-10) and have no faithfulness or context precision.
- **Faithfulness and correctness:** on v3, answers with faithfulness 1.00 scored 0.77 (A) and 0.81 (D) and the others 0.32 and 0.56. On v4 the link is weak: A's 40 answers with faithfulness 1.00 scored 0.60, and D's figure-row answers, all marked correct, have faithfulness 0.87. Individual RAGAS verdicts were not audited.
- **Saved contexts:** the judge saw at most eight contexts per answer, 1,500 characters each. On v4, 16 of D's 90 answers had more than eight evidence items and their faithfulness (0.89) is not lower than the others' (0.81). On v3 the 9 such answers have 0.58 against 0.76, so the cut may have cost D some support there.
- **Not computed:** RAGAS for the ablation runs, for lack of time.
- **Cost:** about 18 seconds per answer with the 7B judge. `compute_ragas.py` runs the judge for every answer first and the embedding model afterwards, because the two do not fit on the 6 GB GPU together.

### Runtime

Ollama updated itself from 0.40.0 to **0.40.3** on 2026-10-12 at 14:46 IST (`%LOCALAPPDATA%\Ollama\upgrade.log`), before the Step 5 runs and today's ablations. The Phase 4 runs (held-out v3) were on 0.40.0. The check made after the 0.35 → 0.40.0 update (embeddings equal to the stored index, old-set verdicts unchanged) was not repeated for 0.40.3.

## How the temporal graph's dates are reported

Leadership edges carry `valid_from` and `valid_to`. Both are **filing dates**: the date of the first filing that reported the fact and of the first filing that no longer did. Answers, evidence text and the UI word them as "reported in filings from … to …" (or "to the latest filing" while still reported) — never as the dates a person started, served or left. Phase 3 found the earlier wording was graded wrong, correctly (EV-27).

## Frozen held-out sets

| File | SHA-256 | Frozen | Commit / tag |
|---|---|---|---|
| `backend/eval/heldout_v3.jsonl` | `010032f53a0e5cf4609ea3af53cc299bc0715cca70644672948072ad2a642641` | 2026-10-02 | `eb9b00b` / `heldout-v3-frozen` |
| `backend/eval/heldout_v4.jsonl` | `760e0cb0bf9d1f0592b410e54bf56c7868410ac3c9aa4bd70e0957a5940ab093` | 2026-10-08 | tag `heldout-v4-frozen` |

**Rules:**
- The file is never edited, and nothing is tuned against it.
- `backend/tests/unit/test_frozen_heldout.py` fails if its hash changes.
- Phase 4 verifies the hash before running.
- The file is stored without line-ending conversion (`.gitattributes`), so the hash holds on every checkout.

### How held-out v3 was built
- **Source:** written from the filings only. Text was read from `backend/data/chunks/*/chunks.json` and checked against the leadership snapshots. GRACE was not run on these questions, and no answers were inspected.
- **Citations:** every reference answer cites verbatim filing quotes (80 in total). `scripts/verify_eval_citations.py backend/eval/heldout_v3.jsonl` reports 0 missing.
- **Chart questions:** reference values come from the data tables the filings print under each chart (e.g. NVIDIA S&P 500 $200.33 vs Nasdaq 100 $206.01). For the pay-versus-performance charts, the values come from the proxies' pay-for-performance tables, so readings can be scored exactly. Each question's chart image exists in `backend/data/images/`.
- **Wording:** checked against the 75 earlier questions. The highest word overlap is 0.38 after rewording three questions that shared phrasing.
- **Board and change facts:** confirmed in filing text, not taken from the graph alone. Several graph snapshot diffs turned out to be extraction noise and were discarded:
  - "Barbara Novick left Intel's board", "Eric Brandt left Lam's board" and "Harry You left Broadcom's board" were all wrong.
  - Two real overlaps the graph misses were included: Mark Fields (Qualcomm and Lam Research) and Robert Swan (Micron director, former Intel CEO).

| Category | n | What it tests |
|---|---|---|
| implicit_company | 10 | Company described, not named. Includes one genuinely ambiguous case (four Santa Clara companies) where the right answer is to ask |
| role_wording | 10 | General Counsel / Chief Legal Officer / COO / principal financial, accounting and executive officer, in varied wording |
| strategy_text | 12 | Why / how / strategy, answered from 10-K prose |
| chart | 8 | Stock-performance graphs (including two near-overlapping lines) and dense pay-versus-performance charts |
| board_comparison | 5 | Directors shared across companies, former roles elsewhere, and one "no overlap" case |
| change_over_time | 5 | Board and officer changes between consecutive filings |

Small categories (n = 5–12) are noisy; report them with n.

### How held-out v4 was built (Phase 6 Step 0)

Thirty questions on what the corpus says about the companies beyond their leadership, written and frozen **before** any Phase 6 change to the system (XBRL facts, section labels, relationship extraction). The same rules apply as for v3: the file is never edited, nothing is tuned against it, the hash is verified before every run, and `test_frozen_heldout.py` fails if it changes.

- **Source:** written from the filings only — the latest 10-K of each company, read from `backend/data/chunks/*/chunks.json`. GRACE was not run on these questions and no answers were inspected. Seven questions asked of the live system earlier that day (Phase 5 checks) were kept out, and so were their subjects (Qorvo's product areas, what Entegris sells).
- **Citations:** every reference answer cites verbatim filing text with the filing's accession number (43 quotes). `scripts/verify_eval_citations.py backend/eval/heldout_v4.jsonl` reports 0 missing.
- **Figures:** each financial figure is the filing's own, with its fiscal year stated. The 11 questions on revenue, R&D and profit also carry the matching SEC XBRL facts (`xbrl_facts`: tag, period end, value, accession number), fetched from the SEC Company Facts API. Every derived figure in a reference (growth, share of revenue, margin) was recomputed from those values.
- **Cross-company questions (4):** H4-05 (Synopsys against Cadence), H4-08 (Texas Instruments against Monolithic Power), H4-21 (foundries NVIDIA and Qualcomm share), H4-24 (the competitor Lam Research names that is itself in the corpus).
- **Companies:** 19 of the 22, old and new: ADI, AMD, CDNS, ENTG, INTC, KLAC, LRCX, MCHP, MKSI, MPWR, MRVL, NVDA, ON, QCOM, QRVO, SNPS, SWKS, TER, TXN.
- **Wording:** checked against the 132 earlier questions (eval set, held-out v1 and v3, the Phase 5 live checks); the highest word overlap is 0.46, between questions about different facts.
- **Key terms:** `a|b` means either form counts; figures are given as the filing writes them plus the usual rounded forms. Every reference answer satisfies its own key terms.
- **`ideal_tools`:** `graph` stands for a structured fact (a figure or a relationship, wherever Phase 6 stores it), `vector` for text. No fact-lookup tool existed when the file was frozen.
- **State at the freeze:** the 78-filing corpus; leadership, auditor and headquarters repairs described above already applied; none of Steps 1–4.

| Category | n | What it tests |
|---|---|---|
| revenue_growth | 5 | Revenue by year and growth, including a three-year comparison and one cross-company comparison |
| rd_spending | 3 | R&D expense, its change and its share of revenue (one cross-company) |
| profitability | 3 | Net income, gross margin and their direction |
| segment_revenue | 4 | Revenue by segment and what drove it |
| customers | 3 | Major customers and their share of revenue |
| suppliers | 3 | Foundries and assembly/test suppliers (one cross-company: shared foundries) |
| competitors | 3 | Named competitors (one cross-company: a competitor that is in the corpus) |
| products | 3 | Product lines, divisions and service businesses |
| strategy | 3 | What a company says it is focusing on |

Categories have 3 to 5 questions: one question moves a category by 0.20 to 0.33. Step 5 reports them with n, as mean and range over three runs each of A and D with seeds 42, 43 and 44 — the Phase 4 protocol.
