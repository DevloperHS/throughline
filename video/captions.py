"""Caption chunking (line captions, <= 42 chars a line, <= 2 lines), ASS and SRT writers."""

from __future__ import annotations

NB = " "
KEEP = [
    "Sam Altman",
    "Greg Brockman",
    "Hydra D-B",
    "HydraDB",
    "SelfGraph",
    "Self Graph",
    "November 2023",
    "Throughline watches",
]
ARTICLES = {"a", "an", "the", "of", "to", "its", "his", "my"}


def tokens(text: str) -> list[str]:
    for k in KEEP:
        text = text.replace(k, k.replace(" ", NB))
    words = text.split(" ")
    out, i = [], 0
    while i < len(words):
        w = words[i]
        if w.lower().strip(",.:;") in ARTICLES and i + 1 < len(words):
            w = w + NB + words[i + 1]
            i += 1
        out.append(w)
        i += 1
    return out


def wrap_lines(toks: list[str], maxc: int = 42) -> list[str]:
    lines, cur = [], ""
    for t in toks:
        if not cur:
            cur = t
        elif len((cur + " " + t).replace(NB, " ")) <= maxc:
            cur += " " + t
        else:
            lines.append(cur)
            cur = t
    if cur:
        lines.append(cur)
    return lines


def _split_even(toks, n):
    """Split tokens into n groups of similar character length, preferring breaks after punctuation."""
    lens = [len(t.replace(NB, " ")) + 1 for t in toks]
    total = sum(lens)
    groups, cur, acc = [], [], 0
    for k, (t, l) in enumerate(zip(toks, lens)):
        cur.append(t)
        acc += l
        target = total * (len(groups) + 1) / n
        remaining = len(toks) - k - 1
        if len(groups) < n - 1 and remaining >= (n - len(groups) - 1):
            punct = t.endswith((",", ":", ";", ".", "?", "!"))
            if acc >= target - (6 if punct else 0) and (acc >= target or punct):
                groups.append(cur)
                cur = []
    if cur:
        groups.append(cur)
    return groups


def chunk_sentence(text: str, maxc: int = 42) -> list[str]:
    """Caption chunks: each is one line, or two balanced lines, of at most maxc characters per line."""
    toks = tokens(text)
    flat = " ".join(toks).replace(NB, " ")
    n_chunks = max(1, -(-len(flat) // (2 * maxc - 6)))
    chunks = []
    for g in _split_even(toks, n_chunks):
        line = " ".join(g)
        if len(line.replace(NB, " ")) <= maxc:
            chunks.append(line)
            continue
        a, b = _split_even(g, 2)[:2] if len(_split_even(g, 2)) > 1 else (g, [])
        la, lb = " ".join(a).replace(NB, " "), " ".join(b).replace(NB, " ")
        if max(len(la), len(lb)) > maxc:  # rebalance: split where the longer line is shortest
            best = min(
                range(1, len(g)),
                key=lambda k: max(
                    len(" ".join(g[:k]).replace(NB, " ")), len(" ".join(g[k:]).replace(NB, " "))
                ),
            )
            a, b = g[:best], g[best:]
        chunks.append(" ".join(a) + "\n" + " ".join(b))
    return [c.replace(NB, " ") for c in chunks]


def timed_chunks(text: str, t0: float, dur: float, maxc: int = 42):
    chunks = chunk_sentence(text, maxc)
    weights = [len(c.replace("\n", " ")) for c in chunks]
    tot = sum(weights)
    out, t = [], t0
    for c, w in zip(chunks, weights):
        d = dur * w / tot
        out.append((t, t + d, c))
        t += d
    return out


def ts_ass(t: float) -> str:
    h = int(t // 3600)
    m = int(t % 3600 // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def ts_srt(t: float) -> str:
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def write_ass(path, cues):
    hdr = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Segoe UI Semibold,46,&H00FFFFFF,&H00FFFFFF,&H00221409,&H80000000,0,0,0,0,100,100,0,0,1,3.2,1,2,120,120,46,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(hdr)
        for a, b, txt in cues:
            f.write(
                f"Dialogue: 0,{ts_ass(a)},{ts_ass(b)},Cap,,0,0,0,,{txt.replace(chr(10), chr(92) + 'N')}\n"
            )


def write_srt(path, cues):
    with open(path, "w", encoding="utf-8") as f:
        for i, (a, b, txt) in enumerate(cues, 1):
            f.write(f"{i}\n{ts_srt(a)} --> {ts_srt(b)}\n{txt}\n\n")
