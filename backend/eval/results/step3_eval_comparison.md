## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| step2 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| step3 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | step2 A | step2 D | step3 A | step3 D |
|---|---|---|---|---|---|
| chart_interpretation | 6 | 0.92 · terms 0.86 | 1 · terms 0.94 | — | 0.92 · terms 0.86 |
| cross_company | 6 | 0.75 · terms 0.86 | 1 · terms 0.44 | — | 0.92 · terms 0.44 |
| direct_factual | 6 | 0.83 · terms 0.83 | 1 · terms 1 | — | 1 · terms 1 |
| financial_metric | 7 | 0.86 · terms 0.86 | 1 · terms 0.93 | — | 1 · terms 0.93 |
| mixed_text_graph | 7 | 0.64 · terms 0.82 | 0.93 · terms 0.86 | — | 0.86 · terms 0.86 |
| mixed_text_visual | 5 | 0.7 · terms 0.8 | 1 · terms 0.9 | — | 1 · terms 1 |
| multi_hop_graph | 6 | 0.83 · terms 0.92 | 0.92 · terms 1 | — | 0.83 · terms 0.92 |
| temporal | 7 | 0.71 · terms 0.71 | 0.79 · terms 0.86 | — | 0.79 · terms 0.86 |
| all | 50 | 0.78 · terms 0.83 | 0.95 · terms 0.87 | — · terms — | 0.91 · terms 0.86 |

## Efficiency

| Metric | step2 | step3 |
|---|---|---|
| valid JSON, first try (D) | 100% | 100% |
| valid JSON, after repair/retry (D) | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 240 | 0 / 0 / 0 of 239 |
| output tokens/sec (all modes) | 54 | 51.6 |
| prompt tokens/sec (all modes) | 2191.4 | 2061.8 |
| seconds/question A (mean · median) | 4.6 · 4.4 | — · — |
| seconds/question D (mean · median) | 17.6 · 15.2 | 20.3 · 17.8 |
| LLM calls/question (D) | 5 | 5 |
| errors | 0 | 0 |
| clarification requests (A · D) | 0 · 0 | 0 · 0 |
| generations cut at the token limit (all modes) | 0 | 0 |
| answers with looping text (A · D) | 0 · 0 | 0 · 0 |
| GPU memory before run (MB) | 5679 | 5671 |
| peak GPU memory (MB, whole GPU) | 5747 | 5730 |
| peak GPU memory above baseline (MB) | 68 | 59 |
| peak system RAM in use (GB) | 16.33 | 16.4 |
| lowest free RAM (GB) | 0.08 | 0.01 |
| peak Ollama RSS (GB) | 7.6 | 6.48 |
| models loaded: size GB, share on GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.34 GB, 100% GPU | qwen3.5:4b 3.34 GB, 100% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU |

## Verdict changes in mode D: step2 → step3

0 improved, 4 regressed (of 50 questions in both runs)

| Change | Question | Category | Before | After | Answer path | Text |
|---|---|---|---|---|---|---|
| −0.5 | EV-08 | multi_hop_graph | correct | partial | grace | Which company does Sanjay Mehrotra lead, and who is that company's CFO? |
| −0.5 | EV-16 | cross_company | correct | partial | grace | Which of AMD, NVIDIA and Intel are audited by Ernst & Young? |
| −0.5 | EV-35 | chart_interpretation | correct | partial | grace | Which indices appear in Applied Materials' stockholder return graph? |
| −0.5 | EV-42 | mixed_text_graph | correct | partial | grace | Who is Texas Instruments' CEO, and why does TI invest in 300mm manufacturing cap |
