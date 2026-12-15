# Committed results (copies)

These five files are copies of the committed results in `data/results/`, placed here so the
benchmark folder can be read on its own: `summary.md`, `summary.csv`, `settings.json`,
`not_run.txt`, `questions.csv`. The source of truth is `data/results/`, which the harness
(`python -m throughline.eval.runner`, `python -m throughline.eval.report`) writes to; if you rerun
the benchmark, copy the new files here again. `python benchmark/check_results.py` recomputes the
headline numbers from `questions.csv` and compares them with `summary.csv`.
