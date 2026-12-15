# What visitors see on the hosted copy

With no key, the hosted copy answers the three example questions of the built-in workspace from `cache/demo/`: real model replies stored once, found again by hashing the same prompt, so a visit makes 0 provider calls. The card's cost footer says "Replayed answer from the shipped cache". Built by `python scripts/build_demo_cache.py --graph <graph.sqlite>` on 2026-12-15 against the SQLite graph the container builds (606 of 609 articles written; the same 3 articles fail on every backend, D-040). Model `gemini-3.5-flash-lite`, 3 real calls of the 12 allowed, nothing tuned afterwards. Checked in a container started with no keys: all three replay with `calls: 0`.

The model was never asked to be impressed: two of the three examples **abstain**, and that is what visitors see.

| # | Type | Question (short) | Result | Gold answer | Cost (tokens in / out, first run) |
|---|---|---|---|---|---|
| 1 | comparison | TechCrunch on Israel's tech employees vs GitLab's workforce reduction: different scale of impact? | Abstains: "Insufficient information in these sources." The card lists 3 related TechCrunch articles | Yes | 4,667 / 3, 5.9 s |
| 2 | inference | Organization founded in late 2015, reported on by The Age, also in a TechCrunch article on GPT-4 with vision | Abstains: "Insufficient information in these sources." The card lists 3 related articles | OpenAI | 4,355 / 3, 2.3 s |
| 3 | temporal | Starz layoffs (Sep 28, 2023) vs Synapse (Oct 8, 2023): larger or smaller percentage? | Answers: "Starz is laying off more than 10% of its staff [2]. Synapse confirmed October 6 that it had laid off 86 people, about 40% of the a16z-backed fintech company [3]." Citation check passed; both citations point at TechCrunch's "A comprehensive list of 2023 tech layoffs" (2023-09-28) | Larger | 3,734 / 51, 2.7 s |

Reading it honestly:

- Example 3 gives the facts that make the gold answer ("Larger", 40% against more than 10%), but it does not state "larger" and it cites a list article dated Sep 28 for a Synapse figure from Oct 6 (the list page is updated over time). It is a correct-looking answer with a weak citation, not a clean win.
- Examples 1 and 2 are misses on this backend: the evidence the model saw did not contain the comparison or the founding year. We do not claim the graph answers them. The benchmark (README) is the evidence about accuracy, and it ran on HydraDB.
- Every other question needs a key (the visitor's own, or the owner's capped demo key).
