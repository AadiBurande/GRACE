## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| corpus78 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| step1 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | corpus78 A | corpus78 D | step1 A | step1 D |
|---|---|---|---|---|---|
| chart_interpretation | 6 | 0.92 · terms 0.86 | 0.92 · terms 0.86 | — | 1 · terms 0.94 |
| cross_company | 6 | 0.5 · terms 0.86 | 0.92 · terms 0.36 | — | 1 · terms 0.44 |
| direct_factual | 6 | 0.83 · terms 0.83 | 1 · terms 1 | — | 1 · terms 1 |
| financial_metric | 7 | 0.79 · terms 0.71 | 0.79 · terms 0.93 | — | 1 · terms 0.93 |
| mixed_text_graph | 7 | 0.5 · terms 0.82 | 0.86 · terms 0.86 | — | 0.93 · terms 0.86 |
| mixed_text_visual | 5 | 0.7 · terms 0.7 | 1 · terms 1 | — | 1 · terms 0.9 |
| multi_hop_graph | 6 | 0.92 · terms 0.92 | 0.83 · terms 0.92 | — | 0.92 · terms 0.92 |
| temporal | 7 | 0.5 · terms 0.64 | 0.57 · terms 0.57 | — | 0.71 · terms 0.86 |
| all | 50 | 0.7 · terms 0.79 | 0.85 · terms 0.81 | — · terms — | 0.94 · terms 0.86 |

## Efficiency

| Metric | corpus78 | step1 |
|---|---|---|
| valid JSON, first try (D) | 100% | 100% |
| valid JSON, after repair/retry (D) | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 236 | 0 / 1 / 0 of 240 |
| output tokens/sec (all modes) | 51.8 | 53.8 |
| prompt tokens/sec (all modes) | 2132.9 | 2208.6 |
| seconds/question A (mean · median) | 5.1 · 4.4 | — · — |
| seconds/question D (mean · median) | 19.7 · 19.4 | 18 · 15.6 |
| LLM calls/question (D) | 4.9 | 5 |
| errors | 0 | 0 |
| clarification requests (A · D) | 0 · 0 | 0 · 0 |
| generations cut at the token limit (all modes) | 3 | 0 |
| answers with looping text (A · D) | 0 · 0 | 0 · 0 |
| GPU memory before run (MB) | 1122 | 5709 |
| peak GPU memory (MB, whole GPU) | 5771 | 5779 |
| peak GPU memory above baseline (MB) | 4649 | 70 |
| peak system RAM in use (GB) | 16.32 | 16.32 |
| lowest free RAM (GB) | 0.09 | 0.09 |
| peak Ollama RSS (GB) | 6.9 | 7.01 |
| models loaded: size GB, share on GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU | qwen3.5:4b 3.34 GB, 100% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU |

## Verdict changes in mode D: corpus78 → step1

7 improved, 0 regressed (of 50 questions in both runs)

| Change | Question | Category | Before | After | Answer path | Text |
|---|---|---|---|---|---|---|
| +0.5 | EV-11 | multi_hop_graph | incorrect | partial | grace | Which company is led by Gary Dickerson, and who is its CFO? |
| +0.5 | EV-17 | cross_company | partial | correct | grace | Compare who audits Micron and Texas Instruments. |
| +0.5 | EV-22 | financial_metric | partial | correct | grace | What was Texas Instruments' revenue in 2025? |
| +0.5 | EV-35 | chart_interpretation | partial | correct | grace | Which indices appear in Applied Materials' stockholder return graph? |
| +0.5 | EV-43 | mixed_text_graph | partial | correct | grace | Who is Intel's current CEO, and what does Intel say about export controls? |
| +1 | EV-20 | financial_metric | incorrect | correct | grace | What was Intel's net revenue in 2025? |
| +1 | EV-32 | temporal | incorrect | correct | grace | Did Lam Research change its auditor, and to which firm? |
