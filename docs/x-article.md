# DRAFT for the owner to edit and post. Nothing is posted by tooling.

Replace `[repo link]` and `[demo link]` before posting. Every number below comes from files in the repository; check them again if the results are re-run.

---

# The answer was No. One article later it was Yes.

I asked Throughline a simple question: "Is Sam Altman the CEO of OpenAI?"

I had given it three articles from the week OpenAI's board removed him. It answered No. The board had ousted him, and it cited the 21 November TechCrunch article as its source. For those three articles, that is the right answer: they stop before his return on 22 November.

I marked the question as watched and added another article, the saved copy of TechCrunch's timeline of Altman's firing (dated 18 November in the dataset; the live page is gone, so I pasted the text). I refreshed. The answer changed to Yes, resting on an "agreement in principle" for his return. Throughline showed the old answer and the new one side by side and named that article as the cause.

I should be straight about that second article. It is not a report announcing his return. It calls him CEO in passing, and the Yes rests on those passing mentions. We say so in the demo. I also added a different, later article from 18 December, and the answer correctly stayed No. The wording changed, the verdict did not, and Throughline did not report a change.

That is the product: questions you care about, and a flag when a new article changes the answer, naming the article.

## Why this is hard with plain search

Most question-answering over documents splits text into chunks, finds the chunks most similar to the question and gives them to a model. That works when one passage holds the answer. It does not know which report is newer, whether a fact was replaced, or how two articles connect.

Throughline stores each article as passages plus short dated facts, such as "A is CEO of B", each with the quote that supports it. The graph lives in HydraDB and is written through SelfGraph. A newer fact supersedes an older one, and the older one stays in the history. That allows two things a chunk index cannot easily do: answer as of a chosen date, and notice that an answer changed.

Every answer shows the path through the graph and numbered citations, and a word-level check rejects an answer whose citations do not match. When the sources do not say, the answer is "Insufficient information in these sources".

## Built for $0

- Building the graph for 609 articles took 213 LLM calls, 1.52 million tokens in and 0.41 million out. Spend: $0.00.
- SelfGraph's stock extraction, four calls per 512-token chunk, would have needed an estimated 13,428 calls. We send one call per article, three articles at a time.
- HydraDB runs in local Docker, spaCy and the baseline's embeddings run locally, and the model is the Gemini free tier. No card.

The free tier was not painless. The model we pinned for the benchmark allows 500 requests a day. During ingestion the provider answered "high demand" 74 times. The first model we tried could take only 16K tokens a minute, which left room for about 1.6K tokens of evidence per question; it answered none of nine answerable test questions. We switched models and recorded each limit, with its measurement, in a ledger in the repository.

## The benchmark, including where it loses

We compared the graph pipeline with a plain vector-RAG baseline on MultiHop-RAG, using the same model, prompt and settings for both. Only retrieval differs.

The run is partial. The daily quota ran out, so 168 of the 200 sampled questions were completed by both systems. On those, the graph got 90 right and the baseline 80. That difference is not statistically significant (exact McNemar test, p=0.154). We do not claim Throughline beats vector RAG.

By question type:

- Inference: graph 41 of 55, vector 32. The only slice with a p-value under 0.05 (0.049), and it is one of four slices tested without correction. A lead to check, not a finding.
- Comparison: 17 against 16. A tie.
- Temporal: graph 11, vector 12 of 37. The graph loses by one question, and temporal questions are the case a versioned graph was supposed to help.
- Null questions (the answer is "not in the sources"): graph 21 of 21, vector 20 of 21. Both systems abstain on about half of all questions, so a perfect null score comes with many abstains on questions that did have answers.

Other caveats: MultiHop-RAG has no official train and test split, so we used a seeded sample and tuned only on a separate 30-question draw. The graph pipeline retries once on a failed citation check; the baseline does not. The graph is also slower: 11.86 seconds at the median against 4.11, mostly HydraDB reads.

Extraction is the weakest part. We judged 30 extracted relations by hand against their quotes: 50% fully correct, 83% correct or partly correct. The sample is small. We wrote fixes for the worst cases, such as treating "former CEO" as a current job, but they apply only to newly added sources, so the published benchmark still describes the original graph.

## What is next

Run the missing 32 questions and then the full 2,556 on a fresh quota day. Re-extract with the improved rules and measure precision and recall properly. Cut answer latency. RSS and Atom feed input is not built yet.

The model replies behind the benchmark are committed. Replaying them with every provider call blocked reproduced the results: 0 calls, 0 mismatches.

Repo: [repo link]
Demo: [demo link]
