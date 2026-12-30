"""The rules of the optional voices, with a stand-in for the voice program: who is heard, when, and getting the download.
python -X utf8 tests/test_voices.py [path of the real voice program]"""
import hashlib
import json
import sys
import tempfile
import threading
import time
import types
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "companion"))
import events  # noqa: E402
import voices  # noqa: E402

bad, real = 0, sys.argv[1] if len(sys.argv) > 1 else None
FAKE = '''import json, sys, wave
for line in sys.stdin:
    q = json.loads(line)
    with wave.open(q["out"], "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(bytes(2 * 24000 // 2))
    print(json.dumps({"id": q["id"], "ok": True, "seconds": 0.5}), flush=True)
'''


def check(ok, what):
    global bad
    bad += not ok
    print("  ok  " if ok else "  FAIL", what)


def until(f, most=20.0):
    end = time.monotonic() + most
    while time.monotonic() < end:
        if f():
            return True
        time.sleep(0.02)
    return False


print("Words as they are said")
for a, b in (("Seat 14C, please.", "Seat fourteen Charlie, please."), ("A 54-year-old man", "A fifty four year old man"), ("a 3-month-old baby", "a three month old baby"), ("Divert to LFPG.", "Divert to Lima Foxtrot Papa Golf."), ("Door 2L", "Door two left"), ("position 6R", "position six right"), ("35,000 feet", "thirty five thousand feet"), ("in 120 minutes", "in one hundred and twenty minutes")):
    check(voices.clean(a) == b, f"{a!r}: {voices.clean(a)!r}")
book, d = voices.Book(), events.Director(seed=9)
d.plan = {"origin": "KJFK", "dest": "OMDB", "alt": "LEMD", "callsign": "UAE2A", "pax": 200, "engines": 4}
n = 0
for x in d.all:
    for lang in (voices.US, voices.GB):
        for s in voices.sentences(d.fill(x["text"], {**d.words(), **d.numbers(x), "what": x["title"], "stair_end": "forward"})):
            n += bool(book.one(s, lang))
check(n > 3500 and not book.unknown, f"every story can be spoken: {n} sentences, unknown words: {sorted(book.unknown)[:8]}")
long = max(len(p) for v in book.say.values() for p in v.values())
check(long < 500, f"no sentence is too long for the voice ({long})")
runs, most, fast, odd = 0, 0, 0.0, 0
for x in d.all:
    for who in ("First officer", "Fire chief", "Purser", "Dispatch"):
        text = d.fill(x["text"], {**d.words(), **d.numbers(x), "what": x["title"]})
        lang = voices.ROLES[who][1]
        parts = [(book.one(s, lang), s.endswith("!") and x["sev"] > 1) for s in voices.sentences(text)]
        say = voices.breath(parts, *voices.manner(who, x["sev"]), text)
        runs, most, fast = runs + 1, max([most] + [len(p[0]) for p in say]), max([fast] + [p[1] for p in say])
        odd += " ".join(p[0] for p in say) != " ".join(p for p, _ in parts) or any(p[2] != 1.0 for p in say)
check(most < 450 and not odd and 1.2 < fast < 1.4, f"whole messages in one breath, nothing lost: {runs}, the longest {most} signs, the fastest {fast:.2f}")

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    fake = Path(tmp) / "fake.py"
    fake.write_text(FAKE, encoding="utf-8")
    program = [real] if real else [sys.executable, str(fake)]
    said = []

    class Player:
        def __setattr__(self, k, v):
            said.append(v)

    def app(**conf):
        a = types.SimpleNamespace(lock=threading.RLock(), engine=types.SimpleNamespace(config=conf, save=lambda: None), director=events.Director(seed=4), player=Player())
        a.director.last = "r"
        a.v = voices.Voices(a, tmp, program)
        a.v.start()
        return a

    def begin(a, cat, sev):
        with a.lock:
            a.director.close(cancel=True)
            a.director.fire(next(x for x in a.director.all if x["cat"] == cat and x["sev"] == sev and "r" in x["ph"] and "{" not in x["title"]))
        said.clear()

    spoke = lambda: any(x[0] for x in said)
    print("What has happened by itself, the rest once the panel is open")
    a = app()
    begin(a, "med", 3)
    a.v.seen = time.monotonic()
    time.sleep(0.5)
    check(not said and not a.v.proc, "switched off: nothing starts")
    a.v.change({"on": True})
    a.v.seen = 0.0
    check(until(spoke, 3), "the panel is closed: what has happened is spoken by itself")
    a.v.until = 0.0
    said.clear()
    with a.lock:
        a.director.say("Purser", "It is getting better.")
    check(until(lambda: len(a.v.made) > 1 and all(m["state"] == "ready" for m in a.v.made.values())), "a message is prepared as it arrives")
    time.sleep(0.3)
    check(not spoke(), "but nobody says anything more while the panel is closed")
    left = a.director.s["active"]["left"]
    a.v.seen = time.monotonic()
    check(until(spoke, 1.5), "opening the panel: it is spoken")
    time.sleep(0.15)
    check(a.director.hold, "the time to answer waits")
    a.v.seen = time.monotonic()
    check(until(lambda: not a.director.hold), "and goes on afterwards")
    said.clear()
    time.sleep(0.4)
    check(not spoke(), "it is not repeated by itself")
    a.v.change({"do": "again"})
    check(until(spoke, 3), "say again: it is repeated")

    print("The captain, and the reply")
    order = []
    old = a.v.play
    a.v.play = lambda m: (order.append(next(k for k, v in a.v.made.items() if v is m)[2]), old(m))
    with a.lock:
        a.director.answer(a.director.answers()[0][0])
        a.v.seen = time.monotonic() + 60
    mine = next(t["text"] for t in a.director.s["active"]["talk"] if t["me"])
    check(until(lambda: order), "the answer is spoken")
    check(order[:1] == [mine], f"by the captain: {mine!r}")
    with a.lock:
        a.director.say("Purser", "We have a doctor here.")
    check(until(lambda: len(order) > 1) and order[-1] == "We have a doctor here.", "then the reply")
    with a.lock:
        a.director.close(cancel=True)
    time.sleep(0.3)
    check(not a.v.snapshot()["again"], "event gone: nothing to say again")

    print("Who is heard")
    act = lambda sev: {"worst": sev}
    c, v = a.engine.config, a.v
    check(not v.audible("ATC", act(3)) and not v.audible("Tower", act(3)), "air traffic control is off by default")
    v.change({"atc": True})
    check(v.audible("ATC", act(1)), "and can be switched on")
    check(not v.audible("Dispatch", act(2)) and v.audible("Dispatch", act(3)), "dispatch: text in the air, a call in an emergency")
    a.director.last = "p"
    check(v.audible("Duty manager", act(1)), "on the ground they phone")
    v.change({"company": "acars", "captain": "off"})
    check(not v.audible("Dispatch", act(3)) and not v.audible("You", act(3)), "text only, and no captain")
    v.change({"captain": "female"})
    check(v.audible("You", act(1)), "captain: female")
    said.clear()
    v.change({"do": "test"})
    check(until(spoke, 5), "the sample in the settings")
    v.close()
    check(v.proc is None, "the voice program ends with the companion")

    print("Getting them")
    z = Path(tmp) / "pack.zip"
    with zipfile.ZipFile(z, "w") as f:
        f.writestr(voices.EXE, "x")
        f.writestr("model.onnx", "x")
    a = types.SimpleNamespace(lock=threading.RLock(), engine=types.SimpleNamespace(config={}, save=lambda: None), director=events.Director(seed=4), player=Player())
    v = voices.Voices(a, Path(tmp) / "home")
    (Path(tmp) / "home").mkdir()
    v.work("file", str(z))
    check(not v.there and "not the voice file" in v.error, "a wrong file is refused")
    v.error, v.pack = "", {"sha256": hashlib.sha256(z.read_bytes()).hexdigest(), "size": 1, "url": z.as_uri()}
    v.work("download", "")
    check(v.there and v.on and not v.error and not (Path(tmp) / "home" / "voices.download").exists(), "the right one is downloaded, unpacked and switched on")
    v.work("remove", "")
    check(not v.there and not v.on, "and removed")
    check(len(json.loads((ROOT / "companion" / "data" / "voices.json").read_text())["sha256"]) == 64, "this version knows which file belongs to it")
print("FAILED" if bad else "all passed")
sys.exit(bool(bad))
