## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| phase3-after | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | model defaults | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| phase3-check2 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| phase3-check | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | model defaults | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | phase3-after A | phase3-after D | phase3-check2 A | phase3-check2 D | phase3-check A | phase3-check D |
|---|---|---|---|---|---|---|---|
| chart_interpretation | 2 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 |
| cross_company | 4 | 0.5 · terms 0.75 | 0.75 · terms 0.75 | 0.38 · terms 0.75 | 1 · terms 0.75 | 0.5 · terms 0.75 | 1 · terms 0.75 |
| direct_factual | 4 | 0.88 · terms 1 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 |
| implicit_company | 6 | 0.75 · terms 0.75 | 0.83 · terms 0.83 | 0.83 · terms 0.75 | 0.83 · terms 0.83 | 0.75 · terms 0.67 | 0.83 · terms 0.83 |
| strategy_narrative | 6 | 0.83 · terms 1 | 1 · terms 0.83 | 0.83 · terms 1 | 0.92 · terms 0.83 | 0.75 · terms 1 | 0.83 · terms 0.83 |
| temporal | 3 | 0.5 · terms 1 | 1 · terms 0.83 | 1 · terms 1 | 0.67 · terms 0.5 | 0.67 · terms 0.83 | 0.67 · terms 0.67 |
| all | 25 | 0.74 · terms 0.9 | 0.92 · terms 0.86 | 0.82 · terms 0.9 | 0.9 · terms 0.82 | 0.76 · terms 0.86 | 0.88 · terms 0.84 |

## Efficiency

| Metric | phase3-after | phase3-check2 | phase3-check |
|---|---|---|---|
| valid JSON, first try (D) | 100% | 100% | 100% |
| valid JSON, after repair/retry (D) | 100% | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 108 | 0 / 0 / 0 of 106 | 0 / 0 / 0 of 105 |
| output tokens/sec (all modes) | 40.8 | 52.1 | 50.4 |
| prompt tokens/sec (all modes) | 1863.7 | 2113.7 | 2038.4 |
| seconds/question A (mean · median) | 6.3 · 5.5 | 5.6 · 4.8 | 5.9 · 5.4 |
| seconds/question D (mean · median) | 21.2 · 21.5 | 17.8 · 18.6 | 19.8 · 19.3 |
| LLM calls/question (D) | 4.5 | 4.4 | 4.5 |
| errors | 0 | 0 | 0 |
| clarification requests (A · D) | 0 · 2 | 0 · 2 | 0 · 2 |
| generations cut at the token limit (all modes) | 0 | 0 | 1 |
| answers with looping text (A · D) | 0 · 0 | 0 · 0 | 0 · 0 |
| GPU memory before run (MB) | 5731 | 5779 | 5756 |
| peak GPU memory (MB, whole GPU) | 5754 | 5792 | 5789 |
| peak GPU memory above baseline (MB) | 23 | 13 | 33 |
| peak system RAM in use (GB) | 16.25 | 16.41 | 16.4 |
| lowest free RAM (GB) | 0.17 | 0 | 0.02 |
| peak Ollama RSS (GB) | 4.73 | 4.74 | 4.77 |
| models loaded: size GB, share on GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU |

## Verdict changes in mode D: phase3-after → phase3-check2

1 improved, 2 regressed (of 25 questions in both runs)

| Change | Question | Category | Before | After | Answer path | Text |
|---|---|---|---|---|---|---|
| −1 | HO-22 | temporal | correct | incorrect | grace | Since when has Lip-Bu Tan been Intel's CEO? |
| −0.5 | HO-11 | strategy_narrative | correct | partial | grace | Besides making Intel's own products, what does the Intel Foundry segment do? |
| +1 | HO-17 | cross_company | incorrect | correct | grace | Do AMD and Lam Research have a director in common? |
