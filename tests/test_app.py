"""The companion with a pretend aircraft at a made-up airport: with the vehicles switched off, then with them; and the extras' maker
without anything to make them from.   python -X utf8 tests/test_app.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "companion"))
PORT, bad = 8899, 0


def check(ok, what):
    global bad
    bad += not ok
    print("  ok  " if ok else "  FAIL", what)


print("Airports to divert to")
from diversions import Book  # noqa: E402
import testfield  # noqa: E402
b = Book(known=testfield.NEAR)
got = b.alternates((49.0, 2.5), 35.0, set(), None)
check([a["icao"] for a in got][:1] == ["XAAA"] and all(a["rwy"] >= 1900 for a in got), f"long enough for the aircraft, nearest first: {[a['icao'] for a in got]}")

print("Start with MSFS 2020 and 2024")
import simstart  # noqa: E402
with tempfile.TemporaryDirectory() as d:
    old = {k: os.environ.get(k) for k in ("LOCALAPPDATA", "APPDATA", "ME_SIM_DIR")}
    os.environ.pop("ME_SIM_DIR", None)
    os.environ.update(LOCALAPPDATA=d, APPDATA=d)
    both = [Path(d) / "Packages" / "Microsoft.Limitless_8wekyb3d8bbwe" / "LocalCache", Path(d) / "Microsoft Flight Simulator"]
    check(not simstart.status()["available"], "no simulator: nothing to switch on")
    for x in both:
        x.mkdir(parents=True)
        (x / "UserCfg.opt").write_text("x")
    simstart.set_enabled(True)
    check(simstart.status()["on"] and all(b"MSFS Emergency companion" in (x / "exe.xml").read_bytes() for x in both), "both get the entry")
    simstart.set_enabled(False)
    check(not simstart.status()["on"] and not any(b"MSFS Emergency" in (x / "exe.xml").read_bytes() for x in both), "and both lose it")

    print("The extras' maker, with nothing to make them from")
    import vehicles  # noqa: E402
    (both[1] / "UserCfg.opt").write_text(f'InstalledPackagesPath "{Path(d) / "p2020"}"')
    (Path(d) / "p2020" / "Community").mkdir(parents=True)
    g = vehicles.Garage("1.0")
    s = g.snapshot()
    check([x["year"] for x in s["sims"]] == [2020] and not s["ready"] and not s["sims"][0]["base"] and not s["sims"][0]["gsx"], "MSFS found, but neither its vehicles nor GSX: nothing can be made")
    try:
        g.make()
        check(False, "it refuses")
    except ValueError as ex:
        check(True, f"it refuses: {ex}")
    for k, v in old.items():
        os.environ.pop(k, None) if v is None else os.environ.update({k: v})


def get(path, **h):
    with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", headers=h), timeout=5) as r:
        return r.read()


def do(**q):
    r = urllib.request.Request(f"http://127.0.0.1:{PORT}/api/do", json.dumps(q).encode(), {"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=5).read())["ok"]


def state():
    return json.loads(get("/api/state"))


def start(*more):
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "companion" / "run.py"), "--sim", "--mute", "--airport", "TEST", "--port", str(PORT), *more],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(80):
        try:
            state()
            break
        except OSError:
            time.sleep(0.25)
    time.sleep(0.6)
    return p


print("The companion, vehicles switched off")
p = start()
try:
    check(state()["full"], "a new installation starts with vehicles and people")
    do(cmd="vehicles", on=False)
    s = state()
    check(s["airport"]["icao"] == "TEST" and not s["full"] and s["events"]["place"] == "g", "at the gate, vehicles and people switched off")
    check(do(cmd="dispatch", where="now", units={"crash": 1}) and not state()["units"], "nobody comes when asked for")
    do(cmd="fake", do="fly", runway=json.loads(get("/api/map"))["runways"][0]["name"], km=30, agl=30000)
    time.sleep(1.0)
    do(cmd="event", do="plan", when="now", id="med-chest-pain")
    a = state()["events"]["active"]
    check(a and len(a["alternates"]) >= 2 and {x["icao"] for x in a["alternates"]} <= {"XAAA", "XBBB", "XCCC"}, f"an emergency in the air lists airports, one in each direction: {[x['icao'] for x in (a or {}).get('alternates', [])]}")
    if a:
        do(cmd="event", do="answer", i=next(x[0] for x in a["answers"] if x[1].startswith("Divert and request")))
        a = state()["events"]["active"]
        check(a["asked"] and len(a["talk"]) >= 2 and not state()["units"], "an answer has consequences, but brings no vehicles")
        check(do(cmd="event", do="stop") and state()["events"]["active"] is None, "cancelled")
    check(do(cmd="event", do="rate", pct=20) and state()["events"]["rate"] == "custom" and do(cmd="event", do="rate", pct=33) and state()["events"]["rate"] == "often", "chance per hour, and the presets")
    check(do(cmd="event", do="flight", flight="cargo") and state()["events"]["cargo"], "a cargo flight")
    check(state()["vehicles"] is not None and state()["simbrief"]["plan"] is None, "the settings know about vehicles and SimBrief")
    su = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/setup", timeout=15).read())
    check(len(su["rows"]) >= 2 and all(r["text"] for r in su["rows"]), f"the setup check: {len(su['rows'])} lines")
    me = [n.lower() for n in (Path.home().name, os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", "")) if len(n) > 2]
    check("MSFS Emergency" in su["report"] and not any(n in su["report"].lower() for n in me), "the report has no Windows or computer name in it")
    check(do(cmd="look", theme="light") and state()["look"]["theme"] == "light", "look")
    for page in ("/", "/MEPanel.js", "/MEPanel.css", "/fonts/selawk.ttf", "/settings", "/settings.js", "/settings.css", "/app.ico", "/api/scenarios", "/api/history", "/api/diag"):
        check(len(get(page)) > 20, page)
    for path in ("/../../../../companion/run.py", "/..%2f..%2f..%2f..%2fcompanion/run.py"):
        try:
            get(path)
            check(False, "files outside the panel are not served")
        except urllib.error.HTTPError as e:
            check(e.code == 404, "files outside the panel are not served")
    try:
        get("/api/state", Origin="https://example.com")
        check(False, "web sites are refused")
    except urllib.error.HTTPError as e:
        check(e.code == 403, "web sites are refused")
finally:
    p.terminate()
    p.wait(10)

print("The companion, with vehicles and people")
p = start()
try:
    do(cmd="vehicles", on=True)
    check(state()["full"], "switched on")
    do(cmd="dispatch", where="now", units={"crash": 1, "ambulance": 1})
    time.sleep(1.5)
    check([u["name"] for u in state()["units"]] == ["Airport fire truck", "Ambulance", "Airport ops"], f"with nothing else installed they come, with airport ops: {[u['name'] for u in state()['units']]}")
    m = json.loads(get("/api/map"))
    check(m["icao"] == "TEST" and m["runways"] and m["lines"] and m["stands"], "the map of the airport")
    do(cmd="clear")
    do(cmd="fake", do="wild", km=12)
    end = time.time() + 12
    while time.time() < end and not state()["wild"]:
        time.sleep(0.3)
    m = json.loads(get("/api/map"))
    check(m["bare"] and not m["lines"] and m["craft"] and m["near"] and all(x["nm"] >= 1 for x in m["near"]), f"away from it: the aircraft, and where the nearest airports are {[(x['icao'], x['nm']) for x in m['near']]}")
finally:
    p.terminate()
    p.wait(10)
print("FAILED" if bad else "all passed")
sys.exit(bool(bad))
