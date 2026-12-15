"""Objective checks on the rendered video: duration, size, loudness, true peak, silent gaps, SRT stats."""

import json
import re
import subprocess
import sys

mp4, srt = sys.argv[1], sys.argv[2]


def sh(args):
    return subprocess.run(args, capture_output=True, text=True)


pr = json.loads(
    sh(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", mp4]).stdout
)
v = next(s for s in pr["streams"] if s["codec_type"] == "video")
a = next(s for s in pr["streams"] if s["codec_type"] == "audio")
print(
    "duration",
    pr["format"]["duration"],
    "video",
    v["codec_name"],
    v["width"],
    "x",
    v["height"],
    v["pix_fmt"],
    v["r_frame_rate"],
    "audio",
    a["codec_name"],
    a["sample_rate"],
)
r = sh(
    ["ffmpeg", "-hide_banner", "-nostats", "-i", mp4, "-af", "ebur128=peak=true", "-f", "null", "-"]
).stderr
sm = r[r.rindex("Summary:") :]
print(
    "loudness:",
    re.search(r"I:\s+(-?[\d.]+) LUFS", sm).group(1),
    "LUFS; LRA",
    re.search(r"LRA:\s+([\d.]+)", sm).group(1),
    "; true peak",
    re.search(r"Peak:\s+(-?[\d.]+) dBFS", sm).group(1),
    "dBTP",
)
vd = sh(["ffmpeg", "-hide_banner", "-i", mp4, "-af", "volumedetect", "-f", "null", "-"]).stderr
print(
    "mean/max volume:",
    re.search(r"mean_volume: (-?[\d.]+)", vd).group(1),
    re.search(r"max_volume: (-?[\d.]+)", vd).group(1),
)
sd = sh(
    ["ffmpeg", "-hide_banner", "-i", mp4, "-af", "silencedetect=n=-45dB:d=2.0", "-f", "null", "-"]
).stderr
gaps = re.findall(
    r"silence_start: ([\d.]+)|silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", sd
)
starts = [float(g[0]) for g in gaps if g[0]]
ends = [(float(g[1]), float(g[2])) for g in gaps if g[1]]
print(
    "silences >= 2.0 s (start, duration):",
    [(round(s, 1), round(d, 1)) for s, (e, d) in zip(starts, ends)],
)
txt = open(srt, encoding="utf-8").read().strip().split("\n\n")
cps, maxl, lines = [], 0, []


def t(x):
    h, m, s = x.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


for b in txt:
    l = b.split("\n")
    a_, b_ = l[1].split(" --> ")
    body = l[2:]
    dur = t(b_) - t(a_)
    chars = sum(len(x) for x in body)
    cps.append(chars / dur)
    maxl = max(maxl, max(len(x) for x in body))
    lines.append(len(body))
print(
    "SRT cues",
    len(txt),
    "max line chars",
    maxl,
    "max lines",
    max(lines),
    "chars/sec mean %.1f max %.1f" % (sum(cps) / len(cps), max(cps)),
)
