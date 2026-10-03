## Models per run

| Run | LLM | size / quant | ctx | think | options | Vision | Embeddings | Judge |
|---|---|---|---|---|---|---|---|---|
| phase3-after | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | model defaults | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| phase3-check2 | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | {'top_p': 0.8, 'top_k': 20, 'min_p': 0.0, 'presence_penalty': 1.5, 'repeat_penalty': 1.0} | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |
| phase3-check | ollama:qwen3.5:4b | 4.7B Q4_K_M | 8192 | False | model defaults | qwen3.5:4b | embeddinggemma (graphrag_chunks_embgemma) | qwen2.5:7b |

## Answer correctness (judge: correct 1 / partial 0.5 / incorrect 0) and key-term recall

| Group | n | phase3-after A | phase3-after D | phase3-check2 A | phase3-check2 D | phase3-check A | phase3-check D |
|---|---|---|---|---|---|---|---|
| chart_interpretation | 6 | 0.92 · terms 0.86 | 0.92 · terms 0.86 | 0.92 · terms 0.86 | 0.92 · terms 0.86 | 0.92 · terms 0.86 | 0.83 · terms 0.75 |
| cross_company | 6 | 0.75 · terms 0.86 | 0.75 · terms 0.78 | 0.67 · terms 0.86 | 0.92 · terms 0.36 | 0.67 · terms 0.86 | 0.92 · terms 0.36 |
| direct_factual | 6 | 0.83 · terms 0.83 | 1 · terms 1 | 0.83 · terms 0.83 | 1 · terms 1 | 0.83 · terms 0.83 | 1 · terms 1 |
| financial_metric | 7 | 0.86 · terms 0.86 | 0.93 · terms 0.86 | 0.86 · terms 0.86 | 1 · terms 0.93 | 0.86 · terms 0.86 | 1 · terms 0.93 |
| mixed_text_graph | 7 | 0.57 · terms 0.82 | 0.86 · terms 0.86 | 0.5 · terms 0.82 | 0.93 · terms 0.76 | 0.57 · terms 0.82 | 0.86 · terms 0.86 |
| mixed_text_visual | 5 | 0.6 · terms 0.73 | 0.9 · terms 0.9 | 0.7 · terms 0.7 | 0.8 · terms 0.8 | 0.8 · terms 0.8 | 1 · terms 0.9 |
| multi_hop_graph | 6 | 0.92 · terms 0.92 | 0.92 · terms 0.92 | 0.92 · terms 0.92 | 0.75 · terms 0.83 | 0.92 · terms 0.92 | 0.92 · terms 0.92 |
| temporal | 7 | 0.64 · terms 0.71 | 0.43 · terms 0.86 | 0.5 · terms 0.64 | 0.79 · terms 0.86 | 0.64 · terms 0.71 | 0.64 · terms 1 |
| all | 50 | 0.76 · terms 0.83 | 0.83 · terms 0.88 | 0.73 · terms 0.81 | 0.89 · terms 0.8 | 0.77 · terms 0.83 | 0.89 · terms 0.84 |

## Efficiency

| Metric | phase3-after | phase3-check2 | phase3-check |
|---|---|---|---|
| valid JSON, first try (D) | 100% | 100% | 99% |
| valid JSON, after repair/retry (D) | 100% | 100% | 100% |
| JSON requests: repaired / retried / failed (D) | 0 / 0 / 0 of 233 | 1 / 0 / 0 of 239 | 1 / 0 / 1 of 232 |
| output tokens/sec (all modes) | 41 | 52.1 | 50.6 |
| prompt tokens/sec (all modes) | 1886.5 | 2130 | 2037.8 |
| seconds/question A (mean · median) | 5.7 · 5.2 | 5.7 · 4.8 | 5.2 · 5 |
| seconds/question D (mean · median) | 22.5 · 20.2 | 20.8 · 19.2 | 21.1 · 20.3 |
| LLM calls/question (D) | 4.8 | 4.9 | 4.8 |
| errors | 0 | 0 | 0 |
| clarification requests (A · D) | 0 · 0 | 0 · 0 | 0 · 0 |
| generations cut at the token limit (all modes) | 0 | 5 | 3 |
| answers with looping text (A · D) | 0 · 0 | 0 · 0 | 0 · 0 |
| GPU memory before run (MB) | 5697 | 5037 | 5802 |
| peak GPU memory (MB, whole GPU) | 5744 | 5770 | 5823 |
| peak GPU memory above baseline (MB) | 47 | 733 | 21 |
| peak system RAM in use (GB) | 16.38 | 16.41 | 16.38 |
| lowest free RAM (GB) | 0.03 | 0 | 0.03 |
| peak Ollama RSS (GB) | 5.76 | 6.13 | 4.99 |
| models loaded: size GB, share on GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU | qwen2.5:7b 5.38 GB, 76% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU<br>embeddinggemma:latest 0.68 GB, 100% GPU | embeddinggemma:latest 0.68 GB, 100% GPU<br>qwen3.5:4b 3.27 GB, 100% GPU |

## Verdict changes in mode D: phase3-after → phase3-check2

8 improved, 4 regressed (of 50 questions in both runs)

| Change | Question | Category | Before | After | Answer path | Text |
|---|---|---|---|---|---|---|
| −1 | EV-07 | multi_hop_graph | correct | incorrect | grace | Who is the CFO of the company whose CEO is Lisa Su? |
| −0.5 | EV-11 | multi_hop_graph | correct | partial | grace | Which company is led by Gary Dickerson, and who is its CFO? |
| −0.5 | EV-28 | temporal | partial | incorrect | grace | Which director joined AMD's board according to its 2026 proxy statement? |
| −0.5 | EV-46 | mixed_text_visual | correct | partial | grace | What was NVIDIA's fiscal 2026 revenue, and which indices does its stock performa |
| +0.5 | EV-08 | multi_hop_graph | partial | correct | grace | Which company does Sanjay Mehrotra lead, and who is that company's CFO? |
| +0.5 | EV-24 | financial_metric | partial | correct | grace | How much did NVIDIA's revenue grow in fiscal 2026? |
| +0.5 | EV-26 | temporal | incorrect | partial | grace | Who was CEO of Intel in the earlier filing, and who is CEO now? |
| +0.5 | EV-30 | temporal | partial | correct | grace | Did NVIDIA's CEO change between its 2025 and 2026 10-K filings? |
| +0.5 | EV-43 | mixed_text_graph | partial | correct | grace | Who is Intel's current CEO, and what does Intel say about export controls? |
| +1 | EV-13 | cross_company | incorrect | correct | grace | Is there any overlap between the board members of NVIDIA and Intel? |
| +1 | EV-27 | temporal | incorrect | correct | grace | Who were Intel's interim co-CEOs before Lip-Bu Tan? |
| +1 | EV-29 | temporal | incorrect | correct | grace | Which new independent director did Intel appoint to its board in November 2025? |
