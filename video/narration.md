# Narration, captions and on-screen labels

Voice: Kokoro-82M, voice `af_heart`, speed 0.95. The spoken column uses respellings for the voice; the caption column is what appears on screen.


## B1: Hook (cold open on the Changed card, then the empty Demo workspace)

- `b1a` spoken: Every analyst has a question they check again and again.
- `b1b` spoken: The risk is the one new article that quietly changes the answer.
- `b1c` spoken: Throughline watches those questions for you.

## B2: Add sources (three links, cost lines, a paywalled link)

- `b2a` spoken: Here's a story from November twenty twenty-three.
  - caption: Here's a story from November 2023.
- `b2b` spoken: I paste three article links into an empty workspace.
- `b2c` spoken: Each one is read once, and written into a knowledge graph on Hydra D-B, built with Self Graph.
  - caption: Each one is read once, and written into a knowledge graph on HydraDB, built with SelfGraph.
- `b2d` spoken: Every row shows its cost: under one model call, zero dollars.
- `b2e` spoken: If a link is paywalled, it says why, and lets me paste the text.

## B3: Ask and watch

- `b3a` spoken: Now I ask: is Sam Altman the C-E-O of OpenAI?
  - caption: Now I ask: is Sam Altman the CEO of OpenAI?
- `b3b` spoken: From these three articles, the answer is no. He had just been fired.
- `b3c` spoken: Every claim has a numbered source, checked against its passage.
- `b3d` spoken: I'll watch this question.

## B4: The flip (paste the saved copy, refresh, Changed card)

- `b4a` spoken: Then a newer article arrives.
- `b4b` spoken: Its live page is gone, so I paste the saved copy, dated November eighteenth.
- `b4b2` spoken: It goes through the same reading step as any link.
- `b4c` spoken: Now I refresh the watchlist.
- `b4c2` spoken: It tells me the cost first, then re-asks only the watched question.
- `b4d` spoken: The answer changed.
- `b4e` spoken: Before: no. After: yes.
- `b4f` spoken: The article reports an agreement in principle for him to return, and Throughline shows exactly which article caused the change.
- `b4g` spoken: You don't re-read everything. You're told what moved, and why.

## B5: Evidence brief export

- `b5a` spoken: One click exports an evidence brief: the question, the old and new answers, numbered sources with dates, and the article that changed it.

## B6: Feature montage (history, citations, cost, abstain, as-of date)

- `b6a0` spoken: Past answers reopen instantly, with no new call.
- `b6a` spoken: Every answer shows its numbered sources and its cost.
- `b6b` spoken: Ask something the sources don't cover, and it says so, instead of guessing.
- `b6c` spoken: Slide the date back to see what was known then.
- `b6d` spoken: Before the first article, it says there is nothing to answer from.

## B7: Benchmark (honest partial run)

- `b7a` spoken: Does it answer well? We tested it on a public multi-hop benchmark.
- `b7b` spoken: The free quota ran out at one hundred sixty-eight of two hundred questions.
- `b7c` spoken: The graph got ninety right, vector search eighty.
- `b7d` spoken: That gap is not statistically significant, so we don't claim a win.
- `b7e` spoken: On time-based questions, the graph lost by one.
- `b7f` spoken: Every number reruns from the repository.

## B8: End card

- `b8a` spoken: Throughline is for people who check the same questions every week.
- `b8b` spoken: It runs on free tiers, for zero dollars.
- `b8c` spoken: The code, the benchmark and the limits are on GitHub.

## On-screen labels (exact wording)

- (a) Waits shortened. Free tier, real time 7 to 40 s per step.
- (b) Saved copy of the original TechCrunch article (Nov 18, 2023). The live page now returns 404.
- (c) Nov 2023 story, replayed as new articles.
- (d) Partial run: 168 of 200 questions (free quota ran out). Graph 90, vector RAG 80. Not statistically significant (p = 0.15). Not a claim that graph beats vector RAG.
- (e) Measured on free tiers, one user. $0.00 spent.
- (f) Article reports an agreement in principle to return (Nov 21, 2023).
