## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| v3_phase4-seed42 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| v3_phase4-seed43 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| v3_phase4-seed44 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| v3_phase4-ablations | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | v3_phase4-seed42 A | v3_phase4-seed42 B | v3_phase4-seed42 C | v3_phase4-seed42 D | v3_phase4-seed42 E | v3_phase4-seed42 F | v3_phase4-seed43 A | v3_phase4-seed43 B | v3_phase4-seed43 C | v3_phase4-seed43 D | v3_phase4-seed43 E | v3_phase4-seed43 F | v3_phase4-seed44 A | v3_phase4-seed44 B | v3_phase4-seed44 C | v3_phase4-seed44 D | v3_phase4-seed44 E | v3_phase4-seed44 F | v3_phase4-ablations A | v3_phase4-ablations B | v3_phase4-ablations C | v3_phase4-ablations D | v3_phase4-ablations E | v3_phase4-ablations F |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| role_wording | 10 | 0.7 · terms 0.65 | — | — | 0.7 · terms 0.65 | — | — | 0.7 · terms 0.75 | — | — | 0.65 · terms 0.65 | — | — | 0.65 · terms 0.65 | — | — | 0.6 · terms 0.65 | — | — | — | 0.7 · terms 0.65 | 0.7 · terms 0.65 | — | 0.65 · terms 0.75 | 0.8 · terms 0.65 |
| chart | 8 | 0.38 · terms 0.5 | — | — | 0.56 · terms 0.62 | — | — | 0.69 · terms 0.44 | — | — | 0.69 · terms 0.25 | — | — | 0.62 · terms 0.56 | — | — | 0.38 · terms 0.38 | — | — | — | 0.56 · terms 0.62 | 0.56 · terms 0.62 | — | 0.44 · terms 0.44 | 0.56 · terms 0.44 |
| board_comparison | 5 | 0.4 · terms 0.5 | — | — | 0.5 · terms 0.3 | — | — | 0.5 · terms 0.5 | — | — | 0.5 · terms 0.3 | — | — | 0.4 · terms 0.4 | — | — | 0.5 · terms 0.3 | — | — | — | 0.4 · terms 0.1 | 0.5 · terms 0.3 | — | 0.7 · terms 0.5 | 0.2 · terms 0.1 |
| change_over_time | 5 | 0.4 · terms 0.5 | — | — | 0.5 · terms 0.4 | — | — | 0.5 · terms 0.6 | — | — | 0.4 · terms 0.6 | — | — | 0.6 · terms 0.6 | — | — | 0.6 · terms 0.7 | — | — | — | 0.5 · terms 0.4 | 0.5 · terms 0.4 | — | 0.4 · terms 0.5 | 0.5 · terms 0.6 |
| implicit_company | 10 | 0.35 · terms 0.36 | — | — | 0.5 · terms 0.44 | — | — | 0.3 · terms 0.28 | — | — | 0.55 · terms 0.53 | — | — | 0.3 · terms 0.38 | — | — | 0.6 · terms 0.49 | — | — | — | 0.5 · terms 0.44 | 0.5 · terms 0.44 | — | 0.5 · terms 0.51 | 0.5 · terms 0.4 |
| strategy_text | 12 | 0.71 · terms 0.57 | — | — | 0.79 · terms 0.67 | — | — | 0.75 · terms 0.53 | — | — | 0.75 · terms 0.62 | — | — | 0.71 · terms 0.57 | — | — | 0.79 · terms 0.69 | — | — | — | 0.79 · terms 0.67 | 0.79 · terms 0.67 | — | 0.79 · terms 0.6 | 0.83 · terms 0.71 |
| all | 50 | 0.52 · terms 0.52 | — · terms — | — · terms — | 0.62 · terms 0.55 | — · terms — | — · terms — | 0.59 · terms 0.51 | — · terms — | — · terms — | 0.62 · terms 0.52 | — · terms — | — · terms — | 0.56 · terms 0.53 | — · terms — | — · terms — | 0.6 · terms 0.56 | — · terms — | — · terms — | — · terms — | 0.61 · terms 0.53 | 0.62 · terms 0.55 | — · terms — | 0.6 · terms 0.57 | 0.62 · terms 0.52 |

## Efficiency

| Metric | v3_phase4-seed42 | v3_phase4-seed43 | v3_phase4-seed44 | v3_phase4-ablations |
|---|---|---|---|---|
| valid JSON, first try (D) | 100% | 87% | 100% | — |
| valid JSON, after repair/retry (D) | 100% | 100% | 100% | — |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 229 | 0 / 31 / 0 of 236 | 0 / 0 / 0 of 238 | 0 / 0 / 0 of 0 |
| output tokens/sec (all modes) | 52.3 | 48.9 | 37.4 | 41.6 |
| prompt tokens/sec (all modes) | 2138 | 2185.1 | 1749.7 | 1893.1 |
| seconds/question A (mean · median) | 5 · 4.2 | 5.7 · 5.2 | 8 · 6.3 | — · — |
| seconds/question B (mean · median) | — · — | — · — | — · — | 23.2 · 23.2 |
| seconds/question C (mean · median) | — · — | — · — | — · — | 24.8 · 23.3 |
| seconds/question D (mean · median) | 22.8 · 20.9 | 28.4 · 25.1 | 28.5 · 25.4 | — · — |
| seconds/question E (mean · median) | — · — | — · — | — · — | 25.9 · 24.4 |
| seconds/question F (mean · median) | — · — | — · — | — · — | 26.1 · 24.1 |
| LLM calls/question (D) | 5.2 | 6 | 5.4 | — |
| errors | 0 | 0 | 0 | 0 |
| clarification requests (A · B · C · D · E · F) | 0 · 0 · 0 · 2 · 0 · 0 | 0 · 0 · 0 · 2 · 0 · 0 | 0 · 0 · 0 · 2 · 0 · 0 | 0 · 2 · 2 · 0 · 2 · 2 |
| generations cut at the token limit (all modes) | 2 | 32 | 4 | 1 |
| answers with looping text (A · B · C · D · E · F) | 0 · 0 · 0 · 0 · 0 · 0 | 0 · 0 · 0 · 0 · 0 · 0 | 0 · 0 · 0 · 0 · 0 · 0 | 0 · 0 · 0 · 0 · 0 · 0 |
| GPU memory before run (MB) | 5347 | 5330 | 5028 | 5032 |
| peak GPU memory (MB, whole GPU) | 5848 | 5815 | 5763 | 5809 |
| peak GPU memory above baseline (MB) | 501 | 485 | 735 | 777 |
| peak system RAM in use (GB) | 16.37 | 16.29 | 16.34 | 16.41 |
| lowest free RAM (GB) | 0.04 | 0.13 | 0.08 | 0 |
| peak Ollama RSS (GB) | 9.35 | 8.4 | 8.59 | 8.86 |
| models loaded: size GB, share on GPU | qwen2.5:7b 5.38 GB, 76% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.34 GB, 100% GPU | qwen2.5:7b 5.38 GB, 76% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.34 GB, 100% GPU | qwen2.5:7b 5.38 GB, 76% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.34 GB, 100% GPU | qwen3.5:4b 3.34 GB, 100% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU |
