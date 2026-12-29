"""Make the spoken prompts of the speaking test (app/static/audio/placement/*.mp3) from the texts in app/placement/bank.py.

Needs the coach's voice service (deploy/coach-voice/server.py) on COACH_VOICE_URL, by default http://127.0.0.1:8010.
Run it from girls_castle/ after changing a text; only missing files are made, --all makes every file again:

    python tools/placement_audio.py [--all]
"""
import json
import os
import pathlib
import sys
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app.placement.bank import TASK_BY_ID, audio_name  # noqa: E402

OUT = ROOT / "app/static/audio/placement"
URL = os.environ.get("COACH_VOICE_URL", "http://127.0.0.1:8010") + "/tts"
OUT.mkdir(parents=True, exist_ok=True)
for name, task in {audio_name(t): t for t in TASK_BY_ID.values()}.items():
    path = OUT / f"{name}.mp3"
    if path.exists() and "--all" not in sys.argv:
        continue
    body = json.dumps({"text": task["prompt"], "voice": "af_heart", "speed": 0.92}).encode()
    with urllib.request.urlopen(urllib.request.Request(URL, body, {"Content-Type": "application/json"}), timeout=60) as r:
        path.write_bytes(r.read())
    print(path.name, path.stat().st_size)
