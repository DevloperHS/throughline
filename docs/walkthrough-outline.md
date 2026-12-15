# Technical walkthrough: outline (6 to 9 minutes)

Talking points for the technical walkthrough video: what was built, the challenges and how they were
resolved. This is an outline, not a script. The presenter speaks in his own words, on camera, with the
screen shared; nothing here is meant to be read aloud. Every number below comes from a file in this
repository, named in the evidence column of the table near the end, so it can be checked before
recording.

Requirement being met: a technical walkthrough of what was done, the challenges faced and how they
were resolved. Own voice, screen plus the presenter's face, uploaded to Loom or YouTube. No synthetic
voiceover.

Time budget (total 7 to 8 minutes, hard stop under 10):

| Part | Minutes |
| --- | --- |
| a. Intro | 0:30 |
| b. Architecture | 1:15 |
| c. Build timeline | 0:45 |
| d. Challenges and fixes | 2:30 |
| e. Live demo | 1:30 |
| f. What the benchmark shows | 0:45 |
| g. What is next, h. close | 0:45 |

## a. Intro (30 seconds)

Face to camera first, then screen.

- Who you are, one sentence.
- What: Throughline is a tool for people who keep re-checking the same news questions ("is X still the
  case?"). It builds a graph of dated facts from articles, answers with numbered sources, and
  re-asks a watched question when new articles arrive, so you can see an answer change and which
  article changed it.
- Why: a vector index returns passages that look alike and has no idea which report is newer.
  Dated facts can answer "as of this date".
- Constraint worth saying early: the whole thing was built on free tiers, $0 spend. That shapes
  every challenge below.

Screen: README top, the answer-card screenshot (`docs/img/desktop-answer.png`).

## b. Architecture on one slide (1 minute 15)

Show the "How it works" diagram in `README.md` (section "How it works"), then the repo tree in an
editor. Walk the diagram left to right, then point at the three places where HydraDB and SelfGraph are
used. Open each file and stay on it for a few seconds.

| What to say | File and line to show |
| --- | --- |
| One article goes into HydraDB as passages plus dated, quote-backed relations in a single `insert.text(...)` call, stamped with `event_time`, with `replace_source=True` | `src/throughline/graph/writer.py:247` (`graph.insert.text`). Longer relation lists spill into `insert.facts` for the same source at `writer.py:264` |
| Reads: `retrieve` with `numbered=True`, `as_of` and `known_at`, depth 3, budget 6,000 tokens. This is what makes "as of this date" work | `src/throughline/answer/pipeline.py:458` (options with `numbered`, `as_of`, `known_at`) and `pipeline.py:476` (`graph.retrieve`). The cutoff for dropping later sources is computed at `pipeline.py:409` |
| The model sees numbered evidence and cites by number. A word-level citation check runs on the answer; on failure it retries once, and a failed check is never hidden | `src/throughline/answer/pipeline.py:558` and `pipeline.py:575` (`graph.check_citations`) |
| Provenance recovery: on an as-of read SelfGraph can return a relation with no source id, so the app attributes it from the quote or the article | `src/throughline/graph/provenance.py:115` (`source_for_relation`), called at `pipeline.py:187` |
| Watch: stored verdict compared with the last good one; same kind of answer is compared by value | `src/throughline/answer/verdict.py:145` (`compare_verdicts`) |
| Opening a graph per workspace namespace | `src/throughline/graph/store.py:97` (`open_graph`) |

Also name the pieces: FastAPI app and one-page web UI (`src/throughline/api/`, `web/`), the one LLM
client with a disk cache and call ledger (`src/throughline/llm/`), the eval harness
(`src/throughline/eval/`), the `benchmark/` folder for reproduction.

Line numbers drift: open each anchor once before recording and fix them in this file if they moved.

## c. Build timeline in short steps (45 seconds)

Say it as a list; do not read dates. Source: `git log`, PR numbers in brackets.

1. 14 Dec: scaffold, spec and CI. Local HydraDB start script and round-trip check (#42). Provider limits
   read from AI Studio (#43). LLM client with cache and ledger (#44). SelfGraph pin and schema (#45).
2. 14 Dec: MultiHop-RAG corpus loader (#46), extractor (#47), graph writer (#48), the 609-article
   built-in ingest (#50), answer pipeline with numbered citations (#51).
3. 15 Dec: switch the answer model (#53), URL fetch (#54), API (#55), eval harness (#56), brief export
   (#57), web UI (#58), add-sources pipeline (#59), watchlist and as-of slider (#60).
4. 15 Dec: benchmark results and replay check (#61), extraction v3 rules and the 30-relation spot-check
   (#62), docs and limits ledger (#63), demo rehearsal fixes (#64), the review state for changed answer
   form (#65).

Screen: `git log --oneline` in a terminal, or the PR list.

## d. Challenges and how they were resolved (2 minutes 30 seconds)

Pick the six or seven you can tell best; the table further down covers all of them for the questions
afterwards. For each: the problem with the number, what you tried, what you changed.

1. **Free-tier limits shaped the design.** The first pinned answer model, Gemma 4 31B, allows 16K
   tokens a minute. Evidence could only be about 1.6K tokens, asks took 70 to 130 s, and 0 of 9
   answerable live questions were answered. Switched answers and the eval to `gemini-3.1-flash-lite`
   (250K tokens a minute): the same 12 questions ran with about 4.1K tokens in, a 14 s median per ask,
   and 3 answered. Cost of the switch: only 500 requests a day. (D-019, D-047; `docs/limits.md` row 1.)
2. **Extraction cost.** SelfGraph's stock extraction needs about four calls per 512-token chunk: an
   estimated 13,428 calls for 609 articles. We send one call per article, three articles packed per
   call: 213 real calls, 1.52M tokens in, 0.41M out, $0.00. Quotes are checked in code and bad
   relations dropped. (`data/results/ingest_builtin_summary.json`, `docs/limits.md` summary item 1.)
3. **What HydraDB and SelfGraph taught us.**
   - `insert.facts` stores relations but no passages, so a graph written that way has no text to cite.
     Using `insert.text(..., facts=...)` stores both. (`docs/selfgraph-notes.md`, the section on `insert.text`.)
   - As-of reads can return relations with no source id. Provenance recovery attributes them from the
     quote or the article body, and marks ambiguous matches. (`graph/provenance.py`.)
   - A SelfGraph `TypeError` in `_ops.resettle_endpoints` (datetime against int) failed 4 articles in
     the full ingest; the next resume run wrote them. Not fixed upstream and not filed; on a SQLite
     rebuild 2 of 609 articles stay unwritten. We pinned SelfGraph and made ingest resumable. (D-040.)
   - The container-recreate incident: removing and recreating the HydraDB container on a populated
     store made every write fail with a LocalFileSystem `PutMode::Update` error, while reads and
     `readyz` looked fine. Fixed by making the start script restart an existing container instead of
     recreating it. (D-036, #49.)
4. **The 503 "high demand" storm.** 74 "high demand" 503 retries in the 609-article ingest, 0 429s,
   about 589 s of waiting, 1,400 s wall over 4 runs. The stop rule is a ratio, not a count (D-039): stop when more than 80% of the last 30 attempts were 429/503, or when the
   remaining requests for the day would drop under 40; ingest is resumable. (D-039; `ingest/builtin.py:71`.)
5. **Quota exhaustion left the benchmark at 168 of 200.** The pinned model's 500 requests a day ran out
   because the day's budget was also spent on live checks of other work. Result: 32 unfinished
   questions. What we did: kept them visible as `not_run`, never filled them with another model, and
   excluded them from accuracy. Lesson: reserve the quota for the benchmark alone. (D-132, D-130.)
6. **A leaked API key.** The key was once saved into `.env.example` and committed by mistake. D-020 says the key must be rotated (confirm that you did it before saying so on camera), and CI now fails any PR where `.env.example` holds a value for a key other than the
   two non-secret settings (`secret-guard` job in `.github/workflows/ci.yml`). (D-020.) Say plainly
   that the key had to be rotated; do not show any key on screen.
7. **Extraction precision.** Hand-checked 30 random relations: strict precision 15/30 = 50%
   (Wilson 95%: 33% to 67%), lenient 25/30 = 83%. Causes: ANNOUNCED used as a catch-all verb, CEO_OF
   read as "leads" (198 of 327 CEO_OF quotes had no CEO wording), former roles stored as current, and
   dates. Rules v3 fixed the top three offline: 1,908 relations became 1,642. v3 applies to new sources
   only; the built-in graph stays on v2 so the published benchmark replays unchanged. v3 precision was
   not re-measured (no quota). (`docs/extraction-spot-check.md`, D-140 to D-146, D-145.)
8. **A false "Changed" flag.** A watched question flipped from "yes" to "changpeng zhao" because the
   model changed the answer's form, not because the facts moved. `compare_verdicts` now returns
   changed, same or not_comparable, and a not-comparable check is stored as `needs_review` instead of
   a change. (D-159 found it, D-170 fixed it, #65.)
9. **Honest benchmark reporting.** Graph 90 right, vector 80, on 168 paired questions: McNemar
   p=0.154. No win claim. The inference slice is p=0.049 but is one of four slices tested without
   correction. Temporal: graph loses by one question. Both systems abstain about half the time.
   (`docs/results.md`.)
10. **The weak flip.** The demo's "answer changes" story is real but thin: the flip article says OpenAI
    and Altman reached an agreement in principle for him to return, so "Yes" is a step ahead of the
    facts. Another candidate article did not flip it (D-129), and the live URL of the flip article is
    gone, so the demo uses a saved copy pasted in, labelled as a saved copy on screen. A fixture
    written by hand would also be labelled FIXTURE. (`docs/demo-script.md`, `docs/limits.md` row 17.)

Not to say unless you can back it up: a disk-full incident. `docs/limits.md` row 18 records that it is
not documented anywhere in the repository. Skip it or tell it only from your own memory.

## e. Live demo segments to screen-record (1 minute 30 seconds on video)

Full step list with timings and fallbacks: `docs/demo-script.md`. Record each step separately and cut
the waiting; free-tier calls take 7 to 40 s. Say "sped up" on screen where you speed up.

Setup: the hosted site (link pending, see `docs/submission-checklist.md`), or locally
`bash scripts/hydradb_start.sh`, `make ingest`, then `make app` and open http://127.0.0.1:8000. The
local HydraDB is on the screen share too, in a terminal tab. Record in the Demo workspace, with a fresh
app database (see the precompute checklist in `docs/demo-script.md`).

1. Add sources: paste the three OpenAI links; show each row's cost ("about 12 calls for the stock
   pipeline, 0.3 here").
2. Ask "Is Sam Altman the CEO of OpenAI?": show the verdict, "Citations checked: passed", the numbered
   source, the cost line. Drag the as-of slider once. Click Watch this question.
3. Add the newer article: its URL is dead, so show the failure row and "Paste text instead"; say it is a
   saved copy because the page is gone. Open Watchlist, Refresh now: the card turns to Changed with old
   and new answer and the article that caused it.
4. Export brief; open the Markdown for two seconds.
5. Benchmark tab: read the yellow note aloud (partial run, no claim).
6. Terminal: `python benchmark/check_results.py` prints the numbers and PASS.

## f. What the benchmark shows and does not show (45 seconds)

Shows: on 168 questions finished by both systems, graph 90 and vector 80 correct; graph led on
inference (41 against 32 of 55), tied on comparison, was one question behind on temporal; every number
re-derives from the committed rows and cache, with 0 provider calls (replay: 169 vector rows and 168
graph rows, 0 mismatches).

Does not show: that graph beats vector RAG. Partial sample (6.6% of the 2,556 questions), p=0.154, one
prompt, one pass, a free-tier model, and the baseline has no citation retry. Say "no claim" and mean it.

Screen: `benchmark/README.md` results table, then `docs/results.md` "What this shows and what it does
not".

## g. What is next (30 seconds)

From `docs/limits.md`, "What we would do next": finish the benchmark (the 32 questions, then all 2,556,
with the quota reserved); re-extract with v3 and re-measure precision on a fresh sample of 30 or more
plus recall; cut ask latency (HydraDB retrieval costs 3 to 7 s; a SQLite read copy was about 5 times
faster in D-048); sentence-aware chunks (a 512-token chunk holds the exact fact about 60% of the time,
D-049); report the SelfGraph TypeError upstream.

## h. Closing (15 seconds)

Repo link, `benchmark/` folder, the limits ledger. One sentence on what you learned. Stop.

## Rehearsal checklist

- [ ] Camera: face centred, eyes near the top third of the frame, window or lamp in front of you, not
  behind. Plain background. Phone on do-not-disturb.
- [ ] Loom: record "Screen + camera" with the camera bubble in a corner that does not cover the
  browser address bar or the terminal prompt. Record the full screen or the one window you need, 1080p.
- [ ] Mic check: record 10 seconds, play it back; use a headset or a close microphone; no fan noise.
- [ ] Own voice only; no synthetic or AI-generated voiceover, and no voiceover added in editing.
  Speak live over the screen.
- [ ] Show the repo (tree, the code anchors in section b) and the running app (section e), not only
  slides.
- [ ] Total length under 10 minutes; aim for 7 to 8. Time the rehearsal with a stopwatch.
- [ ] Start servers and fill the precompute list in `docs/demo-script.md` before pressing record;
  check the quota meter has at least 20 free requests.
- [ ] Close every tab and file that shows a key, `.env`, tokens, email or personal data. Do not open `.env`.
- [ ] Use only real numbers from the repo; if a figure is not on your screen or in the table below,
  do not quote it.
- [ ] Upload as Loom or YouTube (unlisted is fine), open the link signed out, check audio and face
  are both in the recording, then paste the link into `docs/submission-checklist.md`.

## Challenge -> evidence file -> one-sentence explanation

For judge questions. Paths are relative to the repository root.

| Challenge | Evidence file | One-sentence explanation |
| --- | --- | --- |
| Gemma 16K tokens a minute | `docs/DECISIONS.md` D-019, D-047; `docs/limits.md` row 1 | Evidence fit only about 1.6K tokens and 0 of 9 answerable questions were answered, so answers and the eval moved to gemini-3.1-flash-lite (14 s median per ask). |
| 500 requests a day | `docs/limits.md` row 2; `docs/SPEC.md` section 3 | It shaped everything: one packed extraction call, a 200-question sample plus a 30-question dev draw, and a cache so reruns cost nothing. |
| Extraction cost | `data/results/ingest_builtin_summary.json` | 213 real calls for 609 articles against an estimated 13,428 for the stock pipeline, at $0.00. |
| insert.facts has no passages | `docs/selfgraph-notes.md`; `src/throughline/graph/writer.py:247` | Writing facts alone leaves nothing to quote, so each article goes in through insert.text with its facts attached. |
| As-of reads lose source ids | `src/throughline/graph/provenance.py` | The app recovers the source from the quote or the article and marks ambiguous matches, so as-of answers still cite. |
| Rewrite TypeError | `docs/DECISIONS.md` D-040; `docs/limits.md` row 7 | A SelfGraph datetime-versus-int error failed 4 articles; resume wrote them, 2 of 609 stay unwritten on SQLite, and it is not reported upstream. |
| Container recreate incident | `docs/DECISIONS.md` D-036; `scripts/hydradb_start.sh` | Recreating the container on a populated store made every write fail while reads looked fine, so the script now restarts the existing container. |
| 503 storm | `docs/DECISIONS.md` D-039; `data/results/ingest_builtin_summary.json` | 74 "high demand" retries cost about 589 s, so the stop rule is a ratio (more than 80% of the last 30 attempts) and ingest resumes. |
| 168 of 200 | `docs/results.md`; `data/results/not_run.txt`; `docs/DECISIONS.md` D-132 | The daily quota ran out, the 32 questions stay marked not_run and were not filled by another model, and the lesson is to reserve quota for the benchmark. |
| Leaked key | `docs/DECISIONS.md` D-020; `.github/workflows/ci.yml` | A key was committed in `.env.example`, D-020 says it must be rotated (confirm you did), and the secret-guard job now fails any PR that puts a value there. |
| Extraction precision | `docs/extraction-spot-check.md` | On 30 hand-checked relations strict precision is 50% and lenient 83%; the causes were catch-all verbs, CEO_OF wording, former roles and dates. |
| v3 rules | `docs/DECISIONS.md` D-140 to D-146; `docs/limits.md` rows 9 and 10 | v3 cut 1,908 relations to 1,642 offline for new sources only, and the built-in graph stays on v2 so the benchmark replays unchanged. |
| False Changed flag | `docs/DECISIONS.md` D-159, D-170 | A change of answer form (yes/no to a name) is now "needs review", not "Changed". |
| No win claim | `docs/results.md` | 90 against 80 on 168 questions has McNemar p=0.154, so the difference may be noise. |
| Weak flip and the saved copy | `docs/demo-script.md`; `docs/limits.md` row 17 | The flip is real but rests on an "agreement in principle" article whose URL is gone, so the demo pastes a saved copy and says so. |
| Replay without the model | `scripts/verify_replay.py`; `benchmark/README.md` | Every recorded answer re-derives from the cache with all providers blocked: 169 vector rows and 168 graph rows, 0 calls, 0 mismatches. |
| Open gap | `docs/results.md` end; `benchmark/README.md` "Known gaps" | A replay against a HydraDB freshly built by `make ingest` has not been verified. |
