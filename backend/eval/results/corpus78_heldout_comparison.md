## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| ollama040-check | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| corpus78 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | ollama040-check A | ollama040-check D | corpus78 A | corpus78 D |
|---|---|---|---|---|---|
| chart_interpretation | 2 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 |
| cross_company | 4 | 0.38 · terms 0.75 | 1 · terms 0.75 | 0.25 · terms 0.75 | 1 · terms 0.75 |
| direct_factual | 4 | 1 · terms 1 | 1 · terms 1 | 0.75 · terms 0.75 | 1 · terms 1 |
| implicit_company | 6 | 0.83 · terms 0.75 | 0.83 · terms 0.83 | 0.67 · terms 0.75 | 0.83 · terms 0.83 |
| strategy_narrative | 6 | 0.83 · terms 1 | 0.92 · terms 0.83 | 0.92 · terms 1 | 1 · terms 1 |
| temporal | 3 | 1 · terms 1 | 0.67 · terms 0.5 | 1 · terms 1 | 1 · terms 0.83 |
| all | 25 | 0.82 · terms 0.9 | 0.9 · terms 0.82 | 0.74 · terms 0.86 | 0.96 · terms 0.9 |

## Efficiency

| Metric | ollama040-check | corpus78 |
|---|---|---|
| valid JSON, first try (D) | 100% | 100% |
| valid JSON, after repair/retry (D) | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 106 | 0 / 0 / 0 of 103 |
| output tokens/sec (all modes) | 52.5 | 41.7 |
| prompt tokens/sec (all modes) | 2146.6 | 1875.9 |
| seconds/question A (mean · median) | 4.4 · 3.9 | 6.1 · 5 |
| seconds/question D (mean · median) | 16.1 · 16.6 | 19.9 · 22 |
| LLM calls/question (D) | 4.4 | 4.4 |
| errors | 0 | 0 |
| clarification requests (A · D) | 0 · 2 | 0 · 2 |
| generations cut at the token limit (all modes) | 0 | 0 |
| answers with looping text (A · D) | 0 · 0 | 0 · 0 |
| GPU memory before run (MB) | 5784 | 5297 |
| peak GPU memory (MB, whole GPU) | 5795 | 5698 |
| peak GPU memory above baseline (MB) | 11 | 401 |
| peak system RAM in use (GB) | 16.2 | 16.2 |
| lowest free RAM (GB) | 0.21 | 0.22 |
| peak Ollama RSS (GB) | 6.47 | 7.81 |
| models loaded: size GB, share on GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU | qwen2.5:7b 5.38 GB, 76% GPU<br>qwen3.5:4b 3.34 GB, 100% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU |

## Verdict changes in mode D: ollama040-check → corpus78

2 improved, 0 regressed (of 25 questions in both runs)

| Change | Question | Category | Before | After | Answer path | Text |
|---|---|---|---|---|---|---|
| +0.5 | HO-11 | strategy_narrative | partial | correct | grace | Besides making Intel's own products, what does the Intel Foundry segment do? |
| +1 | HO-22 | temporal | incorrect | correct | grace | Since when has Lip-Bu Tan been Intel's CEO? |
