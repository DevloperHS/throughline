# What visitors see on the hosted copy

With no key, the hosted copy answers the four example questions of the built-in workspace from `cache/demo/`: real model replies stored once, found again by hashing the same prompt, so a visit makes 0 provider calls. The card's cost footer says "Replayed answer from the shipped cache". Built by `python scripts/build_demo_cache.py --graph <graph.sqlite>` on 2026-12-15 against the SQLite graph the container builds (606 of 609 articles written; the same 3 articles fail on every backend, D-040). Model `gemini-3.5-flash-lite`. Checked in-process in hosted mode with no keys (TestClient over that graph): all four replay with `calls: 0` and the tag "Replayed answer from the shipped cache".

## How the examples were chosen (D-210)

The first version of this page (3 calls) showed two abstains and one weakly cited answer, because the three examples were drawn at random by a seed. They are now picked, not tuned. No prompt, retrieval setting or code was changed to make an example pass.

- Candidate pool: MultiHop-RAG questions the graph already answered correctly and without abstaining in `data/results/questions.csv`, of the types comparison, inference and temporal. No question under 160 characters qualified (the shortest was 187), so the 160-character preference could not be applied. Plus one hand-written question about the same story and one off-topic question.
- An offline pass (no model call) checked that the gold evidence articles are in the retrieved context of each candidate. Then **10 real calls** to `gemini-3.5-flash-lite` (the only model used, nothing else) ran the real ask pipeline against the SQLite graph. An answer that needs a second call because the first citation check failed counts 2.
- Kept: non-abstaining, citation check passed, and the cited passages (read by hand) support the sentence.

## The four examples

| # | Type | Calls | Tokens in / out | First-run time |
|---|---|---|---|---|
| 1 | inference (dataset #2) | 2 (citation retry) | 7,345 / 70 | 3.6 s |
| 2 | comparison (dataset #442) | 1 | 4,143 / 51 | 10.9 s |
| 3 | story (hand-written) | 2 (citation retry) | 8,445 / 42 | 7.1 s |
| 4 | off-topic (hand-written) | 1 | 3,762 / 3 | 3.1 s |

Replays cost 0 calls. Total of the shipped replies: 6 real calls. Four more went to candidates that were rejected (below).

**1. Inference.** "Who is the figure associated with generative AI technology whose departure from OpenAI was considered shocking according to Fortune, and is also the subject of a prevailing theory suggesting a lack of full truthfulness with the board as reported by TechCrunch?" Answer: "Sam Altman, as his departure follows a deliberative review process by the board, which concluded that he was not consistently candid in his communications with the board [1, 2]." Gold: Sam Altman (matches). Sources: TechCrunch 2023-11-17 "Sam Altman ousted as OpenAI's CEO" and TechCrunch 2023-11-18 "WTF is going on at OpenAI? We have theories". Verdict: both passages quote the board's "not consistently candid" wording and say he was ousted, so the sentence is supported. The Fortune half of the question ("shocking") is not cited; the name is right and the evidence for it is there, but the answer does not show the Fortune link.

**2. Comparison.** "Does the 'Fortune' article suggest that Sam Altman's prominence in the AI field is due to the impact of ChatGPT, while the 'TechCrunch' article implies a discrepancy in Altman's communication with the board, without attributing his prominence to ChatGPT?" Answer: "Yes, in the year since Altman catapulted ChatGPT to global fame, he has become Silicon Valley's sought-after voice on the promise and potential dangers of artificial intelligence [4]. Altman was not consistently candid in his communications with the board [1]." Gold: Yes (matches). Sources: Fortune 2023-11-18 "OpenAI's ex-chairman accuses board of going rogue in firing Altman..." [4] and TechCrunch 2023-11-17 "Sam Altman ousted as OpenAI's CEO" [1]. Verdict: each sentence is in its cited passage (the Fortune text says "In the year since Altman catapulted ChatGPT to global fame..."; the TechCrunch text has the board's wording). The "without attributing his prominence to ChatGPT" part of the question is not checked by the answer; it supports the Yes by giving both halves.

**3. Story (hand-written, not from the dataset, no gold answer).** "Why did OpenAI's board fire Sam Altman in November 2023?" Answer: "Altman wasn't consistently candid in his communications with other board members [1]." Source: TechCrunch 2023-11-17 "Sam Altman ousted as OpenAI's CEO", which states the board's review "concluded that Altman 'wasn't consistently candid in his communications' with other board members". Verdict: supported, and it is the board's stated reason, not a claim about the underlying cause. A brief answer by design.

**4. "The sources don't say" (hand-written, off-topic).** "What is the best recipe for sourdough bread?" Answer: "Insufficient information in these sources." The card is the dashed grey abstain card, lists the missing term (sourdough) and three loosely related articles (Walmart deals, Kelce tweets, a fantasy-football column), which are retrieval neighbours and not evidence. This is the honest abstain on purpose: the corpus is news from 2023-09 to 2023-12 and has nothing on baking. It is not a miss.

## Rejected candidates

| Candidate | Result | Why not shipped |
|---|---|---|
| Dataset #1500 (inference, Google, The Age and TechCrunch) | Answered "Google, because some critics contend that Google uses semantic keyword matching ... and maintains that Google manipulates Search to maximise ad revenue [2, 5]"; 2 calls | Right name (gold Google), but both citations are the same Age article, the TechCrunch half is not cited, and the sentence stitches two phrases. Weakly cited. |
| Dataset #3 (comparison, Rainforest/Epoch Times) | Abstained, 1 call | Abstain |
| Dataset #1296 (temporal, Carter-Vickers before or after) | Abstained, 1 call | Abstain |

The previous Starz/Synapse temporal example was not re-run. Result: **no temporal example ships**: the shipped set covers inference, comparison, a hand-written story question and an abstain. The one temporal candidate tried (#1296) abstained.

## Reading it honestly

- These answers are correct and cited, but all four rest on one story, which is the one the demo flip uses, and two of the three answers use the same two TechCrunch sentences. They show the card, the citations and the replay; they are not evidence about accuracy. The benchmark (README) is that evidence, and it ran on HydraDB.
- The sample was small: 7 questions were run to find these. Of the 6 on-topic ones, 3 qualified and 3 did not (two abstained, one weakly cited), even though all six were questions the graph had answered correctly in the benchmark run (model and prompt state differ between runs). Do not read the four as the typical result.
- Every other question needs a key (the visitor's own, or the owner's capped demo key).
