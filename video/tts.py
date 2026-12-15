"""Synthesize one WAV per sentence with Kokoro (af_heart, speed 0.95). Writes durations to timings."""

import json
import pathlib
import sys

import soundfile as sf
from kokoro_onnx import Kokoro

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from narration import SENTENCES

model_dir = pathlib.Path(sys.argv[1])
out = pathlib.Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
k = Kokoro(str(model_dir / "kokoro-v1.0.onnx"), str(model_dir / "voices-v1.0.bin"))
timings = {}
for sid, beat, spoken, caption, gap in SENTENCES:
    audio, sr = k.create(spoken, voice="af_heart", speed=0.95, lang="en-us")
    sf.write(out / f"{sid}.wav", audio, sr)
    timings[sid] = {"dur": len(audio) / sr, "sr": sr}
    print(sid, round(len(audio) / sr, 2), flush=True)
json.dump(timings, open(out / "timings.json", "w"), indent=1)
print("total", sum(t["dur"] for t in timings.values()))
