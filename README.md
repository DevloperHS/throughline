# Throughline

Point it at the news sources you follow, ask questions, and **watch** the ones that matter. When a new article changes an answer, Throughline flags it, shows old versus new, and names the article that caused the change. Every answer shows the chain of connections behind it and numbered citations, and it says "Insufficient information in these sources" instead of guessing. Any answer exports as a dated evidence brief.

Built for the Prove It HydraDB Hackathon (deadline Dec 15, 2026, 9:00 AM IST). Runs on free tiers only: $0.

- Product requirements: [docs/prd.md](docs/prd.md)
- Spec: [docs/SPEC.md](docs/SPEC.md)
- Requirements matrix: [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md)
- Roadmap and dependencies: [docs/ROADMAP.md](docs/ROADMAP.md)
- Decisions: [docs/DECISIONS.md](docs/DECISIONS.md)
- How to work here: [AGENTS.md](AGENTS.md)

## Status

Scaffold only. Setup, run and eval instructions land with issue #35.

## Develop

```
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
make lint
make test
```

Licensed under Apache-2.0.
