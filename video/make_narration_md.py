"""Write video/narration.md from narration.py (spoken form, caption form, labels)."""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from narration import LABELS, SENTENCES

BEATS = {
    "B1": "Hook (cold open on the Changed card, then the empty Demo workspace)",
    "B2": "Add sources (three links, cost lines, a paywalled link)",
    "B3": "Ask and watch",
    "B4": "The flip (paste the saved copy, refresh, Changed card)",
    "B5": "Evidence brief export",
    "B6": "Feature montage (history, citations, cost, abstain, as-of date)",
    "B7": "Benchmark (honest partial run)",
    "B8": "End card",
}
out = [
    "# Narration, captions and on-screen labels",
    "",
    "Voice: Kokoro-82M, voice `af_heart`, speed 0.95. The spoken column uses respellings for the voice; the caption column is what appears on screen.",
    "",
]
cur = None
for sid, beat, spoken, cap, gap in SENTENCES:
    if beat != cur:
        out += ["", f"## {beat}: {BEATS[beat]}", ""]
        cur = beat
    out.append(f"- `{sid}` spoken: {spoken}")
    if cap:
        out.append(f"  - caption: {cap}")
out += ["", "## On-screen labels (exact wording)", ""]
for k, v in LABELS.items():
    out.append(f"- ({k}) {v}")
out.append("")
pathlib.Path(__file__).with_name("narration.md").write_text("\n".join(out), encoding="utf-8")
print("ok")
