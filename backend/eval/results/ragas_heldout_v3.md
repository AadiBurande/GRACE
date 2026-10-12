# RAGAS metrics, heldout_v3 (reimplemented; judge qwen2.5:7b, temperature 0)

Computed by `scripts/compute_ragas.py` from the saved answers and contexts of: `20261007T193621Z_heldout_v3_phase4-seed42`.

Each cell: mean over runs of the run's mean (lowest–highest run), and the number of answers scored. Contexts shown to the judge: up to 8, 1500 characters each.

| Mode | Runs | Answers | faithfulness | answer relevancy | context precision |
|---|---|---|---|---|---|
| A | 1 | 50 | 0.76, n=50 | 0.76, n=50 | 0.56, n=50 |
| D | 1 | 50 | 0.72, n=48 | 0.74, n=50 | 0.58, n=48 |
