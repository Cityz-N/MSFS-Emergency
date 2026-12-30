"""Plays sirens, engines, water and what people say from where they are, through Windows' own XAudio2. Nothing to install."""
from __future__ import annotations

import ctypes as C
import logging
import math
import random
import threading
import time
import wave
from pathlib import Path

import geo

log = logging.getLogger("audio")
SOUNDS = Path(__file__).resolve().parent / "sounds"
HR, VP, U32, F = C.c_long, C.c_void_p, C.c_uint32, C.c_float


class WAVEFORMAT(C.Structure):
    _pack_ = 1
    _fields_ = [("tag", C.c_uint16), ("channels", C.c_uint16), ("rate", U32), ("bytes", U32), ("align", C.c_uint16), ("bits", C.c_uint16), ("extra", C.c_uint16)]


class ADPCM(C.Structure):
    """Packed sound, see build/build_chatter.py: Windows unpacks it while it plays."""
    _pack_ = 1
    _fields_ = [("base", WAVEFORMAT), ("samples", C.c_uint16), ("many", C.c_uint16), ("coef", C.c_int16 * 14)]


class BUFFER(C.Structure):
    _pack_ = 1
    _fields_ = [("flags", U32), ("size", U32), ("data", VP), ("begin", U32), ("length", U32), ("loop_begin", U32), ("loop_length", U32), ("loops", U32), ("context", VP)]


class FILTER(C.Structure):
    _fields_ = [("type", U32), ("freq", F), ("q", F)]


def method(obj, index, *types):
    table = C.cast(obj, C.POINTER(C.POINTER(VP)))[0]
    return lambda *a: C.WINFUNCTYPE(HR, VP, *types)(table[index])(obj, *a)


class Voice:
    """One playing sound. Vtable: 8 filter, 12 volume, 16 matrix, 18 destroy, 19 start, 21 submit, 25 state, 26 pitch."""

    def __init__(self, mixer, name, loop):
        raw, rate = mixer.sounds[name]
        fmt = WAVEFORMAT(1, 1, rate, rate * 2, 2, 16, 0)
        self.open(mixer, name, fmt, rate)
        start = random.randrange(len(raw) // 2) if loop else 0       # two trucks with the same recording are never in step
        self.data = mixer.memory[name]
        self.play(BUFFER(0x40, len(raw), C.cast(self.data, VP), start, 0, 0, 0, 255 if loop else 0, None), len(raw) / 2 / rate)

    def open(self, mixer, name, fmt, rate):
        self.obj, self.mixer, self.name, self.rate, self.data = VP(), mixer, name, rate, getattr(self, "raw", None)
        hr = method(mixer.engine, 5, VP, VP, U32, F, VP, VP, VP)(C.byref(self.obj), C.byref(fmt), 8, 2.0, None, None, None)
        if hr < 0:
            raise OSError(f"voice {hr & 0xFFFFFFFF:08x}")

        mixer.active.add(self)

    def play(self, buf, seconds):
        try:
            self.submit(buf, seconds)
        except Exception:
            self.stop()
            raise

    def submit(self, buf, seconds):
        self.buf = buf
        self.set(0.0)
        if method(self.obj, 21, VP, VP)(C.byref(self.buf), None) < 0 or method(self.obj, 19, U32, U32)(0, 0) < 0:
            raise OSError("could not start audio voice")
        self.until = time.monotonic() + seconds + 0.3

    def set(self, volume, pan=0.0, pitch=1.0, cutoff=7000.0):
        method(self.obj, 12, F, U32)(volume, 0)
        a = (max(-1.0, min(1.0, pan)) + 1) * math.pi / 4
        m = (F * self.mixer.channels)()
        m[0] = math.cos(a)
        if self.mixer.channels > 1:
            m[1] = math.sin(a)
        method(self.obj, 16, VP, U32, U32, VP, U32)(None, 1, self.mixer.channels, m, 0)
        method(self.obj, 26, F, U32)(max(0.5, min(2.0, pitch)), 0)
        f = FILTER(0, min(1.0, 2 * math.sin(math.pi * min(cutoff, self.rate / 6) / self.rate)), 1.0)
        method(self.obj, 8, VP, U32)(C.byref(f), 0)

    def stop(self):
        """It is gone after that, once and for all. What it played stays in the memory for some seconds more: Windows mixes in a thread of its own."""
        if self.obj:
            table = C.cast(self.obj, C.POINTER(C.POINTER(VP)))[0]
            obj, self.obj = self.obj, None
            C.WINFUNCTYPE(None, VP)(table[18])(obj)
            self.mixer.active.discard(self)
            self.mixer.bury(self.data)


class Clip(Voice):
    """Something that is said once."""
    COEF = (256, 0, 512, -256, 0, 0, 192, 64, 240, 0, 460, -208, 392, -232)

    def __init__(self, mixer, raw, book):
        rate, self.raw = book.rate, C.create_string_buffer(raw, len(raw))
        fmt = ADPCM(WAVEFORMAT(2, 1, rate, rate * book.block // book.samples, book.block, 4, 32), book.samples, 7, (C.c_int16 * 14)(*self.COEF))
        self.open(mixer, "", fmt, rate)
        self.play(BUFFER(0x40, len(raw), C.cast(self.raw, VP), 0, 0, 0, 0, 0, None), len(raw) / book.block * book.samples / rate)


class Mixer:
    def __init__(self):
        self.engine, self.master, self.voices, self.shots = VP(), VP(), {}, []
        self.voices_said, self.talk, self.graves = None, {}, []
        self.active = set()
        self.com = C.windll.ole32.CoInitializeEx(None, 0) >= 0
        try:
            self.init_device()
        except Exception:
            self.close()
            raise

    def init_device(self):
        dll = C.WinDLL("xaudio2_9.dll")
        if dll.XAudio2Create(C.byref(self.engine), 0, 1) < 0:
            raise OSError("XAudio2")
        self.sounds, self.memory = {}, {}
        for p in SOUNDS.glob("*.wav"):
            with wave.open(str(p)) as w:
                raw = w.readframes(w.getnframes())
                self.sounds[p.stem] = (raw, w.getframerate())
                self.memory[p.stem] = C.create_string_buffer(raw, len(raw))
        hr = method(self.engine, 7, VP, U32, U32, U32, C.c_wchar_p, VP, C.c_int)(C.byref(self.master), 2, 0, 0, None, None, 6)
        if hr < 0:
            raise OSError("no sound device")
        self.channels = 2

    def bury(self, data):
        now = time.monotonic()
        self.graves = [(t, d) for t, d in self.graves if now - t < 5.0] + [(now, data)]

    def close(self):
        """On the audio thread, release sources before their mastering voice."""
        if self.engine:
            try:
                table = C.cast(self.engine, C.POINTER(C.POINTER(VP)))[0]
                C.WINFUNCTYPE(None, VP)(table[9])(self.engine)
                for voice in list(self.active):
                    voice.stop()
                if self.master:
                    master = C.cast(self.master, C.POINTER(C.POINTER(VP)))[0]
                    C.WINFUNCTYPE(None, VP)(master[18])(self.master)
                    self.master = None
            finally:
                method(self.engine, 2)()  # IUnknown::Release
                self.engine = None
        self.graves.clear()
        self.shots.clear()
        self.voices.clear()
        self.talk.clear()
        self.voices_said = None
        if self.com:
            C.windll.ole32.CoUninitialize()
            self.com = False

    def play(self, name, volume):
        """Once, in the middle: chimes and messages."""
        self.shots = [v for v in self.shots if time.monotonic() < v.until or v.stop()]
        if name in self.sounds and volume > 0:
            v = Voice(self, name, False)
            self.shots.append(v)
            v.set(volume)

    def speak(self, raw, rate, volume):
        """One voice at a time; an empty one ends it."""
        if self.voices_said:
            v, self.voices_said = self.voices_said, None
            v.stop()
        if raw and volume > 0:
            self.sounds["~"], self.memory["~"] = (raw, rate), C.create_string_buffer(raw, len(raw))
            v = self.voices_said = Voice(self, "~", False)
            v.set(volume, cutoff=1e9)

    def chat(self, want, book):
        """want: {number: (clip, volume, pan, pitch, cutoff)} of those who are talking now. Whoever is not in it is silent at once."""
        for k, (clip, *p) in want.items():
            v = self.talk.get(k)
            if k not in self.talk:
                v = self.talk[k] = Clip(self, book.sound(clip), book)
                v.last = p
                v.set(*p)
            elif v and time.monotonic() > v.until:
                self.talk[k] = None
                v.stop()
            elif v:
                v.last = [a + (b - a) * 0.25 for a, b in zip(v.last, p)]
                v.set(*v.last)
        for k in [k for k in self.talk if k not in want]:
            v = self.talk.pop(k)
            if v:
                v.stop()

    def update(self, want):
        """want: {key: (sound, volume, pan, pitch, cutoff)}. Everything else fades out."""
        for k, (name, *p) in want.items():
            v = self.voices.get(k)
            if v and v.name != name:
                del self.voices[k]                      # first out of the list: if there is no new one, nobody may touch the old one again
                v.stop()
                v = None
            if not v and name in self.sounds:
                v = Voice(self, name, True)
                v.vol = 0.0
                self.voices[k] = v
            if v:
                v.vol += (p[0] - v.vol) * 0.35          # no clicks
                old = getattr(v, "last", p)             # and no jumps in place, pitch or colour
                v.last = [a + (b - a) * 0.25 for a, b in zip(old, p)]
                v.set(v.vol, *v.last[1:])
        for k in [k for k in self.voices if k not in want]:
            v = self.voices[k]
            v.vol *= 0.6
            if v.vol < 0.004:
                del self.voices[k]
                v.stop()
            else:
                v.set(v.vol, *v.last[1:])


LEVEL = {"siren": (0.9, 45.0, 1500.0), "truck": (0.5, 14.0, 140.0), "car": (0.22, 8.0, 80.0), "water": (0.6, 20.0, 260.0), "flames": (0.6, 14.0, 220.0), "rotor": (0.75, 45.0, 1500.0),
         "talk": (0.9, 6.0, 75.0), "shout": (1.0, 14.0, 170.0), "crowd": (0.5, 14.0, 230.0)}      # loudness, full volume up to, silent beyond (m)


def heard(kind, f, r, closing, inside, up=0.0, seen=False):
    """Volume, pan, pitch and dullness of a sound at (forward, right, up) metres from the camera, or, not seen, from the aircraft."""
    loud, ref, reach = LEVEL[kind]
    d = max(1.0, math.hypot(f, r, up))
    if not seen and not inside and kind in ("talk", "shout", "crowd"):          # nobody knows how close the camera is to them
        d *= 0.5
    v = loud * min(1.0, ref / d) * max(0.0, 1 - d / reach)
    return v * (0.4 if inside else 1.0), 0.8 * r / max(d, 12.0), 1 / max(0.6, 1 - closing / 343), 1100.0 if inside else max(1800.0, 7000.0 - d * 5)


def balance(got, vol, spoken, siren, talking=0.0):
    """{key: (sound, kind, loudness, pan, pitch, dullness)} -> what the mixer wants, with the pilot's volumes. talking: how loud those are who speak now."""
    calls = sum(x[2] for x in got.values() if x[1] == "siren")
    level = {"siren": siren * min(1.0, 1 / max(calls, 0.01)), "crowd": spoken}       # many sirens are held back first: below, the slider would change nothing any more
    want = {k: (name, loud * level.get(kind, vol), *rest) for k, (name, kind, loud, *rest) in got.items()}
    want = dict(sorted(((k, x) for k, x in want.items() if x[1] > 0.002), key=lambda x: -x[1][1])[:12])
    loud, room = sum(x[1] for x in want.values()), 1.0 - 0.5 * min(1.0, talking)
    if loud > room:                             # too much at once would overload the sound card, and nobody could be understood
        want = {k: (x[0], x[1] * room / loud, *x[2:]) for k, x in want.items()}
    return want


class Player(threading.Thread):
    def __init__(self, engine, director, lock):
        super().__init__(daemon=True, name="audio")
        self.e, self.d, self.lock = engine, director, lock
        self.stopping = threading.Event()
        self.error = None
        self.speech = None          # (samples, rate, volume) of a message to be spoken now: voices.py

    def shutdown(self):
        self.stopping.set()
        if self.is_alive():
            self.join(3)

    def run(self):
        self.mixer = None
        try:
            self.loop()
        finally:
            if self.mixer:
                self.mixer.close()

    def loop(self):
        self.clock, self.moved, broken, told, again = None, 0.0, 0, set(), 0.0
        while not self.stopping.wait(0.05):
            if self.mixer is None:
                self.renew()
                if self.mixer is None:
                    self.stopping.wait(15)
                    continue
            try:
                self.once()
                broken = 0
            except OSError as ex:                       # Windows refuses: the headphones were pulled out, or the like
                broken += 1
                self.error = str(ex)
                if broken >= 20 and time.monotonic() > again:
                    again, broken = time.monotonic() + 15.0, 0
                    self.renew()
            except Exception as ex:                     # a mistake of ours: once in the log, and on with the next moment
                self.error = f"{type(ex).__name__}: {ex}"
                if self.error not in told and len(told) < 20:
                    told.add(self.error)
                    log.exception("sound")

    def renew(self):
        try:
            new = Mixer()
        except (OSError, AttributeError) as ex:
            self.error = str(ex)
            return
        if self.mixer:
            self.mixer.close()
        self.mixer, self.error = new, None
        log.info("sound: started again")

    def once(self):
        mixer = self.mixer
        mixer.shots = [v for v in mixer.shots if time.monotonic() < v.until or v.stop()]
        mixer.graves = [(t, d) for t, d in mixer.graves if time.monotonic() - t < 5]
        with self.lock:
            now, got, talk, shot = time.monotonic(), {}, {}, self.d.sound
            self.d.sound = None
            said, self.speech = self.speech, None
            if self.e.clock != self.clock:
                self.clock, self.moved = self.e.clock, now
            vol, spoken, siren = (self.e.config[k] / 100 for k in ("volume", "talk", "siren"))
            if now - self.moved < 0.4 and (vol > 0 or spoken > 0 or siren > 0) and self.e.ac:           # silent while the sim is paused or gone
                inside = self.e.ac.get("cam", 2) == 2
                x, y, z, turned, seen = self.e.ear()
                a, sp = math.radians(self.e.hdg), self.e.gs
                own = (math.sin(a) * sp, math.cos(a) * sp)
                for key, name, kind, p, speed, pitch, *gain in self.e.sounds():
                    f, r = geo.to_local((x, y), turned, p)
                    dx, dy = x - p[0], y - p[1]
                    d = max(8.0, math.hypot(dx, dy))
                    # from the speeds, not from positions: those move once per frame and made the pitch wobble
                    close = ((speed[0] - own[0]) * dx + (speed[1] - own[1]) * dy) / d
                    v = heard(kind, f, r, max(-40.0, min(40.0, close)), inside, z, seen)
                    got[key] = (name, kind, v[0] * (gain[0] if gain else 1.0), v[1], v[2] * pitch, v[3])
                for who, t in (self.e.others.talkers() if self.e.others else [(self.e.chatter, t) for t in self.e.chatter.now]) if spoken > 0 else ():
                    p, h = who.spot(t)
                    v = heard(t.kind, *geo.to_local((x, y), turned, p), 0.0, inside, h - z, seen)
                    talk[t.id] = (t.clip, v[0] * spoken, v[1], 1.0, v[3])
        if said:
            mixer.speak(*said)
        if shot:
            mixer.play(shot, vol * 0.7)
        mixer.update(balance(got, vol, spoken, siren, sum(x[1] for x in talk.values())))
        mixer.chat(talk, self.e.chatter.clips)
