## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| ollama040-check | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| corpus78 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | ollama040-check A | ollama040-check D | corpus78 A | corpus78 D |
|---|---|---|---|---|---|
| chart_interpretation | 6 | 0.92 · terms 0.86 | 0.92 · terms 0.86 | 0.92 · terms 0.86 | 0.92 · terms 0.86 |
| cross_company | 6 | 0.67 · terms 0.86 | 0.92 · terms 0.36 | 0.5 · terms 0.86 | 0.92 · terms 0.36 |
| direct_factual | 6 | 0.83 · terms 0.83 | 1 · terms 1 | 0.83 · terms 0.83 | 1 · terms 1 |
| financial_metric | 7 | 0.86 · terms 0.86 | 1 · terms 0.93 | 0.79 · terms 0.71 | 0.79 · terms 0.93 |
| mixed_text_graph | 7 | 0.5 · terms 0.82 | 0.93 · terms 0.76 | 0.5 · terms 0.82 | 0.86 · terms 0.86 |
| mixed_text_visual | 5 | 0.7 · terms 0.7 | 0.8 · terms 0.8 | 0.7 · terms 0.7 | 1 · terms 1 |
| multi_hop_graph | 6 | 0.92 · terms 0.92 | 0.92 · terms 1 | 0.92 · terms 0.92 | 0.83 · terms 0.92 |
| temporal | 7 | 0.5 · terms 0.64 | 0.79 · terms 0.86 | 0.5 · terms 0.64 | 0.57 · terms 0.57 |
| all | 50 | 0.73 · terms 0.81 | 0.91 · terms 0.82 | 0.7 · terms 0.79 | 0.85 · terms 0.81 |

## Efficiency

| Metric | ollama040-check | corpus78 |
|---|---|---|
| valid JSON, first try (D) | 100% | 100% |
| valid JSON, after repair/retry (D) | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 1 / 0 of 239 | 0 / 0 / 0 of 236 |
| output tokens/sec (all modes) | 52.5 | 51.8 |
| prompt tokens/sec (all modes) | 2101.4 | 2132.9 |
| seconds/question A (mean · median) | 4.8 · 4.1 | 5.1 · 4.4 |
| seconds/question D (mean · median) | 19.2 · 17.2 | 19.7 · 19.4 |
| LLM calls/question (D) | 4.9 | 4.9 |
| errors | 0 | 0 |
| clarification requests (A · D) | 0 · 0 | 0 · 0 |
| generations cut at the token limit (all modes) | 5 | 3 |
| answers with looping text (A · D) | 0 · 0 | 0 · 0 |
| GPU memory before run (MB) | 2164 | 1122 |
| peak GPU memory (MB, whole GPU) | 5807 | 5771 |
| peak GPU memory above baseline (MB) | 3643 | 4649 |
| peak system RAM in use (GB) | 16.27 | 16.32 |
| lowest free RAM (GB) | 0.14 | 0.09 |
| peak Ollama RSS (GB) | 7.19 | 6.9 |
| models loaded: size GB, share on GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU |

## Verdict changes in mode D: ollama040-check → corpus78

2 improved, 6 regressed (of 50 questions in both runs)

| Change | Question | Category | Before | After | Answer path | Text |
|---|---|---|---|---|---|---|
| −1 | EV-20 | financial_metric | correct | incorrect | grace | What was Intel's net revenue in 2025? |
| −1 | EV-32 | temporal | correct | incorrect | grace | Did Lam Research change its auditor, and to which firm? |
| −0.5 | EV-11 | multi_hop_graph | partial | incorrect | grace | Which company is led by Gary Dickerson, and who is its CFO? |
| −0.5 | EV-22 | financial_metric | correct | partial | grace | What was Texas Instruments' revenue in 2025? |
| −0.5 | EV-31 | temporal | correct | partial | grace | Which long-serving NVIDIA director is no longer on the board in the 2026 proxy s |
| −0.5 | EV-43 | mixed_text_graph | correct | partial | grace | Who is Intel's current CEO, and what does Intel say about export controls? |
| +0.5 | EV-46 | mixed_text_visual | partial | correct | grace | What was NVIDIA's fiscal 2026 revenue, and which indices does its stock performa |
| +0.5 | EV-50 | mixed_text_visual | partial | correct | grace | What were Applied Materials' benchmarks in its stockholder return graph, and who |
