"""Makes companion/sounds/*.wav: seamless loops from free recordings, plus a few generated tones.

    python -I build/build_sounds.py [--download]

Recordings: BigSoundBank.com, Joseph Sardin, CC0 (public domain). Generated here: the message tone, the American siren and the sound of a fire.
"""
import math
import site
import sys
import urllib.request
import wave
from pathlib import Path

sys.path.append(site.getusersitepackages())
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RAW, OUT = ROOT / "build" / "raw_sounds", ROOT / "companion" / "sounds"
SR = 44100
SOURCES = {     # name: (BigSoundBank number, loop length range in seconds)
    "fire": (2731, (4.0, 12.0)), "police": (886, (3.0, 9.0)), "ambulance": (1463, (4.0, 12.0)),
    "truck": (1442, (3.0, 8.0)), "water": (507, (6.0, 12.0)), "radio": (589, None),
}


def read(path):
    with wave.open(str(path)) as w:
        n, ch, sw, sr = w.getnframes(), w.getnchannels(), w.getsampwidth(), w.getframerate()
        b = w.readframes(n)
    if sw == 3:
        a = np.frombuffer(b, np.uint8).reshape(-1, 3).astype(np.int32)
        x = ((a[:, 0] << 8 | a[:, 1] << 16 | a[:, 2] << 24) >> 8) / 2 ** 23
    else:
        x = np.frombuffer(b, {2: np.int16, 4: np.int32}[sw]) / 2 ** (8 * sw - 1)
    x = np.mean([declip(c) for c in x.reshape(-1, ch).T], 0)
    if sr != SR:
        t = np.arange(int(len(x) * SR / sr)) * sr / SR
        x = np.interp(t, np.arange(len(x)), x)
    return x


def declip(x):
    """Round off the tops that were cut flat in the recording: a curve that carries on from the slopes on both sides."""
    top = np.abs(x).max()
    flat = np.abs(x) > top * 0.985
    edge = np.flatnonzero(np.diff(np.concatenate(([0], flat.astype(np.int8), [0]))))
    y, n = x.copy(), 0
    for a, b in zip(edge[::2], edge[1::2]):
        if b - a < 2 or a < 3 or b > len(x) - 3:
            continue
        a, b = a - 1, b                         # last good sample before, first good one after
        w = b - a
        t = np.arange(1, w) / w
        s0, s1 = (x[a] - x[a - 1]) * w, (x[b + 1] - x[b]) * w
        y[a + 1:b] = (2 * t ** 3 - 3 * t ** 2 + 1) * x[a] + (t ** 3 - 2 * t ** 2 + t) * s0 + (3 * t ** 2 - 2 * t ** 3) * x[b] + (t ** 3 - t ** 2) * s1
        n += 1
    if n:
        print(f"  {n} clipped peaks repaired")
    return y


def save(name, x, peak=0.8):
    x = x / max(1e-9, np.abs(x).max()) * peak
    OUT.mkdir(exist_ok=True)
    with wave.open(str(OUT / f"{name}.wav"), "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(SR)
        w.writeframes((x * 32767).astype("<i2").tobytes())
    rms = 20 * math.log10(np.sqrt((x ** 2).mean()) + 1e-9)
    print(f"{name}: {len(x) / SR:.2f} s, level {rms:.0f} dB")


def spectrum(x, hop=1024, size=4096):
    f = np.array([np.abs(np.fft.rfft(x[i:i + size] * np.hanning(size)))[2:600] for i in range(0, len(x) - size, hop)])
    return f / (np.linalg.norm(f, axis=1, keepdims=True) + 1e-9)


def loop(x, span, gaps=False):
    """Find a stretch whose end sounds like its start (a whole number of siren cycles), then cross-fade the seam."""
    hop = 1024
    env = np.array([np.sqrt((x[i:i + 8192] ** 2).mean()) for i in range(0, len(x) - 8192, hop)])
    s = spectrum(x, hop)
    n = min(len(s), len(env))
    best = (-9, 0, 0)
    w = 12                                  # compare about a quarter of a second
    lo, hi = int(span[0] * SR / hop), int(span[1] * SR / hop)
    level = np.median(env[env > np.percentile(env, 60)])
    for a in range(4, max(5, n - lo - w), 6):
        if env[a:a + w].mean() < level * 0.5:
            continue
        for b in range(a + lo, min(a + hi, n - w), 1):
            if not gaps and env[a:b].min() < level * 0.2:
                continue
            q = float((s[a:a + w] * s[b:b + w]).sum() / w) - 0.4 * abs(math.log(env[a:a + w].mean() / env[b:b + w].mean()))
            if q > best[0]:
                best = (q, a * hop, b * hop)
    q, a, b = best
    if b == 0:
        raise SystemExit("no loop found")
    d = min(4096 * 2, (b - a) // 4)
    seam = x[b:b + d * 2]                   # line the two waves up to the sample
    c = np.correlate(seam, x[a:a + d], "valid")
    b += int(np.argmax(c))
    y = x[a:b].copy()
    t = np.linspace(0, math.pi / 2, d)
    y[:d] = x[b:b + d] * np.cos(t) + x[a:a + d] * np.sin(t)
    print(f"  loop {a / SR:.2f}-{b / SR:.2f} s, match {q:.2f}")
    return y


def tone(f, seconds, decay):
    t = np.arange(int(seconds * SR)) / SR
    return sum(g * np.sin(2 * math.pi * f * k * t) for k, g in ((1, 1.0), (2, 0.25), (3, 0.12))) * np.exp(-t / decay) * np.minimum(1, t / 0.004)


def mix(*parts):
    n = max(int(at * SR) + len(x) for at, x in parts)
    y = np.zeros(n)
    for at, x in parts:
        y[int(at * SR):int(at * SR) + len(x)] += x
    return y


def siren(f, weights, seed):
    """A seamless loop with the given pitch curve (Hz per sample), heard outdoors: a few harmonics and a short echo."""
    ph = np.cumsum(f) / SR
    ph *= round(ph[-1]) / ph[-1]            # a whole number of cycles, so it loops
    rng = np.random.default_rng(seed)
    x = sum(np.sin(2 * math.pi * (k * ph + rng.random())) * g for k, g in weights)
    t = np.arange(len(x)) / SR
    echo = rng.standard_normal(len(x)) * np.exp(-t / 0.12) * (t < 0.8)
    echo *= 0.45 / np.sqrt((echo ** 2).sum())
    echo[0] += 1.0
    return np.fft.irfft(np.fft.rfft(x) * np.fft.rfft(echo), len(x))


SOFT = ((1, 1.0), (2, 0.4), (3, 0.28), (4, 0.12), (5, 0.07))
HORN = ((1, 0.8), (2, 1.0), (3, 0.7), (4, 0.45), (5, 0.3), (6, 0.18), (7, 0.1))


ELECTRONIC = ((1, 1.0), (2, 0.10), (3, 0.34), (4, 0.05), (5, 0.17), (7, 0.08))


def charge(sec, lo, hi, n=1, up=0.55):
    """The pitch of a North American electronic siren: it shoots up and gets slower towards the top, and falls the same way (user, 2026-12-29: the old ones sounded terrible)."""
    x = (np.arange(int(sec * SR)) / SR * n / sec) % 1.0
    a, k = np.where(x < up, x / up, (x - up) / (1 - up)), 2.6
    rise = (1 - np.exp(-k * a)) / (1 - math.exp(-k))
    y = lo * (hi / lo) ** np.where(x < up, rise, 1 - rise)
    w = int(0.012 * SR)                     # no corner at the top
    return np.convolve(np.concatenate((y[-w:], y, y[:w])), np.ones(w) / w, "same")[w:-w]


def horn(x):
    """Out of the loudspeaker in the grille: nothing low, nothing very high."""
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return np.fft.irfft(np.fft.rfft(x) / (1 + (380.0 / np.maximum(f, 1.0)) ** 3) / (1 + (f / 3400.0) ** 4), len(x))


def sweep(sec, lo, hi, n=1):
    """Up and down n times: slow for the wail, fast for the yelp."""
    t = np.arange(int(sec * SR)) / SR
    return lo + (hi - lo) * (0.5 - 0.5 * np.cos(2 * math.pi * n * t / sec)) ** 0.8


def tones(a, b, each, n):
    """Two notes in turn, n times, with a short glide between them."""
    k = int(each * SR)
    f = np.tile(np.concatenate((np.full(k, float(a)), np.full(k, float(b)))), n)
    w = int(0.018 * SR)
    g = np.concatenate((f[-w:], f, f[:w]))
    return np.convolve(g, np.ones(w) / w, "same")[w:-w]


def burning(sec=7.0, seed=11):
    """A fire: a low roar that comes and goes, and crackling. Everything wraps around, so it loops without a seam."""
    rng = np.random.default_rng(seed)
    n = int(sec * SR)

    def band(lo, hi, slope):
        f = np.fft.rfftfreq(n, 1 / SR)
        a = np.where(f > 0, np.maximum(f, 1) ** slope, 0) / (1 + (lo / np.maximum(f, 1)) ** 4) / (1 + (f / hi) ** 4)
        x = np.fft.irfft(a * np.exp(2j * np.pi * rng.random(len(f))), n)
        return x / np.abs(x).max()

    def slow(k):
        t = np.arange(n) / n * 2 * np.pi
        x = sum(np.cos(i * t + rng.uniform(0, 6.28)) / i ** 0.4 for i in range(1, k))
        return (x - x.min()) / (x.max() - x.min())
    x = band(45, 420, -0.6) * (0.55 + 0.45 * slow(22)) + band(700, 5200, -0.5) * 0.22 * (0.3 + 0.7 * slow(40))
    for _ in range(int(sec * 17)):
        k = int(rng.uniform(0.0015, 0.011) * SR)
        pop = rng.normal(size=k) * np.exp(-np.arange(k) / (k * 0.22)) * rng.uniform(0.05, 0.55) ** 1.6
        x[(int(rng.integers(n)) + np.arange(k)) % n] += pop
    return x


def rotor(sec=4.0, seed=5):
    """A helicopter: the beat of the blades, the rush of the air with it, and the turbine far above. Everything wraps around."""
    rng = np.random.default_rng(seed)
    n = int(sec * SR)
    t = np.arange(n) / SR
    beat = round(23.0 * sec) / sec              # blades that pass in a second
    a = (beat * t) % 1.0

    def band(lo, hi):
        f = np.fft.rfftfreq(n, 1 / SR)
        g = 1 / (1 + (lo / np.maximum(f, 1)) ** 4) / (1 + (f / hi) ** 4)
        x = np.fft.irfft(g * np.exp(2j * np.pi * rng.random(len(f))), n)
        return x / np.abs(x).max()
    slap = np.exp(-a / 0.10) * np.sin(2 * math.pi * 74 * a / beat) + 0.6 * np.exp(-a / 0.2) * np.sin(2 * math.pi * 46 * a / beat)
    every = 1 + 0.16 * np.cos(2 * math.pi * round(beat / 4 * sec) / sec * t)          # no two blades are quite alike
    whine = sum(g * np.sin(2 * math.pi * round(f * sec) / sec * t) for f, g in ((1180, 0.035), (2360, 0.02), (3110, 0.012)))
    return slap * every + band(180, 1500) * (0.22 + 0.55 * np.exp(-a / 0.25)) + band(1500, 6000) * 0.10 * (0.4 + np.exp(-a / 0.3)) + whine


def main():
    RAW.mkdir(exist_ok=True)
    for name, (num, span) in SOURCES.items():
        p = RAW / f"{num:04d}.wav"
        if not p.exists():
            if "--download" not in sys.argv:
                raise SystemExit(f"{p} is missing: run once with --download")
            r = urllib.request.Request(f"https://bigsoundbank.com/UPLOAD/bwf-en/{num:04d}.wav", headers={"User-Agent": "Mozilla/5.0"})
            p.write_bytes(urllib.request.urlopen(r, timeout=120).read())
        x = read(p)
        print(f"{name}: source {len(x) / SR:.1f} s")
        if name == "fire":
            x = x[:SR * 60]
        if name == "radio":
            k = int(2.2 * SR)                 # the busiest 2.2 seconds
            c = np.cumsum(np.abs(x))
            a = int(np.argmax(c[k:] - c[:-k]))
            x = x[a:a + k] * np.minimum(1, np.linspace(40, 0, int(2.2 * SR)))
            save(name, x, 0.6)
        else:
            save(name, loop(x, span, name == "ambulance"), 0.8)
    save("wail", horn(siren(charge(5.2, 640, 1420), ELECTRONIC, 1)), 0.7)                # North America
    save("yelp", horn(siren(charge(3.0, 680, 1420, 10), ELECTRONIC, 2)), 0.7)
    save("pinpon", siren(tones(435, 488, 0.55, 4), HORN, 3), 0.7)           # town fire engine: the French two-tone horn
    save("hilo", siren(tones(660, 880, 0.32, 6), SOFT, 4), 0.7)             # command car
    # chime and urgent are not made here: they are the user's own sound
    save("message", mix((0, tone(1046.5, 0.5, 0.12)), (0.14, tone(1318.5, 0.7, 0.16))), 0.5)                     # company message
    save("flames", burning(), 0.7)
    save("rotor", rotor(), 0.8)


if __name__ == "__main__":
    main()
