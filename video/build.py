"""Edit the live take into the launch video.

    python video/build.py plan   TAKE_DIR BUILD_DIR     # timeline, audio, captions, overlay spec (fast, no video)
    python video/build.py base   TAKE_DIR BUILD_DIR     # retimed screen capture (NVENC)
    python video/build.py final  TAKE_DIR BUILD_DIR     # composite overlay + captions + audio, loudnorm, mux

The overlay PNG sequence is rendered by video/render_overlay.py between `plan` and `final`.
Everything on screen except the overlay graphics and captions is the recorded live app.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys

import numpy as np
import soundfile as sf

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
from captions import timed_chunks, write_ass, write_srt  # noqa: E402
from narration import LABELS, SENTENCES  # noqa: E402

FPS = 30
COLD = 10.8  # cold open + title length (s); recomputed per plan from the narration timings
APP_H = 918

NVENC = [
    "-c:v",
    "h264_nvenc",
    "-preset",
    "p5",
    "-tune",
    "hq",
    "-rc",
    "vbr",
    "-cq",
    "19",
    "-b:v",
    "0",
    "-pix_fmt",
    "yuv420p",
]
NVENC_HQ = [
    "-c:v",
    "h264_nvenc",
    "-preset",
    "p5",
    "-tune",
    "hq",
    "-rc",
    "vbr",
    "-cq",
    "14",
    "-b:v",
    "0",
    "-pix_fmt",
    "yuv420p",
]

# Plan: contiguous spans of the take. (to_event, mode, value, flags). mode "x" = playback speed, "d" = fixed dest seconds.
# Waits (real model/network time) are the only spans sped up beyond 1.5x, and each gets label (a).
PLAN = [
    ("B2_ws_selected", "x", 1.0, ""),
    ("B2_empty_hold_end", "d", 1.2, ""),
    ("B2_urls_pasted", "x", 1.2, ""),
    ("B2_add_clicked", "x", 1.0, ""),
    ("wait_end:add3", "d", 6.2, "wait"),
    ("B2_cost_zoom_start", "x", 1.4, ""),
    ("B2_cost_zoom_end", "x", 1.0, ""),
    ("B2_nyt_clicked", "x", 1.5, ""),
    ("wait_end:nyt", "x", 1.0, "wait"),
    ("B2_nyt_hold_end", "x", 1.6, ""),
    ("B2_end", "x", 2.0, ""),
    ("B3_typed", "x", 1.0, ""),
    ("B3_ask_clicked", "x", 1.3, ""),
    ("B3_card_shown", "d", 1.6, "wait"),
    ("B3_card_read_start", "x", 1.3, ""),
    ("B3_card_read_end", "x", 1.0, ""),
    ("B3_watch_clicked", "x", 1.0, ""),
    ("wait_end:watch", "d", 1.2, "wait"),
    ("B3_end", "x", 1.0, ""),
    ("B4_flipurl_clicked", "x", 1.6, ""),
    ("wait_end:flipurl", "d", 1.5, "wait"),
    ("B4_flipurl_failed", "x", 1.0, ""),
    ("B4_paste_open", "x", 1.4, ""),
    ("B4_text_pasted", "x", 2.4, ""),
    ("B4_text_added_clicked", "x", 1.6, ""),
    ("wait_end:flipadd", "d", 1.6, "wait"),
    ("B4_flip_ready", "x", 1.0, ""),
    ("B4_watch_tab", "x", 2.0, ""),
    ("B4_estimate_shown", "x", 1.4, ""),
    ("B4_refresh_clicked", "x", 1.2, ""),
    ("wait_end:refresh", "d", 1.6, "wait"),
    ("B4_hold_start", "x", 1.5, ""),
    ("B4_push_end", "x", 1.0, ""),
    ("B4_hold_end", "x", 1.0, ""),
    ("B5_start", "x", 1.5, ""),
    ("B5_downloaded", "x", 1.0, ""),
    ("B5_view_shown", "x", 1.0, ""),
    ("B5_view_end", "x", 1.25, ""),
    ("B5_end", "x", 1.2, ""),
    ("B6_start", "x", 1.6, ""),
    ("B6_history_clicked", "x", 1.8, ""),
    ("B6_cite_clicked", "x", 2.0, ""),
    ("B6_cost_zoom_start", "x", 1.0, ""),
    ("B6_cost_zoom_end", "x", 1.3, ""),
    ("B6_abstain_clicked", "x", 2.5, ""),
    ("B6_abstain_shown", "d", 1.0, "wait"),
    ("B6_abstain_end", "x", 1.5, ""),
    ("B6_slider_start", "x", 2.5, ""),
    ("B6_slider_done", "x", 1.4, ""),
    ("B6_asof_clicked", "x", 1.5, ""),
    ("wait_end:asof", "d", 1.0, "wait"),
    ("B6_end", "x", 2.0, ""),
    ("B7_start", "x", 1.8, ""),
    ("B7_note_hold_end", "x", 1.0, ""),
    ("B7_end", "x", 1.0, ""),
]

# Sentence anchors: (event, offset) puts the sentence at dest(event)+offset; None chains after the previous one.
ANCH = {
    "b1a": ("abs", 0.4),
    "b2a": ("load_done", 0.1),
    "b2b": ("B2_urls_pasted", 0.2),
    "b2c": ("B2_add_clicked", 0.3),
    "b2d": ("B2_cost_zoom_start", 0.2),
    "b2e": ("B2_nyt_clicked", 0.4),
    "b3a": ("B2_end", -0.5),
    "b3b": ("B3_card_shown", -1.1),
    "b3c": None,
    "b3d": ("B3_watch_clicked", 0.2),
    "b4a": ("B3_end", 0.6),
    "b4b": ("B4_flipurl_failed", 0.3),
    "b4b2": ("B4_text_pasted", 0.2),
    "b4c": ("B4_flip_ready", -1.2),
    "b4c2": ("B4_estimate_shown", -0.4),
    "b4d": ("B4_hold_start", 3.0),
    "b5a": ("B4_hold_end", 0.5),
    "b6a0": ("B6_start", -0.5),
    "b6a": ("B6_cite_clicked", -0.3),
    "b6b": ("B6_cost_zoom_end", 0.3),
    "b6c": ("B6_abstain_end", -0.4),
    "b6d": ("B6_asof_clicked", -0.6),
    "b7a": ("B7_start", 0.2),
    "b8a": ("B7_end", 1.4),
}


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        print(" ".join(map(str, cmd))[:400])
        print(r.stderr[-1500:])
        raise SystemExit(1)
    return r


class Plan:
    def __init__(self, take_dir, build_dir, wav_dir):
        self.take = pathlib.Path(take_dir)
        self.out = pathlib.Path(build_dir)
        self.out.mkdir(parents=True, exist_ok=True)
        self.wav = pathlib.Path(wav_dir)
        ev = json.load(open(self.take / "events.json"))
        self.ev = {}
        self.box = {}
        for e in ev:
            n = e["name"]
            if n.startswith("box:"):
                self.box[n[4:]] = e.get("box")
                self.boxt = getattr(self, "boxt", {})
                self.boxt[n[4:]] = e["t"]
            elif n not in self.ev:
                self.ev[n] = e["t"]
        self.timings = json.load(open(self.wav / "timings.json"))
        self.voff = (
            float(json.load(open(self.take / "voff.json"))["voff"])
            if (self.take / "voff.json").exists()
            else 0.85
        )
        self.build_spans()
        self.build_audio_timeline()

    def D(self, name):
        """Destination time of a take event."""
        t = self.ev[name]
        for a, b, da, db in self.spans:
            if a - 1e-6 <= t <= b + 1e-6:
                return da + (t - a) * (db - da) / (b - a)
        raise KeyError(name)

    def Db(self, boxname):
        t = self.boxt[boxname]
        for a, b, da, db in self.spans:
            if a - 1e-6 <= t <= b + 1e-6:
                return da + (t - a) * (db - da) / (b - a)
        raise KeyError(boxname)

    def word_onset(self):
        """Time (s) at which the narrator starts saying the product name (first word of sentence b1c)."""
        a, sr = sf.read(self.wav / "b1c.wav", dtype="float32")
        idx = np.nonzero(np.abs(a) > 0.02)[0]
        lead = float(idx[0]) / sr if len(idx) else 0.0
        s3 = 0.4 + self.timings["b1a"]["dur"] + 0.25 + self.timings["b1b"]["dur"] + 0.25
        return s3 + lead

    def title_end(self):
        """The title is held until just before the sentence after the product name starts."""
        s3 = 0.4 + self.timings["b1a"]["dur"] + 0.25 + self.timings["b1b"]["dur"] + 0.25
        s4 = s3 + self.timings["b1c"]["dur"] + 0.4
        return round((s4 - 0.1) * FPS) / FPS

    def build_spans(self):
        spans = []  # (src_a, src_b, dest_a, dest_b)
        # cold open: the settled Changed card at the end of the hold
        he = self.ev["B4_hold_end"]
        self.cold_len = self.title_end()
        self.cold = (he - self.cold_len, he)
        prev = "load_done"
        dest = self.cold_len
        frames_dest = round(dest * FPS)
        for to, mode, val, flag in PLAN:
            a, b = self.ev[prev], self.ev[to]
            n = b - a
            d = n / val if mode == "x" else val
            if d <= 0:
                prev = to
                continue
            f1 = round((dest + d) * FPS)
            d = (f1 - frames_dest) / FPS if f1 > frames_dest else 1 / FPS
            spans.append((a, b, dest, dest + d, flag, n / d))
            dest += d
            frames_dest = f1
            prev = to
        self.end_src = self.ev[prev]
        self.main_end = dest
        self.spans = [(a, b, da, db) for a, b, da, db, *_ in spans]
        self.span_info = spans

    def build_audio_timeline(self):
        starts = {}
        prev_end = 0.0
        for sid, beat, spoken, cap, gap in SENTENCES:
            anchor = ANCH.get(sid, None)
            if sid == "b8a":
                t = self.main_end + 1.4
            elif anchor and anchor[0] == "abs":
                t = anchor[1]
            elif anchor:
                t = self.D(anchor[0]) + anchor[1]
            else:
                t = 0
            t = max(t, prev_end + gap if sid != "b1a" else 0.4)
            starts[sid] = t
            prev_end = t + self.timings[sid]["dur"]
        self.starts = starts
        self.speech_end = prev_end
        self.total = max(prev_end + 4.2, self.main_end + 1.4 + 14.0)
        # Beat starts (dest) for the progress bar
        self.beats = [
            ("B1", 0.0),
            ("B2", self.D("B2_ws_selected") - 0.5),
            ("B3", self.D("B2_end")),
            ("B4", self.D("B3_end")),
            ("B5", self.D("B4_hold_end")),
            ("B6", self.D("B5_end")),
            ("B7", self.D("B6_end")),
            ("B8", self.main_end),
        ]

    # ---------- audio ----------
    def write_audio(self):
        sr = 24000
        n = int((self.total + 1) * sr)
        mix = np.zeros(n, dtype=np.float32)
        for sid, *_ in SENTENCES:
            a, _ = sf.read(self.wav / f"{sid}.wav", dtype="float32")
            i = int(self.starts[sid] * sr)
            mix[i : i + len(a)] += a
        sf.write(self.out / "narration_raw.wav", mix, sr)

    # ---------- captions ----------
    def cues(self):
        out = []
        for sid, beat, spoken, cap, gap in SENTENCES:
            text = cap or spoken
            d = self.timings[sid]["dur"]
            for a, b, c in timed_chunks(text, self.starts[sid], d):
                out.append((a, b, c))
        # hold each chunk to the next start if the gap is small, so captions do not flicker
        res = []
        for i, (a, b, c) in enumerate(out):
            if i + 1 < len(out) and out[i + 1][0] - b < 0.45:
                b = out[i + 1][0]
            res.append((a, b, c))
        return res

    # ---------- overlay spec ----------
    def overlay_spec(self):
        D, B = self.D, self.box
        items = []
        items.append({"type": "fade", "dir": "out", "t0": 0.0, "t1": 0.45})
        items.append(
            {
                "type": "title",
                "t0": round(self.word_onset() - 0.25, 3),
                "t1": round(self.cold_len + 0.3, 3),
                "sub": "Ask. Watch. Know what changed.",
            }
        )
        items.append(
            {
                "type": "progress",
                "t0": 0.5,
                "t1": self.main_end + 0.2,
                "total": self.main_end,
                "beats": [{"t0": t} for _, t in self.beats[:-1]],
            }
        )

        def lab(key, t0, dur=3.0, **kw):
            items.append(
                {
                    "type": "label",
                    "text": LABELS[key],
                    "t0": round(t0, 3),
                    "t1": round(t0 + dur, 3),
                    "ybase": APP_H,
                    **kw,
                }
            )

        # (c) near the start of the story
        lab("c", D("B2_ws_selected") + 0.3, 3.6)
        # (a) every sped-up wait
        last_a = -9
        for a, b, da, db, flag, spd in self.span_info:
            if flag == "wait" and spd >= 1.8:
                t0 = max(da - 0.1, last_a + 3.0 + 0.2)
                right = abs(self.ev["wait_end:watch"] - b) < 1e-6
                lab(
                    "a",
                    t0,
                    3.0 if (db - da) < 3 else min(3.4, db - da),
                    **({"x": 1010} if right else {}),
                )
                last_a = t0
        # (e) cost line
        lab("e", D("B2_cost_zoom_start") + 0.5, 3.0, w=800)
        # (b) pasted saved copy
        lab(
            "b",
            D("B4_paste_open") + 0.2,
            max(4.0, D("B4_text_added_clicked") - D("B4_paste_open") - 0.2),
            w=900,
        )
        # (f) verdict flip
        lab("f", D("B4_hold_start") + 3.2, 4.2, w=900)
        # (d) benchmark honesty label: >= 5.5 s
        lab("d", D("B7_start") + 0.6, 8.6, w=1280)

        # --- tags ---
        def tag(box, text, t0, dur=2.6, **kw):
            if box:
                items.append(
                    {
                        "type": "tag",
                        "box": box,
                        "text": text,
                        "t0": round(t0, 3),
                        "t1": round(t0 + dur, 3),
                        **kw,
                    }
                )

        tag(
            B.get("costline_z"),
            "Under one model call. $0.00",
            D("B2_cost_zoom_start") + 0.2,
            2.6,
            side="right",
        )
        tag(
            B.get("nytrow_z"),
            "Says why, and lets you paste the text",
            D("B2_nyt_hold_start") + 0.1,
            1.8,
            side="right",
        )
        tag(
            B.get("citepill"),
            "Every citation checked against its passage",
            D("B3_card_read_start") + 0.1,
            2.4,
            side="below",
        )
        tag(B.get("watchbtn"), "Watch it", D("B3_watch_clicked") - 1.1, 1.6, side="above")
        # flip: pulses on the real old/new pills + a No -> Yes morph chip in the free corner of the Changed card
        o, n = B.get("oldpill_z"), B.get("newpill_z")
        cz = B.get("changed_z")
        if o and n and cz:
            items.append(
                {
                    "type": "flip",
                    "old": o,
                    "new": n,
                    "x": cz["x"] + cz["width"] - 330,
                    "y": cz["y"] + 12,
                    "t0": round(self.starts["b4e"] - 0.3, 3),
                    "t1": round(self.starts["b4e"] + 4.2, 3),
                }
            )
        cb = B.get("causedby_z")
        tag(
            cb,
            "The article that caused it",
            self.starts["b4f"] + 2.4,
            2.8,
            side="below",
            px=(cb["x"] + 360 if cb else 0),
            py=(cb["y"] + 70 if cb else 0),
        )
        tag(
            B.get("hist_item"),
            "Past answers reopen instantly",
            D("B6_start") + 0.2,
            1.5,
            side="below",
        )
        tag(
            B.get("hl_source"),
            "Every claim cites its source",
            D("B6_cite_clicked") + 0.1,
            1.9,
            side="above",
        )
        tag(
            B.get("cost_hist_z"),
            "$0.00. One call per article",
            D("B6_cost_zoom_start") - 0.1,
            1.7,
            side="above",
        )
        tag(
            B.get("abstain_h"),
            "Says \u201cI don't know\u201d instead of guessing",
            D("B6_abstain_shown") + 0.6,
            2.3,
            side="below",
        )
        tag(
            B.get("asof"),
            "Time travel: what was known then",
            D("B6_slider_done") - 0.2,
            2.4,
            side="below",
        )
        tag(
            B.get("temporal_row"),
            "Temporal: the graph lost by one",
            self.Db("temporal_row") + 0.3,
            3.2,
            side="above",
        )
        # benchmark counters panel beside the real tab
        items.append(
            {
                "type": "bench",
                "x": 1250,
                "y": 6,
                "w": 650,
                "t0": round(self.starts["b7b"] - 0.1, 3),
                "t1": round(self.starts["b7d"] + 3.6, 3),
            }
        )
        # transitions (wipes): at beat joins that fall on a wait or settle
        for t in (D("B4_hold_end"), D("B5_end"), D("B6_end")):
            items.append({"type": "wipe", "t0": round(t - 0.25, 3), "t1": round(t + 0.25, 3)})
        items.append(
            {
                "type": "endcard",
                "t0": round(self.main_end, 3),
                "t1": round(self.total, 3),
                "tagline": "Ask. Watch. Know what changed.",
                "line2": "Built on HydraDB and SelfGraph. Runs on free tiers. $0.00 spent.",
                "url": "github.com/DevloperHS/throughline",
            }
        )
        return {"duration": round(self.total, 3), "items": items}


def stage_plan(take, bld, wav):
    P = Plan(take, bld, wav)
    P.write_audio()
    cues = P.cues()
    write_ass(P.out / "cap.ass", cues)
    write_srt(P.out / "throughline-demo.srt", cues)
    spec = P.overlay_spec()
    json.dump(spec, open(P.out / "overlay_spec.json", "w"), indent=1)
    json.dump(
        {
            "starts": P.starts,
            "total": P.total,
            "main_end": P.main_end,
            "speech_end": P.speech_end,
            "spans": P.span_info,
            "cold": P.cold,
            "beats": P.beats,
        },
        open(P.out / "plan.json", "w"),
        indent=1,
    )
    print(f"total {P.total:.1f}s main_end {P.main_end:.1f} speech_end {P.speech_end:.1f}")
    for name in (
        "B2_urls_pasted",
        "B2_add_clicked",
        "wait_end:add3",
        "B3_ask_clicked",
        "B4_flipurl_clicked",
        "B4_hold_start",
        "B5_downloaded",
        "B6_start",
        "B7_start",
        "B7_end",
    ):
        print(f"  {name:22s} dest {P.D(name):6.1f}")
    prev_end = 0
    for sid, *_ in SENTENCES:
        s = P.starts[sid]
        dur = P.timings[sid]["dur"]
        print(
            f"  {sid} {s:6.1f}-{s + dur:6.1f}"
            + ("  (late/overlap fix)" if s > prev_end + 1.6 and sid in ANCH else "")
        )
        prev_end = s + dur
    return P


def stage_base(take, bld, wav):
    P = Plan(take, bld, wav)
    tk = pathlib.Path(take)
    mp4 = P.out / "take.mp4"
    if not mp4.exists():
        run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-i",
                str(tk / "take.webm"),
                "-vf",
                "fps=30",
                *NVENC_HQ,
                "-g",
                "30",
                str(mp4),
            ]
        )
    segdir = P.out / "seg"
    segdir.mkdir(exist_ok=True)
    pad = "pad=1920:1080:0:0:color=0x0e1621,format=yuv420p"
    segs = []

    def make(name, va, vb, dur, spd, hold_after=0.0):
        out = segdir / f"{name}.mp4"
        n = round(dur * FPS)
        vf = f"setpts=PTS/{spd:.5f},fps={FPS},tpad=stop_mode=clone:stop_duration=30,{pad},trim=end_frame={n},setpts=N/{FPS}/TB"
        run(
            [
                "ffmpeg",
                "-y",
                "-v",
                "error",
                "-ss",
                f"{va:.3f}",
                "-t",
                f"{max(vb - va, 0.05):.3f}",
                "-i",
                str(mp4),
                "-vf",
                vf,
                "-an",
                *NVENC_HQ,
                "-g",
                "30",
                str(out),
            ]
        )
        segs.append(out)

    fr = P.out / "cold.png"
    run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            f"{P.ev['B4_hold_start'] - P.voff - 0.05:.3f}",
            "-i",
            str(mp4),
            "-frames:v",
            "1",
            str(fr),
        ]
    )
    nfr = round(P.cold_len * FPS)
    cold = segdir / "00_cold.mp4"
    run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(fr),
            "-vf",
            f"scale=3840:1836,zoompan=z='1+0.07*on/{nfr}':x='iw*0.62-iw/zoom*0.62':y='ih*0.3-ih/zoom*0.3':d={nfr}:s=1920x918:fps={FPS},{pad}",
            "-frames:v",
            str(nfr),
            "-an",
            *NVENC_HQ,
            "-g",
            "30",
            str(cold),
        ]
    )
    segs.append(cold)
    for i, (a, b, da, db, flag, spd) in enumerate(P.span_info):
        make(f"{i + 1:02d}", a - P.voff, b - P.voff, db - da, spd)
    # tail: hold the last frame under the end card
    tail = P.total - P.main_end
    last = P.ev["take_end"] - P.voff - 0.2
    make("99_tail", last, last + 0.2, tail, 1.0)
    lst = P.out / "concat.txt"
    lst.write_text("".join(f"file 'seg/{p.name}'\n" for p in segs), encoding="utf-8")
    run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(lst),
            "-c",
            "copy",
            str(P.out / "base.mp4"),
        ]
    )
    print("base ok", len(segs), "segments")


def loudnorm(inp, outp):
    r = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(inp),
            "-af",
            "loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
    )
    txt = r.stderr[r.stderr.rindex("{") : r.stderr.rindex("}") + 1]
    m = json.loads(txt)
    af = (
        f"loudnorm=I=-14:TP=-1.5:LRA=7:measured_I={m['input_i']}:measured_TP={m['input_tp']}:measured_LRA={m['input_lra']}"
        f":measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true,aresample=48000"
    )
    run(["ffmpeg", "-y", "-v", "error", "-i", str(inp), "-af", af, str(outp)])


def stage_final(take, bld, wav, ovdir):
    P = Plan(take, bld, wav)
    loudnorm(P.out / "narration_raw.wav", P.out / "narration.wav")
    ov = pathlib.Path(ovdir)
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        "base.mp4",
        "-framerate",
        str(FPS),
        "-i",
        str(ov / "%05d.png"),
        "-i",
        "narration.wav",
        "-filter_complex",
        "[0:v][1:v]overlay=0:0:format=auto:shortest=1[a];[a]ass=cap.ass[v]",
        "-map",
        "[v]",
        "-map",
        "2:a",
        *NVENC,
        "-r",
        str(FPS),
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-t",
        f"{P.total:.3f}",
        "-movflags",
        "+faststart",
        "throughline-demo.mp4",
    ]
    run(cmd, cwd=str(P.out))
    print("final ok")


if __name__ == "__main__":
    stage, take, bld = sys.argv[1], sys.argv[2], sys.argv[3]
    wav = sys.argv[4] if len(sys.argv) > 4 else str(HERE.parent / "build_wav")
    if stage == "plan":
        stage_plan(take, bld, wav)
    elif stage == "base":
        stage_base(take, bld, wav)
    elif stage == "final":
        stage_final(take, bld, wav, sys.argv[5])
