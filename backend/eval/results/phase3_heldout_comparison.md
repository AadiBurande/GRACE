## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| phase3-before | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | model defaults | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| phase3-after | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | model defaults | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | phase3-before A | phase3-before D | phase3-after A | phase3-after D |
|---|---|---|---|---|---|
| chart_interpretation | 2 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 | 1 · terms 1 |
| cross_company | 4 | 0.62 · terms 0.75 | 0.88 · terms 1 | 0.5 · terms 0.75 | 0.75 · terms 0.75 |
| direct_factual | 4 | 1 · terms 1 | 0.75 · terms 0.75 | 0.88 · terms 1 | 1 · terms 1 |
| implicit_company | 6 | 0.75 · terms 0.67 | 0.83 · terms 0.75 | 0.75 · terms 0.75 | 0.83 · terms 0.83 |
| strategy_narrative | 6 | 0.67 · terms 1 | 1 · terms 1 | 0.83 · terms 1 | 1 · terms 0.83 |
| temporal | 3 | 0.67 · terms 0.83 | 0.67 · terms 0.67 | 0.5 · terms 1 | 1 · terms 0.83 |
| all | 25 | 0.76 · terms 0.86 | 0.86 · terms 0.86 | 0.74 · terms 0.9 | 0.92 · terms 0.86 |

## Efficiency

| Metric | phase3-before | phase3-after |
|---|---|---|
| valid JSON, first try (D) | 100% | 100% |
| valid JSON, after repair/retry (D) | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 114 | 0 / 0 / 0 of 108 |
| output tokens/sec (all modes) | 52.1 | 40.8 |
| prompt tokens/sec (all modes) | 2073.5 | 1863.7 |
| seconds/question A (mean · median) | 4.8 · 4.4 | 6.3 · 5.5 |
| seconds/question D (mean · median) | 19.9 · 18.1 | 21.2 · 21.5 |
| LLM calls/question (D) | 5 | 4.5 |
| errors | 0 | 0 |
| GPU memory before run (MB) | 5800 | 5731 |
| peak GPU memory (MB, whole GPU) | 5816 | 5754 |
| peak GPU memory above baseline (MB) | 16 | 23 |
| peak system RAM in use (GB) | 16.07 | 16.25 |
| lowest free RAM (GB) | 0.35 | 0.17 |
| peak Ollama RSS (GB) | 2.98 | 4.73 |
| models loaded: size GB, share on GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU |

## Verdict changes in mode D: phase3-before → phase3-after

4 improved, 2 regressed (of 25 questions in both runs)

| Change | Question | Category | Before | After | Answer path | Text |
|---|---|---|---|---|---|---|
| −1 | HO-01 | implicit_company | correct | incorrect | grace | What were the pivotal strategic decisions that allowed the company to anticipate |
| −1 | HO-17 | cross_company | correct | incorrect | grace | Do AMD and Lam Research have a director in common? |
| +0.5 | HO-20 | cross_company | partial | correct | grace | Do Micron and Texas Instruments share any directors? |
| +1 | HO-03 | implicit_company | incorrect | correct | grace | In which Texas cities is the company headquartered in Dallas ramping its newest  |
| +1 | HO-13 | direct_factual | incorrect | correct | grace | Who runs Qualcomm's finances? |
| +1 | HO-22 | temporal | incorrect | correct | grace | Since when has Lip-Bu Tan been Intel's CEO? |
