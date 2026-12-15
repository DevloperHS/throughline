"""Render the motion-graphic overlay as a transparent PNG sequence (30 fps) with a manual animation clock.

    python video/render_overlay.py spec.json OUTDIR [--workers 6] [--only 12.0:15.0]

Every frame is an independent Playwright screenshot of video/overlay.html at time t = n / 30, so the
result is deterministic. Frames where nothing is drawn are copies of one blank PNG.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import pathlib
import shutil

from playwright.sync_api import sync_playwright

FPS = 30
HERE = pathlib.Path(__file__).parent


def active_frames(spec, total_frames):
    on = set()
    for it in spec["items"]:
        if it["type"] == "progress":
            a, b = 0, total_frames
        else:
            a = max(0, int((it["t0"] - 0.1) * FPS))
            b = min(total_frames, int((it["t1"] + 0.1) * FPS) + 1)
        on.update(range(a, b))
    return on


def worker(args):
    wid, frames, spec_path, outdir = args
    spec = json.load(open(spec_path))
    with sync_playwright() as p:
        br = p.chromium.launch(channel="msedge", headless=True)
        pg = br.new_page(viewport={"width": 1920, "height": 1080})
        pg.goto((HERE / "overlay.html").resolve().as_uri())
        pg.evaluate("(s)=>window.build(s)", spec)
        for n in frames:
            pg.evaluate("(t)=>window.setT(t)", n / FPS)
            pg.screenshot(path=str(pathlib.Path(outdir) / f"{n:05d}.png"), omit_background=True)
        br.close()
    return wid


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("outdir")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--only", default=None, help="t0:t1 seconds, for previews")
    a = ap.parse_args()
    spec = json.load(open(a.spec))
    out = pathlib.Path(a.outdir)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    total = int(spec["duration"] * FPS) + 1
    on = sorted(active_frames(spec, total))
    if a.only:
        t0, t1 = [float(x) for x in a.only.split(":")]
        on = [n for n in on if t0 * FPS <= n <= t1 * FPS]
        frames_all = on
    else:
        frames_all = range(total)
    # blank
    with sync_playwright() as p:
        br = p.chromium.launch(channel="msedge", headless=True)
        pg = br.new_page(viewport={"width": 1920, "height": 1080})
        pg.goto((HERE / "overlay.html").resolve().as_uri())
        pg.screenshot(path=str(out / "blank.png"), omit_background=True)
        br.close()
    onset = set(on)
    for n in frames_all:
        if n not in onset:
            shutil.copyfile(out / "blank.png", out / f"{n:05d}.png")
    chunks = [on[i :: a.workers] for i in range(a.workers)]
    with mp.Pool(a.workers) as pool:
        pool.map(worker, [(i, c, a.spec, str(out)) for i, c in enumerate(chunks) if c])
    print("frames", len(frames_all), "rendered", len(on))


if __name__ == "__main__":
    main()
