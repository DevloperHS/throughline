# Throughline: submission write-up

## What it is

Throughline is a tool for people who follow the news and keep a list of questions they re-check by hand: is this still true, who is linked to whom, did anything change since last week. You give it sources (URLs, or pasted text), ask a question, and get an answer with the chain of connections behind it and numbered citations. If the sources do not say, it says so. You can mark a question as watched. When a new article changes the answer, Throughline shows the old answer beside the new one and names the article that caused it. Any answer exports as a dated evidence brief.

It is built on HydraDB through SelfGraph. Each article becomes passages plus short dated facts ("A is CEO of B") with the quote that supports each one. Facts are versioned: a newer fact supersedes an older one, and the older one stays in the history. That is what makes "as of this date" questions and "the answer changed" alerts possible.

## How it uses HydraDB and SelfGraph

HydraDB (a local Docker node) stores the graph, one namespace per workspace. SelfGraph writes the passages and facts, supersedes older facts, retrieves evidence and supports reads as of a date. It is pinned to a commit because the released package lacked the SQLite store we use for tests.

## What we proved

- **The whole loop runs live.** On three real articles about the OpenAI board story, adding them took one extraction call and the question "Is Sam Altman the CEO of OpenAI?" was answered "No", with the 21 November article as the source. Adding the saved copy of the TechCrunch timeline article (dataset date 18 November; the live page is gone, so it goes in as pasted text) flipped the watched answer to "Yes", and the card named the article. The Yes rests on an "agreement in principle" for him to return, not an article announcing that he returned, so the demo says that.
- **It is cheap to build.** The 609-article graph took 213 LLM calls, 1.52M tokens in and 0.41M out, spend $0.00. The stock SelfGraph extraction would have needed an estimated 13,428 calls.
- **Every number can be re-derived.** The committed model replies replay both systems with every provider call blocked: 0 calls, 0 mismatches on a clean clone.

## What we did not prove

- **We do not claim to beat vector RAG.** The benchmark is MultiHop-RAG, a seeded 200-question sample. The pinned free model allows 500 requests a day, the quota ran out, and 168 questions were completed by both systems. On those, graph got 90 right and the vector baseline 80. That is not statistically significant (exact McNemar p=0.154).
- **Where the graph loses or ties.** Inference: graph 41 against 32 of 55 (p=0.049, one of four slices tested without correction, so a lead to check, not a finding). Comparison: 17 against 16, a tie. Temporal: graph 11 against vector 12 of 37, graph behind by one. Both systems abstain on about half of all questions (51.8% and 54.4%), so the perfect null score comes with many abstains on answerable questions.
- **There is no official split.** MultiHop-RAG has no train and test partition. We tuned only on a separate 30-question draw. The full 2,556-question set was not run. The graph pipeline also retries once on a failed citation check; the baseline does not.
- **Extraction is imperfect.** On 30 hand-judged relations, strict precision is 50% and lenient 83% (small sample). Fixes exist for new sources only; the built-in graph is frozen so it matches the published benchmark.
- **Speed.** Graph answers take 11.86 s at the median against 4.11 s for vector, mostly HydraDB reads.
- **Not built.** RSS and Atom feed input.

## Built for $0

Gemini free tier (Flash-Lite models), local HydraDB, local spaCy and local embeddings for the baseline, SQLite for app state. No card. The app shows $0.00 on every answer. The limits we hit, with measurements and what we did and did not fix, are in [limits.md](limits.md).

## What is next

Finish the benchmark on fresh quota; re-extract with the improved prompt and re-measure precision and recall; cut answer latency; give the baseline the same citation retry.

## Go-to-market (a plan, not something we have done)

None of this has been tested with customers: no interviews, no pricing study.

**Who it is for.** People with a standing list of questions about the news: communications and PR leads tracking what is reported about their company or a competitor; investigators and OSINT researchers who need to show which report said what; competitive-intelligence analysts; risk and compliance analysts who need a defensible record of what was known on a given date.

**Why they would come back.** A watched question is a standing job that never finishes. Each new article is a reason to re-check, and the "answer changed, because of this article" alert replaces re-reading. The wedge is trust: every answer shows its path and sources, and refuses to guess.

**How they might find it.** The open-source repo and demo video; posts for PR, investigations and OSINT communities showing the changed-answer story; the benchmark report with its losses.

**What a first paid version would add.** RSS and Atom feeds (not built) and pages that need a login or JavaScript; scheduled refresh with alerts (today refresh is manual); shared team workspaces; a stronger model with re-measured accuracy; hosting, so users do not run Docker. A monthly per-seat subscription is the hypothesis; no price is claimed.
