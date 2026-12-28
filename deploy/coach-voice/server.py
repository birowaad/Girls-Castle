"""Voice service for the speaking coach: speech -> text (Parakeet) and text -> a warm female voice (Kokoro).

Runs on the site's own server next to the website, only reachable from the server itself (127.0.0.1). The website
(app/coach/voice.py) is its only caller and has already checked who is asking. Nothing is written to disk or logged:
a recording lives in memory (and in one temporary file while ffmpeg reads it) and is gone once the text is returned.

  GET  /health                              {"ok": true, "stt": "...", "tts": "..."}
  POST /stt   body = webm / m4a / ogg / wav  {"text": "...", "seconds": 7.2, "took": 0.8}
  POST /stt-long   the same for a whole recording (a student's weekly summary, up to 30 minutes)
  POST /tts   {"text", "voice", "speed"}     audio/mpeg

The server has two processors, so one job of each kind runs at a time and a few may wait; beyond that the answer is
503 at once and the website falls back to the phone's own recognition or voice. A long recording is done one at a
time in short pieces and lets every live answer pass first, so a student talking with the coach does not wait for it.

Models (all allow commercial use): Parakeet TDT 0.6B v2/v3 by NVIDIA, CC BY 4.0 (credited on the coach page);
Kokoro-82M, Apache 2.0.
"""
import functools
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

HOST, PORT = "127.0.0.1", int(os.environ.get("COACH_VOICE_PORT", 8010))
MODELS = os.environ.get("COACH_VOICE_MODELS", "/srv/girls-castle/voice/models")
STT_DIR = os.path.join(MODELS, "parakeet")
TTS_DIR = os.path.join(MODELS, "kokoro")
THREADS = int(os.environ.get("COACH_VOICE_THREADS", 2))
MAX_AUDIO_SECONDS = 185            # the page stops recording at 180
MAX_AUDIO_BYTES = 6 * 1024 * 1024
LONG_AUDIO_SECONDS = 31 * 60       # /stt-long
LONG_AUDIO_BYTES = 10 * 1024 * 1024
MAX_TEXT = 600
MAX_WAITING = 4                    # jobs of one kind, running + waiting
WAIT_SECONDS = 12

# Kokoro 1.0's order in voices.bin; the site offers three of them (app/coach/voice.py).
VOICES = {"af_heart": 3, "af_bella": 2, "bf_emma": 21}
PIECE_SECONDS = 24                 # long answers are recognised in pieces, cut at the quietest moment


class Busy(Exception):
    pass


class Lane:
    """One job at a time, a short queue, then "busy"."""

    def __init__(self):
        self.lock, self.count, self.guard = threading.Lock(), 0, threading.Lock()

    def __enter__(self):
        with self.guard:
            if self.count >= MAX_WAITING:
                raise Busy()
            self.count += 1
        if not self.lock.acquire(timeout=WAIT_SECONDS):
            with self.guard:
                self.count -= 1
            raise Busy()

    def __exit__(self, *_):
        self.lock.release()
        with self.guard:
            self.count -= 1


# ------------------------------------------------------------------ speech -> text
def decode_audio(data, limit=MAX_AUDIO_SECONDS, timeout=20):
    """Any phone recording -> 16 kHz mono samples. Only plain audio containers are opened (no playlists or links)."""
    with tempfile.NamedTemporaryFile(prefix="coach-", suffix=".bin") as fh:
        fh.write(data)
        fh.flush()
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-protocol_whitelist", "file",
                            "-format_whitelist", "matroska,webm,mov,mp4,m4a,ogg,wav,mp3,aac", "-i", fh.name,
                            "-t", str(limit), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout, check=False)
    return np.frombuffer(r.stdout[:len(r.stdout) // 2 * 2], "<i2").astype("float32") / 32768


def pieces(x, rate=16000):
    """Cut a long answer at its quietest moments, so memory and time stay small."""
    size, out = PIECE_SECONDS * rate, []
    while len(x) > size:
        tail = x[size // 2:size]
        frame = rate // 10
        energy = (tail[:len(tail) // frame * frame].reshape(-1, frame) ** 2).mean(axis=1)
        cut = size // 2 + int(energy.argmin()) * frame + frame // 2
        out.append(x[:cut])
        x = x[cut:]
    return out + [x]


class Recogniser:
    def __init__(self):
        import sherpa_onnx
        f = functools.partial(os.path.join, STT_DIR)
        self.model = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=f("encoder.int8.onnx"), decoder=f("decoder.int8.onnx"), joiner=f("joiner.int8.onnx"),
            tokens=f("tokens.txt"), num_threads=THREADS, model_type="nemo_transducer")
        self.lane = Lane()
        self.long = threading.Lock()

    def text(self, data):
        return self.hear(decode_audio(data), long=False)

    def long_text(self, data):
        if not self.long.acquire(blocking=False):
            raise Busy()
        try:
            return self.hear(decode_audio(data, LONG_AUDIO_SECONDS, 120), long=True)
        finally:
            self.long.release()

    def piece(self, part):
        s = self.model.create_stream()
        s.accept_waveform(16000, part)
        self.model.decode_stream(s)
        return s.result.text.strip()

    def hear(self, x, long):
        if len(x) < 1600:
            return "", 0.0
        peak = float(np.abs(x).max())
        if peak < 0.003:                       # a muted microphone: do not let the model invent words
            return "", len(x) / 16000
        if peak < 0.3:                         # she speaks softly or far from the phone
            x = x * min(0.6 / peak, 12)
        words = []
        if long:
            for part in pieces(x):
                while self.lane.count:         # someone is talking with the coach: she goes first
                    time.sleep(0.2)
                with self.lane:
                    words.append(self.piece(part))
        else:
            for part in pieces(x):             # piece by piece: a long answer does not hold up the other students
                with self.lane:
                    words.append(self.piece(part))
        return " ".join(w for w in words if w), len(x) / 16000


# ------------------------------------------------------------------ text -> speech
class Speaker:
    def __init__(self):
        import onnxruntime as ort
        from misaki import en, espeak
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads = THREADS, 1
        self.model = ort.InferenceSession(os.path.join(TTS_DIR, "model.onnx"), o, providers=["CPUExecutionProvider"])
        self.voices = np.fromfile(os.path.join(TTS_DIR, "voices.bin"), dtype="<f4").reshape(-1, 510, 1, 256)
        self.ids = {}
        with open(os.path.join(TTS_DIR, "tokens.txt"), encoding="utf-8") as fh:
            for line in fh:
                sym, num = line.rstrip("\n").rsplit(" ", 1)
                self.ids[sym or " "] = int(num)
        # Names (Ibtihal, Khartoum) are not in the dictionary: espeak works out how to say them.
        self.g2p = {b: en.G2P(trf=False, british=b, fallback=espeak.EspeakFallback(british=b)) for b in (False, True)}
        self.lane = Lane()
        self.input = {i.name: i for i in self.model.get_inputs()}

    def samples(self, text, voice, speed):
        phonemes, _ = self.g2p[voice.startswith("b")](text)
        ids = [self.ids[p] for p in phonemes if p in self.ids]
        out = []
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            style = self.voices[VOICES[voice], min(len(part), 509)]
            out.append(self.model.run(None, {"tokens": np.array([[0, *part, 0]], dtype=np.int64), "style": style,
                                             "speed": np.array([speed], dtype=np.float32)})[0].reshape(-1))
        return np.concatenate(out) if out else np.zeros(0, "float32")

    @functools.lru_cache(maxsize=128)          # the same sentence again ("play again", two students): no work
    def mp3(self, text, voice, speed):
        with self.lane:
            x = self.samples(text, voice, speed)
        if not len(x):
            return b""
        pcm = (x.clip(-1, 1) * 32767).astype("<i2").tobytes()
        # 24 kbit/s MP3: about 3 KB for a second of speech, and every phone plays it.
        return subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "s16le", "-ar", "24000", "-ac", "1",
                               "-i", "-", "-c:a", "libmp3lame", "-b:a", "24k", "-f", "mp3", "-"], input=pcm,
                              stdout=subprocess.PIPE, timeout=20, check=True).stdout


STT = TTS = None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30

    def log_message(self, *_):
        pass

    def send(self, status, body, kind="application/json"):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        if status >= 400:                      # the request may not have been read to its end
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send(200, {"ok": True, "stt": "parakeet", "tts": "kokoro"}) if self.path == "/health" else self.send(404, {})

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if not 0 < size <= (LONG_AUDIO_BYTES if self.path == "/stt-long" else MAX_AUDIO_BYTES):
                return self.send(413, {"error": "size"})
            data, started = self.rfile.read(size), time.monotonic()
            if self.path in ("/stt", "/stt-long"):
                text, seconds = (STT.text if self.path == "/stt" else STT.long_text)(data)
                return self.send(200, {"text": text, "seconds": round(seconds, 1), "took": round(time.monotonic() - started, 2)})
            if self.path == "/tts":
                d = json.loads(data)
                text = re.sub(r"\s+", " ", str(d.get("text") or "")).strip()[:MAX_TEXT]
                voice = d.get("voice") if d.get("voice") in VOICES else "af_heart"
                speed = min(1.2, max(0.7, float(d.get("speed") or 0.92)))
                sound = TTS.mp3(text, voice, round(speed, 2)) if text else b""
                return self.send(200, sound, "audio/mpeg") if sound else self.send(422, {"error": "nothing to say"})
            self.send(404, {})
        except Busy:
            self.send(503, {"error": "busy"})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001  (never the text or the sound in the log: only what went wrong)
            print("coach-voice error:", type(exc).__name__, flush=True)
            self.send(500, {"error": "failed"})


def main():
    global STT, TTS
    started = time.monotonic()
    STT, TTS = Recogniser(), Speaker()
    TTS.mp3("Hello! I'm Coach Castle.", "af_heart", 0.92)       # warm up: the first student does not wait
    print(f"coach-voice ready on {HOST}:{PORT} after {time.monotonic() - started:.0f} s", flush=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
