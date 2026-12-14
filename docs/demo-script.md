# Demo script (3 minutes) and rehearsal log

Written after running the whole flow for real in a browser against a real server (uvicorn, HydraDB backend, port 8772, free-tier `gemini-3.5-flash-lite`) on 2026-12-15. Everything below that has a number was measured in that rehearsal. Anything not measured says so.

## What to show, in one paragraph

Add three real articles about one story, ask a question, watch it, add one newer article, press Refresh, see the answer flip with the old and new answer side by side and the article that caused it, export the brief, and finish on the benchmark table with its honesty note.

## Recommended story (and what is weak about it)

Question: **Is Sam Altman the CEO of OpenAI?**

| Step | Article | How to add it |
| --- | --- | --- |
| Base 1 | https://techcrunch.com/2023/11/17/sam-altman-is-out-as-openais-ceo/ | paste the link |
| Base 2 | https://fortune.com/2023/11/18/how-did-openai-fire-sam-altman-greg-brockman-rogue-board/ | paste the link |
| Base 3 | https://techcrunch.com/2023/11/21/how-the-openai-fiasco-could-bolster-meta-and-the-open-ai-movement/ | paste the link |
| Newer article (the flip) | TechCrunch, "A timeline of Sam Altman's firing from OpenAI, and the fallout" (dataset date 2023-11-18, updated through Nov 21) | link first, then **Paste text instead** (see below) |

Result: base state answers **No** (he was fired), after the timeline article the watched question answers **Yes** ("OpenAI revealed that it and Altman have reached an agreement in principle for him to return as the company's CEO"). The flip happened 3 times out of 3 (see the reproducibility section).

Be straight about three things in the video or the write-up:

1. **The flip article is pasted text, not a live fetch.** Its URL (`https://techcrunch.com/2023/11/18/a-timeline-of-sam-altmans-firing-from-openai-and-the-fallout/`) now redirects through four dated URLs and ends in a 404, so the add-sources row fails with "The site answered with an error". That is a feature for the demo: it shows the failure row and the **Paste text instead** fallback. The text is the real article as saved in the MultiHop-RAG dataset (`python scripts/demo_article.py` writes it to `.cache/demo/paste.txt`). It is not invented and not a fixture we wrote, but say "the saved copy of the article, because the live page is gone".
2. **The new answer is a little ahead of the facts.** The article says OpenAI and Altman reached an agreement "in principle" for him to return. Yes is a fair reading of the article and a loose reading of reality (he was formally reinstated a day later). Say "agreement to return", not "he is back".
3. **The answer card shows no chain of facts** for this question ("No chain of facts to show for this answer"). We did not look for a question that does show a path in this rehearsal, so do not promise one on screen. If you want a path in the video, test a question first.

### Candidates that were tried and rejected

| Candidate | What happened | Verdict |
| --- | --- | --- |
| Engadget, 2023-11-30 (`https://www.engadget.com/how-openais-chatgpt-has-changed-the-world-in-just-a-year-140050053.html?src=rss`) | Flipped to Yes, but the answer text is "Yes, OpenAI CEO Sam Altman was fired from OpenAI, Inc [1, 3]": the article only says "OpenAI CEO Sam Altman" in passing. A flip that contradicts its own sentence. | Do not use |
| TechCrunch, 2023-12-18 (safety team) | Did not flip (earlier live check, D-129). | Do not use |
| Binance: base Verge 2023-10-12, flip TechCrunch 2023-11-21 (CZ steps down, Richard Teng new CEO) | The base answer was "Yes, CZ the CEO of Binance announced on Twitter that he intended to acquire FTX" (right, but from a throwaway line). After the flip article the model answered "Changpeng Zhao, the founder and CEO of Binance", so the article that says he steps down did not change the answer, and the check changed kind (yes/no to a name) which the watchlist reported as a change. Worse than Altman. | Do not use |

A text-only search of the 609-article corpus (no model) found only 12 articles that mention Altman, and after Nov 21 none says he is CEO again except in passing. The timeline article is the only one in the corpus that states his return.

## Before you press record: precompute checklist

The slow parts are the model calls (15 to 40 s each on the free tier, plus retries when the provider is busy). Do not record them cold.

1. **Record in the `demo` workspace.** The `my` workspace maps to the HydraDB namespace `user_my`, which already holds the Altman articles, the Engadget article and the Dec 18 article from earlier live checks. An ask there is answered from those old facts even when the app database lists no sources ("Yes, CEO Sam Altman", citing the Dec 18 article), so the "before" answer would not be the "before" answer. `config/workspaces.toml` now has a second writable workspace, id `demo`, name "Demo workspace", namespace `user_demo`. Pick **Demo workspace** in the workspace switcher. Its graph namespace has never been written to, so it starts empty; keep it that way until the recording (do not rehearse in it). Never delete anything from the shared HydraDB container.

   To rehearse, add a throwaway `[[workspace]]` entry with another id (for example `demo_rehearsal`) to a copy of the config, or run the rehearsal on `my`, and record in `demo`.
2. **Use a fresh app database for the recording**: point `THROUGHLINE_DB_PATH` at a new file, for example `THROUGHLINE_DB_PATH=.cache/record2.db` (a new name every time you start over; the file is created on first start). To reset the app side of `demo`, use a new file. The graph side cannot be reset from the app: if `user_demo` was written during a failed take, switch to a new workspace id instead of reusing it. The History list only shows asks since the server started, so restart the server just before recording.
3. **Rehearse the exact flow once, end to end**, with the same article text and the same question wording. The model replies are cached on disk by prompt (`.cache/llm/`), so a second pass over identical inputs is served from the cache. In our rehearsal the repeat took 6 s to add the three articles (0 model calls), 0.5 s for the ask (0 calls) and about 5 s for the watch, against 49 s and 18 s the first time. The cache only helps if the inputs are identical: same URLs, same pasted text, same date, same question text.
4. Check the quota: the meter in the left column and `GET /api/quota`. A full cold flow cost 5 to 11 real provider requests in the rehearsal (see timings). Keep at least 20 free.
5. Run `python scripts/demo_article.py` and keep `.cache/demo/paste.txt` open in an editor so you can copy it in one go. Set the date field to `2023-11-18` (the dataset date) and leave the link and title as the form prefills them.
6. Open `http://127.0.0.1:8772/`, pick the recording workspace, keep the browser at 1280 wide (the table on the Benchmark tab needs it).
7. Do one dry run of Export brief and make sure the download goes where you expect.
8. Leave the paywalled example ready: `https://www.nytimes.com/2023/11/20/technology/openai-sam-altman-microsoft.html` fails in about 2 seconds with "The site blocked us or asks for a login or subscription" and a Paste text instead button. It needs no model call.

## Minute by minute

Times are the target on the video, not what the app takes. The app is slower, see "Timings" and cut in editing.

**0:00 to 0:10, hook.** Say: "Analysts re-check the same questions every day and miss the article that changes the answer. Throughline watches them." Screen: the empty workspace with "Add sources to start".

**0:10 to 0:40, add sources.** Click the workspace box, paste the three links (one per line), click **Add sources**. Say what happens as the rows move from Waiting to Fetching to Reading to Ready: each row shows its cost ("0.30 calls, 2,424 tokens, $0.00; the stock pipeline would use about 12 calls"). Optionally add the NYT link to show the failure row. Real time: 12 to 49 s for the batch (one packed model call; two of five rehearsal runs hit three 503 retries first). Cut the wait in editing.

**0:40 to 1:10, ask.** Type "Is Sam Altman the CEO of OpenAI?" and click the Ask button. Show the card: the verdict pill No, "Citations checked: passed", the numbered source with its passage, and the cost line (2 calls, about 6.9k tokens, $0.00). Real time: 7 to 18 s. Drag the as-of slider once if you want; a date before the first article gives the "no article was published on or before" card with 0 calls. Click **Watch this question**; it turns into "Watching" (a few seconds, 0 to 1 model calls).

**1:10 to 1:50, watch it flip.** Paste the timeline URL into Add sources and add it: the row fails with "The site answered with an error" and shows **Paste text instead**. Click it (the link and title are prefilled), set the date to 2023-11-18, paste the text, click **Add text**. Say: "That page is gone from the site, so I paste the saved copy." Real time: 6 to 11 s. Open **Watchlist**, click **Refresh**, read the estimate ("re-asks 1 watched question and uses about 2 model calls"), click **Refresh now**. Real time: 8 to 15 s. The card turns to **Changed**: old answer No, new answer Yes, the sentence "The answer changed from 'no' to 'yes' after ... was added", and the **Caused by** line.

**1:50 to 2:15, brief.** Click **Export brief** on the changed item (a Markdown file downloads: question, old answer, new answer, source links, the cause). Open it in an editor for two seconds. Mention the **Print view** link next to it for a printable page. In the History list you can also tick several answers and export them as one brief.

**2:15 to 2:35, proof.** Open the **Benchmark** tab. Read the yellow note out loud, it is the point: "Partial run, 168 of 200 questions, graph 90 right and vector RAG 80, not statistically significant, not a claim that the graph beats vector RAG." Point at the Inference row (graph 41 of 55 against 32 of 55) as a lead worth checking, not a result.

**2:35 to 2:50, close.** Who pays: people who re-check the same questions on a schedule. Built on the free tier ($0.00 shown on every card). Every benchmark number can be re-derived with `make eval-replay`.

## Timings measured in the rehearsal (free tier, one user, no other load)

| Step | What it did | Time | Real provider requests |
| --- | --- | --- | --- |
| Add 3 article links (cold) | fetch, one packed extraction call, write to HydraDB | 12 s, 19 s, 49 s in three runs (the 49 s run and the first UI run each retried a 503 three times) | 1, 1, 4 |
| Add 3 article links (cache hit) | same text, same prompt | 6 s | 0 |
| Ask | retrieval about 3 to 7 s plus one or two answer calls | 18 s in the browser (2 calls), 1.8 to 8.6 s by API | 1 to 2 |
| Watch this question | first check, often the same prompt as the ask | under 1 s to 8 s | 0 to 1 |
| Add the newer article (paste) | extraction call and write | 6 to 11 s | 1 |
| Refresh (1 watched question) | re-ask once, then compare | 8 to 15 s | 1 (the estimate says about 2) |
| Export brief | built from stored rows | under 1 s | 0 |
| Benchmark tab | reads the committed results | under 1 s | 0 |
| Ask with an as-of date before the first article | nothing retrieved, abstain card | 0.3 s | 0 |

A full cold flow took about 90 to 150 s of waiting. The video should not show that waiting; the product prompt says "about 15 to 40 seconds" for an ask and that is the honest range for a busy minute. Suggestion: record each step separately and cut the waits, or speed them up 4x with a visible "sped up" label in the corner.

Two of the five add-sources runs hit three provider 503 responses (the provider says it is busy) before the call went through. Each retry counts as a request against the daily limit. The rehearsal used 35 real provider requests in all: 8 for run 1, 5 for run 2, 11 for run 3, 3 for the Engadget trial, 6 for the Binance trial and 2 for the namespace check.

## Reproducibility of the flip

Three full runs of the same flow, each in its own HydraDB namespace (`rehearsal`, `rehearsal2`, `rehearsal3`), runs 2 and 3 with an empty model-reply cache so every model call was real:

| Run | Base answer | After the timeline article | Flip |
| --- | --- | --- | --- |
| 1 (in the browser) | No ("fired ... the 501(c)(3) nonprofit that acts as the governing body for OpenAI [1]") | Yes ("OpenAI revealed that it and Altman have reached an agreement in principle for him to return as the company's CEO [1]") | yes |
| 2 (fresh cache) | No ("ousted as OpenAI's CEO [1, 2]") | Yes (same sentence as run 1) | yes |
| 3 (fresh cache) | No ("fired ... and step down as CEO [1]") | Yes (same sentence as run 1) | yes |

So the verdict flipped 3 of 3 times and the new answer text was word for word the same in all three. The old answer text was different every time (three different sentences, one of them mentions a 501(c)(3) nonprofit that has nothing to do with the question), and the number of cited sources varied (1 or 2). The model is not fully deterministic across fresh calls even at temperature 0, and the flip depends on the new answer, not the old wording, which is why the watchlist compares verdicts, not text. Three runs is a small sample; this shows the flip is stable on this story, not that it always will be.

The flip was tested only with the pasted text, because the live URL is gone. A live fetch of a flipping article was not tested.

## If something goes wrong

| What goes wrong | What you see | What to do |
| --- | --- | --- |
| Provider busy (503) | Add sources takes 40 to 60 s | Wait, it retries by itself. Cut it in editing. |
| Daily quota out | Rows say "Waiting for free quota" or the ask fails | Stop. Do not record. Use the cache (see precompute step 3) or wait for the reset (the meter shows the time). |
| A source fails | Failed row with a plain reason | Click **Retry** once, then **Paste text instead**. This is also the demo's own failure story. |
| The flip does not happen | The watch says "No change" | Check the new article is listed as Ready in Sources. If the new answer is still No, switch to the labelled fixture below. |
| The answer card says "The sources don't say" | Abstain card with related articles | Reword the question once; the abstain card is a good thing to show for 5 seconds anyway. |
| Server stops | Red banner "Cannot reach the Throughline server" | Restart the server, click **Retry** in the banner. Your question stays in the box. |
| Graph database down | Yellow banner about the knowledge graph | `bash scripts/hydradb_start.sh` (restarts the existing container, never recreates it). |

### Safest fallback: a fixture article, clearly labelled

If no real article flips the answer on the day, paste a short text you wrote yourself through **Paste text instead**, with a title that says it is a fixture, for example "FIXTURE (not a real article): OpenAI board reinstates Sam Altman as CEO", dated after the last base article. Say on screen: "This is a labelled fixture I wrote, because I wanted to show the mechanism." Never present it as a real article, and do not export a brief with it without keeping the word FIXTURE in the title (the brief prints titles). It does not exercise the fetcher, but it does exercise extraction, the graph write, the watch, the refresh and the old-versus-new view, which are the product.

## Known weaknesses to keep out of the "it always works" story

- The flip verdict is "Yes" on an agreement in principle; the answer is a step ahead of the facts.
- No chain of facts is shown for the Altman question.
- A watched question can flip because the model changes the answer's form (Yes/No to a name), not the facts. We saw it on the Binance trial. The watchlist then reports a change whose explanation reads "from 'yes' to 'changpeng zhao'". Not fixed (see D-159).
- The first answer on a fresh workspace is sometimes odd (run 1 mentions a 501(c)(3) nonprofit). Citations were checked and passed, but the sentence is not good.
- Free-tier latency (7 to 40 s per step) and 503 retries make the live flow slow; the video must cut or speed it up.
- Nothing here was measured on a second machine or with another provider key.
