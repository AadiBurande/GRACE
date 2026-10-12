# Patent Claim Outline — GRACE

*Working outline for discussion with a registered patent agent. Not legal advice, and not a filing-ready claim set. Revised 2026-10-12 with the measured results; first draft 2026-09-30.*

## Before anything is published

- **File first, publish second.** A paper, a public GitHub repository, a public demo or a thesis deposited in a library can count as prior disclosure of the invention. Grace periods for one's own disclosures are narrow and differ by country (India's Patents Act allows only limited exceptions). File the **provisional application** before the paper is submitted, the repository is made public, or the viva is held in public.
- **Disclosure so far.** The repository has been private since it was created. The project was demonstrated to the project guide in October 2026. Tell the agent about that demonstration and about any report or slides already handed in, so the agent can judge whether anything counts as disclosure.
- **Software subject matter.** India's Patents Act s. 3(k) excludes "computer programme per se"; the EPO and the USPTO apply comparable tests. The claims below are framed around technical effects: integrity of versioned records built from incomplete extractions, exclusion of model-generated numerals from answers, and fewer unsupported statements reaching the user. The agent should shape the final wording.
- **Inventorship.** Record who conceived each claimed element (student, guide), with dated evidence: this repository's history and `backend/eval/ANALYSIS.md`. An AI coding assistant was used throughout the implementation, including in working out several of the rules below. Tell the agent. Inventorship has to rest on what the human inventors conceived, and the agent should advise how to document that.

---

## Title (working)

System and method for answering questions over dated regulatory filings using a source-attributed, validity-versioned knowledge graph with completeness-gated closure, schema-coverage routing and evidence-rated tool escalation.

## Field

Information retrieval and question answering over document collections using language models. Specifically: knowledge graphs whose facts carry validity intervals and source attributions derived from dated documents, and routing of parts of a question among heterogeneous retrieval tools.

## Problem addressed

1. **A missing name is ambiguous.** A graph built from periodic filings must decide whether a person absent from the latest extraction has left or was simply missed by the extraction. Closing the record on absence alone corrupts the history: in this project's first graph, five sitting directors were recorded as departed.
2. **Language models misread and miscompute figures.** A system that lets the model read a number from retrieved text, or compute a ratio, returns wrong figures at a rate that small models make unacceptable. In our tests a retrieval baseline scored 0.00 on questions asking for an R&D figure and its share of revenue.
3. **A system commits to one retriever before seeing any evidence**, and passes weak evidence to the generator unexamined.
4. **Small locally hosted models copy entities from their prompt examples**, so a plan can target a different company from the one asked about.

---

## Which claims the measurements support

The agent should know this before choosing the lead claim. Full figures are under "Evidence of effect" below.

| Mechanism | Measured support |
|---|---|
| Completeness-gated closure of versioned edges (claim A) | **Direct.** It corrected 5 wrongly ended tenures and recorded 12 real departures; a weaker rule passed two boards with a wrong member. |
| Source-attributed structured facts with schema-coverage routing (claim B) | **Direct.** 0.79 against 0.52 on a frozen question set written before the mechanism existed; all 27 answers written from tag-read figures in the three main runs graded correct. |
| Evidence rating as a reliability indicator (claim C, dependent C6) | **Direct.** Answers rated sufficient at the first attempt scored 0.79 to 0.91; answers with no verified claim scored 0.18 to 0.27. |
| Escalation to another tool on a low rating (claim C) | **Weak.** It recovered 16% and 37% of weakly rated sub-questions on the two sets. Removing it changed one verdict in 50 on the first set (an exact comparison) and the score by 0.08 on the second, where a change that cannot matter moved the score by 0.05. Its value showed when routing was wrong: without schema guidance it recovered 11 of 19 weak sub-questions. |
| Validity versioning as such, apart from the closure rule | **Not shown.** Hiding validity dates changed nothing measurable on the one set with leadership questions (0.60 against 0.62, one run). |

**Recommendation for the agent's consideration:** lead with claims A and B, and keep C as a further independent claim or as dependent claims of B. The earlier draft led with the escalation cascade; the measurements do not make that the strongest ground.

---

## Independent claim A: validity-versioned graph with completeness-gated closure

A computer-implemented method comprising:

1. for each document in a collection of dated regulatory filings about one or more organisations, extracting with a language model a **snapshot** of role relationships (chief executive, executive officers, directors) at the filing date;
2. **grounding** each extracted relationship against the document text by rule: discarding a person whose name does not occur as whole words in the text, discarding signatory mentions and exhibit-index mentions, discarding a chief-executive title that names a different organisation, and accepting interim or joint holders only when the text states it;
3. **reading from the document itself a stated count** of the members of a body (for example the number of director nominees a proxy statement says it has);
4. **identifying members the document states are leaving** (for example "will not stand for re-election", "is retiring from the Board") from sentences of the document, and setting them aside;
5. **determining that the snapshot of that body is complete** only when the number of persons named as members in at least a threshold number of separate passages of the document equals the stated count;
6. replaying the snapshots in filing-date order against a graph store:
   - opening an edge with a start date equal to the filing date for a relationship new in the snapshot;
   - marking an open edge as confirmed by the document when the snapshot repeats it;
   - **closing an open edge**, with an end date equal to the filing date, when the snapshot omits the relationship **only if the snapshot is complete**; an incomplete snapshot opens and confirms edges and closes none;
   - never deleting an edge;
7. answering "current" queries from edges without an end date and historical queries from edges ordered by start date, each answer citing the documents that opened, confirmed or closed the edge and wording the dates as dates of the reporting filings.

**Dependent claims (A):**

- A2. A person named as a member in only one passage is submitted again to the language model together with further passages that name that person, before completeness is determined.
- A3. A statement in an earlier document that a member is leaving is carried forward to a later document that still names the person, and the person is set aside there only if the count then matches.
- A4. For a list of officers, the snapshot closes edges only when the list includes a designated anchor role (the principal financial officer).
- A5. Each edge stores the opening document, the confirming documents, the closing document, an interim flag and a title.
- A6. The replay is idempotent and can be re-run from cached extractions without invoking the language model.
- A7. **Identity across organisations.** Two persons with the same name at different organisations are represented by one node only when their middle initials do not conflict and a document of one organisation ties the person to the other (the other organisation is named in the person's own passage, or in a sentence about the person by honorific and surname); otherwise they are represented by separate nodes. Each decision is stored with the sentence it rests on.
- A8. Organisations are represented by one canonical node per identifier, and extracted organisation names, including short names a filing defines for itself, are resolved to it.
- A9. A sitting chief executive's board seat is not closed by a document that omits it.

## Independent claim B: source-attributed structured facts with schema-coverage routing

A computer-implemented method comprising:

1. building a graph of facts about organisations in which **each fact stores its source document, the document's accession identifier, a fiscal year and period, and either a structured-data tag or a section and quoted sentence**, by:
   - reading numeric facts from structured tags published with the filings (XBRL), selecting among alternative tags for one concept by rule, without a language model reading any numeral;
   - computing derived values (period-over-period change, margins, ratios) in program code and storing each with its formula and inputs;
   - reading dimensional breakdowns (revenue by segment, by product, share by customer) from tags embedded in the filing document itself;
   - extracting named counterparties (competitors, suppliers, customers) with a language model from selected passages, and **keeping an extracted name only when the passage contains that name in a sentence, or the sentence it follows on from, that expresses the relationship**, the sentence being stored as the fact's quotation;
2. receiving a natural-language question and obtaining, at query time, a schema of the graph that includes **which fact types exist for which organisations**;
3. decomposing the question with a language model into sub-questions, each assigned a retrieval tool;
4. **validating each assignment against the schema**: assigning a sub-question to a fixed, parameterised graph query when the schema holds the fact type it asks for about the organisation it names, and to text retrieval otherwise, including when the sub-question asks for an explanation and not a fact;
5. returning, for a graph sub-question, rows in which **every numeral is formatted by program code** from the stored facts, each row carrying its source;
6. generating an answer composed of claims, each linked to identifiers of the evidence items supporting it;
7. **validating each claim by rule against its linked evidence** (numerals in the claim must occur in the evidence, allowing for scale and rounding; runs of content words absent from the evidence mark the claim unverified);
8. when no claim is verified, answering by a single retrieval-and-generation pass and recording that path.

**Dependent claims (B):**

- B2. A sub-question is discarded before execution if it names an organisation not named in the question or contains an unfilled template placeholder; if none remains, the original question is used.
- B3. A graph query written by the language model is refused if it references an organisation not named in the question.
- B4. A question that describes an organisation without naming it is resolved before decomposition: the language model extracts only attributes stated in the question, program code matches them against attributes stored on organisation nodes with their sources, and zero or several matches produce a request for clarification that lists candidates only when a stated attribute narrowed them.
- B5. The fixed queries include: holders of a role now and earlier; persons common to two organisations; a figure and its change; a ranking of several organisations on a figure, computed in code; an organisation's segments, customers, suppliers or competitors; the organisations whose filings name a given counterparty; and the counterparties two organisations have in common, computed in code.
- B6. Text retrieval is restricted to documents of each named organisation and, by topic of the sub-question, widened with candidates from the matching sections of the filing before a reranking step, section labels being read from the filing's own headings.
- B7. A value restated in a later filing is stored beside the originally reported value, and growth is computed against the prior period as the same filing reports it.

## Independent claim C: evidence-rated escalation across heterogeneous tools

A computer-implemented method comprising steps 2 to 4 of claim B and, for each sub-question in dependency order:

1. executing the assigned tool (dense text retrieval, structured graph query, or image analysis of document figures);
2. obtaining from a language model a **categorical evidence-sufficiency rating** selected from an ordered set of bands, and mapping the band to a numeric score;
3. when the score is below a threshold and an escalation budget remains, selecting a different tool (the tool named by the rating step if not yet tried and able to answer, otherwise the next untried tool in a predetermined order, **skipping tools that the schema or the available figures show cannot answer the sub-question**), executing it and rating its evidence again;
4. retaining for each sub-question the highest-scoring evidence and merging non-empty evidence from all attempts;
5. recording, for each escalation, the sub-question, source tool, target tool, scores before and after, and the reason.

**Dependent claims (C):**

- C2. The ordered bands are {irrelevant, mentions topic, general, partial, substantial, complete}, and the rating step also returns whether required named entities are present and a list of missing facts.
- C3. The image tool selects a figure only from documents of the organisation named in the question, by figure type inferred from the question, caption overlap, a named year and document recency, and supplies the image with its source caption to a vision-language model.
- C4. The escalation order, threshold and budget are configuration parameters, and disabling individual steps yields a set of ablated systems for measurement.
- C5. The method of claim B steps 6 to 8 is applied to the evidence retained.
- C6. **Reliability indicator.** The rating of each sub-question's evidence, whether an escalation occurred, and whether the answer came from verified claims or from the single-pass fallback are presented with the answer as an indication of its reliability.

## Independent claim D: system

A system comprising one or more processors and memory storing instructions that perform the method of claim B using the graph of claim A, with the escalation of claim C. It also comprises an interface that streams, per sub-question, the assigned tool, the rating, each escalation, and the claims with their evidence and verification status.

## Independent claim E: medium

A non-transitory computer-readable medium storing instructions that cause a processor to perform the method of claim A, B or C.

---

## Figures to prepare

1. System architecture: building the indexes and answering a question (the diagram in `README.md` and `docs/paper_draft.md`).
2. Flowchart of claim A: snapshot extraction → grounding → stated count and leavers → completeness test → date-ordered replay (open, confirm, close only if complete).
3. Worked example of the completeness test: Intel's 2025 proxy states 11 nominees and names 14 directors, three of them retiring.
4. Worked example of versioned edges: Intel's chief executive over three filings (Gelsinger → interim co-CEOs → Tan) with the filing-date intervals.
5. Flowchart of claim B: fact building (tags, inline tags, sentence-grounded names) → schema with coverage → routing check → fixed query → code-formatted rows → claims → validation → fallback.
6. Flowchart of claim C: tool → rating → escalate or accept, with the band-to-score table.
7. Example interface trace showing a rating, an escalation and cited claims.

## Distinctions from prior art to discuss with the agent

A formal search has not been done. These are the distinctions we would expect to argue.

| Prior art (to be searched formally) | What it does | Difference claimed |
|---|---|---|
| Zep / Graphiti (Rasmussen et al. 2025) | Bi-temporal edges for conversational agent memory | Validity from dated regulatory snapshots; an edge is closed on absence only when the snapshot is shown complete against a count the document states; cross-organisation identity needs corroborating text |
| Temporal knowledge-graph construction from text generally | Extracts dated facts; resolves conflicts by recency or confidence | The completeness test uses a self-reported count in the source document, not model confidence |
| XBRL financial-data tools and text-to-SQL / text-to-Cypher systems | Query structured filings data; generate queries from a schema | **Reading XBRL is known and is not claimed by itself.** Claimed: per-organisation schema coverage deciding between a fixed query and text retrieval for each sub-question, code-formatted evidence rows, rule validation of each generated claim against them, and fallback when none verifies |
| GraphRAG (Edge et al. 2024) and similar | Graph from model extraction over text; community summaries | Facts carry tag or sentence provenance; names are kept only with a supporting sentence in a relationship context |
| Self-RAG (Asai et al. 2023) | Fine-tuned reflection tokens decide retrieval and relevance | No fine-tuning; categorical rating per sub-question; escalation to structurally different tools gated by what each tool can answer |
| CRAG (Yan et al. 2024) | Grades documents; falls back to web search | Fallback among local heterogeneous tools; rating shown to the user as a reliability indicator |
| Adaptive-RAG (Jeong et al. 2024) | Classifies query complexity up front | The decision is made after seeing evidence, per sub-question |

**Risk the agent should weigh.** The parts of claim B that rest on XBRL may be judged obvious in view of existing financial-data products. Claim A's completeness test and claim A7's identity rule are the most specific mechanisms and have the clearest before-and-after evidence.

---

## Evidence of effect

All figures are from logged runs; the full record is `backend/eval/ANALYSIS.md` and the paper draft. Everything ran on local models (answer model `qwen3.5:4b`, judge `qwen2.5:7b`) on a 6 GB laptop GPU. Corpus: 78 filings from 22 companies.

**Claim A: completeness-gated closure.**

- 42 of 46 proxy statements match the director count they state. Of the other four, three state no count and one names nine directors where it states eight.
- Applying the rule changed the graph: 5 tenures that had been ended wrongly were restored, 12 real departures were recorded, and 3 people named by a proxy but said to be leaving were given no seat. Current directors across the 22 companies went from 210 to 201.
- A weaker test ("the N most-named people") passed two proxies with a wrong member (Qualcomm 2025 and KLA 2026), which the exact-count test rejects.
- Identity rule (A7): 15 same-name pairs across companies; 14 judged one person, each with a quoted sentence, and 1 judged two people (different middle initials and different careers). All 15 decisions were right when read against the filings.

**Claim B: sourced structured facts and schema-coverage routing.**

- On 30 frozen questions about figures and business relationships, written before the mechanism was built: the full system scored **0.79** (0.78–0.82 over three runs) against **0.52** (0.50–0.55) for retrieve-rerank-answer with the same models. Difference +0.27, 95% bootstrap interval +0.17 to +0.38. The system was better on 20 questions, the baseline on 3.
- All 27 answers written from tag-read figures in the full system's three runs were graded correct (the baseline scored 0.54 on the same questions). The 35 answers written from relationship rows scored 0.80 (baseline 0.56), and the 17 written from text alone 0.79 (baseline 0.59).
- In three ablation runs that keep the same lookup, 29 further answers written from figures scored 0.86: 8 were marked partial, none for a wrong figure (four for the wording or completeness of the answer, four by the judge on answers it had accepted elsewhere).
- The baseline scored 0.00 in every run on questions asking for R&D spending with a ratio or change.
- RAGAS metrics computed afterwards with the same judge (reimplemented from the published definitions): faithfulness 0.83 against the baseline's 0.79 and answer relevancy 0.83 against 0.85, so about equal; context precision 0.73 against 0.50, and 0.80 where the answer was written from figure or relationship rows. The system's evidence holds the answer more often; it does not make the model more faithful to what it reads.
- All 217 tag-read values whose annual report is in the corpus also appear in that report's text. Of 20 relationship records drawn at random, 19 were right.
- In the full system's 90 answers on that set the routing check overrode the planner often: 36 questions that asked only for figures were sent whole to a fixed lookup in place of the planner's sub-questions, 30 further sub-questions were moved from text search to the graph, and 4 were moved from the graph to text. A query written by the model was used 3 times; fixed queries answered the rest of the graph sub-questions.
- With the schema and the routing check removed (one run, same seed), the planner sent 39 of 41 sub-questions to text search. Tool-selection accuracy fell from 0.82 to 0.25, the score on the 11 figure questions from 0.91 to 0.64, and time per question rose from 20.6 to 30.5 seconds because escalation had to find the graph. The overall score fell from 0.78 to 0.73, which is within the variation of a single run (about 0.05).
- Guards (B2, B3): in the same 90 answers 4 planned sub-questions were dropped by the guard (a company not asked about, an unfilled placeholder, or a topic absent from the question); no model-written graph query had to be refused.

**Claim C: rating and escalation.**

- Escalation-catch rate: 15 of 96 weakly rated sub-questions recovered on the first frozen set (0.16) and 10 of 27 on the second (0.37). By route on the second set, text → graph reached the threshold in 9 of 12 escalations and graph → text in 1 of 5.
- Effect on correctness: on the first set, where runs were repeatable, removing escalation changed one verdict in 50 (0.61 against 0.62). On the second it scored 0.70 against 0.78 in single runs, of which about 0.03 falls on the questions where escalation had acted; a change that cannot matter on that set (removing chart reading) moved the score by 0.05.
- With schema guidance removed, escalation recovered 11 of 19 weak sub-questions (13 escalations from text to the graph, 11 reaching the threshold).
- The rating as an indicator (C6): answers whose first tools were all rated sufficient scored 0.79 and 0.91 on the two frozen sets; answers where a weak first tool stayed weak scored 0.53 and 0.70; answers with no verified claim, which fell back to the single pass, scored 0.18 and 0.27.

**What the measurements do not support.**

- On the first frozen set (50 questions on leadership, role wording, strategy text and charts, run before claim B's facts existed) the full system scored 0.61 against 0.56, a difference of +0.06 with an interval of −0.03 to +0.14. That is not distinguishable from zero.
- On that set no single mechanism's removal changed the score measurably: without escalation 0.61, without chart reading 0.62, with validity dates hidden 0.60, without schema guidance 0.62, against 0.62 for the full system with the same seed.
- On the second frozen set the same four removals scored 0.70, 0.73, 0.78 and 0.73 against 0.78, each in a single run. A single run varies by about 0.05 on that set, so none of these is a reliable difference in correctness either. The system with both the routing check and escalation removed was not run.
- The question sets are small (50 and 30), were written with the same AI assistant that helped build the system, and were graded by one local judge model whose verdicts a hand-check disagreed with in 5 of 20 cases on each set.
- The full system takes 24 to 27 seconds per question against about 6 for the baseline.
