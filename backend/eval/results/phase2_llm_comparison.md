## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| llm-qwen2.5-7b | ollama:qwen2.5:7b | 7.6B Q4_K_M | 8192 | False | — | qwen2.5vl:3b | nomic-embed-text (graphrag_chunks_v2) | qwen2.5:7b |
| llm-qwen3.5-4b | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | model defaults | qwen2.5vl:3b | nomic-embed-text (graphrag_chunks_v2) | qwen2.5:7b |
| llm-qwen3.5-9b | ollama:qwen3.5:9b | 9.7B Q4_K_M | 8192 | False | model defaults | qwen2.5vl:3b | nomic-embed-text (graphrag_chunks_v2) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | llm-qwen2.5-7b A | llm-qwen2.5-7b D | llm-qwen3.5-4b A | llm-qwen3.5-4b D | llm-qwen3.5-9b A | llm-qwen3.5-9b D |
|---|---|---|---|---|---|---|---|
| company_identification | 5 | 0.7 · terms 0.8 | 0.4 · terms 0.4 | 0.8 · terms 0.8 | 0.6 · terms 0.4 | 0.7 · terms 0.8 | 0.3 · terms 0.3 |
| role_wording | 4 | 0.88 · terms 0.75 | 0.75 · terms 0.5 | 0.75 · terms 0.75 | 0.88 · terms 0.75 | 0.75 · terms 0.75 | 0.75 · terms 0.75 |
| chart | 8 | 0.88 · terms 0.9 | 0.81 · terms 0.75 | 0.88 · terms 0.9 | 0.75 · terms 0.75 | 0.88 · terms 0.9 | 0.81 · terms 0.77 |
| plain_text | 10 | 0.75 · terms 0.77 | 0.65 · terms 0.77 | 0.75 · terms 0.77 | 1 · terms 0.87 | 0.7 · terms 0.77 | 0.75 · terms 0.67 |
| all | 27 | 0.8 · terms 0.81 | 0.67 · terms 0.65 | 0.8 · terms 0.81 | 0.83 · terms 0.73 | 0.76 · terms 0.81 | 0.69 · terms 0.64 |

## Efficiency

| Metric | llm-qwen2.5-7b | llm-qwen3.5-4b | llm-qwen3.5-9b |
|---|---|---|---|
| valid JSON, first try (D) | 100% | 100% | 100% |
| valid JSON, after repair/retry (D) | 100% | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 135 | 0 / 0 / 0 of 131 | 0 / 0 / 0 of 116 |
| output tokens/sec (all modes) | 21.3 | 52 | 11.7 |
| prompt tokens/sec (all modes) | 1664.1 | 1740.9 | 725.9 |
| seconds/question A (mean · median) | 4.6 · 4.1 | 5.4 · 3.8 | 8.9 · 7.2 |
| seconds/question D (mean · median) | 31.4 · 26.2 | 20.8 · 20.6 | 57 · 61.4 |
| LLM calls/question (D) | 5.7 | 5.6 | 4.8 |
| errors | 0 | 0 | 0 |
| GPU memory before run (MB) | 1127 | 726 | 720 |
| peak GPU memory (MB, whole GPU) | 5410 | 5409 | 5539 |
| peak GPU memory above baseline (MB) | 4283 | 4683 | 4819 |
| peak system RAM in use (GB) | 16.29 | 16.13 | 16.09 |
| lowest free RAM (GB) | 0.13 | 0.28 | 0.32 |
| peak Ollama RSS (GB) | 5.08 | 5.48 | 6.17 |
| models loaded: size GB, share on GPU | not recorded | nomic-embed-text:latest 0.32 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU | nomic-embed-text:latest 0.32 GB, 100% GPU<br>qwen3.5:9b 6.28 GB, 55% GPU<br>qwen2.5vl:3b 3.05 GB, 100% GPU |
