"""Events: where the aircraft is, the conversations, the history. No simulator needed."""
import json
import re
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "companion"))
import events  # noqa: E402

bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print("  ok  " if ok else "  FAIL", what)


def ac(**k):
    return {"lat": 49.0, "lon": 2.5, "hdg": 0, "gs": 0.0, "ground": True, "engines": True, "brake": True, "agl": 0, "vs": 0, **k}


print("Where the aircraft is")
for name, a, place, flown, want in [
        ("parked at the stand", ac(), "stand", False, "g"), ("at the stand, engines running, no brake", ac(brake=False), "stand", False, "o"),
        ("stopped on the runway with the brake set", ac(), "runway", False, "h"), ("stopped on a taxiway with the brake set", ac(), "", False, "o"),
        ("engines off away from any known stand", ac(engines=False), "", False, "g"), ("taxiing", ac(gs=12, brake=False), "", False, "o"),
        ("take-off run", ac(gs=90, brake=False), "runway", False, None), ("on the runway after landing", ac(), "runway", True, "i"),
        ("taxiway after landing, brake set", ac(), "", True, "i"), ("stand after landing", ac(), "stand", True, "p")]:
    p = events.Phase()
    p.flown = flown
    got = p.tick(a, 1, place)
    check(got == want, f"{name}: {got}")

print("Stories only where they make sense")
GATE = ("jetway", "boarding stairs", "at the gate", "next stand", "your stand")
d = events.Director(seed=1)
for x in d.all:
    if any(g in x["text"].lower() for g in GATE) and set(x["ph"]) & set("oh") and x["cat"] not in ("pax", "dis"):
        check(False, f"gate story allowed on the way to the runway: {x['title']}")
wrong = 0
for ph in events.PHASES:
    for cat in [None, *events.CATS]:
        for _ in range(60):
            x = d.choose(cat, ph)
            wrong += bool(x and ph not in x["ph"])
check(not wrong, "a chosen kind never gives a story from another part of the flight")
check(all(d.choose(None, ph) for ph in events.PHASES), "every part of the flight has stories")
d = events.Director(seed=1)
d.tick(ac(), 1, {}, "runway")
check(d.last == "h" and not d.plan_event("now", "unr", "unr-refuses-to-leave"), "on the runway, 'Refuses to leave' is refused")
check(d.plan_event("now", "unr") and "h" in d.s["active"]["ph"], f"on the runway: {d.s['active']['title']}")
check("tower" in d.snapshot()["active"]["advice"].lower(), "the advice fits the runway")
d = events.Director(seed=1)
check(d.plan_event("now"), "works before the simulator has sent anything")

print("Conversations")
trees, cats, titles, extra = events.read_talk()
names = {x["title"] for x in d.all}
check(not [t for t in titles if t not in names], f"every named story exists {[t for t in titles if t not in names]}")
check(all(x["tree"] or x["title"] in titles or x["cat"] + str(x["sev"]) in cats or x["cat"] in cats for x in d.all), "every story has a conversation")
check(not [x["title"] for x in d.all if x["tree"] and x["tree"] not in trees] and len(d.all) >= 1000 and len({x["id"] for x in d.all}) == len(d.all), f"{len(d.all)} stories, all different")
check(not [x["title"] for x in d.all if re.search("hijack", x["title"] + x["text"], re.I)], "no hijacks")
check(all(e["better"] and e["same"] and e["worse"] for e in extra.values() if e["role"] == "for"), "every conversation has news: better, worse and unchanged")
for tn, t in trees.items():
    role = extra[tn]["role"]
    used = {"open" if role == "aside" else "start"} | ({"ordered"} if tn == "blocked" else set()) | {extra[tn]["crisis"]} - {""} | {n["when"][2:] for n in t.values() if n["when"][0] in "vz"} | {x for n in t.values() for q in n["ask"] + [{"to": n["next"] or []}] for x, _ in q["to"]}
    problems = [f"{a} unknown" for a in used - set(t)] + [f"{a} never used" for a in set(t) - used] + [f"settled {a}" for a in extra[tn]["settled"] - set(t)]
    for k, n in t.items():
        if ("end" in n["flags"]) == bool(n["ask"] or n["next"]):
            problems.append(f"{k} has no way on, or goes on after the end")
    # an end can be reached from everywhere, and lines without a question never run in circles
    good = {k for k, n in t.items() if "end" in n["flags"]}
    while True:
        more = {k for k, n in t.items() if k not in good and any(x in good for q in n["ask"] + [{"to": n["next"] or []}] for x, _ in q["to"])}
        if not more:
            break
        good |= more
    problems += [f"{k} never ends" for k in set(t) - good]
    if problems:
        check(False, f"{tn}: {problems}")
units = {"crash", "engine", "ambulance", "police", "command", "hazmat", "ops", "bus", "engineer", "tv"}
looks = {k for k, _ in events.survey.WORDS} | {"all", "story"}
for tn, t in trees.items():
    for n in t.values():
        for q in n["ask"]:
            for a in q["acts"]:
                ok = a in ("+call", "+evac", "+alt", "+board", "+tug", "+newtug", "+tugfire", "+tugfail", "+towback", "+bag", "+course:land", "+course:continue", "+open:simbrief") and (a != "+open:simbrief" or t[q["to"][0][0]] is n and "patient" in n["flags"]) or a.startswith("+later:") and a[7:] in trees or a.startswith("+risk:") and extra[a[6:]]["role"] == "risk" or a == "+inspect" or a.startswith("+inspect:") and set(a[9:].split(",")) <= looks or a.startswith("+call:") and all(p.split("=")[0] in units and p.split("=")[1].isdigit() for p in a[6:].split(","))
                if not ok:
                    check(False, f"{tn}: action {a}")

steps, longest, shown, ends, few = [], 0, 0, {}, []
t0 = time.time()
for seed in range(6):
    d = events.Director(seed=seed)
    for x in d.all:
        for ph in x["ph"]:
            d.phase.flown, d.phase.cur, d.phase.t, d.last = ph in "crdip", ph, 0.0, ph
            here = {"g": (ac(), "stand"), "o": (ac(gs=10, brake=False), ""), "h": (ac(), "runway"), "i": (ac(gs=10, brake=False), ""), "p": (ac(), "stand"),
                    "c": (ac(ground=False, gs=250, agl=9000, vs=1500), ""), "r": (ac(ground=False, gs=450, agl=35000), ""), "d": (ac(ground=False, gs=250, agl=9000, vs=-1500), "")}[ph]
            d.ac = here[0]
            d.s["flight"] = "cargo" if x["kind"] == "F" else "pax"
            d.plan = {"final": 6.0, "crossing": True, "coast": True} if x["placed"] == "final" or x["show"] in ("gdepart", "garrive") else {}
            d.fire(x)
            first = d.answers()
            tree = d.trees[d.s["active"]["tree"]]
            fit = sum(ph in q["ph"] and d.fits_flight(q) for q in tree["start"]["ask"])
            if fit < 2 and seed == 0:
                few.append(f"{x['title']} ({ph})")
            shown = max(shown, len(first))
            n = 0
            for _ in range(2000):
                a = d.s["active"]
                if a["end"]:
                    break
                ans = [x for x in d.answers() if not d.opener(d.node()["ask"][x[0]])]
                if ans:
                    d.answer(d.rng.choice(ans)[0])
                    n += 1
                else:
                    if a["wait"] and a["wait"]["for"] in "dlp" and ph not in "goh" and d.rng.random() < 0.15:
                        d.follow(a, 30, "p")
                    else:
                        d.rng.random() < 0.2 and d.ask_news()
                        d.follow(a, 30, ph)
            steps.append(n)
            longest = max(longest, n)
            ends[d.s["active"]["end"]] = ends.get(d.s["active"]["end"], 0) + 1
            if any("{" in l["text"] for l in d.s["active"]["talk"]) or "{" in d.s["active"]["text"]:
                check(False, f"unfilled word in {x['title']}")
            d.wish.clear()
check("" not in ends, f"{len(steps)} random conversations all ended: {ends}")
check(longest < 30 and shown <= 5, f"on average {sum(steps) / len(steps):.1f} decisions, at most {longest}; at most {shown} answers at a time")
check(not few, f"at least two fitting answers at the start of every story {few[:8]}")
print(f"       ({time.time() - t0:.1f} s)")

print("Around the aircraft after an evacuation, and above the sea")
here = {k: ex for k, ex in extra.items() if ex["role"] == "scene"}
check({n for ex in here.values() for n in ex["needs"]} == {"tv", "boats", "heli", "out"}, f"somebody has something to say for everyone who can be there: {sorted(here)}")
ends, wild = {}, 0
for seed in range(60):
    for k, ex in here.items():
        d = events.Director(seed=seed)
        wet = "boats" in ex["needs"]
        now = ac(ground=not wet, water=wet, gs=1.5 if wet else 0)
        d.phase.flown = True
        d.tick(now, 1)
        d.scene({"evac"} | ex["needs"])
        for _ in range(4000):
            d.tick(now, 1)
            d.scene({"evac"} | ex["needs"])
            a = d.s["active"]
            if a and a["end"]:
                break
            if d.answers():
                d.answer(d.rng.choice(d.answers())[0])
        a = d.s["active"]
        wild += not a or a["tree"] != k or a["from"] != ex["by"] or len(a["talk"]) < 2
        ends[a and a["end"]] = ends.get(a and a["end"], 0) + 1
        for _ in range(1300):
            d.tick(now, 1)
            d.scene({"evac"} | ex["needs"])
        wild += bool(d.s["active"] or d.s["later"])
check(not wild and set(ends) <= {"It ended well", "It is settled"}, f"each comes once, says who they are, and goes in peace: {ends}")
d = events.Director(seed=1)
d.tick(ac(), 1)
d.scene({"evac", "tv"})
check(len(d.s["later"]) == 1, "the television wants something")
d.scene({"evac"})
check(not d.s["later"], "and does not ask any more once they have left")
d.s["flight"] = "cargo"
d.scene(set())
d.scene({"evac", "tv", "out"})
check([x["tree"] for x in d.s["later"]] == ["f_tv"], "no purser on a cargo flight")
d = events.Director(seed=2)
d.phase.flown = True
for sea in (False, True):
    d.ac = ac(ground=False, gs=450, agl=35000, sea=sea)
    got = {d.choose("haz", "r")["tree"] for _ in range(1500)}
    check(("seek" in got) == sea, f"{'above water: the coast guard may ask' if sea else 'above land: no coast guard'}")

print("The company doctor, and other aircraft in trouble")
cruise = ac(ground=False, gs=450, agl=35000)
advice = {}
for title, sev in (("Fainted passenger", 2), ("Cardiac arrest", 3)):
    got = {}
    for seed in range(300):
        d = events.Director(seed=seed)
        d.phase.flown = True
        d.tick(cruise, 1)
        d.fire({**next(x for x in d.all if x["title"] == title), "sev": sev})
        a = d.s["active"]
        d.answer(next(i for i, l in d.answers() if "MedLink" in l))
        for _ in range(400):
            if a["node"].startswith("ml_"):
                break
            q = [x for x in d.answers() if "Tell me" not in x[1]]
            if q:
                d.answer(d.rng.choice(q)[0])
            else:
                d.follow(a, 10, "r")
        got[a["node"]] = got.get(a["node"], 0) + 1
    advice[sev] = got
check(advice[3].get("ml_divert", 0) > 185 and set(advice[2]) == {"ml_go", "ml_wait", "ml_divert"} and advice[2]["ml_divert"] < 150, f"the doctor's advice follows how serious it is: {advice}")
others = [x for x in d.all if d.tree_of(x) in events.OTHERS]
check(len(others) >= 25 and {ph for x in others for ph in x["ph"]} >= set("gohcrdi"), f"{len(others)} stories about somebody else")
for x in others:
    d = events.Director(seed=1)
    d.tick(ac() if x["ph"][0] in "goip" else cruise, 1)
    d.plan = {"final": 6.0, "crossing": True, "coast": True} if x["placed"] == "final" or x["show"] in ("gdepart", "garrive") else {}
    d.fire(x)
    a = d.s["active"]
    if a["from"] != events.OTHERS[a["tree"]] or bool(a["units"]) != bool(x["spot"]):
        check(False, f"{x['title']}: {a['from']}, {a['units']}")

print("Your example: restrain and keep on board")
d = events.Director(seed=4)
cruise = ac(ground=False, gs=450, agl=35000)
d.phase.flown = True
d.tick(cruise, 1)
d.fire(next(x for x in d.all if x["title"] == "Drunk and aggressive"))
i = next(i for i, l in d.answers() if "Restrain" in l)
d.answer(i)
for _ in range(400):
    if d.s["active"]["end"]:
        break
    a = d.answers()
    if a:
        d.answer(a[0][0])
    d.tick(ac(gs=10, brake=False) if d.s["active"]["wait"] and d.s["active"]["wait"]["for"] == "d" else cruise, 20)
for l in d.s["active"]["talk"]:
    print("      ", ("YOU: " if l["me"] else l["by"] + ": ") + l["text"])
check(d.wish == [{"police": 2, "ops": 1}] and d.snapshot()["active"]["off"]["who"] == "police", f"police called {d.wish}, and the Cabin tab knows it")
d.handed_over()
check(d.snapshot()["active"]["end"] and not d.snapshot()["active"]["off"]["who"], "handed over: the story is finished")

print("No answer, short final, gate stories in the air")
d = events.Director(seed=2)
d.phase.flown = True
d.tick(cruise, 1)
d.fire(next(x for x in d.all if x["title"] == "Chest pain"))
for _ in range(230):
    d.tick(cruise, 1)
talk = d.s["active"]["talk"]
check(talk[0]["text"] in events.HURRY[3] and talk[1]["by"] == "First officer decided", f"an emergency is pressing: '{talk[0]['text']}', and after three and a half minutes the crew decides")
d.s["active"].update(stack=[])
n = len(d.s["active"]["talk"])
for _ in range(3000):
    d.tick(ac(ground=False, gs=140, agl=1500, vs=-700), 1)
check(len(d.s["active"]["talk"]) == n, "nothing new below 3000 ft")
d = events.Director(seed=2)
d.tick(ac(), 1, {}, "stand")
d.fire(next(x for x in d.all if x["title"] == "Refuses to leave"))
d.tick(ac(ground=False, gs=250, agl=9000, vs=1500), 1)
check(d.s["active"]["end"] != "", "a gate story does not follow the aircraft into the air")

print("News, other callers, consequences")
kinds, aside, crisis, t0 = {}, 0, 0, time.time()
for seed in range(300):
    d = events.Director(seed=seed)
    d.phase.flown = True
    d.tick(cruise, 1)
    d.fire(next(x for x in d.all if x["title"] == ("Severe abdominal pain", "Engine vibration", "Flaps not equal")[seed % 3]))
    a = d.s["active"]
    d.answer(next(i for i, l in d.answers() if l.startswith("Land as soon")) if seed % 3 == 0 else d.answers()[0][0])
    for _ in range(40):
        if d.answers():
            d.answer(d.answers()[-1][0])
        d.ask_news()
        d.tick(cruise, 60)
    for l in a["talk"]:
        if not l["me"]:
            k = {1: "worse", -1: "better", 0: "same"}[l["worse"]]
            kinds[k] = kinds.get(k, 0) + 1
    aside += a["asides"] > 0
    crisis += a["crisis"]
check(all(kinds.get(k, 0) > 150 for k in ("better", "worse", "same")), f"asked for news during 40 minutes, 300 times: {kinds}, other callers in {aside}, a turn for the worse in {crisis} ({time.time() - t0:.0f} s)")
d = events.Director(seed=5)
d.phase.flown = True
d.tick(cruise, 1)
d.fire(next(x for x in d.all if x["title"] == "Cabin pressure lost"))
d.answer(0)
d.tick(ac(ground=False, gs=400, agl=33000, vs=-3500), 5)
check("level" in d.s["active"]["path"], "pressure: the crew sees that you really descend")
d.fire(next(x for x in d.all if x["title"] == "Cabin pressure lost"))
d.answer(0)
for _ in range(170):
    d.tick(cruise, 1)
check(d.s["active"]["hurt"] and d.s["active"]["node"] == "nodescent", "and what happens if you do not")
check(not [1 for _ in range(400) if (lambda x: x["tree"] in ("gear", "flaps") and "r" not in x["ph"])(d.choose("avi", "d"))], "no landing gear stories at cruising level")
d.ac = ac(ground=False, agl=5000, gs=200)
check(not [1 for _ in range(400) if d.choose("avi", "c")["tree"] == "pressure"], "no loss of pressure at 5000 ft")
back = {}
for seed in range(120):
    d = events.Director(seed=seed)
    d.phase.flown = True
    d.tick(cruise, 1, {"dest_pos": (60.0, 2.5)})
    d.fire(next(x for x in d.all if x["title"] == "Engine failure"))
    d.answer(next(i for i, l in d.answers() if l.startswith("Land as soon")))
    for k in range(700):
        if d.answers():
            d.answer(d.answers()[0][0])
        d.tick(ac(engines=False), 10, {"dest_pos": (60.0, 2.5)}, "stand")
        if d.s["active"] and d.s["active"]["cat"] == "fol":
            back[d.s["active"]["title"]] = back.get(d.s["active"]["title"], 0) + (d.s["active"]["node"] == "start")
check(len(back) >= 5 and back.get("Why did you divert?"), f"afterwards, at the gate: {list(back)}")
d.tick(ac(engines=False), 1, {"dest_pos": (49.0, 2.5)}, "stand")
n = d.s["count"]
d.come_back({"tree": "f_whydivert", "words": {}, "dest": (49.0, 2.5)})
check(d.s["count"] == n, "nobody asks why you diverted when you landed at your destination")

print("Changing the route in SimBrief")
for ph, here, where in (("g", ac(), "stand"), ("r", cruise, "")):
    d = events.Director(seed=1)
    d.phase.flown = ph == "r"
    d.tick(here, 1, {}, where)
    d.fire(next(x for x in d.all if x["title"] == "Airspace closed on your route"))
    d.answer(0)
    a = d.s["active"]
    first = d.snapshot()["active"]["answers"][0]
    said = len(a["talk"])
    check(first[2] == "simbrief" and d.answer(first[0]) and d.answer(first[0]) and d.opens == ["simbrief"] * 2 and len(a["talk"]) == said and len(d.answers()) == 3, f"{events.PHASES[ph]}: the button opens the plan, as often as needed, and the question stays open")
    for _ in range(40):
        d.tick(here, 60, {}, where)
    check(a["node"] == "accept" and not [t for t in a["talk"][said:] if t["text"] in sum(events.HURRY.values(), ())], "40 minutes later nobody has pressed or decided")
    e = d.answers()
    d.answer(next(i for i, l in e if l == "The route is changed"))
    for _ in range(12):
        d.tick(here, 60, {}, where)
    check({"changed"} <= set(a["path"]) and {"filed", "level"} & set(a["path"]), "confirmed: the story goes on")
d.fire(next(x for x in d.all if x["title"] == "Airspace closed on your route"))
d.answer(0)
for _ in range(50):
    d.tick(cruise, 60)
check("byhand" in d.s["active"]["path"], "never confirmed: after 45 minutes dispatch files it")

print("Cancel and report")
with tempfile.TemporaryDirectory() as f:
    d = events.Director(Path(f) / "events.json", seed=3)
    d.phase.flown = True
    d.tick(cruise, 1)
    for x in d.all:
        d.plan = {"final": 6.0, "crossing": True, "coast": True} if x["placed"] == "final" or x["show"] in ("gdepart", "garrive") else d.plan
        d.s["flight"] = "cargo" if x["kind"] == "F" else "pax"
        d.fire(x)
        check_target = d.s["active"]
        assert check_target and check_target["id"] == x["id"], x["title"]
        d.remember("f_call", check_target)
        if d.answers():
            d.answer(d.answers()[0][0])
        d.close(cancel=True)
    check(d.s["active"] is None and not d.s["later"] and {e["end"] for e in d.history} <= {"Cancelled by you", "It is settled", "It ended well", "It ended, with some trouble"}, "every story can be cancelled at any time, and nothing of it comes back")
    d.fire(d.all[0])
    check(d.report() and not d.report() and d.snapshot()["active"]["reported"], "reported once from the card")
    d.close()
    check(d.history[-1].get("reported") and not d.report(d.history[-1]["n"]), "still marked in the history")
    n = d.history[-2]["n"]
    check(d.report(n) and events.Director(Path(f) / "events.json").past(n)["reported"], "and from the history")
    text = (Path(f) / "reports.txt").read_text(encoding="utf-8")
    check(text.count("## ") == 2 and "agl 35000" in text and "conversation: " in text, "reports.txt has what is needed to fix them")
    print("      ", text.splitlines()[0])

print("After something serious")
def after(title_cat, sev, course="", cancel=False, seed=3, hours=1.5, worse=0):
    """How many events come by chance on 'busy' in the time after one of this kind."""
    d = events.Director(seed=seed)
    d.set_rate("busy")
    d.phase.flown = True
    d.tick(cruise, 1)
    d.fire(next(x for x in d.all if x["cat"] == title_cat and x["sev"] == sev and "r" in x["ph"]))
    d.s["active"].update(course=course, turns=[0, worse])
    if not cancel:
        d.finish()
        d.s["later"] = []
    d.close(cancel=cancel)
    n, first = 0, None
    for t in range(int(hours * 360)):
        d.tick(cruise, 10)
        if d.s["active"]:
            n, first = n + 1, first or t / 6
            d.close(cancel=True)
    return n, first or 1e9
rs = range(12)
check(all(after("fir", 3, seed=k, hours=6)[0] == 0 for k in rs), "a fire in flight: nothing new for the rest of it, even on 'busy'")
check(all(after("med", 2, "land", seed=k, hours=6)[0] == 0 for k in rs), "diverting: nothing new")
check(all(after("med", 3, seed=k, hours=6, worse=1)[0] == 0 for k in rs), "a patient who got worse: nothing new")
m3, m2, m1, c = ([after(*a, seed=k, hours=8, **kw) for k in rs] for a, kw in ((("med", 3), {}), (("med", 2), {}), (("med", 1), {}), (("fir", 3), {"cancel": True})))
check(min(x[1] for x in m3) >= 60 and sum(x[0] for x in m3) > 12, f"an emergency that ended well: quiet for an hour, then as usual ({min(x[1] for x in m3):.0f} min)")
check(min(x[1] for x in m2) >= 25 and sum(x[0] for x in m2) > 12, f"an urgent one: quiet for 25 minutes ({min(x[1] for x in m2):.0f} min)")
check(sum(x[0] for x in m1) > 12 and sum(x[0] for x in c) > 12, "a small one, or one cancelled: as usual")
d = events.Director(seed=2)
d.phase.flown = True
d.tick(cruise, 1)
d.fire(next(x for x in d.all if x["cat"] == "fir" and x["sev"] == 3 and "r" in x["ph"]))
n = d.s["active"]["n"]
d.plan_event(1, "med")
for _ in range(200):
    d.tick(cruise, 1)
check(d.s["active"]["n"] == n and d.s["planned"], "what was planned does not cut off a fire")
d.finish()
d.s["later"] = []
d.s["active"]["off"]["who"] = ""
d.tick(cruise, 1)
check(d.s["active"]["n"] == n + 1 and not d.s["planned"], "it comes afterwards")
d.close(cancel=True)
check(d.calm() is not None, "cancelling the small one keeps the quiet after the big one")
d.phase.flown = False
check(d.calm() is None, "a new flight starts afresh")

print("Planned for several parts of the flight")
taxi, up, down = ac(gs=12, brake=False), {**cruise, "vs": 1800, "agl": 9000}, {**cruise, "vs": -1500, "agl": 9000}


def flight(d, *legs):
    """(minutes, aircraft, place) one after the other; every event ends a minute after it came. Returns (part of the flight, kind, severity) of each."""
    got = []
    for minutes, a, place in legs:
        for _ in range(int(minutes * 60)):
            n = d.s["count"]
            d.tick(a, 1, {"final": 6.0} if a is down and _ > minutes * 45 else {}, place)          # the end of the descent is an approach: some stories wait for it
            if d.s["count"] > n:
                got.append((d.last, d.s["active"]["cat"], d.s["active"]["sev"]))
                since = 0
            if d.s["active"]:
                since += 1
                if since > 60:
                    d.close(cancel=True)
    return got


whole = ((8, ac(), "stand"), (6, taxi, ""), (0.6, ac(), "runway"), (0.5, ac(gs=90, brake=False), "runway"), (12, up, ""), (40, cruise, ""), (12, down, ""), (4, taxi, ""), (8, ac(), "stand"))
for k in range(6):
    d = events.Director(seed=k)
    d.set_rate("off")
    check(d.plan_event("ohcdi", "") and [p["label"] for p in d.snapshot()["planned"]] == ["Taxiing out", "On the runway", "Climb", "Descent", "Taxiing in"], "five parts of the flight, five events planned") if not k else d.plan_event("ohcdi", "")
    got = flight(d, *whole)
    check([g[0] for g in got] == list("ohcdi") and not d.s["planned"], f"one event in each: {got}")
d = events.Director(seed=1)
d.set_rate("off")
d.plan_event("cr", "med")
d.plan_event("r", "tec")
check([(p["what"], p["label"]) for p in d.snapshot()["planned"]] == [(events.CATS["med"][0], "Climb"), (events.CATS["med"][0], "Cruise"), (events.CATS["tec"][0], "Cruise")], "planned again for the same part: on top of the first one")
d.unplan(3)
d.plan_event(30)
n = [p["n"] for p in d.snapshot()["planned"]]
check(len(set(n)) == 3 and d.snapshot()["planned"][0]["label"].startswith("in about "), f"and one after a time: {[p['label'] for p in d.snapshot()['planned']]}")
d.unplan(n[1])
check([p["n"] for p in d.snapshot()["planned"]] == [n[0], n[2]], "one of them cancelled")
d.unplan()
check(d.snapshot()["planned"] == [], "all of them cancelled")
for m in (1, 7, 45, 600):
    d.plan_event(m, "med", exact=True)
    check(d.snapshot()["planned"][0]["label"] == f"in {m} min" and d.s["planned"][-1]["left"] == m * 60, f"in exactly {m} minutes")
    d.unplan()
d = events.Director(seed=3)
d.set_rate("off")
d.phase.flown = True
d.plan_event(3, "med", exact=True)
n = next(i for i in range(1, 600) if d.tick(cruise, 1) or d.s["active"])
check(178 <= n <= 182, f"it comes after {n} seconds")
for k in range(4):                                                          # several in one part of the flight, one after the other
    d = events.Director(seed=k)
    d.set_rate("off")
    d.phase.flown = True
    d.plan_event("rd", "", many=3)
    check([p["label"] for p in d.snapshot()["planned"]] == ["Cruise"] * 3 + ["Descent"] * 3, "three in the cruise, three in the descent") if not k else None
    d.plan_event("r", "med", many=9)
    check(len(d.s["planned"]) == 5 + 3, f"never more than five in one part ({len(d.s['planned'])})")
    got = flight(d, (90, cruise, ""), (60, down, ""), (6, taxi, ""), (6, ac(), "stand"))
    check(len(got) == 8 and [g[0] for g in got][:5] == ["r"] * 5 and not d.s["planned"], f"all of them came: {[g[0] for g in got]}")
d = events.Director(seed=2)
one = next(x for x in d.all if x["ph"] == "r")
check(d.plan_event("oc", one["cat"], one["id"]) is False and d.plan_event("crp", one["cat"], one["id"]) and [p["label"] for p in d.snapshot()["planned"]] == ["Cruise"], f"a story that only fits the cruise ({one['title']}) is only planned there")
check(d.snapshot()["planned"][0]["what"] == one["title"] and flight(d, (12, cruise, ""))[0][1] == one["cat"], "and comes")
d.plan_event("cd", "med")
d.phase.flown = True
d.tick(up, 1)
d.fire(next(x for x in d.all if x["cat"] == "fir" and x["sev"] == 3 and "c" in x["ph"]))
n = d.s["count"]
for a in [up] * 300 + [cruise] * 60:
    d.tick(a, 1)
check(d.s["count"] == n and d.snapshot()["planned"][0]["label"] == "after this event", f"the climb goes by during another event: {[p['label'] for p in d.snapshot()['planned']]}")
d.close(cancel=True)
d.tick(cruise, 1)
check(d.s["count"] == n, "not in the same moment")
check([g[0] for g in flight(d, (4, cruise, ""), (8, down, ""))] == ["r", "d"], "it comes soon after it, and the other one in the descent")
with tempfile.TemporaryDirectory() as f:
    p = Path(f) / "events.json"
    p.write_text(json.dumps({"planned": {"cat": "med", "id": None, "when": "d", "delay": 50, "label": "Descent", "what": "Medical"}}), encoding="utf-8")
    d = events.Director(p, seed=1)
    check(d.snapshot()["planned"] == [{"n": 1, "what": "Medical", "label": "Descent"}], "what was planned with 3.3.0 is still planned")
    d.plan_event("ip")
    check(len(events.Director(p).s["planned"]) == 3, "kept when the program starts again")
    p.write_text(json.dumps({"planned": None}), encoding="utf-8")
    check(events.Director(p).snapshot()["planned"] == [], "nothing planned with 3.3.0")

print("How serious")
for off in ([1], [2], [3], [1, 2], [1, 3], [2, 3]):
    d = events.Director(seed=4)
    d.set_off(sev=off)
    d.set_limit(None)
    d.set_rate("busy")
    d.phase.flown = True
    hit = set()
    for _ in range(150):
        d.s.update(since=5.0, dice=0.0001, active=None, calm=None)
        d.tick(cruise, 1)
        hit.add(d.s["active"]["sev"])
    for k in range(60):
        d.plan_event("now", ("", "med", "tec")[k % 3])
        hit.add(d.s["active"]["sev"])
    check(hit == {1, 2, 3} - set(off), f"without {off}: only {sorted(hit)}, by chance and started without a choice")
big = next(x for x in d.all if x["sev"] == 3 and "r" in x["ph"])
check(d.plan_event("now", big["cat"], big["id"]) and d.s["active"]["sev"] == 3, "a story picked by its name comes anyway")
d.set_off(sev=[1, 2, 3])
check(d.s["off_sev"] == [1, 2, 3] and d.s["rate"] == "off" and d.snapshot()["possible"]["left"] == 0, "all three off: the rate goes to off")
for off in (False, True):
    check(d.plan_event("r", "med") and d.plan_event("now", "tec"), "what is planned by hand may be anything then")
    d.unplan()
d.set_off(sev=[2, 3])
check(d.s["off_sev"] == [2, 3] and d.s["rate"] == "busy", "one of them on again: the rate is back")
d.set_off(sev=[1, 2, 3])
d.set_rate("rare")
check(d.s["off_sev"] == [] and d.s["rate"] == "rare", "a rate chosen while all are off: all three are on again")
d.set_rate("off")
d.set_off(sev=[1, 2, 3])
d.set_off(sev=[1])
check(d.s["rate"] == "off", "it was off before: it stays off")
d.set_rate(pct=40)
d.set_off(sev=[1, 2, 3])
d.set_off(sev=[2, 3])
check(d.s["rate"] == "custom" and d.s["pct"] == 40, "the pilot's own percentage comes back too")
d.set_rate("busy")
p = d.possible()
check(p["left"] == p["sev"][1] and p["sev"][3] and p["left"] < len(d.all), f"counted: {p['sev']}, {p['left']} left")
d.set_limit(0)
check(d.possible()["sev"][3] == 0, "no emergencies by chance: none counted")
d.set_off(sev=[])
check(d.snapshot()["possible"] is None, "everything on")

print("Emergencies per flight, and what the panel says")
def grave(limit, hours=60):
    d = events.Director(seed=5)
    d.set_rate("busy")
    d.set_limit(limit)
    d.phase.flown, d.s["hours"], n = True, 20.0, 0
    for _ in range(hours * 60):
        d.tick(cruise, 60)
        if d.s["active"]:
            n += d.s["active"]["sev"] == 3
            d.s["active"].update(sev=1, worst=1)         # no quiet time here: only the limit is tested
            d.close()
    return n
g0, g1, g2, gx = grave(0), grave(1), grave(2), grave(None)
check((g0, g1, g2) == (0, 1, 2) and gx > 3, f"none, one, two, no limit: {g0}, {g1}, {g2}, {gx}")
d = events.Director(seed=5)
d.phase.flown = True
d.tick(cruise, 1)
fire = next(x for x in d.all if x["cat"] == "fir" and x["sev"] == 3 and "r" in x["ph"])
d.fire(fire)
check(d.s["grave"]["n"] == 1 and d.snapshot()["quiet"] is None, "counted, and no quiet message while it goes on")
d.finish()
q = d.snapshot()["quiet"]
check(q and q["rest"] and q["title"] == d.s["active"]["title"], "the panel knows why it is quiet")
d.close(cancel=True)
check(d.s["grave"]["n"] == 0 and d.snapshot()["quiet"] is None, "a cancelled one does not count")
d.fire(fire)
d.close()
d.phase.flown = False
d.tick(ac(), 1, {}, "stand")
check(d.s["grave"]["n"] == 0, "the next flight starts at zero")
with tempfile.TemporaryDirectory() as f:
    d = events.Director(Path(f) / "events.json", seed=1)
    d.tick(cruise, 1)
    d.fire(d.choose(None, "r"))
    d.report(why="moment")
    check("why: Wrong moment" in (Path(f) / "reports.txt").read_text(encoding="utf-8"), "a report says what is wrong")

print("History and restarts")
with tempfile.TemporaryDirectory() as f:
    p = Path(f) / "events.json"
    p.write_text(json.dumps({"hours": 5, "count": 2, "log": [{"n": 1, "cat": "unr", "kind": "Unruly passenger", "title": "Old one", "text": "x", "time": 1.0, "sev": 2}],
                             "active": {"n": 2, "cat": "unr", "steps": []}}), encoding="utf-8")
    d = events.Director(p, seed=1)
    check(d.s["active"] is None and [e["title"] for e in d.history] == ["Old one"], "events from 0.2.1 are kept")
    d.phase.flown = True
    for k in range(20):
        d.tick(cruise, 1, {"origin": "LFPG", "dest": "EGLL"})
        d.fire(d.choose(None, "r"))
        d.answer(d.answers()[0][0])
    e = events.Director(p, seed=1)
    check(e.s["active"] is None and e.history[-1]["n"] == d.s["active"]["n"] and e.history[-1]["talk"] == d.s["active"]["talk"], "a restart closes the open event, with its conversation in the history")
    e = events.Director(p, seed=1)
    pg = e.pages()
    check(pg["total"] == 21 and pg["pages"] == 3 and len(pg["rows"]) == 8 and pg["rows"][0]["n"] == 22 and pg["rows"][0]["flight"] == "LFPG - EGLL", f"history: {pg['total']} events on {pg['pages']} pages")
    check(e.past(10)["talk"], "an old event opens with its conversation")
    check(len(e.pages(page=99)["rows"]) > 0 and all(r["cat"] == pg["rows"][0]["cat"] for r in e.pages(pg["rows"][0]["cat"])["rows"]), "pages and filter")
    print(f"       {(Path(f) / 'history.jsonl').stat().st_size / 21:.0f} bytes per event")
    events.KEEP = 5
    for k in range(101):
        d.fire(d.choose(None, "r"))
        d.close()
    check(5 <= len(d.history) <= 105 and len((Path(f) / "history.jsonl").read_text().splitlines()) == len(d.history), "old ones are dropped at the limit")
    d.forget()
    check(events.Director(p).pages()["total"] == 0, "clear")
    d = events.Director(p, seed=3)
    d.fire(next(x for x in d.all if x["title"] == "Chest pain"))
    d.save()                                        # cut off with an event open
    e = events.Director(p)
    check(e.s["active"] is None and e.history[-1]["title"] == "Chest pain" and e.history[-1]["end"] == "Closed: the program had stopped"
          and events.Director(p).s["active"] is None, "an event left open is closed for good on the next start")
    e.fire(next(x for x in e.all if x["title"] == "Chest pain"))
    e.shut()
    check(events.Director(p).s["active"] is None and e.history[-1]["end"] == "Closed when the program stopped", "and when the program stops")
print("FAILED" if bad else "all passed")
sys.exit(bool(bad))
