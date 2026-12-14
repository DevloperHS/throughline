# Extraction quality spot-check (issue #10)

A hand-judged random sample of 30 relations from the built-in extraction (`extract.v2`,
`builtin_multihop`, 609 articles, Gemini Flash-Lite).

## How the sample was drawn

- The kept relations were rebuilt offline: `analyse_articles` was run over `data/raw/corpus.json`
  in the ingest's fixed packs of 3, with a client that only reads the committed cache
  `cache/eval/` and raises on a miss. Result: 212 cache hits, 0 misses, 0 failed articles,
  1,908 kept relations. That matches `data/results/ingest_builtin_summary.json` (1,908 kept). Two
  type counts are off by one (ANNOUNCED 328 vs 329, PARTNERED_WITH 51 vs 50) and the raw count is
  2,038 vs 2,040. Most likely the 2 "unchanged" articles were recorded from an earlier reply. It
  does not matter for a sample of this size.
- The kept relations were listed in corpus order (article, then relation order within the
  article). 30 indices were drawn with `random.Random(10).sample(range(1908), 30)`.
- Each relation was judged against its quote and the surrounding article text:
  - **correct**: the article supports subject, relation and object, with the right meaning and
    direction.
  - **partial**: the entities are right, but the type is stretched or vague, the fact is stale
    ("former"), an endpoint is mangled, or the stored date is wrong or more precise than the
    text allows.
  - **wrong**: the article does not support the fact, the direction is reversed, or the
    endpoints are wrong.
- Dates: the graph stores `event_date` = the date from the text if one was given, else the
  publication date. A stored date counts against the relation when it puts the event in the
  wrong year, or gives a day the text does not state. Without the date criterion, the strict
  numbers are shown separately below.

## Results

| | count | share | Wilson 95% interval |
|---|---|---|---|
| correct | 15 | 50% | 33% to 67% |
| partial | 10 | 33% | |
| wrong | 5 | 17% | |
| **precision, strict** (correct only) | 15/30 | **50%** | 33% to 67% |
| **precision, lenient** (correct + partial) | 25/30 | **83%** | 66% to 93% |
| strict, dates ignored (rows 7, 11, 13 become correct) | 18/30 | 60% | 42% to 75% |

By relation type (main sample):

| type | n | correct | partial | wrong |
|---|---|---|---|---|
| WORKS_AT | 11 | 8 | 3 | 0 |
| REPORTED | 6 | 4 | 0 | 2 |
| ANNOUNCED | 4 | 0 | 2 | 2 |
| PARTNERED_WITH | 2 | 0 | 2 (date) | 0 |
| CEO_OF | 1 | 0 | 0 | 1 |
| ACQUIRED | 1 | 0 | 1 (date) | 0 |
| COMPETES_WITH | 1 | 0 | 1 | 0 |
| SUPPLIES | 1 | 0 | 1 | 0 |
| INVESTED_IN | 1 | 1 | 0 | 0 |
| LAUNCHED | 1 | 1 | 0 | 0 |
| LOCATED_IN | 1 | 1 | 0 | 0 |
| RELATED_TO | 0 | | | |

## The 30 rows

| # | Article | Subject | Relation | Object | Quote excerpt | Verdict | Reason |
|---|---|---|---|---|---|---|---|
| 1 | How Did the Houston Astros Cheat in 2017? | Jeff Luhnow | WORKS_AT | McKinsey & Company | "he brought in Jeff Luhnow, former McKinsey & Company management consultant, as General Manager." | partial | Past job, stored as current on 2023-10-22. WORKS_AT is single-valued, so this can replace his real role. |
| 2 | Fans spot Travis Kelce wearing Taylor Swift-themed friendship bracelet | Kansas City Chiefs | COMPETES_WITH | Chicago Bears | "After the game, which saw the Chiefs beat the Chicago Bears 41-10, Kelce was seen leaving the stadium..." | partial | One game played, not a standing rivalry. The type is stretched. |
| 3 | THE GREATEST! Boks beat All Blacks ... | Ian Foster | WORKS_AT | All Blacks | "All Blacks coach Ian Foster's tenure in charge has also come to an end, with Scott Robertson to take over" | correct | He is the coach (his tenure is ending, which the article also says). |
| 4 | Is Sam Bankman-Fried a bad 'man' or a good 'boy'? | Damian Williams | WORKS_AT | Southern District (Place) | "...and Damian Williams, U.S. attorney for the Southern District of New York." | partial | The meaning is right, but the endpoint is cut to "Southern District" and typed as a Place, not the US Attorney's office for SDNY. |
| 5 | Video games in 2023: Acquisitions, layoffs, unions | Sean Krankel | WORKS_AT | Night School | "Night School co-founder Sean Krankel told Engadget in June that the move to Netflix was a boon..." | correct | Co-founder of the studio. |
| 6 | ASX set to open lower as Wall Street closes September ... | United Auto Workers | ANNOUNCED | General Motors | "...after the United Auto Workers said it would expand its limited strike to include another facility for each." | partial | UAW announced a strike expansion. GM is the target, not the thing announced. |
| 7 | How OpenAI's ChatGPT has changed the world in just a year | Associated Press | PARTNERED_WITH | OpenAI | "The Associated Press announced in August that it had entered into a licensing agreement with OpenAI..." | partial | The fact is right. Date stored as 2023-08-01, but the text gives only the month (the prompt forbids inventing a day). |
| 8 | Early impressions of Google's Gemini aren't great | Charlie Stross | REPORTED | Gemini Pro | "Science fiction author Charlie Stross found many more examples of confabulation in a recent blog post." | correct | Stross reported errors made by Gemini Pro. |
| 9 | Jamaica vs Canada live score ... | Michail Antonio | WORKS_AT | West Ham United | "West Ham United forward Antonio immediately signalled for treatment before limping down the tunnel..." | correct | Plays for West Ham. |
| 10 | Where to watch England vs South Africa ... | Saint-Denis | LOCATED_IN | France | "played at the Stade de France in Saint-Denis, France" | correct | Stated directly. |
| 11 | Digital twin market: Analyzing growth and 4 emerging trends | Siemens | PARTNERED_WITH | AWS | "In 2021, Siemens and AWS announced an expansion of their partnership, with digital twin technology..." | partial | The fact is right but is stamped with the publication date, 2023-11-18. The text says 2021. |
| 12 | The best video games of the year so far | Recreate Games | ANNOUNCED | Party Animals | "I do not know how Recreate Games managed to render some of the cutest animals I've ever seen." | partial | Recreate is the developer. Nothing was announced. |
| 13 | Microsoft Activision: What does deal mean for gamers? | Microsoft | ACQUIRED | Mojang | "...Microsoft buying up Minecraft developer Mojang for $2.5bn in 2014" | partial | The fact is right. The date 2014-01-01 is a padded year that got past the year-padding filter, because "Mojang" contains "jan". |
| 14 | USA squad for October friendlies 2023 ... | Alex Zendejas | WORKS_AT | Club America | "...with Alex Zendejas of Club America named to the roster in his place." | correct | Plays for Club America. |
| 15 | Man United vs Fulham: Red Devils determined ... | Fulham | ANNOUNCED | Manchester United | "Fulham will host the Red Devils in the hopes of finally winning against them for the first time since 2019." | wrong | A fixture preview. Nobody announced anything. |
| 16 | WebSummit derailed by founder's public fight ... | Keith Rabois | WORKS_AT | Founders Fund | "...chimed in Keith Rabois, the Founders Fund partner and entrepreneur." | correct | Partner at Founders Fund. |
| 17 | Seahawks vs. Giants live score ... | DK Metcalf | ANNOUNCED | Seahawks | "As time expires in the first quarter, Geno Smith rolls out and finds DK Metcalf, who hauls in his second touchdown..." | wrong | A touchdown catch, not an announcement. The real fact (plays for the Seahawks) was mistyped. |
| 18 | Deft is building e-commerce search ... | Long Ecommerce Ventures | INVESTED_IN | Deft | "The company raised $1.8 million in a seed round from Hustle Fund, Frontier VC, Vitalize, Long Ecommerce Ventures..." | correct | Seed investor. |
| 19 | Connecticut moms prowl neighborhood as zombies ... | Cancer Couch | SUPPLIES | Memorial Sloan Kettering | "...100% of the money raised is matched and goes directly to fund metastatic breast cancer research at ... Memorial Sloan Kettering." | partial | It funds research there. INVESTED_IN ("funds or backs") fits better than SUPPLIES. |
| 20 | Meta turned a blind eye to kids on its platforms ... | Karina Newton | WORKS_AT | Meta | "Instagram Head of Public Policy Karina Newton responded, \"we're not collecting user names right?\"" | correct | Instagram head of policy, and Instagram is Meta's, as the article frames it. |
| 21 | Northern Lights: Here are the best tips ... | New Scientist | REPORTED | Space Weather Prediction Center | "\"Recent observations of sunspots ... peak of the 11-year solar cycle in 2024 or 2025,\" New Scientist reported." | wrong | The quote does not mention the Space Weather Prediction Center. Two names that happen to sit near each other. |
| 22 | Sources: Palo Alto in advanced talks to buy Talon and Dig ... | TechCrunch | REPORTED | Talon Cyber Security | "TechCrunch has confirmed with multiple sources that Palo Alto is in advanced negotiations to buy ... two, security startups..." | correct | TechCrunch reported the planned Talon deal, which the next sentence names. |
| 23 | Check Point sees 'fantastic' year ahead ... | Stifel | REPORTED | Fortinet | "Stifel, which likes the company, said moving parts will take time to play out and shares are expected trade sideways..." | correct | Analyst comment on Fortinet. |
| 24 | U.S.-China relations are now more about crisis prevention | Shen Yamei | REPORTED | CNBC | "\"This easing is a relaxation of the atmosphere,\" she said in Mandarin, translated by CNBC." | wrong | Direction is reversed: CNBC reported Shen's remarks. |
| 25 | MLB free agency tracker ... | Yuki Matsui | WORKS_AT | Tohoku Rakuten Golden Eagles | "starring for Tohoku Rakuten Golden Eagles for nearly a decade." | partial | Past club. The article says he just signed with the Padres, and that fact was not used. |
| 26 | Shohei Ohtani rumors tracker ... | Ken Rosenthal | WORKS_AT | Athletic | "Source: Ken Rosenthal, The Athletic" | correct | Right. "The" is dropped by the name normaliser on purpose. |
| 27 | The Steam Deck OLED arrives November 16 ... | Pierre-Loup Griffais | WORKS_AT | Valve | "...Valve engineer Pierre-Loup Griffais noted that, so long as interest in handheld gaming remains high..." | correct | Valve engineer. |
| 28 | Apple 16-inch M3 Max MacBook Pro review ... | Apple | LAUNCHED | M3 | "What announcing the M3, M3 Pro and M3 Max at once affords the company, however, is options..." | correct | Apple announced and launched the M3 line. |
| 29 | Inter Miami friendly matches for 2024 preseason ... | Chris Henderson | CEO_OF | Inter Miami | "...said Chief Soccer Officer and Sporting Director Chris Henderson." | wrong | He is the sporting director, not the CEO. CEO_OF is single-valued, so this pushes out the real CEO. |
| 30 | Shop 200+ Walmart doorbuster deals for Black Friday | Mashable | REPORTED | Apple AirPods Pro (Organization) | "...\"sound wonderful and have almost uncanny active noise cancelation,\" said Mashable senior editor Stan Schroeder" | correct | The fact is right. The product is mistyped as Organization, which gives it a different entity id from the Product node. |

## Does RELATED_TO behave worse?

RELATED_TO is 181 of 1,908 kept relations (9.5%), but none of them fell into the seed-10 sample.
To answer the question anyway, I drew a separate supplementary sample of 10 RELATED_TO relations
(`random.Random(10).sample` over the RELATED_TO indices). It is not part of the numbers above.

| # | Subject | Object | Quote excerpt | Verdict | Reason |
|---|---|---|---|---|---|
| R1 | Travis Kelce | Taylor Swift | "Fans have spotted Travis Kelce wearing a friendship bracelet with Taylor Swift lyrics on it..." | partial | There is a real link, but the relation says nothing specific. |
| R2 | Kansas City Chiefs | Travis Kelce | "...the Kansas City Chiefs star acknowledged that his posts weren't really noticed back then." | partial | Should be Kelce WORKS_AT Chiefs. The direction is reversed and the type is vague. |
| R3 | SportsLine | Rashee Rice | "You can find more in my weekly projections over at SportsLine." | wrong | Two names that happen to sit near each other. |
| R4 | Patrick Lussier | Dracula II: Ascension (Organization) | "...you can't enjoy Lussier's sequel, Dracula II: Ascension" | partial | He directed it. The film is mistyped as Organization. |
| R5 | Thuso Mbedu | Annette | "ferrokinetic Vodoun practitioner Annette (Thuso Mbedu)" | correct | Actor and character. No specific type fits. |
| R6 | Taylor Swift | All Too Well | "\"All Too Well (10 Minute Version) (Taylor's Version)\" by Taylor Swift hit No. 1..." | correct | Her song. |
| R7 | Adolis Garcia | Rangers | "Adolis Garcia is not in the lineup for Texas." | partial | Should be WORKS_AT. |
| R8 | Portal | Portal 2 | "This Switch remaster includes both Portal and Portal 2..." | wrong | Two titles listed together, which the prompt forbids. |
| R9 | Jayden de Laura | Tetairoa McMillan | "...backup quarterback Jayden de Laura hitting McMillan for a 51-yard touchdown." | partial | A single play between teammates. Real, but of little use. |
| R10 | Gabriel Jesus | Arsenal | "Gabriel Jesus's sublime goal and assist gives Arsenal vital victory in Sevilla" (title) | partial | Should be WORKS_AT. |

RELATED_TO: 2 correct, 6 partial, 2 wrong. Strict 20% (Wilson 6% to 51%), lenient 80%. On the
strict reading it does worse than the main sample (50%). On the lenient reading it is about the
same. The main problem is not invented links. RELATED_TO is used as a fallback where a specific
type clearly fits (4 of 10 should have been WORKS_AT or a directed credit), so the edge is useless
for typed questions such as "who plays for X". With n=10 this is a signal, not a measurement.

## Main failure patterns

1. **ANNOUNCED used as a catch-all verb** (4 of 4 in the sample not correct: rows 6, 12, 15 and
   17). The model uses ANNOUNCED for any action or statement and puts the target, opponent or
   employer in the object slot. Across all 328 ANNOUNCED relations the object is an Organization
   (132) or a Person (97) far more often than a Product (56), which suggests most of them are
   not "X announced Y" in a usable sense. Row 17 shows the cost: the real fact (DK Metcalf plays
   for the Seahawks) ended up as "DK Metcalf ANNOUNCED Seahawks".
2. **Wrong dates and stale facts.** The prompt rules on dates are not followed: a day is invented
   for a month-only date (row 7), and the bare-year filter is fooled by any quote that contains
   "jan" (row 13, "Mojang"). Only 90 of 1,908 relations carry a date from the text, so about 95%
   are stamped with the publication date, including past events (row 11, a 2021 partnership
   stamped 2023) and former jobs (rows 1 and 25). In the whole set, 24 WORKS_AT quotes contain
   "former". Because WORKS_AT (per person) and CEO_OF (per organization) are single-valued and
   superseding, a stale or wrong fact can replace a correct current one, which hurts "who
   is/was" and as-of questions directly.
3. **CEO_OF read as "leads".** Row 29 (sporting director as CEO) is not a one-off. Outside the
   sample, 198 of 327 CEO_OF quotes contain neither "CEO" nor "chief executive". Spot checks show
   football managers (Klopp, ten Hag), head coaches, captains (Odegaard), chairmen, founders and
   medical directors. 22 CEO_OF relations also run Organization -> Person (reversed). Two smaller
   patterns: names that happen to sit near each other or reversed REPORTED edges (rows 21 and
   24), and mistyped entities that split nodes (rows 4 and 30).

## Top three fixes, ranked by expected impact on question answering

1. **Tighten CEO_OF and add a check on the quote for it.** In the prompt, CEO_OF means the
   quote calls the person CEO or chief executive. Managers, coaches, captains, chairs, founders
   and directors go to WORKS_AT. In validation, demote CEO_OF to WORKS_AT when the quote has no
   CEO or chief executive wording, and swap Organization -> Person endpoints. This has the largest
   expected impact: CEO_OF is the third-largest type (327), it is single-valued with supersede,
   and probably more than half of it is wrong now. "Who runs X" questions get wrong answers, and
   good facts are pushed out.
2. **Handle tense and dates properly.** In the prompt, do not emit WORKS_AT or CEO_OF for
   "former" or past roles (or add an explicit past flag), and emit the year or month of past
   events instead of nothing. In validation, store only a date precision the quote supports (reject
   a day when the quote has no day number). Fix the `"jan" in quote` check (match a month word,
   for example `\bjan(uary)?\b`). Do not let publication-date-stamped facts supersede
   single-valued relations that were dated from the text. This affects as-of and "when" questions
   and the watchlist verdict diff.
3. **Restrict ANNOUNCED and RELATED_TO.** ANNOUNCED needs a Product, Event, Law or Other object
   (or a deal), and an Organization or Person object should be dropped or retyped. Add a "plays
   for / player of" example under WORKS_AT and say that sports results are not COMPETES_WITH or
   ANNOUNCED. In validation, drop RELATED_TO when its quote also supports a specific type that
   the reply already holds for the same pair. This is lower impact per edge (ANNOUNCED and
   RELATED_TO edges are seldom the answer path), but together they are 27% of the graph and add
   noise to multi-hop retrieval.

## Caveats

- n=30 is small. The strict precision of 50% has a 95% Wilson interval of 33% to 67%, and the
  lenient 83% has an interval of 66% to 93%. The per-type counts are anecdotes, not rates.
- One judge, no second rater, no blinding. The line between correct and partial is a judgment
  call, especially for dates (rows 7, 11 and 13 move the strict figure from 60% to 50%) and for
  rows 20 and 22.
- The sample contained no RELATED_TO. The separate 10-relation RELATED_TO sample is even noisier.
- This measures precision only. Recall (facts in the article that were not extracted, such as
  Matsui signing with the Padres or Palo Alto's planned purchase of Talon) was not measured.
- The judgment uses the article text only, with no outside knowledge. The rebuilt relation set
  matches the committed summary's total of 1,908, with a +/-1 difference in two type counts.
