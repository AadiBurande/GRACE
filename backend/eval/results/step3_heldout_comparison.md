## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| step2 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| step3 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | step2 A | step2 D | step3 A | step3 D |
|---|---|---|---|---|---|
| chart_interpretation | 2 | 1 · terms 1 | 1 · terms 1 | — | 1 · terms 1 |
| cross_company | 4 | 0.25 · terms 0.75 | 1 · terms 0.75 | — | 1 · terms 0.75 |
| direct_factual | 4 | 0.75 · terms 0.75 | 1 · terms 1 | — | 1 · terms 1 |
| implicit_company | 6 | 0.58 · terms 0.75 | 0.83 · terms 0.83 | — | 0.75 · terms 0.75 |
| strategy_narrative | 6 | 0.92 · terms 1 | 1 · terms 1 | — | 1 · terms 1 |
| temporal | 3 | 0.67 · terms 1 | 1 · terms 0.83 | — | 1 · terms 1 |
| all | 25 | 0.68 · terms 0.86 | 0.96 · terms 0.9 | — · terms — | 0.94 · terms 0.9 |

## Efficiency

| Metric | step2 | step3 |
|---|---|---|
| valid JSON, first try (D) | 100% | 100% |
| valid JSON, after repair/retry (D) | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 106 | 0 / 0 / 0 of 105 |
| output tokens/sec (all modes) | 53.7 | 51.4 |
| prompt tokens/sec (all modes) | 2203.2 | 2049 |
| seconds/question A (mean · median) | 5.4 · 4.4 | — · — |
| seconds/question D (mean · median) | 16.7 · 18.4 | 19.6 · 20.1 |
| LLM calls/question (D) | 4.4 | 4.5 |
| errors | 0 | 0 |
| clarification requests (A · D) | 0 · 2 | 0 · 2 |
| generations cut at the token limit (all modes) | 1 | 1 |
| answers with looping text (A · D) | 0 · 0 | 0 · 0 |
| GPU memory before run (MB) | 5014 | 5296 |
| peak GPU memory (MB, whole GPU) | 5755 | 5662 |
| peak GPU memory above baseline (MB) | 741 | 366 |
| peak system RAM in use (GB) | 16.08 | 16.23 |
| lowest free RAM (GB) | 0.34 | 0.19 |
| peak Ollama RSS (GB) | 7.03 | 6.53 |
| models loaded: size GB, share on GPU | qwen2.5:7b 5.38 GB, 76% GPU<br>qwen3.5:4b 3.34 GB, 100% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.34 GB, 100% GPU |

## Verdict changes in mode D: step2 → step3

0 improved, 1 regressed (of 25 questions in both runs)

| Change | Question | Category | Before | After | Answer path | Text |
|---|---|---|---|---|---|---|
| −0.5 | HO-03 | implicit_company | correct | partial | grace | In which Texas cities is the company headquartered in Dallas ramping its newest  |
