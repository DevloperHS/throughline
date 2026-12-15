"""Find the offset between the take's logged wall clock and the video clock.

The select change at B2_ws_selected is the last visible change in the workspace box before the event.
Writes voff.json next to the take: video_time = event_time - voff.
"""

import json
import pathlib
import subprocess
import sys

import numpy as np


def main(take):
    take = pathlib.Path(take)
    ev = {
        e["name"]: e["t"]
        for e in json.load(open(take / "events.json"))
        if not e["name"].startswith("box:")
    }
    t_ev = ev["B2_ws_selected"]
    fps = 40
    r = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-t",
            "8",
            "-i",
            str(take / "take.webm"),
            "-vf",
            f"fps={fps},crop=300:50:1450:20,format=gray",
            "-f",
            "rawvideo",
            "-",
        ],
        capture_output=True,
    )
    a = np.frombuffer(r.stdout, np.uint8).reshape(-1, 50, 300).astype(float)
    m = a.mean(axis=(1, 2))
    d = np.abs(np.diff(m))
    times = (np.arange(len(d)) + 1) / fps
    idx = [i for i in range(len(d)) if d[i] > 0.12 and t_ev - 3.0 < times[i] + 0.9 < t_ev + 0.4]
    t_change = times[idx[-1]] if idx else t_ev - 0.85
    voff = t_ev - t_change
    json.dump({"voff": round(float(voff), 3)}, open(take / "voff.json", "w"))
    print("voff", round(voff, 3), "change at", t_change)


main(sys.argv[1])
