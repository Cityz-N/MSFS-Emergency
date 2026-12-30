"""Optional voices for the messages. The voice program is a separate download; without it nothing here does anything.
Messages are prepared as they arrive, and only heard once the pilot has opened the panel or the pop-up."""
from __future__ import annotations

import gzip
import hashlib
import json
import logging
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import wave
import zipfile
from pathlib import Path

log = logging.getLogger("voices")
DATA = Path(__file__).resolve().parent / "data"
EXE = "Emergency Voices.exe"
IDLE = 300.0            # seconds without a message until the voice program ends and gives its memory back
NATO = "Alpha Bravo Charlie Delta Echo Foxtrot Golf Hotel India Juliett Kilo Lima Mike November Oscar Papa Quebec Romeo Sierra Tango Uniform Victor Whiskey X-ray Yankee Zulu".split()
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()

US, GB = "en-us", "en-gb"
# who: (voices, language, sound in the air, on the ground, evened out, kind)       kind: crew, services, company (text by ACARS unless urgent), atc (off unless wanted)
# evened out: only a little. Three and more took the breath out of them, and they sounded like machines
OFFICE = ({"am_eric": 0.5, "am_liam": 0.5}, US, "sat", "phone", 1.5, "company")
ROLES = {
    "First officer": ({"am_michael": 0.55, "bm_fable": 0.45}, US, "plain", "plain", 1.5, "crew"),
    "Purser": ({"af_heart": 0.6, "bf_emma": 0.4}, GB, "intercom", "intercom", 1.5, "crew"),
    "Cabin crew": ({"af_heart": 1.0}, US, "intercom", "intercom", 0, "crew"),
    "Doctor": ({"bm_george": 1.0}, GB, "intercom", "intercom", 0, "crew"),
    "Midwife": ({"bf_isabella": 1.0}, GB, "intercom", "intercom", 0, "crew"),
    "Groom": ({"am_puck": 0.5, "bm_george": 0.5}, GB, "intercom", "outside", 0, "crew"),
    "Fire chief": ({"bm_george": 0.5, "bm_fable": 0.5}, GB, "radio", "headset", 2.0, "services"),
    "Hazmat crew": ({"am_michael": 0.5, "bm_george": 0.5}, GB, "radio", "headset", 0, "services"),
    "Police": ({"bm_george": 0.5, "am_fenrir": 0.5}, GB, "phone", "outside", 1.5, "services"),
    "Paramedic": ({"am_puck": 1.0}, US, "phone", "outside", 0, "services"),
    "Ambulance crew": ({"am_puck": 1.0}, US, "phone", "outside", 0, "services"),
    "Engineer": ({"am_fenrir": 0.6, "am_michael": 0.4}, US, "phone", "headset", 0, "services"),
    "Ground crew": ({"am_fenrir": 0.6, "am_michael": 0.4}, US, "headset", "headset", 0, "services"),
    "Ramp crew": ({"am_fenrir": 0.6, "am_michael": 0.4}, US, "headset", "headset", 0, "services"),              # as the ground crew: on the headset at the nose wheel
    "Load control": ({"am_michael": 1.0}, US, "phone", "outside", 0, "services"),
    "Handling agent": ({"bf_emma": 1.0}, GB, "phone", "outside", 0, "services"),
    "Ground staff": ({"bf_emma": 1.0}, GB, "phone", "outside", 0, "services"),
    "De-icing crew": ({"am_michael": 1.0}, US, "headset", "headset", 0, "services"),
    "Airport operations": ({"bm_fable": 1.0}, GB, "phone", "headset", 0, "services"),
    "Vet": ({"af_bella": 1.0}, US, "phone", "outside", 0, "services"),
    "Customs": ({"bm_daniel": 0.5, "bm_george": 0.5}, GB, "phone", "outside", 0, "services"),
    "Health authority": ({"af_bella": 0.5, "bf_emma": 0.5}, GB, "phone", "outside", 0, "services"),
    "Reporter": ({"af_sarah": 0.5, "af_bella": 0.5}, US, "phone", "outside", 0, "services"),
    "Coast guard": ({"am_onyx": 0.6, "bm_fable": 0.4}, GB, "radio", "radio", 0, "services"),
    "Helicopter crew": ({"am_liam": 0.5, "am_fenrir": 0.5}, US, "radio", "radio", 0, "services"),
    "Fighter pilot": ({"am_liam": 0.6, "am_michael": 0.4}, US, "radio", "radio", 0, "services"),
    "Dispatch": OFFICE,
    "Maintenance": ({"am_michael": 0.5, "am_eric": 0.5}, US, "sat", "phone", 1.5, "company"),
    "Operations": ({"bf_emma": 0.6, "af_bella": 0.4}, GB, "sat", "phone", 1.5, "company"),
    "Medical advice": ({"af_bella": 1.0}, US, "sat", "phone", 0, "crew"),           # a call that the crew asked for
    "ATC": ({"bm_daniel": 1.0}, GB, "radio", "radio", 0, "atc"),
    "Tower": ({"bm_daniel": 0.4, "bm_fable": 0.6}, GB, "radio", "radio", 0, "atc"),
    "Ground control": ({"bf_emma": 0.7, "bf_isabella": 0.3}, GB, "radio", "radio", 0, "atc"),
    "Ramp control": ({"bf_emma": 0.7, "bf_isabella": 0.3}, GB, "radio", "radio", 0, "atc"),
    "Another aircraft": ({"am_michael": 0.5, "am_liam": 0.5}, US, "radio", "radio", 0, "atc"),
}
CAPTAIN = {"male": ({"am_onyx": 0.5, "am_fenrir": 0.5}, US, "plain", "plain", 0, "crew"), "female": ({"af_sarah": 0.6, "bf_isabella": 0.4}, US, "plain", "plain", 0, "crew")}        # the pilot
TONE = {"m": ("am_liam", 1.0), "f": ("af_bella", 2.0)}        # emergencies: the intonation of a livelier voice, chosen by ear: men am_liam as it is, women af_bella twice as strong
TUNE = {"m": ("am_puck", 1.0), "f": ("af_sarah", 1.0)}        # everything else: the melody of the voices whose pitch moves most (measured), so that nobody reads from a list
TUNES = {"Fire chief": ("am_fenrir", 1.0), "Engineer": ("am_fenrir", 1.0), "Ground crew": ("am_fenrir", 1.0), "Ramp crew": ("am_fenrir", 1.0), "Police": ("bm_fable", 1.0), "Doctor": ("bm_fable", 1.0), "Purser": ("af_heart", 1.5),
         "Operations": ("af_heart", 1.5), "Maintenance": ("am_fenrir", 1.0), "Medical advice": None, "Coast guard": None}         # not all with the same one. None, and everybody at air traffic control: calm, as they are
PACE = {1: (1.04, 0.24), 2: (1.11, 0.18), 3: (1.19, 0.11)}        # how pressing: speed, pause. The pitch is left alone: moving it afterwards sounds like a machine
SILENCE = 5.5           # seconds that "..." lasts: a controller who waits for an answer that does not come (user, 2026-12-29)
LONG = 230              # signs spoken in one breath. Sentences spoken together flow into each other; one by one each has the same melody


def manner(who, level):
    """Speed and pauses of somebody at this level of urgency."""
    v, pause = PACE[level]
    if who == "Fire chief":
        return (v + 0.05, pause * 0.7) if level > 1 else (1.09, pause)
    if ROLES.get(who, OFFICE)[5] == "company":
        return min(v, 1.13), 0.2
    return (v if ROLES.get(who, OFFICE)[4] else min(v, 1.15)), pause          # some sound natural only without changing them much


def breath(parts, speed, pause, seed):
    """[[pronunciation, speed, pitch, pause], ...] from [(pronunciation, called out)]: a cry at the beginning stands alone and is faster, what follows is said in one go. Nobody says two
    messages at quite the same speed."""
    rng, out = random.Random(seed), []
    for p, cry in parts:
        if out and not out[-1][1] and len(out[-1][0]) + len(p) < LONG:
            out[-1][0] += " " + p
        else:
            out.append([p, cry and not out])
    return [[p, round((speed + (0.06 if cry else 0)) * rng.uniform(0.97, 1.03), 3), 1.0, round(pause * (0.5 if cry else 1.0) * rng.uniform(0.8, 1.25), 3)] for p, cry in out]


# ---------------------------------------------------------------- text to pronunciation, from a prepared list
def number(n):
    n = int(n)
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10 - 2] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    if n < 1000:
        return ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " and " + number(n % 100))
    if n < 1000000 and n % 100 == 0:
        return (number(n // 1000) + " thousand" if n % 1000 == 0 else number(n // 1000) + " thousand " + number(n % 1000)).strip()
    return " ".join(ONES[int(c)] for c in str(n))


SIDE = {"": "", "L": " left", "R": " right", "C": " center"}


# letters of the names of fixes, as they are said. The simulator and the libraries have a quarter of a million of these made-up words: nobody can prepare them all
PAIRS = {"TH": "θ", "SH": "ʃ", "CH": "tʃ", "PH": "f", "CK": "k", "QU": "kw", "NG": "ŋ", "EE": "iː", "EA": "iː", "IE": "iː", "OO": "uː", "AI": "eɪ", "AY": "eɪ", "EI": "eɪ", "EY": "eɪ", "AU": "ɔː", "AW": "ɔː", "OU": "aʊ", "OW": "aʊ", "OA": "oʊ", "OI": "ɔɪ", "OY": "ɔɪ", "EU": "uː"}
SINGLE = {"A": "æ", "B": "b", "D": "d", "E": "ɛ", "F": "f", "G": "ɡ", "H": "h", "I": "ɪ", "J": "dʒ", "K": "k", "L": "l", "M": "m", "N": "n", "O": "ɑː", "P": "p", "Q": "k", "R": "ɹ", "S": "s", "T": "t", "U": "ʌ", "V": "v", "W": "w", "X": "ks", "Z": "z"}
LAST = {"A": "ə", "E": "iː", "I": "iː", "O": "oʊ", "U": "uː", "Y": "i"}


def guess(word, lang="en-us"):
    """How a fix sounds: ALSAN, KEDON. "" if nobody can say it, then it is only spelled."""
    w = word.upper()
    if not re.search(r"[AEIOUY]", w) or re.search(r"[^AEIOUY]{4}", w) or re.match(r"[^AEIOUYHLRW]{3}", w):
        return ""
    out, i, vowels = [], 0, 0
    while i < len(w):
        two, c, after = w[i:i + 2], w[i], w[i + 1:i + 2]
        if two in PAIRS:
            p, i = PAIRS[two], i + 2
        else:
            p = LAST[c] if i == len(w) - 1 and c in LAST and vowels else "s" if c == "C" and after in tuple("EIY") else "k" if c == "C" else "j" if c == "Y" and after in tuple("AEIOU") else "ɪ" if c == "Y" else "oʊ" if c == "O" and re.match(r"O[^AEIOUY][AEIOUY]", w[i:]) else "uː" if c == "U" and re.match(r"U[^AEIOUY][AEIOUY]", w[i:]) else "z" if c == "X" and not i else SINGLE[c]
            i += 1
        if out and out[-1] == p and p not in "iːuː":           # a double letter is said once
            continue
        if p[0] in "æɛɪɑʌəioueaɔ":
            vowels += 1
            p = "ˈ" + p if vowels == 1 else p
        out.append(p)
    s = "".join(out)
    return s.replace("oʊ", "əʊ").replace("ɑː", "ɒ") if lang == "en-gb" else s


def clean(text):
    """The words as somebody says them: 14C is fourteen Charlie, LFPG is Lima Foxtrot Papa Golf."""
    letters = lambda s: " ".join(NATO[ord(c) - 65] if c.isalpha() else ONES[int(c)] for c in s)
    text = text.replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"').replace('"', "").replace(" - ", ", ").replace("%", " percent")
    text = re.sub(r"\b(\d{4})Z\b", lambda m: " ".join(ONES[int(c)] for c in m[1]) + " Zulu", text)
    text = re.sub(r"(?<=axiway )[A-Z]{1,3}\b|(?<=between )[A-Z]{1,3}(?= and [A-Z0-9]+\b)", lambda m: letters(m[0]), text)
    text = re.sub(r"(?<=axiways )[A-Z0-9]+(?:(?:, | and )[A-Z0-9]+)+", lambda m: re.sub(r"\b[A-Z]{1,3}\b", lambda k: letters(k[0]), m[0]), text)
    text = re.sub(r"\b(\d{2})([LRC]?)/(\d{2})([LRC]?)\b", lambda m: " ".join(ONES[int(c)] for c in m[1]) + SIDE[m[2]] + ", " + " ".join(ONES[int(c)] for c in m[3]) + SIDE[m[4]], text)      # a runway
    text = re.sub(r"\b(\d{1,2})([LR])\b", lambda m: number(m[1]) + (" left" if m[2] == "L" else " right"), text)
    text = re.sub(r"\b(\d{1,2})([A-K])\b", lambda m: number(m[1]) + " " + NATO[ord(m[2]) - 65], text)
    text = re.sub(r"\b[A-Z]{2,3}\d{1,4}[A-Z]{0,2}\b", lambda m: letters(m[0]), text)
    text = re.sub(r"\b(Skylark|Marigold|Sunbeam|Kingfisher Blue) (\d+)", lambda m: f"{m[1]} {letters(m[2])}", text)          # a callsign: eight six six
    text = re.sub(r"\b[A-Z]\d{1,3}[A-Z]?\b", lambda m: letters(m[0]), text)            # a stand or a taxiway
    text = re.sub(r"(?<=direct )([A-Z]{5})\b", lambda m: (m[1] + ", " if guess(m[1]) else "") + letters(m[1]), text)            # a fix: as a word, and then spelled (user, 2026-12-29)
    text = re.sub(r"(?<=heading )\d{3}\b", lambda m: " ".join(ONES[int(c)] for c in m[0]), text)
    text = re.sub(r"\b[A-Z]{4}\b", lambda m: letters(m[0]), text)
    text = re.sub(r"\b(year|month|week|day)-old\b", r"\1 old", text)
    text = re.sub(r"\b(\d{3})(?= degrees at)", lambda m: " ".join(ONES[int(c)] for c in m[1]), text)          # the wind: two four zero
    text = re.sub(r"(\d+)-(?=[a-z])", r"\1 ", text)
    text = re.sub(r"(\d+)\.(\d+)", lambda m: number(m[1]) + " point " + " ".join(ONES[int(c)] for c in m[2]), text)
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    text = re.sub(r"\d+", lambda m: number(m[0]), text)
    return re.sub(r"\s+", " ", text).strip()


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", clean(text)) if re.search(r"\w", s)]


class Book:
    """Whole sentences as prepared; one with changing words in it is put together word by word."""

    def __init__(self, path=DATA / "speech.json.gz"):
        self.say, self.words, self.unknown = {}, {}, set()
        if path.exists():
            d = json.loads(gzip.decompress(path.read_bytes()).decode("utf-8"))
            self.say, self.words = d["say"], d["words"]

    def one(self, s, lang):
        known = self.say.get(lang, {}).get(s)
        if known:
            return known
        w, out = self.words.get(lang, {}), []
        for t in s.split():
            m = re.match(r"^(\W*)(.*?)(\W*)$", t)
            core = m[2]
            p = w.get(core) or w.get(core.lower()) or w.get(core.capitalize())
            if not p and "-" in core:
                p = " ".join(filter(None, (w.get(x) or w.get(x.lower()) for x in core.split("-"))))
            if not p and re.fullmatch(r"[A-Z]{5}", core):
                p = guess(core, lang)
            if not p:
                self.unknown.add(core)
                continue
            out.append(p + "".join(c for c in m[3] if c in ".,!?;:"))
        return " ".join(out)

    def with_callsign(self, s, lang, call):
        """A sentence with the callsign in front of it or behind it is spoken like the same sentence without it: that one was prepared as a whole."""
        if call and call in s and s not in self.say.get(lang, {}):
            if s.startswith(call + ", "):
                rest = s[len(call) + 2:]
                return self.one(call + ",", lang) + " " + self.one(rest[:1].upper() + rest[1:], lang)
            m = re.match(r"(.*), " + re.escape(call) + r"([.!?]*)$", s)
            if m:
                whole = self.one(m[1] + (m[2] or "."), lang)
                return whole.rstrip(".!? ") + ", " + self.one(call, lang) + (m[2] or ".")
        return self.one(s, lang)


class Voices(threading.Thread):
    def __init__(self, app, folder, program=None):
        super().__init__(daemon=True, name="voices")
        self.app, self.dir, self.program = app, Path(folder) / "voices", program       # program: for tests, instead of the exe
        self.pack = json.loads((DATA / "voices.json").read_text(encoding="utf-8")) if (DATA / "voices.json").exists() else {}
        self.busy, self.part, self.error, self.seen = False, 0, "", 0.0
        self.book, self.proc, self.used, self.made, self.count = None, None, 0.0, {}, 0
        self.heard, self.line, self.until, self.again, self.failed = set(), None, 0.0, False, 0
        self.tmp, self.stopping, self.test = None, False, None

    # ------------------------------------------------ what the settings show and change
    def conf(self, k, other):
        return self.app.engine.config.get(k, other)

    @property
    def there(self):
        return bool(self.program) or (self.dir / EXE).is_file() and (self.dir / "model.onnx").is_file()

    @property
    def on(self):
        return self.there and bool(self.conf("voice", False)) and not self.busy

    def snapshot(self):
        return {"there": self.there, "on": self.on, "busy": self.busy, "part": self.part, "error": self.error, "mb": round(self.pack.get("size", 0) / 1e6), "volume": self.conf("voice_volume", 80),
                "company": self.conf("voice_company", "urgent"), "captain": self.conf("voice_captain", "male"), "atc": bool(self.conf("voice_atc", False)), "again": bool(self.on and self.last()), "talking": time.monotonic() < self.until}

    def change(self, q):
        c, do = self.app.engine.config, q.get("do")
        if isinstance(q.get("on"), bool):
            c["voice"], self.failed, self.error = q["on"], 0, ""
            if not q["on"]:
                self.hush()
        if isinstance(q.get("atc"), bool):
            c["voice_atc"] = q["atc"]
        if q.get("company") in ("acars", "urgent", "voice"):
            c["voice_company"] = q["company"]
        if q.get("captain") in ("off", *CAPTAIN):
            c["voice_captain"] = q["captain"]
        if isinstance(q.get("volume"), (int, float)):
            c["voice_volume"] = max(0, min(100, int(q["volume"])))
        self.app.engine.save()
        if do == "again":
            self.again = True
        elif do == "test":
            me = self.conf("voice_captain", "male") != "off"
            self.test = (("test", time.time(), ""), "Captain" if me else "First officer", "Land as soon as possible." if me else "Your decision, captain.", me)
        elif do in ("download", "file", "remove") and not self.busy:
            self.busy, self.part, self.error = True, 0, ""
            threading.Thread(target=self.work, args=(do, str(q.get("path") or "").strip().strip('"')), daemon=True).start()

    # ------------------------------------------------ getting the download
    def work(self, do, path):
        try:
            self.end()
            if do == "remove":
                if self.dir.exists():
                    shutil.rmtree(self.dir)
                self.app.engine.config["voice"] = False
            else:
                self.install(Path(path) if do == "file" else self.fetch())
                self.app.engine.config["voice"] = True          # who gets them wants to hear them
            self.app.engine.save()
            log.info("voices: %s finished", do)
        except (OSError, ValueError, zipfile.BadZipFile) as ex:
            log.warning("voices: %s: %s", do, ex)
            self.error = str(ex) if isinstance(ex, ValueError) else f"That did not work: {ex}"
        self.busy = False

    def fetch(self):
        if not self.pack.get("url"):
            raise ValueError("There is no download address yet. Use a file instead")
        to = self.dir.with_name("voices.download")
        with urllib.request.urlopen(urllib.request.Request(self.pack["url"], headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r, to.open("wb") as f:
            size, done = int(r.headers.get("Content-Length") or self.pack["size"]), 0
            while b := r.read(1 << 18):
                f.write(b)
                done += len(b)
                self.part = min(95, round(95 * done / size))
        return to

    def install(self, file):
        if not file.is_file():
            raise ValueError("That file is not there")
        h = hashlib.sha256()
        with file.open("rb") as f:
            while b := f.read(1 << 20):
                h.update(b)
        if h.hexdigest() != self.pack.get("sha256"):
            if file.name == "voices.download":
                file.unlink()
            raise ValueError("This is not the voice file that belongs to this version, or it is damaged. Nothing was changed")
        new = self.dir.with_name("voices.new")
        if new.exists():
            shutil.rmtree(new)
        with zipfile.ZipFile(file) as z:
            z.extractall(new)
        self.part = 98
        if self.dir.exists():
            shutil.rmtree(self.dir)
        new.rename(self.dir)
        if file.name == "voices.download":
            file.unlink()

    # ------------------------------------------------ who is heard
    def audible(self, who, a):
        if who in ("You", "Captain"):
            return self.conf("voice_captain", "male") in CAPTAIN
        kind = ROLES.get(who, OFFICE)[5]
        if kind == "atc":
            return bool(self.conf("voice_atc", False))
        if kind == "company":
            how = self.conf("voice_company", "urgent")
            return how == "voice" or how == "urgent" and (a["worst"] == 3 or self.app.director.last in "gohip")
        return True

    def lines(self):
        """The messages of the event going on: (key, who, text, by the pilot)."""
        a = self.app.director.s["active"]
        if not a:
            return []
        return [((a["n"], 0, a["text"]), a["from"], a["text"], False)] + [((a["n"], t["time"], t["text"]), t["by"], t["text"], t["me"] or t["by"].endswith(" decided")) for t in a["talk"]]

    def last(self):
        a = self.app.director.s["active"]
        x = next((x for x in reversed(self.lines()) if not x[3]), None)
        return x if x and self.audible(x[1], a) else None

    def due(self):
        """What has not been heard: how it began, and the latest. Once the pilot has answered: the answer, and then what comes back."""
        a, ls = self.app.director.s["active"], self.lines()
        mine = next((x for x in ls[:-3:-1] if x[1] == "You"), None)
        mine = [mine] if mine and mine[0] not in self.heard and time.time() - mine[0][1] < 45 and self.audible("You", a) else []
        first = [ls[0]] if ls and len(ls) < 6 and ls[0][0] not in self.heard and self.audible(ls[0][1], a) else []          # what happened is said before anybody answers it, however fast the pilot is (user, 2026-12-29)
        if not ls or ls[-1][3]:
            return first + mine
        return first + mine + [x for x in ls[-1:] if x not in first and x[0] not in self.heard and self.audible(x[1], a)]

    def order(self, x):
        """Everything the voice program needs for a message."""
        a, (key, who, text, _) = self.app.director.s["active"], x
        mine = who in ("You", "Captain")
        mix, lang, air, ground, even, _ = CAPTAIN[self.conf("voice_captain", "male")] if mine else ROLES.get(who, OFFICE)
        level = 2 if key[0] == "test" or not a else max(1, min(3, a["sev"]) - (1 if a["end"] or a["trend"] == "better" else 0))
        if mine and text[-1:] not in ".!?":
            text += "."
        speed, pause = (min(PACE[level][0], 1.15), PACE[level][1]) if mine else manner(who, level)
        self.book = self.book or Book()
        say, call = [], (a["words"].get("callsign") if a else "") or ""
        for part in text.split(" ... "):
            if say:
                say[-1][3] = SILENCE
            say += breath([(p, s.endswith("!") and level > 1) for s in sentences(part) if (p := self.book.with_callsign(s, lang, clean(call)))], speed, pause, part)
        sex, kind = max(mix, key=mix.get)[1], "crew" if mine else ROLES.get(who, OFFICE)[5]
        tone = None if kind == "atc" else TONE[sex] if level == 3 and kind != "company" else TUNES.get(who, TUNE[sex])
        return {"say": say, "mix": mix, "fx": ground if self.app.director.last in "gohip" else air, "press": even, "tone": tone} if say else None

    # ------------------------------------------------ the voice program
    def start_program(self):
        if self.proc and self.proc.poll() is None:
            return
        self.tmp = self.tmp or Path(tempfile.mkdtemp(prefix="emergency-voices-"))
        self.proc = subprocess.Popen(self.program or [str(self.dir / EXE)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                                     creationflags=0x08000000 | 0x00004000)          # no window, and less important than the simulator
        threading.Thread(target=self.listen, args=(self.proc,), daemon=True).start()

    def listen(self, proc):
        for line in proc.stdout:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("fatal"):
                log.warning("the voice program cannot work: %s", r.get("error"))
            m = next((m for m in list(self.made.values()) if m["id"] == r.get("id")), None)
            if m:
                m["state"] = "ready" if r["ok"] else "failed"
                if not r["ok"]:
                    log.warning("a message could not be spoken: %s", r.get("error"))
        if proc is self.proc and not self.stopping and proc.poll() not in (0, None):
            self.failed += 1
            log.warning("the voice program ended by itself (%s)", proc.poll())

    def end(self):
        p, self.proc = self.proc, None
        self.hush()
        if p and p.poll() is None:
            p.stdin.close()
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
        self.made = {}

    def prepare(self, x):
        if x[0] in self.made:
            return self.made[x[0]]
        q = self.order(x)
        self.count += 1
        m = self.made[x[0]] = {"id": self.count, "state": "failed", "file": None, "ordered": time.monotonic()}
        if q:
            self.start_program()
            m.update(state="working", file=str(self.tmp / f"{self.count}.wav"))
            self.proc.stdin.write(json.dumps({"id": m["id"], "out": m["file"], **q}) + "\n")
            self.proc.stdin.flush()
        self.used = time.monotonic()
        return m

    def play(self, m):
        with wave.open(m["file"]) as w:
            raw, rate = w.readframes(w.getnframes()), w.getframerate()
        self.app.player.speech = (raw, rate, self.conf("voice_volume", 80) / 100)
        self.until = time.monotonic() + len(raw) / 2 / rate + 0.35
        self.used = time.monotonic()

    def hush(self):
        if time.monotonic() < self.until:
            self.app.player.speech = (b"", 0, 0.0)
        self.until, self.line = 0.0, None

    def run(self):
        while not self.stopping:
            time.sleep(0.1)
            try:
                with self.app.lock:
                    self.step()
            except (OSError, ValueError, wave.Error) as ex:
                self.failed += 1
                log.warning("voices: %s", ex)
            if self.failed >= 3 and not self.error:
                self.error = "The voice program does not work on this PC. Its folder may be blocked by an antivirus program"
            if self.proc and time.monotonic() - self.used > IDLE:
                self.end()

    def step(self):
        d, now = self.app.director, time.monotonic()
        d.hold = now < self.until               # nobody presses for a decision while somebody is speaking
        if not self.on or self.failed >= 3:
            self.again = False
            return
        ls = self.lines()
        if any(m["state"] == "working" and now - m["ordered"] > 60 for m in self.made.values()):          # hangs, or ended before it was done
            self.failed += 1
            log.warning("no answer from the voice program")
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
            for m in self.made.values():
                m["state"] = "failed" if m["state"] == "working" else m["state"]
        if self.test:
            m = self.prepare(self.test)
            if m["state"] == "ready":
                self.hush()
                self.play(m)
                self.line = "test"
            if m["state"] != "working":
                self.test = None
        if self.line and self.line != "test" and self.until and (not ls or self.line != ls[0][0]) and (not ls or ls[-1][3] and ls[-1][0] != self.line and self.line != "again"):
            self.hush()                         # answered, or closed
        for k in [k for k in self.made if (not ls or k[0] != ls[0][0][0]) and (k[0] != "test" or not self.test and now >= self.until)]:
            m = self.made.pop(k)
            if m["file"] and m["state"] != "working":
                Path(m["file"]).unlink(missing_ok=True)
        if self.again:
            x = self.last()
            m = x and self.prepare(x)
            if m and m["state"] == "ready":
                self.hush()
                self.play(m)
                self.line = x[0]
                self.heard.add(x[0])
            if not m or m["state"] != "working":
                self.again = False
            return
        todo = self.due()
        for x in todo:
            self.prepare(x)
        if todo and (now - self.seen < 6 or todo[0][0] == ls[0][0]) and now >= self.until:          # how it begins is said by itself, also while the panel is closed
            m = self.made[todo[0][0]]
            if m["state"] == "ready":
                self.play(m)
                self.line = todo[0][0]
            if m["state"] != "working":
                self.heard.add(todo[0][0])

    def close(self):
        self.stopping = True
        self.end()
        if self.tmp:
            shutil.rmtree(self.tmp, ignore_errors=True)
