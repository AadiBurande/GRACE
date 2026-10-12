# GRACE: Agentic Question Answering over SEC Filings with a Sourced, Time-Versioned Knowledge Graph on a Small Local Model

*Draft v1.0 — 2026-10-12. Author: Aadi Burande (add co-authors and affiliation).*

*Every number in this draft is taken from a logged run or a generated report in `backend/eval/` (named where it is used). Before submission: (1) the references' titles, authors and arXiv numbers were checked against arXiv on 2026-10-12, but venues marked "to confirm" were not, and the one-line descriptions of prior work in Section 2 should be read against the papers; (2) have a human reader repeat the hand-checks in Sections 5.7 and 5.9, which were done by an AI assistant; (3) redraw Figure 1 for the venue's format.*

---

## Abstract

We describe GRACE, a question-answering system over SEC filings that runs entirely on a laptop GPU with a 4.7-billion-parameter language model. GRACE plans each question against the live schema of a knowledge graph, sends each part to one of three tools (reranked text search, graph lookup, chart reading), rates the evidence each tool returns, escalates to another tool when the rating is low, and answers in claims that each cite their source and are checked against it. Every fact in the graph carries its filing, accession number, fiscal year and period. Leadership facts are versioned by filing date, and a director's tenure ends only when a proxy statement's board matches the count the proxy itself states. Financial figures and segment, product and customer breakdowns are read from XBRL tags by code, so no model reads or computes a number. Competitors and suppliers are kept only with the sentence that names them.

We evaluate on two frozen held-out question sets, each run three times against a reranked vector-search baseline that uses the same models. On 30 questions about figures and business relationships, GRACE scores 0.79 against the baseline's 0.52 (difference +0.27, 95% bootstrap interval +0.17 to +0.38), and all 27 answers written from XBRL figures were graded correct. On an earlier set of 50 questions about leadership, strategy text and charts, run before the structured facts were added, the difference was +0.06 (−0.03 to +0.14), which is not distinguishable from zero. Ablations, run once per set, show no reliable effect of any single mechanism on correctness. Without the schema-based routing check, though, the planner sent 39 of 41 sub-questions to text search and reached a similar score only through escalation, taking half as long again. The evidence rating does separate good answers from bad ones: mean correctness was 0.91 when every first tool was rated sufficient and 0.27 when no claim could be verified. RAGAS metrics computed from the saved answers place the baseline's errors in retrieval: the two systems are about equally faithful to their evidence (0.79 and 0.83), but GRACE's evidence is useful for the reference answer much more often (context precision 0.73 against 0.50). We report the negative results, the judge model's 25% disagreement with a hand-check, and the limits of a small benchmark written by the system's developers.

---

## 1 Introduction

Questions about company filings do not all have the same kind of answer. "Which outside foundries make AMD's wafers?" is answered by a paragraph of the annual report. "What share of revenue did Analog Devices spend on R&D?" is two tagged numbers and a division. "Do Qualcomm and Lam Research share a director?" is a join over two proxy statements. "Who was Intel's chief executive in the earlier filing, and who is it now?" needs facts with the period they held for. "What does NVIDIA's stock-performance graph show?" needs a chart.

Retrieval-augmented generation (RAG) embeds the question, retrieves the nearest passages and asks a language model to answer from them. That works for the first kind of question. For the others the model has to find a figure in a table that was flattened into text, compute with it, or reconcile two filings, and small models do this unreliably. The model in this work has 4.7 billion parameters and runs on a 6 GB laptop GPU, the setting that matters where documents and questions cannot be sent to a hosted service.

GRACE started from three ideas about the agent: plan against what the knowledge graph contains, rate evidence before trusting it and switch tools when it is weak, and never overwrite a fact that changed. We built these, froze a 50-question held-out set, and measured a gain over a vector-search baseline that was too small to distinguish from zero (+0.06). Ablating each idea changed nothing measurable. The failures pointed elsewhere: the graph held only leadership facts, some of them wrong, so most of the work fell to text search and to the model's reading of what it retrieved.

The second stage of the work therefore changed what the agent could look up, not how it looked. Financial figures were loaded from the SEC's XBRL data, segment and customer breakdowns from the tags inside each filing, boards were checked against the number of directors each proxy states, and competitors and suppliers were kept only with the sentence naming them. On a second frozen set, written before any of this was built, the system scored 0.79 against the baseline's 0.52.

**Contributions.**

- **A filings graph in which every fact carries its source and period, and a model never reads a number.** Figures and breakdowns come from XBRL tags by code. Names extracted by the model are kept only when the filing text supports them under a stated rule (Section 3.2).
- **A filing-date-versioned leadership graph with a completeness rule for ending a tenure.** A proxy ends a director's tenure only when the directors extracted from it are exactly as many as the proxy says it has (42 of 46 proxies meet this), and two people with the same name at different companies are merged only when a filing ties them together (Section 3.2).
- **An evidence-rated, multi-tool agent, with its measured effect reported as found.** Escalation recovered 16% of weakly answered sub-questions on one set and 37% on the other and did not change answer correctness measurably in ablation, while the rating itself predicts which answers are right (Sections 5.2, 5.4 and 5.5).
- **An evaluation protocol for small benchmarks on local models.** Question sets are frozen by hash before the features they test exist, each system is run with three seeds, differences carry bootstrap intervals, one separate judge model grades every run, and the judge is hand-checked (Section 4).

---

## 2 Related work

**Graph-based RAG.** GraphRAG (Edge et al., 2024) builds an entity graph and community summaries for query-focused summarisation. HippoRAG (Gutiérrez et al., 2024) runs personalised PageRank over an extracted graph for multi-hop recall. Both build the graph by model extraction from text and treat it as static. GRACE takes facts from structured tags wherever the filings provide them, and gives each fact a source and a period.

**Adaptive and self-correcting retrieval.** Self-RAG (Asai et al., 2023) trains a model to emit reflection tokens that decide when to retrieve and whether a passage is relevant. CRAG (Yan et al., 2024) grades retrieved documents and falls back to web search when they are poor. Adaptive-RAG (Jeong et al., 2024) classifies query complexity to choose a retrieval strategy. GRACE's rating is prompted and needs no fine-tuning, is applied to each sub-question, and escalates to a structurally different tool. Our results add a caution: on our data the rating was informative, while acting on it by escalating changed few answers (Sections 5.2 and 5.4).

**Question decomposition.** Self-Ask (Press et al., 2023) and IRCoT (Trivedi et al., 2023) interleave decomposition and retrieval over text. Text-to-Cypher systems generate graph queries from a schema. GRACE uses the schema first to decide whether the graph can answer a sub-question at all, and replaces generated queries with fixed ones for the question shapes it recognises.

**Temporal knowledge graphs for LLM systems.** Zep/Graphiti (Rasmussen et al., 2025) maintains bi-temporal edges for agent memory built from conversations. GRACE applies interval versioning to regulatory snapshots, where the only dates known are filing dates and the difficulty is deciding whether a missing name means a departure or an incomplete extraction.

**Financial question answering and evaluation.** FinanceBench (Islam et al., 2023) shows that RAG over filings fails often even with strong models. RAGAS (Es et al., 2023) defines faithfulness, answer relevancy and context precision, which we reimplement with a local judge (Section 4.4). XBRL financial data from the SEC is widely used in finance tooling; our point is narrower, that routing figure questions to it removes a class of small-model errors.

---

## 3 System

```mermaid
flowchart LR
    subgraph Build[Building the indexes]
        EDGAR[SEC EDGAR<br/>10-K and DEF 14A, HTML] --> CHUNK[chunks with<br/>section labels]
        CHUNK --> EMB[embeddinggemma] --> CHROMA[(vector index<br/>35,191 passages)]
        CHUNK --> LEAD[leadership extraction,<br/>grounding, board-count check] --> REPLAY[replay in<br/>filing-date order]
        XBRL[SEC XBRL facts and<br/>inline XBRL tags] --> FACTS[figures, segments,<br/>product lines, customers]
        CHUNK --> REL[competitors, suppliers<br/>with supporting sentence]
        REPLAY & FACTS & REL --> NEO[(Neo4j graph<br/>every fact sourced)]
        EDGAR --> IMG[chart images]
    end
    subgraph Agent[Answering a question]
        Q[question] --> SCH[live graph schema] --> DEC[decomposition,<br/>routing checked<br/>against the schema]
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
```

*Figure 1: GRACE. Left, how the indexes are built. Right, how a question is answered.*

### 3.1 Corpus and indexes

The corpus is 78 filings from 22 US-listed semiconductor, semiconductor-equipment and design-software companies, downloaded from EDGAR as HTML: annual reports (10-K) and proxy statements (DEF 14A) filed between September 2024 and September 2026. Ten companies have two annual reports and two or three proxies each. Twelve companies added later have one annual report and two proxies each. A corpus check confirms that every filing belongs to the company it is filed under.

**Text.** Filings are split into passages, embedded with `embeddinggemma` and stored in ChromaDB (35,191 passages). Each passage carries the 10-K item or proxy section it belongs to, read from the filing's own headings without a model. A search retrieves 20 candidates and a cross-encoder (`bge-reranker-v2-m3`) keeps the best 8. The baseline uses the same index and reranker.

**Charts.** The images that the HTML filings embed as charts (stock-performance graphs, pay-versus-performance charts) are saved with their company, filing and caption: 259 images.

**Graph.** Neo4j holds one node per company and the facts described next. Table 1 lists them.

*Table 1: facts in the graph (22 companies).*

| Kind of fact | Count | Source | Read by |
|---|---|---|---|
| Leadership: chief executive, executive officers, directors | 369 edges, 39 of them ended | 10-K officer tables, proxy statements | model extraction, then rule checks |
| Annual financial figures and derived metrics | 1,417 facts | SEC Company Facts (XBRL) | code only |
| Segments, product lines, customers with revenue or share | 398 records | inline XBRL tags in each latest 10-K | code only |
| Competitors, suppliers, further product lines and customers | 368 records | 10-K Item 1, Item 1A and notes | model extraction, kept only with a supporting sentence |
| Auditor of record | 32 edges | audit report signature in each 10-K | patterns, no model |

### 3.2 A graph of sourced facts

Every fact stores the filing it came from, the accession number, the fiscal year and period, and either the XBRL tag or the section and sentence it rests on.

**Financial figures.** Annual revenue, gross profit, operating income, net income, R&D expense, operating cash flow and total assets for six fiscal years come from the SEC Company Facts API. Selection of tags, fiscal-year assignment, year-over-year change, margins and R&D share of revenue are all computed in code and stored with their formula and inputs. Companies tag the same concept differently (revenue is `RevenueFromContractWithCustomerExcludingAssessedTax` for 17 companies and `Revenues` for 5), and the loader handles this per concept. Each value is the one in the original 10-K for its period; 13 values restated later are kept alongside. As a check, all 217 values whose 10-K is in the corpus also appear in that filing's text.

**Breakdowns.** The consolidated API has no segment or customer figures. Those are read from the inline XBRL in each company's latest 10-K, where every number in the HTML is tagged with its concept and dimension. Revenue by segment, revenue by product or service, and each major customer's share of revenue or receivables are taken exactly as tagged, for the three fiscal years a filing reports.

**Names from text.** Competitors, suppliers and named customers are not tagged, so the model is asked one narrow question per passage (who are the competitors named here, and so on). An answer is kept only if the passage writes that name in a sentence about that relationship, and the sentence is stored as the quote. A customer's percentage is kept only if the passage prints it beside the name. A name that is a company in the corpus is linked to that company's node.

**Leadership, versioned by filing date.** Each filing gives a snapshot of the chief executive, the executive officers and the directors. Snapshots are replayed in filing-date order. A relationship new in a snapshot opens an edge with `valid_from` set to the filing date, a repeated one is marked confirmed, and a missing one closes the edge with `valid_to`. Nothing is deleted. Both dates are filing dates, and answers say "reported in filings from … to …" and not that a person served from one date to another.

Closing an edge because a name is missing is only right if the extraction is complete. The first version of the graph closed tenures whenever a proxy's extraction missed a name, which is how five sitting directors came to be recorded as departed. The rule now is:

- A proxy ends a director's tenure only if its board is *complete*: exactly as many people are named as directors in two or more passages as the proxy itself states it has nominees or directors.
- Directors the proxy says are leaving ("will not stand for re-election") are set aside before counting, since a proxy counts its nominees but names every sitting director.
- A person named in only one passage is asked about again in other passages that name them.
- An incomplete proxy may add a seat and ends none.

Officers come from the filing's own executive-officer table, and that table ends tenures only if it names the finance chief, which a complete table always does.

**People.** Within a company a person is identified by name. Across companies, two people with the same name are one person only if their middle initials do not conflict and a filing of one company ties the person to the other (a biography listing the other board, for example).

### 3.3 Planning against the schema

The planner model receives the question and a summary of the live graph schema, and returns sub-questions, each with a tool and its dependencies. Code then checks the routing against the schema:

- A sub-question sent to the graph for a relationship the schema lacks goes to text search.
- A lookup of a leadership role, a financial figure or a business relationship that the schema holds for the named company goes to the graph.
- A question that asks how or why stays with the filing text even when it mentions a relationship.
- A chart sub-question goes to text when the company has no chart images.

Small models copy entities from prompt examples, so a sub-question naming a company the user did not name is dropped, and a generated graph query that does so is refused. A question that describes a company without naming it ("the memory company headquartered in Boise") is resolved first: the model extracts only what the question states, and code matches that against company attributes stored in the graph (headquarters, industry, people). No match or several matches produce a clarification request, not a guess.

### 3.4 Tools

**Text search** retrieves and reranks as in Section 3.1, restricted to the named company's filings and with one search per company in a comparison. The planner can scope a search to the 10-K sections that fit the topic (risks to Item 1A, results to Items 7 and 8); the scoped search adds candidates before reranking and never removes any.

**Graph lookup** answers recognised question shapes with fixed queries: current and past holders of a role, shared directors, a financial figure and its change, a ranking of several companies on a metric, a company's segments, customers, suppliers or competitors, the companies that name a given organisation, and what two companies have in common. Every figure in the returned rows is formatted in code. Only questions outside these shapes use a query written by the model.

**Chart reading** picks a chart of the named company by type, caption and year, and asks the same language model (it accepts images) to read it. Chart values are labelled approximate in answers.

### 3.5 Evidence rating and escalation

After each tool call a scorer rates whether the evidence answers the sub-question on six bands, mapped to scores: irrelevant 0.10, mentions the topic 0.28, general 0.45, partial 0.62, substantial 0.78, complete 0.92. An early version asked for a number, and the model returned the prompt's example value for almost every input; bands removed that. The scorer also reports what is missing and may suggest a tool.

```
for each sub-question, in dependency order:
    tool ← the planned tool
    for attempt in 0 … 2:
        evidence ← run(tool)
        score ← band_score(rate(sub-question, evidence))
        keep the highest-scoring evidence so far
        if score ≥ 0.70 or attempt = 2: stop
        tool ← the scorer's suggestion if untried and able to answer,
               otherwise the next untried tool in the order text → graph → chart
        skip a tool that cannot answer (graph without the relationship, charts without a chart question)
        if no tool is left: stop
        log (sub-question, from tool, to tool, score before, score after, reason)
```

*Algorithm 1: the escalation loop.* An earlier version also retried text search with a rewritten query. It recovered none of the eight cases it was tried on in development and was removed.

### 3.6 Synthesis, validation and fallback

The answer model writes claims for each sub-question, each listing the evidence items it rests on, and then a short summary. Graph rows reach it whole (up to 3,600 characters per item) and text passages up to 900 characters each. A validator, in code, marks a claim unverified when a number in it does not occur in the cited evidence, when three or more consecutive content words are absent from it, or when fewer than half of the claim's content words occur in it. Unverified claims are shown as such. If no claim is verified, the system answers as the baseline would (retrieve, rerank, answer in one call) and the trace records that path.

The interface streams each step: the sub-questions and their tools, each rating, each escalation, and the claims with their evidence.

---

## 4 Evaluation

### 4.1 Question sets

Four sets exist (Table 2). Two were used during development and are reported only as such. Two were frozen before the work they test.

*Table 2: question sets.*

| Set | Questions | Written | Used for |
|---|---|---|---|
| Development set | 50, eight categories | with the first system | development; fixes were made while looking at it |
| Held-out v1 | 25 | after the first fixes | inspected after its first run, so development data since |
| **Held-out v3** | 50 | before the model change, retrieval change and agent fixes of the first stage | one comparison, on the first-stage system |
| **Held-out v4** | 30 | before any second-stage change (XBRL facts, section labels, leadership repairs, relationships) | one comparison, on the final system |

**How the frozen sets were made.** Both were written from the filing text with the AI coding assistant used to build the system, without running GRACE on the questions. Every reference answer carries verbatim quotes from the filings (80 in v3, 43 in v4), and a script confirms each quote is in the corpus. In v4 every derived figure in a reference was recomputed from SEC XBRL values. Question wording was checked against all earlier questions to avoid reuse. Each file's SHA-256 is recorded, a unit test fails if it changes, and every run verifies it before starting. Nothing was tuned after either set was run.

*Table 3: categories of the frozen sets.*

| Set | Category | n | Example |
|---|---|---|---|
| v3 | Company described, not named | 10 | How does the memory company headquartered in Boise, Idaho define its fiscal year? |
| v3 | Role in unusual wording | 10 | Who is Intel's top lawyer? |
| v3 | Strategy and reasons, from text | 12 | Why does Texas Instruments build some of its products ahead of demand? |
| v3 | Charts | 8 | On NVIDIA's five-year cumulative return chart, which benchmark line finishes higher at the end of fiscal 2026? |
| v3 | Board comparisons | 5 | Which director sits on the boards of both Qualcomm and Lam Research? |
| v3 | Changes over time | 5 | Who led Micron's worldwide sales organization in its 2024 annual report, and who held that job by the 2025 report? |
| v4 | Revenue and growth | 5 | How did ON Semiconductor's revenue change between 2024 and 2025? |
| v4 | Segment revenue | 4 | How was Qorvo's fiscal 2026 revenue split across its three operating segments? |
| v4 | R&D spending | 3 | How much did Analog Devices spend on research and development in fiscal 2025, and what share of revenue was that? |
| v4 | Profitability | 3 | What happened to ON Semiconductor's gross margin from 2024 to 2025? |
| v4 | Customers | 3 | Who is Entegris's largest customer, and what share of sales does it represent? |
| v4 | Suppliers | 3 | Which outside foundries make AMD's wafers, and for which products? |
| v4 | Competitors | 3 | Which companies does Cadence name as its key competitors? |
| v4 | Products | 3 | Into which divisions does MKS organise its products? |
| v4 | Strategy | 3 | What is ON Semiconductor focusing its product development on? |

The two sets were run on different states of the system. Held-out v3 was run on the first-stage system: 10 companies, 42 filings, a graph holding leadership facts only. Held-out v4 was run on the final system described in Section 3. Held-out v3 was not run again on the final system, because by then it had been read and analysed, and a second run would not be a held-out measurement.

### 4.2 Systems compared

*Table 4: systems.*

| Mode | System | What is switched off |
|---|---|---|
| A | Baseline: embed the question, retrieve 20, rerank to 8, answer in one call | planning, graph, charts, rating, escalation, claim validation |
| B | GRACE without escalation | escalation (budget 0) |
| C | GRACE without chart reading | the chart tool |
| D | GRACE | nothing |
| E | GRACE with a timeless graph | validity dates hidden from the schema and the leadership queries |
| F | GRACE without schema guidance | the schema in the planner's prompt and the routing checks against it |

Every mode uses the same models and settings:

- **Answer model, also used for planning, rating and charts:** `qwen3.5:4b` through Ollama (4.7 billion parameters, 4-bit quantised, 8,192-token context, thinking mode off), sampled with temperature 0.7, top-p 0.8, top-k 20, presence penalty 1.5 and a fixed seed.
- **Embeddings:** `embeddinggemma`. **Reranker:** `bge-reranker-v2-m3`.
- **Judge, used only for grading:** `qwen2.5:7b` at temperature 0.
- **Hardware and runtime:** one laptop with an RTX 4050 (6 GB) and 16 GB of RAM, models served by Ollama (version 0.40.0 for the held-out v3 runs and 0.40.3 for the held-out v4 runs; it updated itself in between). No hosted model was used in any run.

The baseline reads the first 700 characters of each of its eight passages, and GRACE's answer step reads up to 900 characters of each text passage. Passages have a median length of about 1,300 characters, so both see roughly the first half to two-thirds of each.

### 4.3 Protocol

- **Runs.** The baseline and GRACE are each run three times per set with answer-model seeds 42, 43 and 44. Ablations B, C, E and F are run once with seed 42.
- **Reporting.** We give the mean over runs with the lowest and highest run, per category with its n. For the overall difference we give a 95% bootstrap interval from 10,000 resamples of the questions, using each question's mean over the three runs.
- **Grading.** Answers are generated first and graded afterwards in a separate pass by the one judge model, so the judge never varies with the system.
- **Clarification requests.** A rule fixed before held-out v3 was opened: asking which company is meant is correct only if the reference marks the question as ambiguous, and wrong otherwise. The rule, not the judge, sets that verdict.
- **Judge check.** Twenty judge verdicts per set are drawn at random with a fixed seed and re-read.

### 4.4 Metrics

- **Answer correctness.** The judge compares the answer with the reference and returns correct, partial or incorrect, scored 1, 0.5 and 0.
- **Key-term recall.** The share of the reference's key terms found in the answer, with accepted alternatives for figures and names. It needs no judge.
- **Tool-selection accuracy.** The overlap between the first tool chosen for each sub-question and the tools the question's author marked as ideal, divided by the length of the longer list.
- **Escalation-catch rate.** Of the sub-questions whose first tool was rated below 0.70, the share whose final rating reached 0.70.
- **RAGAS metrics.** Faithfulness (share of the answer's statements supported by the retrieved contexts), answer relevancy (similarity between the question and questions generated back from the answer) and context precision (rank-weighted share of contexts useful for the reference answer). The `ragas` package could not be imported next to the installed LangChain version, so the three were reimplemented from their definitions, with the judge model and `nomic-embed-text` for the similarity. Absolute values are not comparable with RAGAS numbers obtained with large hosted judges. They were computed after the runs from the saved answers and contexts (up to eight contexts per answer, 1,500 characters each).
- **Latency.** Wall-clock seconds per question.

---

## 5 Results

### 5.1 Main comparison

*Table 5: GRACE against the baseline on the two frozen sets. Mean over three runs (lowest–highest run).*

| | Held-out v3 (50 questions, first-stage system) | Held-out v4 (30 questions, final system) |
|---|---|---|
| Baseline, correctness | 0.56 (0.52–0.59) | 0.52 (0.50–0.55) |
| GRACE, correctness | 0.61 (0.60–0.62) | 0.79 (0.78–0.82) |
| Difference, 95% bootstrap interval | +0.06, −0.03 to +0.14 | +0.27, +0.17 to +0.38 |
| Questions where GRACE / baseline is better / equal | 14 / 11 / 25 | 20 / 3 / 7 |
| Baseline, key-term recall | 0.52 | 0.50 |
| GRACE, key-term recall | 0.54 | 0.69 |
| Baseline, seconds per question | 6.2 (5.0–8.0) | 5.7 (5.2–6.4) |
| GRACE, seconds per question | 26.6 (22.8–28.5) | 24.1 (20.6–26.6) |

On held-out v4 GRACE is clearly better than the baseline. On held-out v3 the difference is small and its interval includes zero. Key-term recall, which involves no judge, moves the same way in both.

*Table 6: held-out v4 by category.*

| Category | n | Baseline | GRACE |
|---|---|---|---|
| Revenue and growth | 5 | 0.80 (0.70–1.00) | 1.00 (1.00–1.00) |
| Segment revenue | 4 | 0.71 (0.62–0.75) | 0.96 (0.88–1.00) |
| Profitability | 3 | 0.67 (0.50–0.83) | 1.00 (1.00–1.00) |
| R&D spending | 3 | 0.00 (0.00–0.00) | 0.78 (0.67–1.00) |
| Suppliers | 3 | 0.50 (0.33–0.67) | 0.83 (0.83–0.83) |
| Products | 3 | 0.50 (0.50–0.50) | 0.72 (0.67–0.83) |
| Strategy | 3 | 0.50 (0.33–0.67) | 0.67 (0.50–0.83) |
| Customers | 3 | 0.61 (0.50–0.83) | 0.61 (0.50–0.83) |
| Competitors | 3 | 0.17 (0.17–0.17) | 0.39 (0.17–0.50) |
| **All** | **30** | **0.52 (0.50–0.55)** | **0.79 (0.78–0.82)** |

Categories have three to five questions, so one question moves a category by 0.20 to 0.33 and only the overall difference is reliable. The gain follows the kind of evidence an answer rested on (Table 7).

*Table 7: GRACE's 90 answers on held-out v4, by the evidence they were written from, with the baseline's score on the same questions in the same runs.*

| Answer written from | Answers | GRACE | Baseline on the same |
|---|---|---|---|
| Figures from SEC XBRL | 27 | 1.00 | 0.54 |
| Relationship rows (segments, customers, suppliers, competitors, product lines), no figure rows | 35 | 0.80 | 0.56 |
| Filing text only | 17 | 0.79 | 0.59 |
| No verified claim, so the baseline's passages (fallback) | 11 | 0.27 | 0.27 |

The baseline scored 0.00 on the three R&D questions in every run: each asks for a figure and a ratio or a change, and the model did not produce them from retrieved text. The gap is widest where the answer was written from figure rows, smaller for relationship rows, and smallest for text. On the 17 answers GRACE wrote from text alone it still scored 0.79 against the baseline's 0.59 on the same questions, a difference this sample is too small to establish. The 11 answers for which no claim could be verified were written as the baseline writes them and scored as the baseline did.

*Table 8: held-out v3 by category (first-stage system).*

| Category | n | Baseline | GRACE |
|---|---|---|---|
| Company described, not named | 10 | 0.32 (0.30–0.35) | 0.55 (0.50–0.60) |
| Role in unusual wording | 10 | 0.68 (0.65–0.70) | 0.65 (0.60–0.70) |
| Strategy and reasons, from text | 12 | 0.72 (0.71–0.75) | 0.78 (0.75–0.79) |
| Charts | 8 | 0.56 (0.38–0.69) | 0.54 (0.38–0.69) |
| Board comparisons | 5 | 0.43 (0.40–0.50) | 0.50 (0.50–0.50) |
| Changes over time | 5 | 0.50 (0.40–0.60) | 0.50 (0.40–0.60) |
| **All** | **50** | **0.56 (0.52–0.59)** | **0.61 (0.60–0.62)** |

The one clear gain on held-out v3 is on questions that describe a company without naming it, where GRACE resolves the company from stored attributes before searching. The graph categories (board comparisons, changes over time) show no gain. On held-out v1 the earlier system had scored 1.00 against 0.38 and 1.00 against 0.67 on these two categories, and that advantage did not carry over to new questions. On the two development sets the final system scores 0.89 (50 questions) and 0.92 (25 questions) against 0.78 and 0.68 in the baseline's last runs, one run each. We do not offer these as evidence.

### 5.2 Ablations

*Table 9: ablations, one run each with seed 42, next to the baseline and GRACE runs with the same seed.*

| Set | Mode | Correctness | Key-term recall | Tool-selection accuracy | Weak first tools | Recovered | Fallbacks | Seconds per question |
|---|---|---|---|---|---|---|---|---|
| v3 | A Baseline | 0.52 | 0.52 | — | — | — | — | 5.0 |
| v3 | B No escalation | 0.61 | 0.53 | 0.67 | 29 | 0 | 12 | 23.2 |
| v3 | C No chart reading | 0.62 | 0.55 | 0.67 | 29 | 4 | 9 | 24.8 |
| v3 | **D GRACE** | **0.62** | 0.55 | 0.67 | 29 | 6 | 9 | 22.8 |
| v3 | E Timeless graph | 0.60 | 0.57 | 0.68 | 31 | 5 | 10 | 25.9 |
| v3 | F No schema guidance | 0.62 | 0.52 | 0.66 | 32 | 6 | 10 | 26.1 |
| v4 | A Baseline | 0.52 | 0.51 | — | — | — | — | 5.2 |
| v4 | B No escalation | 0.70 | 0.70 | 0.80 | 9 | 0 | 6 | 21.6 |
| v4 | C No chart reading | 0.73 | 0.73 | 0.80 | 9 | 2 | 5 | 22.8 |
| v4 | **D GRACE** | **0.78** | 0.70 | 0.82 | 8 | 2 | 5 | 20.6 |
| v4 | E Timeless graph | 0.78 | 0.74 | 0.78 | 8 | 2 | 4 | 21.7 |
| v4 | F No schema guidance | 0.73 | 0.66 | 0.25 | 19 | 11 | 4 | 30.5 |

Weak first tools: sub-questions whose first tool was rated below 0.70. Recovered: those whose final rating reached 0.70. Fallbacks: answers with no verified claim, written from the baseline's passages.

**Held-out v3.** These runs were repeatable. With the same seed, the system without chart reading gave the same 50 answers as GRACE word for word, and the system without escalation gave the same answer on 45 questions. The comparison is therefore exact for this run. Chart reading was never chosen as a first tool and changed no answer. Escalation changed the verdict on one question, a board question answered from text after the graph lookup was rated weak, which is worth 0.01 overall. Hiding validity dates and removing schema guidance changed more answers (28 and 35 of the 50), but verdicts moved in both directions and the totals stayed within 0.02 of GRACE. No mechanism shows a measurable contribution to correctness on this set.

**Held-out v4.** These runs were not repeatable in the same way, and that sets the yardstick for reading them. Held-out v4 has no chart question, so the system without chart reading should behave exactly as GRACE. It gave the same answer on 3 of 30 questions and the same verdict on 23, and scored 0.73 against 0.78. We take that 0.05 as the variation of a single run on this set; it is as large as GRACE's range over its three seeds (0.78 to 0.82). The model runtime had updated itself between the two evaluations (Section 4.2), and we did not trace the loss of repeatability further. Against that yardstick:

- **Timeless graph, 0.78.** As expected: no question on this set concerns leadership.
- **No escalation, 0.70.** GRACE escalated on four questions in its run with this seed. The system without escalation lost 1.0 point on those four and 1.5 points on the other 26, where escalation played no part. The part attributable to escalation is about 0.03, inside the variation.
- **No schema guidance, 0.73.** The score is inside the variation too, but the behaviour is not (Section 5.3). On the 11 questions that ask for figures this system scored 0.64 against GRACE's 0.91, in one run.

On neither set does removing one mechanism change correctness by more than a single run varies. What the ablations do show is how the mechanisms depend on each other, which the next two sections take up.

### 5.3 Tool selection

GRACE's first tool for a sub-question matched the tools the question's author had marked as ideal with accuracy 0.66 on held-out v3 and 0.80 on held-out v4 (three runs each).

On held-out v3 no ablation moved this figure (0.66 to 0.68). With only leadership relationships in the graph, the planner's own choice and the schema-checked choice mostly coincided.

On held-out v4 removing schema guidance dropped it from 0.82 to 0.25. Left to itself, the planner sent 39 of 41 sub-questions to text search, although the graph held the figure or relationship asked for in most cases. Nineteen first tools were then rated weak, against 8 for GRACE, and escalation took 13 of them to the graph, 11 with success. The answers arrived by a longer route: 30.5 seconds per question against 20.6, and 5.8 model calls against 4.7.

The planner does not find the facts from the schema summary in its prompt either. In GRACE's three runs on held-out v4, where the planner saw the schema, the routing check still moved 30 sub-questions from text search to the graph and 4 the other way, and for 12 of the 30 questions in each run it replaced the planner's sub-questions with a single fact lookup. A query written by the model was used once per run. The check in code, not the model's reading of the schema, is what connects questions to the facts.

### 5.4 Escalation

*Table 10: escalations in GRACE's three runs per set, by route.*

| Route | Held-out v3: escalations | reached 0.70 | mean rating before → after | Held-out v4: escalations | reached 0.70 | mean rating before → after |
|---|---|---|---|---|---|---|
| graph → text | 42 | 10 | 0.23 → 0.47 | 5 | 1 | 0.27 → 0.55 |
| text → graph | 10 | 0 | 0.38 → 0.10 | 12 | 9 | 0.54 → 0.71 |
| text → chart | 7 | 4 | 0.45 → 0.56 | 0 | — | — |
| graph → chart | 6 | 1 | 0.10 → 0.39 | 0 | — | — |
| **All** | **65** | **15** | | **17** | **10** | |

On held-out v3, 96 of GRACE's 193 sub-questions had a first tool rated below 0.70, and escalation brought 15 of them to 0.70: an escalation-catch rate of 0.16. On held-out v4, 27 of 108 were weak and 10 were recovered, a rate of 0.37.

Two things limit the rate. First, a weak sub-question often has no second tool that can answer it. Only 59 of the 96 weak sub-questions on held-out v3 and 17 of the 27 on held-out v4 were escalated at all; the others were text questions for which the graph held nothing relevant and no chart applied. Counting only those that were escalated, the rate is 15 of 59 and 10 of 17.

Second, the route decides the outcome (Table 10). Escalating from text to the graph recovered nothing on held-out v3, when the graph held only leadership facts, and 9 of 12 on held-out v4, when it held the figures and relationships the questions asked about. Escalating from the graph to text reached the threshold about one time in four or five on both sets. Escalation helps when the second tool holds the answer, so the catch rate measures the coverage of the tools as much as the escalation rule.

### 5.5 The evidence rating as a signal

*Table 11: GRACE's answers by what happened to their evidence (three runs per set).*

| Answers whose … | Held-out v3: answers | mean correctness | Held-out v4: answers | mean correctness |
|---|---|---|---|---|
| first tools were all rated sufficient | 73 | 0.79 | 62 | 0.91 |
| weak first tool was recovered by escalation | 11 | 0.86 | 7 | 0.71 |
| weak first tool stayed weak | 36 | 0.53 | 10 | 0.70 |
| claims were all unverified (baseline fallback) | 30 | 0.18 | 11 | 0.27 |

The rating and the validator together sort answers into groups with very different accuracy. Answers whose evidence was rated sufficient at the first attempt scored 0.79 on one set and 0.91 on the other. Answers for which no claim could be verified scored 0.18 and 0.27. Since the interface shows the rating and the fallback, a reader can tell which kind of answer they are looking at. This is the use of the rating that our data supports. The groups are small on held-out v4 and the split was examined after the runs, so it should be confirmed on new questions.

### 5.6 RAGAS metrics

*Table 12: RAGAS metrics (reimplemented, local judge), computed from the saved answers and contexts.*

| Set | System | Runs | Answers | Faithfulness | Answer relevancy | Context precision |
|---|---|---|---|---|---|---|
| Held-out v3 | Baseline | 1 | 50 | 0.76 | 0.76 | 0.56 |
| Held-out v3 | GRACE | 1 | 50 | 0.72 | 0.74 | 0.58 |
| Held-out v4 | Baseline | 3 | 90 | 0.79 (0.78–0.80) | 0.85 (0.85–0.86) | 0.50 (0.50–0.50) |
| Held-out v4 | GRACE | 3 | 90 | 0.83 (0.82–0.83) | 0.83 (0.81–0.84) | 0.73 (0.71–0.76) |

Held-out v3 is the run with seed 42; where a system has three runs, a cell is the mean over runs with the lowest and highest run. Every answer was scored, except that two GRACE answers on held-out v3 are clarification requests with no evidence and so have no faithfulness or context precision.

**Held-out v4.** The two systems differ on one of the three metrics.

- **Faithfulness is about the same**, 0.79 and 0.83. The baseline's answers follow its passages about as closely as GRACE's follow its evidence. The baseline's lower correctness is therefore not mainly invention.
- **Answer relevancy is the same**, 0.85 and 0.83. Both systems answer the question that was asked.
- **Context precision differs**, 0.50 against 0.73. By the judge's reading, GRACE's evidence is useful for the reference answer much more often than the baseline's passages are. The difference comes from the graph: context precision is 0.80 for answers written from figure rows and 0.81 for those written from relationship rows, and 0.53 for GRACE's answers written from text alone, which is the baseline's level.

Read together with Table 7, the three metrics locate the baseline's errors in retrieval and not in generation: it reports its passages fairly, and the passages often do not hold the answer.

Faithfulness says little about correctness here. The baseline's 40 answers with faithfulness 1.00 scored 0.60 on correctness, since an answer can be fully supported by its passages and still miss what the reference asks for. GRACE's answers written from figure rows were all graded correct and have faithfulness 0.87, so the judge marks some of their statements unsupported although the rows hold them. We did not audit individual RAGAS verdicts.

**Held-out v3.** On the first-stage system the two do not differ on any of the three metrics: faithfulness 0.76 and 0.72, answer relevancy 0.76 and 0.74, context precision 0.56 and 0.58, in one run each. This agrees with the correctness result on that set, where no reliable difference was found. Faithfulness follows correctness more closely here than on held-out v4: answers with faithfulness 1.00 scored 0.77 (baseline) and 0.81 (GRACE) on correctness, and the others 0.32 and 0.56.

**Limits of these numbers.** The judge saw at most eight contexts per answer, each cut at 1,500 characters, which is how they were saved. For 16 of GRACE's 90 answers on held-out v4 the evidence had more than eight items; their faithfulness (0.89) is not lower than the rest (0.81), so the cut does not appear to have cost GRACE support there. On held-out v3 it may have: the 9 answers with more than eight items have faithfulness 0.58 against 0.76 for the rest. Both systems wrote their answers from shorter views of text passages (700 and 900 characters) than the judge saw, which can only raise faithfulness. RAGAS metrics were not computed for the ablation runs.

### 5.7 Quality of the graph facts

A graph that answers questions directly has to be right. Each kind of fact was checked separately (Table 13). The hand-checks were made by the AI assistant against the filings and should be repeated by a human reader.

*Table 13: checks on the graph facts.*

| Fact | Check | Result |
|---|---|---|
| Financial figures | every value whose 10-K is in the corpus searched for in that filing's text | 217 of 217 found |
| Boards | directors extracted from each proxy compared with the count the proxy states | 42 of 46 proxies match; 3 of the other 4 state no count |
| Board corrections | effect of the completeness rule on the graph | 5 wrongly ended tenures restored, 12 departures recorded, current directors 210 → 201 |
| Same name at two companies | 15 pairs read against the filings | 15 decisions right: 14 one person, 1 two people |
| Business relationships | 20 records drawn at random, read against the filings | 19 right; the error was a correct figure under a generic label, since fixed |
| Section labels | 40 passages drawn at random | 10-K: 19 of 20 exact; proxies: 13 of 20 exact, 18 of 20 in the right group |

Coverage is limited by what filings disclose. All 22 companies have the seven financial figures for every year kept, except that one company tags no gross profit and one no operating income. Twenty companies tag segments. Customers are mostly unnamed in filings ("Customer A, 19%"): 42 were found for the latest year, 12 of them named. Suppliers are named by 7 companies and competitors by 16.

### 5.8 Cost

GRACE takes 24 to 27 seconds per question against about 6 for the baseline, and makes about five model calls per question against one. Planning, one rating per tool call and one synthesis per sub-question account for the difference. Graph lookups themselves take well under a second.

### 5.9 Errors and judge reliability

**Held-out v4.** Three failures were traced after the runs, and nothing was changed.

- A question on Teradyne's competitors in one business was wrong in all three runs. The graph holds the company's 25 named competitors, but the rows do not say which business each competes in, no claim was verified, and the fallback found no names.
- NVIDIA's two largest direct customers are tagged in the filing together with a segment, a combination the tag reader skips, so the lookup returned receivables shares.
- "How dependent is Skyworks on Apple?" was read as a request for description, went to text search and was answered about foundries. The graph holds the figure asked for (67% of revenue).

The baseline was better than GRACE on three questions: the Skyworks question above, one on segment revenue and one on strategy.

**Answers from figure rows in the ablation runs.** All 27 such answers in GRACE's three runs were graded correct. The three ablation runs that keep the same lookup (no escalation, no chart reading, timeless graph) produced 29 more, and 8 of them were marked partial. On reading them, every figure quoted is the filing's. In four the answer itself falls short: two summary sentences present the year-over-year change as the prior year's income and carry an unfilled template placeholder, above a correct claim, and two give a segment's revenue but say its drivers were not found. In the other four the judge marked down an answer that states the same figures and comparison it had accepted from GRACE. Reading numbers by code removes wrong figures; it does not make the sentence around them, or the judge, reliable.

**Held-out v3.** GRACE's main failures were graph lookups that found nothing (30 of 150 answers fell back to the baseline and scored 0.18), one wrong name from an extraction error in the graph, company identification on four questions, and dense pay-versus-performance charts. The second stage addressed the graph's coverage and correctness; chart reading was not improved.

**Judge.** Of 20 sampled verdicts per set, 5 were judged wrong on re-reading in each (25%), all by one step (partial against correct or incorrect). On held-out v4, two verdicts were too kind to GRACE, two too harsh on the baseline and one too kind to the baseline. Corrected, the nine sampled GRACE answers lose 1.0 point in total and the eleven baseline answers gain 0.5. The judge's errors therefore favour GRACE on balance in this sample, and the true difference is probably somewhat smaller than +0.27. The sample is too small to say by how much. The direction is not in doubt: GRACE was better on 20 of the 30 questions and the baseline on 3, and key-term recall agrees.

---

## 6 Discussion

**What produced the gain.** The agent loop was the same on both held-out sets: planning, rating, escalation and validation worked as before, with routing rules and fixed queries added for the new kinds of fact. What changed was the graph. With only leadership facts, extracted by the model and partly wrong, GRACE was not distinguishable from the baseline. With figures read from tags and relationships tied to sentences, it was 0.27 better, and the answers resting on tag-read figures were all graded correct. For a small model, the dependable way to answer a question about a number is to keep the model from reading or computing the number. The model's job shrinks to recognising what is asked and wording rows that code produced.

**What the agent machinery is for.** Three findings, in decreasing order of support.

- **The routing check is the link between a small planner and the graph.** Without it the planner ignored the graph almost entirely on held-out v4. Showing the model the schema was not enough; code had to compare each sub-question with what the graph holds.
- **Escalation is a second attempt at routing.** When the first tool is right, as it mostly is with the routing check, escalation has little to do, and its effect on correctness is within noise on both sets. When routing is wrong, it recovers much of the loss (11 of 19 weak sub-questions without schema guidance) at a cost in time. We did not run the system with both removed, which is the run that would show what the pair contributes together.
- **The rating is worth having where escalation is not.** It marks which answers to trust (Table 11), and it costs one short model call per tool call.

**Held-out sets written before the feature.** On the earlier question sets GRACE's graph categories scored 1.00 and the system looked finished. The first frozen set showed +0.06 overall and no gain in those categories. Had we reported development numbers, the paper would have claimed a result that did not exist. Freezing a set before building what it tests costs little, and it is the only reason the second result can be believed.

**The comparison is not symmetric.** Held-out v4 asks for the facts the second stage set out to add, so it favours structured facts by design. It shows that the facts, once added, are found and used correctly on questions written before they existed. It does not show that GRACE is 0.27 better than vector search on filings questions in general; held-out v3, which was not built around structured facts, suggests the general gain is small.

---

## 7 Limitations

- **Benchmark size and authorship.** The frozen sets have 50 and 30 questions, written with the same AI assistant that helped build the system, and no independent annotator wrote or reviewed them. Categories have 3 to 12 questions.
- **One judge model, 25% disagreement.** Correctness and the RAGAS metrics are graded by one 7-billion-parameter local model. The hand-checks of the judge and of the graph facts were made by an AI assistant, not by human annotators.
- **Two system states.** The two held-out results come from different states of the system and different corpus sizes, so they cannot be subtracted to give the effect of the second stage. Held-out v3 was not re-run on the final system.
- **Ablations run once, and not repeatable on the second set.** Each ablation is a single run. On held-out v4 a run with the same seed did not reproduce the same answers, and a change that cannot matter on that set moved the score by 0.05. The system with both the routing check and escalation removed was not run.
- **One model, one domain.** All results are for one 4.7-billion-parameter model and semiconductor-industry filings. A stronger model may read figures from text reliably and narrow the gap; we did not test one.
- **A simple baseline.** The baseline is single-shot retrieval with a reranker and reads the first 700 characters of each passage. It has no query rewriting and no table-aware retrieval.
- **Graph scope.** Financial figures are annual and consolidated. Breakdowns and relationship names come from each company's latest annual report only. Customers and suppliers are recorded only as far as filings name them. About 140 edges of an early unsourced extraction (risks, partnerships, acquisitions, from three filings) remain in the graph and are not used by the fixed lookups.
- **Dates are filing dates.** A leadership fact is bounded by the filings that reported it, not by the actual dates of appointment and departure.
- **Charts.** Chart reading was not improved after the first stage and remains approximate, especially on dense charts with overlapping lines.
- **Cost.** GRACE is four to five times slower than the baseline.

---

## 8 Conclusion

GRACE answers questions about SEC filings on a laptop GPU, and on questions about figures and business relationships it is clearly more accurate than vector search with the same models: 0.79 against 0.52. The gain came from giving the agent facts that code had read from tags and checked against the filings, together with a routing check that sends a question to those facts. The loop of rating and escalating that the project began with showed no reliable effect on correctness by itself, although the rating tells a reader which answers to trust.

Two practices made these conclusions possible: freezing each question set before building what it tests, and reporting each mechanism's ablation as measured. The work that remains is a larger question set written by independent annotators, a run with both routing aids removed, a stronger model as a second point of comparison, and figures below the annual, consolidated level.

---

## References

- Asai, A., Wu, Z., Wang, Y., Sil, A., Hajishirzi, H. (2023). Self-RAG: Learning to Retrieve, Generate, and Critique through Self-Reflection. arXiv:2310.11511. (Venue to confirm: ICLR 2024.)
- Edge, D., Trinh, H., Cheng, N., Bradley, J., Chao, A., Mody, A., Truitt, S., Metropolitansky, D., Ness, R. O., Larson, J. (2024). From Local to Global: A Graph RAG Approach to Query-Focused Summarization. arXiv:2404.16130.
- Es, S., James, J., Espinosa-Anke, L., Schockaert, S. (2023). Ragas: Automated Evaluation of Retrieval Augmented Generation. arXiv:2309.15217. (Venue to confirm: EACL 2024, system demonstrations.)
- Gutiérrez, B. J., Shu, Y., Gu, Y., Yasunaga, M., Su, Y. (2024). HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models. NeurIPS 2024. arXiv:2405.14831.
- Islam, P., Kannappan, A., Kiela, D., Qian, R., Scherrer, N., Vidgen, B. (2023). FinanceBench: A New Benchmark for Financial Question Answering. arXiv:2311.11944.
- Jeong, S., Baek, J., Cho, S., Hwang, S. J., Park, J. C. (2024). Adaptive-RAG: Learning to Adapt Retrieval-Augmented Large Language Models through Question Complexity. NAACL 2024. arXiv:2403.14403.
- Press, O., Zhang, M., Min, S., Schmidt, L., Smith, N. A., Lewis, M. (2023). Measuring and Narrowing the Compositionality Gap in Language Models. Findings of EMNLP 2023. arXiv:2210.03350.
- Rasmussen, P., Paliychuk, P., Beauvais, T., Ryan, J., Chalef, D. (2025). Zep: A Temporal Knowledge Graph Architecture for Agent Memory. arXiv:2501.13956.
- Trivedi, H., Balasubramanian, N., Khot, T., Sabharwal, A. (2023). Interleaving Retrieval with Chain-of-Thought Reasoning for Knowledge-Intensive Multi-Step Questions. ACL 2023. arXiv:2212.10509.
- Yan, S.-Q., Gu, J.-C., Zhu, Y., Ling, Z.-H. (2024). Corrective Retrieval Augmented Generation. arXiv:2401.15884.
- To add from their own pages: the model cards of Qwen3.5 (answer model), Qwen2.5 (judge), EmbeddingGemma and BGE reranker v2-m3, and the SEC's documentation of the EDGAR Company Facts API and inline XBRL.

## Reproducing the numbers

| Result | Where |
|---|---|
| Held-out v3 runs | `backend/eval/results/*_heldout_v3_phase4-seed42`, `-seed43`, `-seed44`, `-ablations`; report `backend/eval/PHASE4_REPORT.md` |
| Held-out v4 runs | `backend/eval/results/*_heldout_v4_step5-seed42`, `-seed43`, `-seed44`, `-ablations`; tables `phase6_step5_heldout_v4.md` |
| Tool selection, escalation, cost | `scripts/custom_metrics.py` → `backend/eval/results/custom_metrics_heldout_v3.md`, `custom_metrics_heldout_v4.md` |
| RAGAS metrics | `scripts/compute_ragas.py` → `backend/eval/results/ragas_heldout_v3.md`, `ragas_heldout_v4.md` |
| Judge hand-checks | `backend/eval/results/phase4_handcheck_sample.md`, `phase6_step5_judge_sample.md` |
| Fact checks | `backend/eval/results/phase6_board_validation.md`, `phase6_relationships_coverage.md`, `phase6_financial_coverage.md`, `phase6_section_labels.md` |
| Full record of every phase | `backend/eval/ANALYSIS.md` |
