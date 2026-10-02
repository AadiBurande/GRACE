## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| phase3-before | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | model defaults | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| phase3-after | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | model defaults | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | phase3-before A | phase3-before D | phase3-after A | phase3-after D |
|---|---|---|---|---|---|
| chart_interpretation | 6 | 0.92 · terms 0.86 | 0.75 · terms 0.75 | 0.92 · terms 0.86 | 0.92 · terms 0.86 |
| cross_company | 6 | 0.33 · terms 0.86 | 0.75 · terms 0.86 | 0.75 · terms 0.86 | 0.75 · terms 0.78 |
| direct_factual | 6 | 0.83 · terms 0.83 | 1 · terms 1 | 0.83 · terms 0.83 | 1 · terms 1 |
| financial_metric | 7 | 0.93 · terms 0.86 | 0.93 · terms 0.93 | 0.86 · terms 0.86 | 0.93 · terms 0.86 |
| mixed_text_graph | 7 | 0.57 · terms 0.82 | 0.79 · terms 0.95 | 0.57 · terms 0.82 | 0.86 · terms 0.86 |
| mixed_text_visual | 5 | 0.7 · terms 0.8 | 1 · terms 0.9 | 0.6 · terms 0.73 | 0.9 · terms 0.9 |
| multi_hop_graph | 6 | 0.92 · terms 0.92 | 0.83 · terms 0.92 | 0.92 · terms 0.92 | 0.92 · terms 0.92 |
| temporal | 7 | 0.64 · terms 0.71 | 0.43 · terms 0.86 | 0.64 · terms 0.71 | 0.43 · terms 0.86 |
| all | 50 | 0.73 · terms 0.83 | 0.8 · terms 0.9 | 0.76 · terms 0.83 | 0.83 · terms 0.88 |

## Efficiency

| Metric | phase3-before | phase3-after |
|---|---|---|
| valid JSON, first try (D) | 100% | 100% |
| valid JSON, after repair/retry (D) | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 254 | 0 / 0 / 0 of 233 |
| output tokens/sec (all modes) | 52.1 | 41 |
| prompt tokens/sec (all modes) | 2142.6 | 1886.5 |
| seconds/question A (mean · median) | 4.4 · 4 | 5.7 · 5.2 |
| seconds/question D (mean · median) | 21.3 · 20.9 | 22.5 · 20.2 |
| LLM calls/question (D) | 5.5 | 4.8 |
| errors | 0 | 0 |
| GPU memory before run (MB) | 5721 | 5697 |
| peak GPU memory (MB, whole GPU) | 5815 | 5744 |
| peak GPU memory above baseline (MB) | 94 | 47 |
| peak system RAM in use (GB) | 16.41 | 16.38 |
| lowest free RAM (GB) | 0 | 0.03 |
| peak Ollama RSS (GB) | 4.24 | 5.76 |
| models loaded: size GB, share on GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU |

## Verdict changes in mode D: phase3-before → phase3-after

9 improved, 7 regressed (of 50 questions in both runs)

| Change | Question | Category | Before | After | Answer path | Text |
|---|---|---|---|---|---|---|
| −1 | EV-13 | cross_company | correct | incorrect | grace | Is there any overlap between the board members of NVIDIA and Intel? |
| −1 | EV-27 | temporal | correct | incorrect | grace | Who were Intel's interim co-CEOs before Lip-Bu Tan? |
| −0.5 | EV-08 | multi_hop_graph | correct | partial | grace | Which company does Sanjay Mehrotra lead, and who is that company's CFO? |
| −0.5 | EV-24 | financial_metric | correct | partial | grace | How much did NVIDIA's revenue grow in fiscal 2026? |
| −0.5 | EV-30 | temporal | correct | partial | grace | Did NVIDIA's CEO change between its 2025 and 2026 10-K filings? |
| −0.5 | EV-39 | mixed_text_graph | correct | partial | grace | Who is NVIDIA's CEO, and which foundries does NVIDIA say it uses? |
| −0.5 | EV-50 | mixed_text_visual | correct | partial | grace | What were Applied Materials' benchmarks in its stockholder return graph, and who |
| +0.5 | EV-14 | cross_company | partial | correct | baseline_fallback | Do AMD and Intel share any board members? |
| +0.5 | EV-16 | cross_company | partial | correct | grace | Which of AMD, NVIDIA and Intel are audited by Ernst & Young? |
| +0.5 | EV-22 | financial_metric | partial | correct | grace | What was Texas Instruments' revenue in 2025? |
| +0.5 | EV-28 | temporal | incorrect | partial | grace | Which director joined AMD's board according to its 2026 proxy statement? |
| +0.5 | EV-42 | mixed_text_graph | partial | correct | grace | Who is Texas Instruments' CEO, and why does TI invest in 300mm manufacturing cap |
| +0.5 | EV-43 | mixed_text_graph | incorrect | partial | grace | Who is Intel's current CEO, and what does Intel say about export controls? |
| +1 | EV-11 | multi_hop_graph | incorrect | correct | grace | Which company is led by Gary Dickerson, and who is its CFO? |
| +1 | EV-31 | temporal | incorrect | correct | grace | Which long-serving NVIDIA director is no longer on the board in the 2026 proxy s |
| +1 | EV-38 | chart_interpretation | incorrect | correct | baseline_fallback | Which three indices does Lam Research's performance graph track? |
