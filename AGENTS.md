# Working on Throughline

Read in this order before changing anything:
1. `docs/DECISIONS.md`: what we decided and why. Append-only.
2. `docs/SPEC.md`: what we are building.
3. `docs/REQUIREMENTS.md`: every requirement ID and how it is verified.
4. `docs/ROADMAP.md`: order, dependencies, cut list.
5. Your issue: owned paths, depends-on, done-when.

Rules:
- One issue per branch: `<type>/<issue#>-<slug>`, for example `feat/4-llm-client`. One PR per issue. Squash merge after CI is green. The PR body starts with `Closes #<n>`.
- Do not start an issue before its dependencies are merged. Touch only the paths the issue owns.
- Conventional Commits: `feat(ingest): ...`, `fix(answer): ...`, `test: ...`, `docs: ...`, `ci: ...`, `chore: ...`.
- Every LLM call goes through `throughline.llm.client.complete()`. No other code touches a provider.
- Changing a prompt under `src/throughline/prompts/`, a file in `config/`, or `data/sample_ids.json` needs a line in `docs/DECISIONS.md` or `CHANGELOG.md` in the same PR (CI enforces this).
- Made a choice someone would ask about later? Add a `D-0xx` row to `docs/DECISIONS.md` in the same PR.
- Update the Status column in `docs/REQUIREMENTS.md` for the IDs your PR proves, with the verify output in the PR body.
- Nothing paid, no card. Anything that needs one is a fallback only with the owner's explicit ok.
- No secrets in the repo. API keys live in `.env` (gitignored). `.env.example` lists the names.
- CI never calls a real provider: tests use the scripted fake LLM.
- No AI attribution lines in commits, PRs or files.
- Copy code only from MIT, Apache or BSD sources; add it to `NOTICE`.
