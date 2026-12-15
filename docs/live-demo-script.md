# Live demo script (about 3 minutes, on the deployed site)

Site: https://throughline-ujsj.onrender.com

Story: the Australia Post data breach (Dec 8 to 9, 2026). One question starts as "the sources don't say" and, after a newer article is added and Refresh is pressed, becomes "Yes". The app names the article that caused the change.

Use the lines as a guide, not word for word. Look at the screen and talk about what you are clicking.

## What was tested, and what was not

- Tested on the live site (Dec 15, 2026, with a real Gemini key saved in the browser, `gemini-3.5-flash-lite`): ITWire article only, the question showed "The sources don't say". After pressing **Watch this question**, adding the SBS article and pressing **Refresh**, the watchlist showed **Changed**: old answer "The sources don't say", new answer "Yes, delivery instructions were among the customer data accessed in the Australia Post breach", with the SBS article named as the cause.
- The **Watch this question** button on a "sources don't say" card only exists since PR #75. It shows only in your own workspace, never on the built-in news set, and not when an as-of date is set.
- A model call can fail once with "The model could not read this article just now" when Google is busy. The row shows **Retry**. Click it and say so ("free tier, so it hiccups sometimes"). It worked on the second try.
- Real waits on the live site: adding a link 10 to 40 seconds, an answer 5 to 35 seconds, a refresh about 30 seconds. Cut or speed up the waits in editing and say so on screen.
- Both links returned the page from the live host. BleepingComputer and eSecurityPlanet block automated fetching, so do not use them. If a link fails, use **Paste text instead** with the article text and the date 2026-12-09, and say so on screen.
- The model's wording changes a little from run to run. The change from "the sources don't say" to "Yes" held.

## Links

| When | Link | Role |
| --- | --- | --- |
| Start | https://itwire.com/business-it-news/security/australia-post-hack-delivers-five-million-customers-details-to-cyber-criminals-in-the-middle-of-the-christmas-parcel-rush | Base article, 2026-12-09. Does not mention delivery instructions. |
| After Watch | https://www.sbs.com.au/news/article/australia-post-data-breach-delivery-instructions-risks/ktu76gkif | The article that flips the answer, 2026-12-09. Says delivery instructions were accessed. |
| Optional | https://www.sbs.com.au/news/article/australia-post-cyber-attack-data-breach-what-to-know/z1y3j1qj8 | Same day. Names, addresses, phone numbers, emails and delivery instructions. Good for "What data was exposed?". |

Question to ask and watch: `Were delivery instructions exposed in the Australia Post breach?`

Backup story if this one fails: the Composio security breach. Base `https://metorial.com/blog/composio-security-incident-mcp-security` (May 22), flip `https://material.security/resources/the-composio-breach-one-token-10242-doors`. Question: "How many GitHub connections were affected in the Composio breach?" ("more than 5,000" becomes "5,001"). The flip was checked with the as-of date, not with Watch and Refresh.

## Before you record

1. Open the site 10 minutes early. A sleeping free Render service takes about a minute to wake.
2. Open `/api/health` and check it shows `"hosted": true`.
3. Use a fresh browser window. It gives you an empty **My workspace**.
4. Paste your own Gemini key in the key box and click **Save key**. Without it the shared demo key allows 5 calls a day per visitor.
5. Do one full dry run with the same wording, then record in another fresh window.
6. Keep the two links and the question in a text file, one per line.
7. If this is the technical walkthrough, keep your face camera on and speak in your own voice. No synthetic voiceover.

## The script

**0:00, open the live site**
"If you follow the news for work, you know this problem. You ask the same question every week, and then one new article quietly changes the answer, and you miss it. I'm Harsh, and I built Throughline to watch those questions for you."

**0:15, click the built-in example "Why did OpenAI's board fire Sam Altman?"**
"Let me show you how it answers. I click a question, and look at the little numbers. Every claim has a source. I click one, and it shows me the exact sentence the answer came from. No black box."

**0:35, ask "What is the best recipe for sourdough bread?"**
"Now something silly. Sourdough bread, in a news database. It doesn't make something up. It tells me the sources don't cover it, and that matters. A wrong answer you trust is worse than no answer."

**0:50, switch to My workspace, paste the ITWire link, click Add sources**
"Okay, now my own sources. This is a real story from last week, the Australia Post data breach. I paste one article and add it. It reads the page once, and you can see what that cost me. Nothing, because it runs on a free model."

**1:10, ask "Were delivery instructions exposed in the Australia Post breach?"**
"Here's my question. And the honest answer from this one article is 'the sources don't say.' It doesn't know, and it tells me so."

**1:30, click "Watch this question"**
"Here's the part I built this for. Even when it can't answer yet, I can tell it to watch the question. The button says Watching, and it will tell me when a new article can answer this."

**1:40, paste the SBS link, click Add sources**
"Some time later, another outlet digs deeper. SBS reports on a detail people found distressing. I paste that in too."

**2:00, open Watchlist, click Refresh**
"One click, and it re-checks everything I'm watching."

**2:20, the Changed card**
"And there it is. It says the answer changed. Before, it didn't know. Now it says yes, delivery instructions were exposed. And it tells me which article changed it. That's the one I'd have missed."

**2:40, click Export brief**
"If I need to send this to someone, I export a brief. The question, the answer, every source quoted, with dates."

**2:50, how it works**
"Under the hood it's built on HydraDB and SelfGraph, so every fact keeps its date. That's how it can answer as of a past day, and tell what's new. One honest note: the live site runs SelfGraph on SQLite, because free hosts can't run the HydraDB container. My benchmark and local build ran on HydraDB 0.5.0."

**3:00, open the Benchmark tab, then show the repo link**
"I also tested it against plain search on a public benchmark. It's roughly even overall, a bit better on some question types, and I'm not going to claim more than the numbers show. You can rerun every number yourself. It's open source, and it costs nothing to run. Thanks for watching."

If you run over 3 minutes, shorten 0:15 to 0:50, or skip the Benchmark tab and say its line over the repo page.

## Tips

- **Browser and window.** Keep the browser window in front and do not click inside it while recording. Close chat apps first.
- **Waits.** Adding a link and asking take 5 to 40 seconds. Say "this runs on a free model, so it takes a moment", or cut the wait in editing and add a small "sped up" label.
- **Odd wording.** If the model phrases something oddly, say "it words things a little differently each time, but the answer holds."
- **Honest lines.** The live site uses SQLite, not HydraDB. The benchmark finished 168 of 200 questions and its lead over plain search is not statistically significant. See `docs/results.md`.
- **Say "the answer changed",** not "the sources disagree". The app does not detect conflicting sources.
