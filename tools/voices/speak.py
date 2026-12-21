"""The voice program of the optional voice download. It gets pronunciations, one JSON object per line, and writes WAV files.

    {"id": 1, "out": "file.wav", "say": [["prənˌʌnsiˈeɪʃən", 1.2, 1.03, 0.1], ...], "mix": {"am_puck": 1.0}, "fx": "plain", "press": 3.0, "tone": ["am_liam", 1.0]}
    say: pronunciation, speed, pitch, pause afterwards in seconds. Answer: {"id": 1, "ok": true, "seconds": 4.2}

Kokoro-82M (Apache 2.0) by hexgrad, run with ONNX Runtime (MIT) and NumPy (BSD). It never sees text, so it needs no text-to-speech front end.
"""
import json
import os
import sys
import wave
from pathlib import Path

try:
    import numpy as np
    import onnxruntime as ort
except Exception as ex:                 # told to the companion, never in a window of its own
    os.write(1, (json.dumps({"ok": False, "fatal": True, "error": f"{type(ex).__name__}: {str(ex).strip()[:300]}"}) + "\n").encode("utf-8"))
    os._exit(3)

SR = 24000
HERE = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(os.environ.get("VOICE_DATA") or Path(__file__).resolve().parent)
rng = np.random.default_rng()


def gap(d):
    return np.zeros(int(d * SR))


def norm(x, p=0.8):
    return x / max(1e-6, np.abs(x).max()) * p


def noise(amount, n):
    return rng.normal(0, amount, n)


def band(x, lo, hi):
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return np.fft.irfft(np.fft.rfft(x) / np.sqrt(1 + (lo / np.maximum(f, 1)) ** 8) / np.sqrt(1 + (f / hi) ** 8), len(x))


def tone(f, d, decay):
    t = np.arange(int(d * SR)) / SR
    return np.sin(2 * np.pi * f * t) * np.exp(-decay * t) * np.minimum(1, t * 200)


def press(x, amount):
    """Evens out loud and soft, as somebody who speaks up."""
    e = np.sqrt(np.convolve(x ** 2, np.ones(480) / 480, "same")) + 0.02
    return norm(x * (e / e.max()) ** (1 / amount - 1))


# ---------------------------------------------------------------- how it reaches the flight deck
def plain(x):
    return norm(x, 0.78)


def intercom(x):
    return np.concatenate([norm(tone(587, 0.4, 5), 0.35), norm(tone(466, 0.6, 5), 0.35), norm(np.tanh(1.8 * norm(band(x, 240, 4400))), 0.72)])


def headset(x):
    y = band(np.concatenate([gap(0.05), x]), 230, 3800)
    return norm(np.tanh(2.4 * norm(y + band(noise(0.05, len(y)), 80, 1200))), 0.72)


def sat(x):
    y = norm(band(np.concatenate([gap(0.25), x, gap(0.2)]), 350, 3000))
    n = int(0.02 * SR)
    f = np.fft.rfft(y[:len(y) // n * n].reshape(-1, n))
    y = np.fft.irfft(np.round(f * 3) / 3, n).ravel()           # speech squeezed through a satellite
    y = band(y + noise(0.007, len(y)), 330, 3100)
    c = norm(tone(1175, 0.16, 2), 0.28)
    return np.concatenate([c, gap(0.09), c, gap(0.3), norm(y, 0.7)])


def phone(x):
    return norm(band(np.concatenate([gap(0.08), x]), 300, 3400), 0.7)


def outside(x):
    return norm(band(x, 90, 9500) + band(noise(0.022, len(x)), 60, 800), 0.78)


def radio(x):
    y = np.concatenate([gap(0.1), x, gap(0.08)])
    y = band(np.tanh(2.6 * norm(band(y, 360, 2900))) + noise(0.04, len(y)), 340, 3100)
    return norm(np.concatenate([y, band(noise(0.3, int(0.08 * SR)), 600, 3000)]), 0.7)


FX = {f.__name__: f for f in (plain, intercom, headset, sat, phone, outside, radio)}


class Speaker:
    def __init__(self):
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads = max(1, min(4, (os.cpu_count() or 4) // 3)), 1
        self.ses = ort.InferenceSession(str(HERE / "model.onnx"), o, providers=["CPUExecutionProvider"])
        self.vocab = json.loads((HERE / "vocab.json").read_text(encoding="utf-8"))
        with np.load(HERE / "voices.npz") as v:
            self.voices = {k: v[k] for k in v.files}

    def one(self, ph, style, speed, pitch):
        ids = [self.vocab[c] for c in ph if c in self.vocab][:500]
        if not ids:
            return gap(0.05)
        x = self.ses.run(None, {"tokens": np.array([[0, *ids, 0]], np.int64), "style": style[len(ids)].reshape(1, -1).astype(np.float32), "speed": np.array([speed / pitch], np.float32)})[0]
        x = np.asarray(x, np.float64).ravel()
        x = np.interp(np.arange(0, len(x) - 1, pitch), np.arange(len(x)), x)
        on = np.flatnonzero(np.abs(x) > 0.012 * np.abs(x).max() + 0.002)
        return x[max(0, on[0] - 240):on[-1] + 700] if len(on) else gap(0.05)

    def say(self, q):
        style = sum(self.voices[v].astype(np.float32) * w for v, w in q["mix"].items())
        if q.get("tone") and q["tone"][0] in self.voices:          # [voice, strength]: the second half of the style (intonation) of a livelier voice
            d, boost = q["tone"]
            style = style.copy()
            style[..., 128:] = self.voices[d][..., 128:]
            if boost != 1.0 and "_mean" in self.voices:
                m = self.voices["_mean"].astype(np.float32)
                style[..., 128:] = m[..., 128:] + boost * (style[..., 128:] - m[..., 128:])
        parts = []
        for ph, speed, pitch, pause in q["say"]:
            y = self.one(ph, style, speed, pitch)
            parts += [press(y, q["press"]) if q.get("press") else norm(y), gap(pause)]
        x = np.clip(FX[q.get("fx", "plain")](np.concatenate(parts)), -1, 1)
        tmp = q["out"] + ".part"
        with wave.open(tmp, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(SR)
            w.writeframes((x * 32767).astype("<i2").tobytes())
        os.replace(tmp, q["out"])
        return len(x) / SR


def main():
    out = open(sys.stdout.fileno(), "w", encoding="utf-8", buffering=1, closefd=False)
    s = Speaker()
    print(json.dumps({"ready": True}), file=out)
    for line in open(sys.stdin.fileno(), encoding="utf-8", closefd=False):          # ends when the companion ends
        q = {}
        try:
            q = json.loads(line)
            a = {"id": q["id"], "ok": True, "seconds": round(s.say(q), 2)}
        except Exception as ex:
            a = {"id": q.get("id"), "ok": False, "error": f"{type(ex).__name__}: {ex}"}
        try:
            print(json.dumps(a), file=out)
        except OSError:                     # nobody listens any more (the companion was closed): end quietly
            os._exit(0)


if __name__ == "__main__":
    try:
        main()
    except BaseException as ex:             # never a window: one line for the companion, if it still listens
        try:
            os.write(1, (json.dumps({"ok": False, "fatal": True, "error": f"{type(ex).__name__}: {ex}"}) + "\n").encode("utf-8"))
        except BaseException:
            pass
        os._exit(3)
