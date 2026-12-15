# Submission checklist

The five stated requirements, the evidence in this repository, the status and the owner action. Status
is as of this file's last commit; "pending" means it does not exist yet, "done" means the file or
command is in the repository and was checked.

| # | Requirement | Evidence | Status | Owner action |
| --- | --- | --- | --- | --- |
| 1 | Deployed site | Link: **pending** (no hosted deployment is recorded in the repository). Local run: `make app`, README Quickstart | Pending | Deploy on Render (free web service; Hugging Face Docker Spaces need PRO, so not free; steps in `docs/deploy.md`), open the link signed out, paste the URL here and in the README |
| 2 | A folder inside the repo with the benchmark harness for reproduction | [`benchmark/`](../benchmark/): README, `run_replay`, `run_sample`, `run_full` (`.sh` and `.ps1`), `check_results.py`, `results/` (copies of `data/results/`). The harness code stays in `src/throughline/eval/` | Done. The folder is committed; `python benchmark/check_results.py` prints PASS. The replay (level A) was verified before on a clean clone, but not re-run for this folder; replay against a fresh `make ingest` HydraDB is still unverified | Optional: run `benchmark/run_replay.*` once on your machine; run level B on a fresh quota day to finish the 32 questions |
| 3 | Technical walkthrough video: what was done, challenges and how they were resolved; own voice, screen plus the presenter's face (Loom or YouTube) | Outline: [`docs/walkthrough-outline.md`](walkthrough-outline.md) (talking points, demo segments, rehearsal checklist, challenge-to-evidence table) | Outline done. Video **not recorded** | Record it in your own voice with camera on, under 10 minutes; upload; put the link here |
| 4 | Launch video for social media | `video/throughline-demo.mp4`: **not in the repository** at this commit (no `video/` folder). Demo steps: [`docs/demo-script.md`](demo-script.md). Post draft: [`docs/x-article.md`](x-article.md) | Pending | Add the file, or link where it is hosted. An AI voice is acceptable for this video; the ban on AI voiceover applies to the walkthrough only |
| 5 | Repository is open source | `LICENSE` (Apache-2.0), `NOTICE` (third-party data: MultiHop-RAG under ODC-By 1.0, articles remain the publishers' copyright). Repository `DevloperHS/throughline` | License files done. Visibility: not checked here | Make the repository public (below) and confirm |

## Steps to flip the repository to public

1. Before flipping: confirm no secret is in the history (`.env.example` once held a key, D-020; confirm
   the key was rotated), and that `.env` and `data/raw/` are not committed (both are in `.gitignore`).
2. GitHub, repository Settings, General, "Danger Zone", "Change repository visibility", choose Public,
   type the repository name to confirm. Or: `gh repo edit DevloperHS/throughline --visibility public --accept-visibility-change-consequences`.
3. Open the repository in a private window to confirm it loads without signing in, and that CI is green
   on `main`.
4. Update the placeholder links in this file, the README and the write-up with the final URLs.

## Before submitting

- [ ] Deployed site link works signed out (1)
- [ ] `benchmark/` folder present, `python benchmark/check_results.py` prints PASS (2)
- [ ] Walkthrough video recorded in own voice with face and screen, link added (3)
- [ ] Launch video file or link added (4)
- [ ] Repository public, Apache-2.0 `LICENSE` and `NOTICE` visible (5)
- [ ] State the partial benchmark honestly wherever it is quoted: 168 of 200 questions, graph 90 and
  vector 80, p=0.154, no claim over vector RAG
