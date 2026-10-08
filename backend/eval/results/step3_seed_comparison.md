## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| step3 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| step3s43 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | step3 D | step3s43 D |
|---|---|---|---|
| chart_interpretation | 6 | 0.92 · terms 0.86 | 1 · terms 1 |
| cross_company | 6 | 0.92 · terms 0.44 | 1 · terms 0.61 |
| direct_factual | 6 | 1 · terms 1 | 1 · terms 1 |
| financial_metric | 7 | 1 · terms 0.93 | 0.93 · terms 0.93 |
| mixed_text_graph | 7 | 0.86 · terms 0.86 | 0.93 · terms 0.79 |
| mixed_text_visual | 5 | 1 · terms 1 | 1 · terms 0.9 |
| multi_hop_graph | 6 | 0.83 · terms 0.92 | 0.92 · terms 0.92 |
| temporal | 7 | 0.79 · terms 0.86 | 0.79 · terms 0.86 |
| all | 50 | 0.91 · terms 0.86 | 0.94 · terms 0.87 |

## Efficiency

| Metric | step3 | step3s43 |
|---|---|---|
| valid JSON, first try (D) | 100% | 85% |
| valid JSON, after repair/retry (D) | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 239 | 0 / 35 / 0 of 238 |
| output tokens/sec (all modes) | 51.6 | 53.1 |
| prompt tokens/sec (all modes) | 2061.8 | 2389.4 |
| seconds/question D (mean · median) | 20.3 · 17.8 | 22.8 · 23.4 |
| LLM calls/question (D) | 5 | 5.6 |
| errors | 0 | 0 |
| clarification requests (D) | 0 | 0 |
| generations cut at the token limit (all modes) | 0 | 35 |
| answers with looping text (D) | 0 | 0 |
| GPU memory before run (MB) | 5671 | 4985 |
| peak GPU memory (MB, whole GPU) | 5730 | 5603 |
| peak GPU memory above baseline (MB) | 59 | 618 |
| peak system RAM in use (GB) | 16.4 | 16.36 |
| lowest free RAM (GB) | 0.01 | 0.05 |
| peak Ollama RSS (GB) | 6.48 | 6.96 |
| models loaded: size GB, share on GPU | qwen3.5:4b 3.34 GB, 100% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU | qwen3.5:4b 3.34 GB, 100% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU |

## Verdict changes in mode D: step3 → step3s43

5 improved, 2 regressed (of 50 questions in both runs)

| Change | Question | Category | Before | After | Answer path | Text |
|---|---|---|---|---|---|---|
| −0.5 | EV-21 | financial_metric | correct | partial | grace | What revenue did Micron report for fiscal 2025? |
| −0.5 | EV-30 | temporal | correct | partial | grace | Did NVIDIA's CEO change between its 2025 and 2026 10-K filings? |
| +0.5 | EV-08 | multi_hop_graph | partial | correct | grace | Which company does Sanjay Mehrotra lead, and who is that company's CFO? |
| +0.5 | EV-16 | cross_company | partial | correct | grace | Which of AMD, NVIDIA and Intel are audited by Ernst & Young? |
| +0.5 | EV-26 | temporal | partial | correct | grace | Who was CEO of Intel in the earlier filing, and who is CEO now? |
| +0.5 | EV-35 | chart_interpretation | partial | correct | grace | Which indices appear in Applied Materials' stockholder return graph? |
| +0.5 | EV-42 | mixed_text_graph | partial | correct | grace | Who is Texas Instruments' CEO, and why does TI invest in 300mm manufacturing cap |
