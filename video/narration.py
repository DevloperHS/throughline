"""Narration for the launch video. One entry per sentence.

Each sentence has: id, beat, spoken (respelled for the voice), caption (written form shown on screen).
`gap` is seconds of silence placed before the sentence (default 0.25).
"""

SENTENCES = [
    # B1 hook
    ("b1a", "B1", "Every analyst has a question they check again and again.", None, 0.4),
    ("b1b", "B1", "The risk is the one new article that quietly changes the answer.", None, 0.25),
    ("b1c", "B1", "Throughline watches those questions for you.", None, 0.25),
    # B2 add sources
    (
        "b2a",
        "B2",
        "Here's a story from November twenty twenty-three.",
        "Here's a story from November 2023.",
        0.4,
    ),
    ("b2b", "B2", "I paste three article links into an empty workspace.", None, 0.25),
    (
        "b2c",
        "B2",
        "Each one is read once, and written into a knowledge graph on Hydra D-B, built with Self Graph.",
        "Each one is read once, and written into a knowledge graph on HydraDB, built with SelfGraph.",
        0.25,
    ),
    ("b2d", "B2", "Every row shows its cost: under one model call, zero dollars.", None, 0.25),
    ("b2e", "B2", "If a link is paywalled, it says why, and lets me paste the text.", None, 0.25),
    # B3 ask
    (
        "b3a",
        "B3",
        "Now I ask: is Sam Altman the C-E-O of OpenAI?",
        "Now I ask: is Sam Altman the CEO of OpenAI?",
        0.4,
    ),
    (
        "b3b",
        "B3",
        "From these three articles, the answer is no. He had just been fired.",
        None,
        0.6,
    ),
    ("b3c", "B3", "Every claim has a numbered source, checked against its passage.", None, 0.25),
    ("b3d", "B3", "I'll watch this question.", None, 0.25),
    # B4 flip
    ("b4a", "B4", "Then a newer article arrives.", None, 0.5),
    (
        "b4b",
        "B4",
        "Its live page is gone, so I paste the saved copy, dated November eighteenth.",
        None,
        0.25,
    ),
    ("b4b2", "B4", "It goes through the same reading step as any link.", None, 0.3),
    ("b4c", "B4", "Now I refresh the watchlist.", None, 0.3),
    (
        "b4c2",
        "B4",
        "It tells me the cost first, then re-asks only the watched question.",
        None,
        0.3,
    ),
    ("b4d", "B4", "The answer changed.", None, 1.0),
    ("b4e", "B4", "Before: no. After: yes.", None, 0.4),
    (
        "b4f",
        "B4",
        "The article reports an agreement in principle for him to return, and Throughline shows exactly which article caused the change.",
        None,
        0.3,
    ),
    ("b4g", "B4", "You don't re-read everything. You're told what moved, and why.", None, 0.4),
    # B5 brief
    (
        "b5a",
        "B5",
        "One click exports an evidence brief: the question, the old and new answers, numbered sources with dates, and the article that changed it.",
        None,
        0.4,
    ),
    # B6 montage
    ("b6a0", "B6", "Past answers reopen instantly, with no new call.", None, 0.4),
    ("b6a", "B6", "Every answer shows its numbered sources and its cost.", None, 0.3),
    (
        "b6b",
        "B6",
        "Ask something the sources don't cover, and it says so, instead of guessing.",
        None,
        0.3,
    ),
    ("b6c", "B6", "Slide the date back to see what was known then.", None, 0.3),
    ("b6d", "B6", "Before the first article, it says there is nothing to answer from.", None, 0.3),
    # B7 benchmark
    ("b7a", "B7", "Does it answer well? We tested it on a public multi-hop benchmark.", None, 0.5),
    (
        "b7b",
        "B7",
        "The free quota ran out at one hundred sixty-eight of two hundred questions.",
        None,
        0.25,
    ),
    ("b7c", "B7", "The graph got ninety right, vector search eighty.", None, 0.25),
    (
        "b7d",
        "B7",
        "That gap is not statistically significant, so we don't claim a win.",
        None,
        0.25,
    ),
    ("b7e", "B7", "On time-based questions, the graph lost by one.", None, 0.25),
    ("b7f", "B7", "Every number reruns from the repository.", None, 0.25),
    # B8 end
    ("b8a", "B8", "Throughline is for people who check the same questions every week.", None, 0.5),
    ("b8b", "B8", "It runs on free tiers, for zero dollars.", None, 0.25),
    ("b8c", "B8", "The code, the benchmark and the limits are on GitHub.", None, 0.25),
]

LABELS = {
    "a": "Waits shortened. Free tier, real time 7 to 40 s per step.",
    "b": "Saved copy of the original TechCrunch article (Nov 18, 2023). The live page now returns 404.",
    "c": "Nov 2023 story, replayed as new articles.",
    "d": "Partial run: 168 of 200 questions (free quota ran out). Graph 90, vector RAG 80. Not statistically significant (p = 0.15). Not a claim that graph beats vector RAG.",
    "e": "Measured on free tiers, one user. $0.00 spent.",
    "f": "Article reports an agreement in principle to return (Nov 21, 2023).",
}
