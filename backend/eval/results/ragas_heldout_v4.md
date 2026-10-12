# RAGAS metrics, heldout_v4 (reimplemented; judge qwen2.5:7b, temperature 0)

Computed by `scripts/compute_ragas.py` from the saved answers and contexts of: `20261012T125746Z_heldout_v4_step5-seed42`, `20261012T131250Z_heldout_v4_step5-seed43`, `20261012T133026Z_heldout_v4_step5-seed44`.

Each cell: mean over runs of the run's mean (lowest–highest run), and the number of answers scored. Contexts shown to the judge: up to 8, 1500 characters each.

| Mode | Runs | Answers | faithfulness | answer relevancy | context precision |
|---|---|---|---|---|---|
| A | 3 | 90 | 0.79 (0.78–0.80), n=90 | 0.85 (0.85–0.86), n=90 | 0.50 (0.50–0.50), n=90 |
| D | 3 | 90 | 0.83 (0.82–0.83), n=90 | 0.83 (0.81–0.84), n=90 | 0.73 (0.71–0.76), n=90 |
