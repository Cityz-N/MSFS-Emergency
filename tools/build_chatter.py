"""Speaks companion/data/chatter.txt: what crews, passengers and rescuers say outside. Makes companion/data/chatter.bin and the murmur of a crowd,
companion/sounds/crowd.wav and crowd_loud.wav. Run it again after changing the text; only new lines are spoken again.

    python -X utf8 build_chatter.py <folder of the voice program (build_voices.py)> <voices.bin>

The voices are Kokoro-82M by hexgrad (Apache 2.0), made by a computer, not recordings of real people. The sound is stored as MS-ADPCM, which Windows plays by itself."""
import concurrent.futures as cf
import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "companion" / "events.py").is_file())
sys.path.insert(0, str(ROOT / "companion"))
import voices  # noqa: E402

RATE, SAMPLES, BLOCK = 16000, 512, 262          # samples and bytes in one block of the packed sound
COEF = ((256, 0), (512, -256), (0, 0), (192, 64), (240, 0), (460, -208), (392, -232))
ADAPT = (230, 230, 230, 230, 307, 409, 512, 614, 768, 614, 512, 409, 307, 230, 230, 230)
MEN = ["am_puck+am_michael", "am_fenrir+bm_fable", "bm_george+am_puck", "am_michael+bm_lewis", "am_echo+am_fenrir"]
WOMEN = ["af_bella+af_river", "af_heart+bf_isabella", "af_sarah+af_jessica", "bf_emma+af_kore", "af_alloy+af_aoede", "bf_lily+af_heart"]
CAST = {        # who: {man or woman: voices}. More than one: every line in each of them, so that two people of the same crew do not sound the same
    "cabin": {"f": ["af_bella", "af_heart+bf_emma"], "m": ["am_puck+bm_fable"]}, "pilot": {"m": ["am_michael+bm_fable", "am_fenrir+am_onyx"]},
    "medic": {"m": ["am_puck", "am_michael+am_liam"], "f": ["af_sarah"]}, "doctor": {"m": ["bm_george+bm_lewis"], "f": ["bf_emma"]},
    "fire": {"m": ["am_fenrir", "bm_george+bm_fable"]}, "police": {"m": ["am_onyx+am_fenrir", "bm_george+bm_daniel"]},
    "engineer": {"m": ["am_echo+am_michael", "am_fenrir+am_michael"]}, "hazmat": {"f": ["af_kore", "af_nova+bf_alice"]},
    "command": {"m": ["bm_george"]}, "ops": {"f": ["bf_alice+bf_emma"]}, "driver": {"m": ["am_onyx+am_puck"]},
    "reporter": {"f": ["af_nova+af_heart"], "m": ["bm_fable+bm_daniel"]}, "camera": {"m": ["am_echo+am_puck"]},
    "sailor": {"m": ["bm_daniel+am_fenrir", "am_michael"]}, "heli": {"m": ["am_puck"]}, "injured": {"m": ["am_eric+am_michael"]}, "folk": {"m": MEN, "f": WOMEN}}
MASK, RADIO = ("fire", "hazmat"), ("command", "ops")          # who speaks through a mask, and who by radio
LIVE = "lˈaɪv"             # "we're live", not "we live"
EXTRA = {       # words that no story uses: American, British
    "careful": ("kˈɛɹfəl", "kˈeəfəl"), "command": ("kəmˈænd", "kəmˈɑːnd"), "don't": ("dˈoʊnt", "dˈəʊnt"), "drive": ("dɹˈaɪv",), "easy": ("ˈiːzi",), "finally": ("fˈaɪnəli",), "he's": ("hiːz",),
    "how's": ("hˈaʊz",), "I'd": ("aɪd",), "I'll": ("aɪl",), "I'm": ("aɪm",), "I've": ("aɪv",), "it's": ("ɪts",), "kick": ("kˈɪk",), "ladies": ("lˈeɪdiz",), "lean": ("lˈiːn",), "let's": ("lˈɛts",),
    "plenty": ("plˈɛnti",), "Sam": ("sˈæm", "sˈam"), "she's": ("ʃiːz",), "squeeze": ("skwˈiːz",), "that's": ("ðæts", "ðats"), "there's": ("ðɛɹz", "ðeəz"), "they'll": ("ðeɪl",), "they're": ("ðɛɹ", "ðeə"),
    "we'll": ("wiːl",), "we're": ("wɪɹ", "wɪə"), "we've": ("wiːv",), "whoa": ("wˈoʊ", "wˈəʊ"), "you're": ("jʊɹ", "jɔː"), "allergies": ("ˈælɚdʒiz", "ˈalədʒiz"), "alongside": ("ɐlˈɔŋsˈaɪd", "ɐlˈɒŋsˈaɪd"),
    "amazing": ("ɐmˈeɪzɪŋ",), "boat": ("bˈoʊt", "bˈəʊt"), "boats": ("bˈoʊts", "bˈəʊts"), "breaths": ("bɹˈɛθs",), "can't": ("kˈænt", "kˈɑːnt"), "countryside": ("kˈʌntɹisˌaɪd",), "caused": ("kˈɔːzd",), "doesn't": ("dˈʌzənt",), "exits": ("ˈɛɡzɪts",),
    "fantastic": ("fæntˈæstɪk", "fantˈastɪk"), "folks": ("fˈoʊks", "fˈəʊks"), "footing": ("fˈʊɾɪŋ", "fˈʊtɪŋ"), "gentlemen": ("dʒˈɛntəlmən",), "goodness": ("ɡˈʊdnəs",), "guess": ("ɡˈɛs",),
    "handrail": ("hˈændɹeɪl", "hˈandɹeɪl"), "hook": ("hˈʊk",), "husband": ("hˈʌzbənd",), "isn't": ("ˈɪzənt",), "job": ("dʒˈɑːb", "dʒˈɒb"), "lane": ("lˈeɪn",),
    "misunderstanding": ("mˌɪsʌndɚstˈændɪŋ", "mˌɪsʌndəstˈandɪŋ"), "movie": ("mˈuːvi",), "mum": ("mˈʌm",), "okay": ("oʊkˈeɪ", "əʊkˈeɪ"), "paramedics": ("pˌæɹəmˈɛdɪks", "pˌaɹəmˈɛdɪks"),
    "positions": ("pəzˈɪʃənz",), "raft": ("ɹˈæft", "ɹˈaft"), "rafts": ("ɹˈæfts", "ɹˈafts"), "really": ("ɹˈiːəli", "ɹˈiəli"), "rocks": ("ɹˈɑːks", "ɹˈɒks"), "sample": ("sˈæmpəl", "sˈɑːmpəl"), "shaken": ("ʃˈeɪkən",),
    "spraying": ("spɹˈeɪɪŋ",), "steep": ("stˈiːp",), "studio": ("stˈuːdɪˌoʊ", "stjˈuːdɪˌəʊ"), "suit": ("sˈuːt",), "swim": ("swˈɪm",), "thanking": ("θˈæŋkɪŋ", "θˈaŋkɪŋ"), "train": ("tɹˈeɪn",), "units": ("jˈuːnɪts",),
    "upwind": ("ʌpwˈɪnd",), "vehicles": ("vˈiːɪkəlz", "vˈiəkəlz"), "who's": ("huːz",)}


def book():
    b = voices.Book()
    for lang, k in ((voices.US, 0), (voices.GB, -1)):
        for w, p in EXTRA.items():
            for x in {w, w[0].upper() + w[1:]}:
                b.words[lang].setdefault(x, p[k])
    return b


def read():
    """[(who, [when, ...], text, (who, answer) or None)]"""
    out, head = [], None
    for n, line in enumerate((ROOT / "companion" / "data" / "chatter.txt").read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line[0] == "#":
            continue
        m = re.fullmatch(r"\[(\w+) ([\w ]+)\]", line)
        if m:
            head = m[1], m[2].split()
            assert head[0] in CAST, f"line {n}: who is {head[0]}?"
            continue
        text, _, back = line.partition(" > ")
        reply = tuple(back.split(": ", 1)) if back else None
        assert head and (not reply or len(reply) == 2 and reply[0] in CAST), f"line {n}"
        out.append((*head, text, reply))
    return out


# ---------------------------------------------------------------- speaking
def order(b, who, sex, voice, text):
    parts = voice.split("+")
    lang = voices.GB if parts[0][0] == "b" else voices.US
    loud = text.endswith("!")
    say = []
    for s in voices.sentences(text):
        p = b.one(s, lang)
        if "live" in s.lower().split() and who == "reporter" or "live in three" in s:
            p = re.sub(r"\bl[ˈˌ]?ɪv\b", LIVE, p)
        say.append([p, 1.14 if loud else 1.04, 1.02 if loud else 1.0, 0.10 if loud else 0.16])
    tone = (voices.TONE[sex][0], voices.TONE[sex][1] * (0.9 if sex == "f" else 1.0)) if loud else None
    return {"say": say, "mix": {v: 1 / len(parts) for v in parts}, "fx": "plain", "press": 4.0 if loud else 2.6, "tone": tone}


def speak(program, todo, work, n=4):
    """todo: {name: order}. Several of the voice program at once."""
    def one(part):
        p = subprocess.Popen([str(program)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", creationflags=0x08000000 | 0x00004000)
        assert json.loads(p.stdout.readline()).get("ready")
        for k, (name, q) in enumerate(part):
            p.stdin.write(json.dumps({"id": k, "out": str(work / (name + ".wav")), **q}) + "\n")
            p.stdin.flush()
            a = json.loads(p.stdout.readline())
            assert a["ok"], a
        p.stdin.close()
        p.wait(10)
    rows = list(todo.items())
    with cf.ThreadPoolExecutor(n) as ex:
        list(ex.map(one, [rows[i::n] for i in range(n)]))


# ---------------------------------------------------------------- sound
def load(path):
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float64) / 32768, w.getframerate()


def band(x, rate, lo, hi):
    f = np.fft.rfftfreq(len(x), 1 / rate)
    return np.fft.irfft(np.fft.rfft(x) / np.sqrt(1 + (lo / np.maximum(f, 1)) ** 6) / np.sqrt(1 + (f / hi) ** 8), len(x))


def resample(x, a, b):
    """Through the spectrum: nothing above half of the new rate remains."""
    n, m = len(x), int(len(x) * b / a)
    f = np.fft.rfft(x)
    g = np.zeros(m // 2 + 1, complex)
    k = min(len(f), len(g))
    g[:k] = f[:k]
    return np.fft.irfft(g, m) * m / n


def finish(x, rate, who):
    x = np.concatenate([np.zeros(int(0.02 * rate)), x, np.zeros(int(0.06 * rate))])
    if who in MASK:                                     # through the mask: dull, with a hollow ring
        y = band(x, rate, 260, 3000)
        d = int(0.0011 * rate)
        x = y + 0.45 * np.concatenate([np.zeros(d), y[:-d]])
    elif who in RADIO:
        y = band(x, rate, 420, 2900)
        x = np.tanh(3.0 * y / max(1e-6, np.abs(y).max()))
    x = resample(band(x, rate, 90, 7300), rate, RATE)
    e = np.sort(np.abs(x))[-max(1, len(x) // 8):].mean()          # as loud as the loud parts of all the others
    x = np.tanh(x * 0.42 / max(1e-6, e))
    return x / max(1.0, np.abs(x).max() / 0.97)


def pack(x):
    """MS-ADPCM: four bits for a sample. All blocks at once, every one of the seven predictors tried for each."""
    n = -(-len(x) // SAMPLES)
    s = np.zeros(n * SAMPLES)
    s[:len(x)] = x * 32767
    s = np.round(s).astype(np.int64).reshape(n, SAMPLES)
    c1, c2 = (np.array([c[i] for c in COEF])[:, None] for i in (0, 1))
    a, b = np.broadcast_to(s[:, 1], (7, n)).copy(), np.broadcast_to(s[:, 0], (7, n)).copy()
    start = np.maximum(16, np.abs(s[:, 2:8] - s[:, 1:7]).mean(1).astype(np.int64) // 3)
    d = np.broadcast_to(start, (7, n)).copy()
    err, nib, adapt = np.zeros((7, n)), np.zeros((SAMPLES, 7, n), np.uint8), np.array(ADAPT)
    for t in range(2, SAMPLES):
        guess = (a * c1 + b * c2) >> 8
        q = np.clip(np.round((s[:, t] - guess) / d), -8, 7).astype(np.int64)
        new = np.clip(guess + q * d, -32768, 32767)
        err += (new - s[:, t]) ** 2.0
        nib[t] = q & 15
        d = np.maximum(16, d * adapt[q & 15] >> 8)
        a, b = new, a
    best, out = err.argmin(0), bytearray()
    for i in range(n):
        k = nib[2:, best[i], i]
        out += struct.pack("<Bhhh", best[i], int(start[i]), int(s[i, 1]), int(s[i, 0])) + (k[0::2] << 4 | k[1::2]).astype(np.uint8).tobytes()
    return bytes(out)


def unpack(raw):
    """The other way round, to compare."""
    out = []
    for i in range(0, len(raw), BLOCK):
        k, d, a, b = struct.unpack_from("<Bhhh", raw, i)
        c1, c2 = COEF[k]
        out += [b, a]
        for byte in raw[i + 7:i + BLOCK]:
            for q in (byte >> 4, byte & 15):
                v = max(-32768, min(32767, (a * c1 + b * c2 >> 8) + (q - 16 if q > 7 else q) * d))
                out.append(v)
                a, b, d = v, a, max(16, d * ADAPT[q] >> 8)
    return np.array(out, np.float64) / 32767


def save(path, x, rate):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def murmur(clips, seconds, many, seed, dull):
    """So many people talk at once that no word can be made out; the end runs into the beginning."""
    rng, rate = np.random.default_rng(seed), 22050
    n = int(seconds * rate)
    out = np.zeros(n)
    total = 0.0
    while total < seconds * many:
        x = clips[rng.integers(len(clips))]
        x = np.interp(np.arange(0, len(x) - 1, rng.uniform(0.86, 1.16) * RATE / rate), np.arange(len(x)), x)
        far = rng.uniform(0.25, 1.0)                    # some closer, some further away
        x = band(x, rate, 130, dull * (0.45 + 0.55 * far)) * far
        cut = rng.uniform(0.0, 0.35)                    # often only the end of a sentence
        x = x[int(len(x) * cut):]
        fade = min(len(x) // 3, 900)
        x[:fade] *= np.linspace(0, 1, fade)
        np.add.at(out, (rng.integers(n) + np.arange(len(x))) % n, x)
        total += len(x) / rate
    f = np.fft.rfftfreq(n, 1 / rate)                    # a little room around them, without an end
    echo = np.random.default_rng(seed + 1).normal(0, 1, int(0.25 * rate)) * np.exp(-np.arange(int(0.25 * rate)) / (0.06 * rate))
    room = np.zeros(n)
    room[:len(echo)] = echo / np.sqrt((echo ** 2).sum())
    out = out + 0.5 * np.fft.irfft(np.fft.rfft(out) * np.fft.rfft(room), n)
    out = np.fft.irfft(np.fft.rfft(out) * (f > 90), n)
    return np.tanh(out / np.sqrt((out ** 2).mean()) * 0.20) , rate


def main():
    folder, bank = Path(sys.argv[1]), Path(sys.argv[2])
    cache = ROOT / "build" / "chatter"
    cache.mkdir(exist_ok=True)
    b, rows, clips, todo = book(), read(), [], {}
    turn = {"m": 0, "f": 0}

    def add(who, when, text, reply):
        for sex, names in CAST[who].items():
            if who == "folk":                           # there are enough of them: each line from one man and one woman
                turn[sex] += 1
                names = [names[turn[sex] % len(names)]]
            for v in names:
                q = order(b, who, sex, v, text)
                name = hashlib.sha1(json.dumps(q, sort_keys=True).encode()).hexdigest()[:16]
                if not (cache / (name + ".wav")).exists():
                    todo[name] = q
                clips.append({"who": who, "when": when, "text": text, "sex": sex, "voice": v, "loud": text.endswith("!"), "reply": reply, "name": name})
    for who, when, text, reply in rows:
        add(who, when, text, list(reply) if reply else None)
    for who, text in dict.fromkeys(r[3] for r in rows if r[3]):
        add(who, ["answer"], text, None)
    assert not b.unknown, sorted(b.unknown)
    print(len(rows), "lines,", len(clips), "clips,", len(todo), "to be spoken")
    if todo:
        own = ROOT / "build" / "chatter" / "program"
        if own.exists():
            shutil.rmtree(own)
        shutil.copytree(folder, own)
        used = sorted({v for c in clips for v in c["voice"].split("+")} | {d for d, _ in voices.TONE.values()})
        with np.load(bank) as v:
            mean = np.mean([v[k].astype(np.float32) for k in v.files if k[:2] in ("af", "am", "bf", "bm")], axis=0)
            np.savez_compressed(own / "voices.npz", _mean=mean.astype(np.float16), **{k: v[k].astype(np.float16) for k in used})
        speak(own / voices.EXE, todo, cache)
        shutil.rmtree(own)
    data, crowd, worst = bytearray(), {False: [], True: []}, []
    for i, c in enumerate(clips):
        x = finish(*load(cache / (c.pop("name") + ".wav")), c["who"])
        raw = pack(x)
        if i % 40 == 0:
            y = unpack(raw)[:len(x)]
            worst.append(10 * np.log10((x ** 2).sum() / max(1e-9, ((y - x) ** 2).sum())))
        c.update(at=len(data), size=len(raw), seconds=round(len(x) / RATE, 2))
        data += raw
        if c["who"] == "folk":
            crowd[c["loud"]].append(x)
    head = json.dumps({"rate": RATE, "samples": SAMPLES, "block": BLOCK, "clips": clips}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    (ROOT / "companion" / "data" / "chatter.bin").write_bytes(b"CHAT" + struct.pack("<I", len(head)) + head + data)
    for name, those, many, dull in (("crowd", crowd[False], 11, 2600), ("crowd_loud", crowd[True] + crowd[False][::3], 13, 3400)):
        x, rate = murmur(those, 23.0 if name == "crowd" else 19.0, many, len(name), dull)
        save(ROOT / "companion" / "sounds" / (name + ".wav"), x, rate)
    print(f"{sum(c['seconds'] for c in clips):.0f} s of speech, {len(data) / 1e6:.1f} MB, packed sound is at least {min(worst):.0f} dB above its error")


if __name__ == "__main__":
    main()
