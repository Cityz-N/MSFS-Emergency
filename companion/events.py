"""Made-up emergencies. Nothing here changes the simulator: an event is a story, a decision for the pilot, and help on arrival.

When something happens is decided by a hazard that grows with the running time since the last event, so events never bunch
up and never feel scheduled. The threshold, the running time and the history are saved: restarting does not re-roll the dice.

A story is alive: it has a condition that gets better, worse or stays the same, by itself and when asked for news. That condition
weighs on every later turn. While it waits, others may call (asides), and some things come back later in the flight or at the gate."""
from __future__ import annotations

import json
import math
import random
import re
import sqlite3
import time
from pathlib import Path

import geo
import items
import runway
import survey

DATA = Path(__file__).resolve().parent / "data" / "scenarios.txt"
TALK = DATA.with_name("dialogues.txt")
KEEP = 1000             # finished events kept in the history
#        name, sender, vehicles to meet the aircraft, who escorts, one line of advice in the air
CATS = {
    "med": ("Medical", "Cabin crew", {"ambulance": 1}, "medic", "Compare the nearest suitable airport with the time left to your destination."),
    "inj": ("Injury", "Cabin crew", {"ambulance": 1}, "medic", "Ask how bad it is and how many are hurt."),
    "unr": ("Unruly passenger", "Cabin crew", {"police": 2}, "police", "Keep the flight deck door locked."),
    "sec": ("Security", "Company security", {"police": 2, "command": 1}, "police", "Keep it between you and the purser."),
    "fir": ("Fire and smoke", "Cabin crew", {"crash": 2, "engine": 1, "ambulance": 1}, "fire", "Smoke or fumes up front: oxygen masks first."),
    "tec": ("Technical report", "Cabin crew", {"crash": 1, "command": 1}, "", "Nothing is broken in the simulator: decide as if it were."),
    "avi": ("Aircraft systems", "First officer", {"crash": 2, "engine": 1, "ambulance": 1}, "", "Fly first, then the checklist, then the radio."),
    "haz": ("Hazard", "Operations", {"crash": 1, "ops": 1}, "", "Seat belts on, then tell ATC what you need."),
    "crw": ("Crew", "Cabin crew", {"ambulance": 1}, "medic", "Make sure somebody is flying the aircraft."),
    "pax": ("Cabin", "Cabin crew", {"ops": 1}, "", "Let the purser lead."),
    "dst": ("Destination", "Dispatch", {}, "", "Check your fuel: how long can you hold?"),
    "dis": ("Company", "Dispatch", {"ops": 1}, "", "Answer when you have time."),
    "gnd": ("On the ground", "Ground control", {"ops": 1, "crash": 1}, "", "Look outside before anything moves."),
    "crg": ("Cargo", "First officer", {"ops": 1}, "", "Ask exactly what is loaded, and where."),
    "fol": ("Follow-up", "Dispatch", {}, "", "It can wait until you have time."),
}
# Passenger and cargo flights. A story marked P in its places is for passenger flights only, F for cargo flights only. Unmarked stories
# go on cargo flights only if nothing in them needs passengers, and their conversation is one of these (answers in them can be marked too).
CARGO_TREES = {"inspect", "engine", "apufire", "gear", "flaps", "radio", "systems", "spill", "fo_minor", "newroute", "deice", "company", "reroute", "cg_ill", "cg_smoke", "cg_load", "cg_dgr",
               "cg_live", "cg_cool", "cg_door", "cg_paper", "mayday", "clearaway", "relay", "giveway"}
PAX_ONLY = re.compile(r"(?i)\{(who|seat|row)\}|passenger|cabin|purser|boarding|galley|aisle|meal|toilet|lavator|overhead|\bbins?\b|trolley|jetway|baby|child|infant|business class|economy")
PAX_TALK = {"x_windows", "x_connect", "x_family", "x_details", "f_call", "f_patient", "f_police", "f_hours", "f_crewtalk", "f_bill", "f_thanks", "f_count"}
OTHERS = {"mayday": "ATC", "clearaway": "ATC", "relay": "Another aircraft", "giveway": "Ground control"}        # somebody else is in trouble: the conversation, and who tells us
ROUGH = re.compile(r"(?i)aggressive|attack|punch|fight|hitting|spitting|threaten|headbutt|chok|restrain|\bbit\b|broken bottle|kicked|hit a ground|pepper spray|slipped past|wanted person|stolen jewels|smuggler")
FLIGHTS = ("auto", "pax", "cargo")
PATIENCE = {1: 600.0, 2: 420.0, 3: 210.0}       # seconds until the crew decides without you
NEWS = {1: (720, 1500), 2: (360, 840), 3: (180, 420)}        # seconds between news while a story waits
QUIET = ("Nothing new, we are as ready as we can be.", "No change. You would be the first to know.", "All as before here.", "Nothing to add for now.")
ODDS = {1: (0.45, 0.4, 0.15), 2: (0.3, 0.4, 0.3), 3: (0.22, 0.36, 0.42)}        # better, same, worse
HURRY = {3: ("Captain, we need a decision now!", "This cannot wait any longer, what do we do?", "Every minute counts here. Your decision, please."),
         2: ("We still need your decision, please.", "What would you like us to do, captain?", "Any decision yet? It is not getting easier."),
         1: ("No hurry, but do not forget us.", "Whenever you have a moment.")}
FIRS = {"E": "Maastricht,London,Karlsruhe,Copenhagen,Warsaw,Scottish,Sweden,Langen", "L": "Marseille,Reims,Brest,Milano,Roma,Madrid,Barcelona,Wien,Zagreb,Athinai,Budapest,Bucharest,Ankara",
        "K": "New York Oceanic,Oakland Oceanic,Miami Oceanic,Houston Oceanic", "C": "Gander,Moncton,Toronto,Winnipeg,Edmonton", "O": "Baghdad,Tehran,Jeddah,Muscat,Emirates,Bahrain,Karachi",
        "V": "Delhi,Mumbai,Kolkata,Dhaka,Yangon,Bangkok", "Z": "Beijing,Shanghai,Guangzhou,Ulaanbaatar", "R": "Fukuoka,Incheon,Taipei,Manila", "W": "Jakarta,Singapore,Kota Kinabalu,Ujung Pandang",
        "Y": "Melbourne,Brisbane", "S": "Amazonica,Brasilia,Lima,Bogota,Santiago", "M": "Mexico,Havana,Central American", "T": "Piarco,San Juan", "G": "Canarias,Dakar,Casablanca",
        "D": "Alger,Niamey,Tunis", "F": "Johannesburg,Luanda,Kinshasa,Windhoek", "H": "Cairo,Khartoum,Addis Ababa,Nairobi", "U": "Almaty,Tashkent,Baku,Tbilisi", "B": "Reykjavik,Nuuk", "N": "Auckland Oceanic,Nadi"}
PATIENT = 2700.0        # while the pilot works on something outside the simulator, nobody presses; after this long they go on without it
ADVICE = {"g": "You are at the stand: nobody needs to hurry.", "p": "You are at the stand: nobody needs to hurry.", "o": "Stop in a safe place and set the parking brake.",
          "h": "Tell tower at once. Vacate, or hold position with the brake set.", "i": "Stop in a safe place and set the parking brake."}
SOON = {"g": (20, 240), "o": (15, 90), "h": (4, 16), "c": (20, 240), "r": (30, 600), "d": (20, 240), "i": (10, 60), "p": (15, 120)}        # seconds into that part of the flight until a planned event comes
CALM = {1: 0.0, 2: 25 / 60, 3: 1.0}             # hours without a new event by chance after one of this severity
WHY = {"moment": "Wrong moment", "flight": "Wrong aircraft or flight", "much": "Too much", "answer": "Bad answer", "never": "Could never happen"}      # what is unrealistic about a story
PCT = {"rare": 5, "normal": 12, "often": 33, "busy": 100}                  # chance of an event per hour of running time, in %
LADDER = (1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 33, 40, 50, 66, 80, 100)    # the slider's steps; the presets are on it
RATES = {"off": 0, **{k: 100 / v for k, v in PCT.items()}}                  # mean running hours between events
PHASES = {"g": "At the gate", "o": "Taxiing out", "h": "On the runway", "c": "Climb", "r": "Cruise", "d": "Descent", "i": "Taxiing in", "p": "Parked after the flight"}
AIR, GROUND = "crd", "gohip"
SPOTS = {"grass", "nextstand", "taxiway", "runway", "terminal", "behind"}
WEATHER = {"ice", "snow", "rain", "wind", "fog", "storm", "warm", "sea"}
HAZMAT = re.compile(r"(?i)^(fuel (seems to be leaking|leaking|trail)|dangerous goods|chemical|mercury|corrosive|undeclared|dripping from the door|solvent|gas leak at|fumes make|smell of (fuel|paint))")      # the hazmat truck comes too
BURNING = re.compile(r"(?i)\b(fire|burn\w*|smoke|flames?)\b")


# Fainted or worse: they are carried, whatever anybody says
CARRIED = re.compile(r"(?i)\b(fainted|faints|passed out|out cold|unconscious|collapsed?|unresponsive|seizure|(will not|won't|cannot|can't) wake|((do|does|did) not|don't|doesn't|didn't) (wake|answer me)"
                     r"|(does|did) not answer|not waking|(cannot|can't) (stand|walk)|(no feeling in|cannot feel|can't feel) (their|the|my) legs"
                     r"|(ankle|leg|hip|foot|knee)( is|'s) (probably )?broken|broken (ankle|leg|hip)|stopped breathing|hardly breathing|no pulse)\b")
CREW_ILL = re.compile(r"(?i)\b(ill|unwell|sick|passed out|faint\w*|fell|fallen|panic|burned|chest pain|pain in your|stomach pain|allergic|can't wake|does not wake)\b")
WALKS = re.compile(r"(?i)(walking|they can walk|yes, with help|she would rather walk)")
INDOORS = re.compile(r"(?i)\b(jetway|galley|cabin|aisle|seat|trolley|toilet|locker|flight deck)\b")       # hurt, but not lying beside the aircraft


def places(text):
    return text.replace("A", AIR).replace("G", GROUND)


def read(path=DATA):
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cat, ph, sev, title, text = (x.strip() for x in line.split(";", 4))
        cat, *marks = re.split(r"(?=[@*])", cat)
        cat, _, tree = cat.partition("/")
        spot, wx = "".join(m[1:] for m in marks if m[0] == "@"), {m[1:] for m in marks if m[0] == "*"}
        kind = "F" if "F" in ph else "P" if "P" in ph else ""
        ph = places(ph.replace("F", "").replace("P", ""))
        if cat not in CATS or not set(ph) <= set(PHASES) or sev not in "123" or spot and spot not in SPOTS or not wx <= WEATHER:
            raise ValueError(f"scenarios.txt line {n}")
        out.append({"id": f"{cat}-{title.lower().replace(' ', '-')}", "cat": cat, "ph": ph, "sev": int(sev), "title": title, "text": text, "tree": tree, "kind": kind, "spot": spot, "wx": wx,
                    "there": cat == "dst" or "{dest}" in text or "destination" in title.lower() or tree == "weather" and ph == "d"})
    return out


def read_talk(path=TALK):
    """({tree: {node: {...}}}, {category: tree}, {story title: tree}, {tree: what else it knows})"""
    trees, cats, titles, extra, tree, node = {}, {}, {}, {}, None, None
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if line.startswith("["):
                name, role, rest = re.fullmatch(r"\[(\w+)\] (for|aside|after|scene):(.*)", line).groups()
                tree, ex = trees.setdefault(name, {}), extra.setdefault(name, {"role": role, "better": [], "same": [], "worse": [], "crisis": "", "settled": set()})
                if role == "for":
                    first, *more = rest.split(";")
                    for c in first.split(","):
                        if c.strip():
                            cats.setdefault(c.strip(), name)
                    for t in more:
                        titles[t.strip()] = name
                    continue
                f = [x.strip() for x in rest.split(";")]
                if role == "scene":             # who is there comes by, see scene()
                    lo, hi = f[1].split("-")
                    ex.update(cats=["fol"], ph=places("AG"), needs=set(f[0].split()), delay=(60 * float(lo), 60 * float(hi)), sev=int(f[2]), title=f[3], text=f[5], by=f[4])
                    continue
                ex["cats"] = [c for c in CATS if c != "fol"] if f[0] == "*" else f[0].split()
                ex["ph"] = places(f[1])
                ex["needs"] = set(f[-1 if role == "aside" else 3].split()) - {"-"}
                if role == "after":
                    lo, hi = f[2].split("-")
                    ex.update(delay=(60 * float(lo), 60 * float(hi)), sev=int(f[4]), title=f[5], text=f[6])
                if not set(ex["cats"]) <= set(CATS) or not set(ex["ph"]) <= set(PHASES):
                    raise ValueError
            elif line.startswith("~crisis"):
                extra[name]["crisis"] = line.split()[1]
            elif line.startswith("~settled"):
                extra[name]["settled"] = set(line.split()[1:])
            elif line.startswith("~"):
                kind, by, text = re.fullmatch(r"~(better|same|worse) ([^:(]+): (.+)", line).groups()
                extra[name][kind] += [(by, t.strip()) for t in text.split("|")]
            elif line == ":start":
                node = tree["start"] = {"by": "", "text": [""], "when": "0", "flags": set(), "ask": [], "next": None}
            elif line.startswith(":"):
                k, when, by, flags, text = re.fullmatch(r":(\w+) (\S+) ([^:(]+?)(?: \(([\w ]+)\))?: (.+)", line).groups()
                node = tree[k] = {"by": by, "text": [t.strip() for t in text.split("|")], "when": when, "flags": set((flags or "").split()), "ask": [], "next": None}
            elif line.startswith(">"):
                node["next"] = targets(line[1:])
            else:
                ph, label, to, acts = re.fullmatch(r"- (?:\{(\w+)\} )?(.+?) > ([\w:, ]+?)((?: \+\S+)*)", line).groups()
                fl = "".join(k for k in "PF" if k in (ph or ""))
                ph = (ph or "").replace("P", "").replace("F", "")
                node["ask"].append({"ph": places(ph or "AG"), "fl": fl, "label": label, "to": targets(to), "acts": acts.split()})
        except (AttributeError, TypeError, ValueError, IndexError):
            raise ValueError(f"dialogues.txt line {n}") from None
    return trees, cats, titles, extra


def targets(text):
    out = []
    for t in text.split(","):
        name, _, w = t.strip().partition(":")
        out.append((name, int(w or 1)))
    return out


def alternates(db, lat, lon, span, exclude=(), here=None, limit=3, least=8):
    """Open airports with a long enough hard runway around a point, nearest first."""
    if not db:
        return []
    need = 2500 if span > 50 else 1900 if span > 25 else 1000
    con = sqlite3.connect("file:" + str(db).replace("\\", "/") + "?mode=ro", uri=True)
    try:
        f, out = geo.Frame(lat, lon), []
        g = geo.Frame(*here) if here else f
        dy = 5.0
        dx = dy / max(0.2, math.cos(math.radians(lat)))
        for ident, icao, name, ln, y, x in con.execute(
                "select ident,icao,name,longest_runway_length,laty,lonx from airport where is_closed=0 and is_military=0 and num_runway_hard>0 and num_taxi_path>0 "
                "and longest_runway_length>? and laty between ? and ? and lonx between ? and ?", (need / 0.3048, lat - dy, lat + dy, lon - dx, lon + dx)):
            code = icao or ident
            d = math.hypot(*f.xy(y, x)) / 1852
            if code not in exclude and d > least:
                fx, fy = g.xy(y, x)
                out.append((d, {"icao": code, "name": name, "nm": round(math.hypot(fx, fy) / 1852), "brg": round(math.degrees(math.atan2(fx, fy)) % 360),
                                "rwy": round(ln * 0.3048 / 50) * 50}))
        out.sort(key=lambda a: a[0])
        return [a for _, a in out[:limit]]
    finally:
        con.close()


class Phase:
    """Which part of the flight this is, from a few simple readings. None while the crew is too busy for stories."""

    def __init__(self):
        self.flown, self.t, self.cur = False, 0.0, None

    def tick(self, ac, dt, place=""):
        """place: "stand", "runway", "apron" (parked somewhere else), or "" for taxiways and unknown airports."""
        if ac["ground"] or ac.get("water"):
            parked = ac["gs"] < 1 and (place == "stand" and (ac["brake"] or not ac["engines"]) or place != "runway" and not ac["engines"])
            if ac["gs"] > 45:
                new = None
            elif parked:
                new = "p" if self.flown else "g"
                if self.flown and not ac["engines"] and self.cur == "p" and self.t > 2400:
                    self.flown = False                      # a long stop: the next flight begins
            elif place == "runway" and not self.flown:
                new = "h"
            else:
                new = "i" if self.flown else "o"
                if self.flown and self.cur == "p" and self.t > 600:     # moving again after a turnaround
                    self.flown, new = False, "o"
        else:
            self.flown = True
            vs = ac.get("vs", 0)
            if ac.get("agl", 99999) < 3000:
                new = None
            elif self.cur in "crd" if self.cur else False:
                new = "c" if vs > 500 else "d" if vs < -500 else ("r" if self.cur != "d" or self.t > 400 else "d")
            else:
                new = "d" if vs < -500 else "c" if vs > 300 else "r"
        self.t = self.t + dt if new == self.cur else 0.0
        self.cur = new
        return new


class Director:
    def __init__(self, path=None, seed=None, db=None):
        self.all, self.path, self.db = read(), Path(path) if path else None, db
        self.trees, self.by_cat, self.by_title, self.extra = read_talk()
        self.rng = random.Random(seed)
        self.phase = Phase()
        self.met = set()                        # who came by already during this evacuation
        self.aboard = None                      # firefighters in the aircraft: "busy", "done", or nobody is seen
        self.looked = None                      # engineers who look at the aircraft: the same
        self.swept = None                       # airport ops on the runway: "busy", "done", "broken" off for the pilot, or nobody is seen
        self.s = {"hours": 0.0, "since": 0.0, "dice": None, "count": 0, "seen": {}, "rate": "normal", "pct": 12, "flight": "auto", "planned": [], "active": None, "calm": None, "max3": 1, "grave": {"n": 0, "flown": False, "at": 0.0}, "later": [], "off_phases": "", "off_cats": [], "off_sev": [], "born": time.time()}
        old = []
        if path and Path(path).exists():
            try:
                self.s.update(json.loads(Path(path).read_text(encoding="utf-8")))
            except ValueError:
                pass
            old = self.s.pop("log", [])
            if not isinstance(self.s["planned"], list):         # until 3.3.0 only one could be planned
                self.s["planned"] = [{"n": 1, **self.s["planned"]}] if self.s["planned"] else []
            a = self.s["active"]
            if a and ("path" not in a or a["tree"] not in self.trees or a["node"] not in self.trees[a["tree"]]):       # from another version
                self.s["active"] = None
        self.hold = False           # somebody is speaking: the time to answer waits
        self.sound = None           # picked up by whoever plays sounds
        self.weather = {"here": None, "there": None}        # words of weather.py, None as long as it is not known
        self.wish = []              # vehicles asked for in an answer: picked up by run.py
        self.opens = []             # web pages asked for in an answer: the same
        self.saved = 0.0
        self.unseen = bool(self.s["active"])
        self.finder = None          # another way to find airports, for a version without a database
        self.ac, self.plan, self.place, self.last = None, {}, "", self.s.get("last") if self.s.get("last") in PHASES else "g"
        self.book = Path(path).with_name("history.jsonl") if path else None
        self.history = []
        if self.book and self.book.exists():
            for line in self.book.read_text(encoding="utf-8").splitlines():
                try:
                    self.history.append(json.loads(line))
                except ValueError:
                    pass
        elif old:
            self.history = [{**e, "talk": [], "end": "", "flight": ""} for e in old if not self.s["active"] or e["n"] != self.s["active"]["n"]]
            self.write_book()
        if self.s["active"]:                    # the program was cut off (Windows shut down, it crashed): the event ends now
            self.shut("Closed: the program had stopped")

    def shut(self, why="Closed when the program stopped"):
        """The program stops: an open event is closed for good and goes into the history. It never comes back on the next start."""
        a = self.s["active"]
        if a:
            if not a["end"]:
                a["end"] = why
            self.close()

    def write_book(self):
        if self.book:
            self.history = self.history[-KEEP:]
            tmp = Path(str(self.book) + ".new")
            tmp.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self.history), encoding="utf-8")
            tmp.replace(self.book)

    def save(self):
        self.saved, self.s["last"] = self.s["hours"], self.last
        if self.path:
            tmp = Path(str(self.path) + ".new")
            tmp.write_text(json.dumps(self.s), encoding="utf-8")
            tmp.replace(self.path)

    # ------------------------------------------------ when
    @property
    def cargo(self):
        """A cargo flight: chosen in the settings, or found from SimBrief (no passengers) or the aircraft's name."""
        f = self.s.get("flight", "auto")
        return f == "cargo" or f == "auto" and bool((self.plan or {}).get("freighter"))

    def tree_of(self, x):
        return x.get("tree") or self.by_title.get(x["title"]) or (self.by_cat.get(x["cat"] + "1") if x["sev"] == 1 else None) or self.by_cat[x["cat"]]

    def flies(self, x):
        """Does this story fit this kind of flight?"""
        k = x.get("kind", "")
        if not self.cargo:
            return k != "F"
        return k == "F" or k != "P" and not PAX_ONLY.search(x["title"] + " " + x["text"]) and self.tree_of(x) in CARGO_TREES

    def fits_flight(self, q):
        return not q.get("fl") or q["fl"] == ("F" if self.cargo else "P")

    def set_rate(self, rate=None, pct=None):
        """A preset, or a chance per hour: on a preset's value, it becomes that preset; otherwise "custom"."""
        if rate in RATES:
            self.s["rate"] = rate
            self.s["pct"] = PCT.get(rate, self.s.get("pct", 12))
        elif isinstance(pct, (int, float)) and not isinstance(pct, bool):
            p = min(LADDER, key=lambda x: abs(x - pct))
            self.s["pct"], self.s["rate"] = p, next((k for k, v in PCT.items() if v == p), "custom")
        else:
            return False
        self.save()
        return True

    def hazard(self):
        """Grows with the square of the time since the last event; its mean is the chosen number of hours."""
        r = self.s["rate"]
        mean = 0 if r == "off" else 100 / max(1, min(100, PCT.get(r) or self.s.get("pct") or 12))
        return (self.s["since"] * math.gamma(1.5) / mean) ** 2 if mean else 0.0

    def tick(self, ac, dt, plan=None, place=""):
        self.ac, self.plan = ac, plan or {}
        ph = self.phase.tick(ac, dt, place)
        self.last = ph or (self.last if (self.last in AIR) != ac["ground"] else "o" if ac["ground"] else "d")
        s = self.s
        s["hours"] += dt / 3600
        if self.last not in s["off_phases"]:        # the waiting time only runs where something may happen
            s["since"] += dt / 3600
        if s["dice"] is None:
            s["dice"] = self.rng.expovariate(1.0)
        if s["hours"] - self.saved > 1 / 60:
            self.save()
        g = s["grave"]
        if g["flown"] and not self.phase.flown or g["n"] and time.time() - g["at"] > 16 * 3600:      # the next flight, or the next day
            s["grave"] = g = {"n": 0, "flown": False, "at": 0.0}
        g["flown"] = g["flown"] or self.phase.flown
        calm = self.calm()
        if calm:
            s["since"] = 0.0
        a = s["active"]
        busy = bool(a and (not a["end"] or a["off"]["who"]))        # one thing at a time: what was planned waits for its turn
        for p in list(s["planned"]):
            if p["when"] == ph:
                p["in"] = p.get("in", 0.0) + dt
            elif p["when"] != "time" and p.get("in", 0) > p.get("delay", 0) and ph and busy:         # that part of the flight went by meanwhile
                p.update(when="time", left=self.rng.uniform(40, 120), label="after this event", after=True)
            if p["when"] == "time" and not (busy and p.get("after")):
                p["left"] = max(0.0, p.get("left", 0) - dt)
            if busy or not ph or (p["left"] > 0 if p["when"] == "time" else p["when"] != ph or p["in"] <= p.get("delay", 0)):
                continue
            x = self.choose(p.get("cat"), ph, p.get("id"))
            if x:                               # otherwise it waits for a part of the flight where it makes sense
                s["planned"].remove(p)
                self.fire(x)
                return
            p.update(when="time", left=0.0, label="as soon as it fits")
        for x in list(s["later"]):              # what comes back later; a new flight forgets the last one
            x["left"] -= dt
            x["age"] = x.get("age", 0) + dt
            if x["flown"] and not self.phase.flown or x["age"] > 6 * 3600:
                s["later"].remove(x)
            x["flown"] = x["flown"] or self.phase.flown
        a = s["active"]
        x = next((x for x in s["later"] if x["left"] <= 0 and ph and (x.get("scene") or ph in self.extra[x["tree"]]["ph"] and (not calm or ph not in AIR or x["n"] == calm["n"]))), None) if not a or a["end"] and not a["off"]["who"] and a.get("done", 0) > 45 else None
        if x:
            s["later"].remove(x)
            self.come_back(x)
        elif a:
            self.follow(a, dt, ph)
        elif not calm and ph and ph not in s["off_phases"] and s["since"] > 0.1 and self.hazard() >= s["dice"]:
            self.fire(self.choose(None, ph, dice=True))

    def keep_calm(self, a):
        """After something serious nobody rings about spilled champagne. The rest of the flight stays quiet when the aircraft itself was
        in danger, when it goes down to land because of it, or when it went badly; otherwise for a while."""
        if a["cat"] == "fol" or a["worst"] < 2 and a["course"] != "land":
            return
        rest = self.phase.flown and bool(set(a["ph"]) & set(AIR)) and (a["course"] == "land" or a["worst"] == 3 and (a["cat"] in ("fir", "tec", "avi", "haz", "sec") or a["turns"][1] > a["turns"][0]))
        until, old = self.s["hours"] + (12.0 if rest else CALM[a["worst"]]), self.s["calm"]
        if not old or until > old["until"]:
            self.s["calm"] = {"n": a["n"], "until": until, "flown": self.phase.flown, "rest": rest, "title": a["title"]}

    def calm(self):
        """The serious event that still keeps new ones away, if there is one. A new flight begins with a clean sheet."""
        c = self.s["calm"]
        if c and (self.s["hours"] >= c["until"] or c["flown"] and not self.phase.flown):
            c = self.s["calm"] = None
        return c

    # ------------------------------------------------ what
    def suits(self, x):
        """Does the weather go with this story? A story that needs some is only told when it is known."""
        now = self.weather["there" if x.get("there") else "here"]
        return not x.get("wx") or bool(now and x["wx"] & now) or "sea" in x["wx"] and bool((self.ac or {}).get("sea"))

    def set_off(self, phases=None, cats=None, sev=None):
        """Parts of the flight, and kinds of events, that the pilot does not want by chance. What they start themself always works.
        sev: how serious events may not be (1 to 3, one stays on): for everything but a story that was picked by its name."""
        if isinstance(phases, str):
            self.s["off_phases"] = "".join(p for p in PHASES if p in phases)
        if isinstance(cats, list):
            self.s["off_cats"] = [c for c in CATS if c in cats and c != "fol"]
        if isinstance(sev, list) and not {1, 2, 3} <= set(sev):
            self.s["off_sev"] = [k for k in (1, 2, 3) if k in sev]
        self.save()

    def set_limit(self, n):
        """Emergencies that may come by chance in one flight; None: no limit."""
        self.s["max3"] = n if n in (0, 1, 2) and not isinstance(n, bool) else None
        self.save()

    def quiet(self):
        """Why nothing comes by chance at the moment, for the panel."""
        c = self.calm()
        if not c or self.s["rate"] == "off" or (self.s["active"] or {}).get("n") == c["n"] and not self.s["active"]["end"]:
            return None
        return {"rest": bool(c.get("rest")), "title": c.get("title", ""), "min": max(1, math.ceil((c["until"] - self.s["hours"]) * 60))}

    def possible(self):
        """How many stories the dice can choose from, by part of the flight and by kind."""
        every = [x for x in self.all if self.flies(x) and not (x["sev"] == 3 and self.s["max3"] == 0)]
        ok = [x for x in every if x["sev"] not in self.s["off_sev"]]
        return {"sev": {k: sum(x["sev"] == k and x["cat"] not in self.s["off_cats"] and bool(set(x["ph"]) - set(self.s["off_phases"])) for x in every) for k in (1, 2, 3)},
                "phases": {p: sum(p in x["ph"] and x["cat"] not in self.s["off_cats"] for x in ok) for p in PHASES},
                "cats": {c: sum(x["cat"] == c and bool(set(x["ph"]) - set(self.s["off_phases"])) for x in ok) for c in CATS if c != "fol"},
                "left": sum(x["cat"] not in self.s["off_cats"] and bool(set(x["ph"]) - set(self.s["off_phases"])) for x in ok)}

    def choose(self, cat=None, ph=None, id_=None, dice=False):
        if id_:
            return next((x for x in self.all if x["id"] == id_ and ph and ph in x["ph"]), None)
        pool = [x for x in self.all if (not cat or x["cat"] == cat) and self.flies(x) and x["sev"] not in self.s["off_sev"]]
        pool = [x for x in pool if ph and ph in x["ph"] and self.sense(x) and self.suits(x)]
        if dice:
            full = self.s["max3"] is not None and self.s["grave"]["n"] >= self.s["max3"]        # enough emergencies for one flight
            pool = [x for x in pool if x["cat"] not in self.s["off_cats"] and not (full and x["sev"] == 3)]
        if not pool:
            return None
        if not cat:                         # first the kind of trouble, then the story: big categories must not drown small ones
            kinds = sorted({x["cat"] for x in pool})
            recent = [e["cat"] for e in self.history[-3:]]
            w = [math.sqrt(sum(x["cat"] == k for x in pool)) * (0.25 if k in recent else 1.0) for k in kinds]
            k = self.rng.choices(kinds, w)[0]
            pool = [x for x in pool if x["cat"] == k]
        least = min(self.s["seen"].get(x["id"], 0) for x in pool)
        pool = [x for x in pool if self.s["seen"].get(x["id"], 0) == least]         # no repeats until all had their turn
        grown = min(1.0, self.s["hours"] / 15)          # gentle at first; serious trouble becomes likelier with experience
        return self.rng.choices(pool, [{1: 1.0 - 0.5 * grown, 2: 1.0, 3: 0.35 + 0.65 * grown}[x["sev"]] * (3 if x.get("wx") else 1) for x in pool])[0]

    def sense(self, x):
        """Not at this height: flaps and wheels belong to the first and last part of a flight, losing the pressure to high altitudes."""
        if x["tree"] == "apufire" and not (self.plan or {}).get("apu", True):       # nothing to burn there
            return False
        if x["tree"] == "swept" and self.phase.cur != "d":      # closed for half an hour, hours before the arrival: nobody would care
            left = self.eta()
            return left is not None and left < 50
        agl = (self.ac or {}).get("agl")
        if agl is None or self.ac_ground():
            return True
        if x["tree"] == "pressure":
            return agl > 14000
        return agl < 13000 or "r" in x["ph"] or not (x["tree"] in ("gear", "flaps", "tyre") or "take-off" in x["title"])

    def eta(self):
        """Minutes to the destination, or None."""
        ac, to = self.ac or {}, (self.plan or {}).get("dest_pos")
        if not to or ac.get("ground", True) or ac.get("gs", 0) < 80 or ac.get("lat") is None:
            return None
        return math.hypot(*geo.Frame(ac["lat"], ac["lon"]).xy(*to)) / (ac["gs"] * 0.5144) / 60 * 1.15

    def clock(self, minutes):
        """("1435Z", seconds until then): about that many minutes from now, by the clock of the simulator."""
        now = (self.ac or {}).get("zulu")
        now = (time.time() if now is None else now) % 86400 / 60
        end = math.ceil((now + minutes) / 5) * 5
        return f"{end // 60 % 24:02d}{end % 60:02d}Z", (end - now) * 60

    def words(self):
        r = self.rng
        age = r.choice([r.randint(19, 45), r.randint(40, 85)])
        row = r.randint(4, 31)
        p = self.plan or {}
        regions = [FIRS[str(p[k])[0]] for k in ("origin", "dest", "alt") if p.get(k) and str(p[k])[0] in FIRS]
        most = max(2, min(6, p.get("pax") or 6))
        return {"eng": r.randint(1, max(1, p.get("engines") or 2)), "side": r.choice(["left", "right"]), "fir": r.choice((regions and r.choice(regions) or FIRS["L"]).split(",")),
                "who": f"{'An' if str(age)[0] == '8' else 'A'} {age}-year-old {r.choice(['man', 'woman'])}", "row": row, "seat": f"{row}{r.choice('ABCDEF')}",
                "n": r.randint(2, most), "alt": p.get("alt") or "your alternate", "callsign": p.get("callsign") or "", "min": r.choice([10, 15, 20, 25, 30, 40]), "door": r.choice(["1L", "1R", "2L", "2R"]),
                "dest": (self.plan or {}).get("dest") or "your destination", "origin": (self.plan or {}).get("origin") or "your departure airport"}

    @staticmethod
    def fill(text, w):
        for k, v in w.items():
            text = text.replace("{" + k + "}", str(v))
        if "who" not in w:
            return text
        out, start = "", True               # "A 54-year-old man" in mid-sentence becomes "a 54-year-old man"
        for part in text.split(w["who"]):
            if out or not start:
                head = out.rstrip()
                out += w["who"] if not head or head[-1] in ".!?" else w["who"][0].lower() + w["who"][1:]
            out += part
            start = False
        return out[0].upper() + out[1:]

    def fire(self, x, words=None):
        if not x:
            return False
        s = self.s
        if s["active"]:
            self.close()
        name, sender, units, who, _ = CATS[x["cat"]]
        sender = x.get("by") or sender
        if self.cargo and sender == "Cabin crew":
            sender = "First officer"
        tree = self.tree_of(x)
        sender = OTHERS.get(tree, sender)
        left = self.eta() if tree == "swept" else None
        until, lasts = self.clock(self.rng.choice((12, 15)) if tree == "sweep" else min(self.rng.choice((10, 15, 20, 25)), max(8.0, (left or 99) - 4)))
        finds = runway.find(x["title"] + " " + x["text"], self.rng)
        w = {"until": until, "found": finds[0], **self.words(), **(words or {}), "what": (words or {}).get("what") or x["title"]}
        p_eng = int((self.plan or {}).get("engines") or 2)
        count = 0
        if who and who != "fire" and ("{who}" in x["text"] or x["cat"] in ("med", "inj", "unr")):
            count = min(4, w["n"]) if "{n} passengers" in x["text"] else 2 if "Two " in x["text"] else 1
        if x["cat"] == "crw" and not CREW_ILL.search(x["title"] + " " + x["text"]):
            units, who, count = {}, "", 0
        if x.get("tree") in ("reroute", "newroute", "coffee", "sweep"):        # airport ops are on their way to the runway already
            units = {}
        if tree in OTHERS:                      # vehicles go to the other aircraft, if that is somewhere at this airport; never to ours
            units = {"crash": 2, "engine": 1, "ambulance": 1} if x.get("spot") else {}
        if x["cat"] in ("tec", "avi") and x["sev"] < 3 and self.last in "gp":           # at the stand somebody has to look at it, nobody has to put it out
            units = {"engineer": 1} if x["cat"] == "tec" else {"engineer": 1, "command": 1}
        if self.tree_of(x) == "inspect":                # nobody has to be saved: they look at it, wherever it stands
            units = {"engineer": 1, "ops": 1}
        if self.tree_of(x) == "spill":                  # foam, somebody to close it, and somebody to look at it afterwards
            units = {"crash": 2 if x["sev"] == 3 else 1, "hazmat": 1, "engineer": 1}
        elif units and HAZMAT.search(x["title"]):
            units = {**units, "hazmat": 1}
        thing = items.find(x["cat"], x["title"] + " " + x["text"])            # what firefighters can carry out, and what the others call it
        if thing:
            w["thing"] = thing[0]
        raw = x["title"] + " " + x["text"]              # on which side of the aircraft it is, if the story says so
        sided = w["side"] if "{side}" in raw else ("left" if w["eng"] <= max(2, p_eng) / 2 else "right") if "{eng}" in raw else ""
        lying = x["cat"] == "inj" and set(x["ph"]) <= set("gp") and not INDOORS.search(x["title"] + " " + x["text"])
        carry = who == "medic" and bool(count) and not lying and tree != "birth" and (x["sev"] == 3 or bool(CARRIED.search(raw)))
        p = self.plan or {}
        e = {"n": s["count"] + 1, "id": x["id"], "cat": x["cat"], "kind": name, "from": sender, "sev": x["sev"], "title": self.fill(x["title"], w), "text": self.fill(x["text"], w),
             "ph": x["ph"], "units": units, "spot": x.get("spot", ""), "burns": x["cat"] == "fir" or bool(BURNING.search(x["title"])), "at": None, "time": time.time(), "words": w, "sided": sided, "age": 0.0, "asked": False, "alternates": [],
             "off": {"who": who if count else "", "count": count, "how": "ground" if lying and count else "stretcher" if carry or x["sev"] == 3 and who == "medic" else "walk", "carry": carry},
             "until": lasts, "sweep": "asked" if tree == "sweep" else "", "finds": finds, "thing": thing, "carried": False, "tree": tree, "node": "start", "talk": [], "left": PATIENCE[x["sev"]], "wait": None, "end": "", "hurt": 0, "note": "",
             "stack": [], "course": "", "mood": max(-1.0, min(1.0, self.rng.gauss(0, 0.45))), "trend": "", "worst": x["sev"], "turns": [0, 0], "used": [], "asides": 0, "still": 0.0,
             "news": self.rng.uniform(*NEWS[x["sev"]]), "ping": None, "quiet": 0.0, "asked_news": 0, "hurried": False, "crisis": False, "place": self.last, "path": ["start"],
             "flight": f"{p.get('origin') or '?'} - {p.get('dest') or '?'}" if p.get("origin") or p.get("dest") else ""}
        if x["cat"] == "dst" or x["sev"] == 3 and not self.ac_ground():
            e["alternates"] = self.where(x["cat"] == "dst")
        s.update(active=e, count=s["count"] + 1)
        if x["cat"] != "fol" and x["sev"] == 3:
            s["grave"].update(n=s["grave"]["n"] + 1, at=time.time())
        if x["cat"] != "fol":                   # what comes back later does not delay the next event
            s.update(since=0.0, dice=self.rng.expovariate(1.0))
            s["seen"][x["id"]] = s["seen"].get(x["id"], 0) + 1
        self.unseen = True
        self.sound = "message" if sender in ("Dispatch", "Operations", "Company security") and x["sev"] < 3 else "urgent" if x["sev"] == 3 else "chime"
        self.save()
        return True

    def where(self, near_destination):
        """Airports to consider: around the destination if that is the problem, otherwise around the aircraft."""
        here = (self.ac["lat"], self.ac["lon"]) if self.ac else None
        p = self.plan or {}
        at = p.get("dest_pos") if near_destination and p.get("dest_pos") else here
        try:
            if self.finder:
                out = self.finder(at, p.get("span", 35), {p.get("dest")} if near_destination else set(), here) if at else []
            else:
                out = alternates(self.db, *at, p.get("span", 35), exclude={p.get("dest")} if near_destination else (), here=here) if at else []
        except sqlite3.Error:
            out = []
        alt = p.get("alt")
        if alt and p.get("alt_pos") and here and alt != p.get("dest"):         # the alternate of the flight plan first
            fx, fy = geo.Frame(*here).xy(*p["alt_pos"])
            out = [{"icao": alt, "name": "Alternate in your flight plan", "nm": round(math.hypot(fx, fy) / 1852), "brg": round(math.degrees(math.atan2(fx, fy)) % 360),
                    "rwy": 0, "planned": True}] + [x for x in out if x["icao"] != alt][:2]
        return out

    # ------------------------------------------------ the conversation
    def cuffs(self, a):
        """Do the police put handcuffs on? Only on those who hurt or threaten somebody, or when it got out of hand."""
        return a["off"]["who"] == "police" and (a["cat"] == "unr" and max(a["sev"], a["worst"]) == 3 or bool(a.get("tied")) or bool(ROUGH.search(a["title"] + " " + a["text"])))

    def answers(self):
        """What can be answered now: [(number, label)]."""
        a = self.s["active"]
        if not a or a["wait"] or a["end"]:
            return []
        ask = self.trees[a["tree"]][a["node"]]["ask"]
        ask = [(i, q) for i, q in enumerate(ask) if self.fits_flight(q) and not (a["off"].get("carry") and WALKS.match(q["label"]))]
        fit = [(i, q["label"]) for i, q in ask if self.last in q["ph"]]
        return fit[:5] or [(i, q["label"]) for i, q in ask][:5]

    def node(self):
        a = self.s["active"]
        return self.trees[a["tree"]][a["node"]]

    def patience(self):
        return PATIENT if "patient" in self.node()["flags"] else PATIENCE[self.s["active"]["sev"]]

    @staticmethod
    def opener(q):
        """The web page that this answer opens, if any. The question stays open: it is answered by the next one."""
        return next((a[6:] for a in q["acts"] if a.startswith("+open:")), None)

    def say(self, by, text, me=False, worse=0):
        a = self.s["active"]
        a["talk"] = (a["talk"] + [{"by": by, "text": self.fill(text, a["words"]), "me": me, "worse": worse, "time": time.time()}])[-40:]
        if not me and not a["stack"] and CARRIED.search(text):
            self.carry(a)

    @staticmethod
    def carry(a):
        """From now on they leave on a stretcher."""
        if a["off"]["who"] == "medic" and a["off"]["how"] != "ground" and a["tree"] != "birth":
            a["off"].update(how="stretcher", carry=True)

    def answer(self, i, by="You"):
        a = self.s["active"]
        if not a or i not in [k for k, _ in self.answers()]:
            return False
        q = self.node()["ask"][i]
        if self.opener(q):
            self.opens.append(self.opener(q))
            a["left"], self.unseen = self.patience(), False
            self.save()
            return True
        self.say(by, q["label"], True)
        if not a["stack"]:
            if re.match(r"(Land as soon|Divert|The nearest suitable|Accept, and divert|Full emergency)", q["label"]):
                a["course"], a["still"] = "land", 0.0
            elif re.match(r"(Keep going|Continue|Hold|Let them rest)", q["label"]):
                a["course"] = "continue"
        for act in q["acts"]:
            if act.startswith("+later:"):
                self.remember(act[7:], a)
            elif act.startswith("+course:"):
                a["course"] = act[8:]
            elif act == "+board":
                a["board"] = "asked"                # see run.py: they go in as soon as the aircraft stands
            elif act.startswith("+inspect"):        # engineers and airport ops look at it: at what the answer names, or at what the story is about
                a["inspect"] = (act[9:].replace(",", " ") or "story").replace("story", survey.guess(a["title"] + " " + a["text"]))
            elif act == "+alt" and not self.ac_ground():
                a["alternates"] = a["alternates"] or self.where(a["cat"] == "dst")
            elif act.startswith("+call") or act == "+evac":
                if act == "+evac":
                    a["units"] = {"crash": 2, "engine": 1, "ambulance": 2, "bus": 2}
                    if "rope" not in q["label"].lower():        # from the cockpit window: no slides
                        side = a.get("sided") or ("other side" in q["label"].lower() and (a.get("words") or {}).get("side"))
                        a["evac"] = {"left": "right", "right": "left"}.get(side, "auto") if "all doors" not in q["label"].lower() else "both"       # away from the trouble
                        if "rear doors" in q["label"].lower():      # an engine cannot be shut down
                            a["evac"] = "rear " + a["evac"]            # and on the side of the engines that did stop
                elif ":" in act:
                    a["units"] = {k: int(v) for k, v in (p.split("=") for p in act.split(":")[1].split(","))}
                if a["units"]:
                    self.wish.append(dict(a["units"]))
        if re.search(r"(?i)restrain|handcuff|tie (them|him|her)|cuffs", q["label"]):
            a["tied"] = True
        if a["off"]["who"] == "medic" and WALKS.match(q["label"]):
            a["off"]["how"] = "walk"
        elif a["off"]["who"] == "medic" and "stretcher" in q["label"].lower():
            a["off"]["how"] = "stretcher"
        self.unseen = False
        self.go(q["to"])
        self.save()
        return True

    def ac_ground(self):
        return bool((self.ac or {}).get("ground", True))

    def lean(self, a, node, w):
        """How likely a turn is: things that go badly tend to go on going badly, and every event has its own luck."""
        c = a["mood"] + 0.5 * (a["turns"][1] - a["turns"][0])
        hard = max(a["sev"], a["worst"]) - 2 + (a["trend"] == "worse") - (a["trend"] == "better")         # what a doctor advises follows how serious it is
        w *= 3.0 ** (hard if "grave" in node["flags"] else -hard if "mild" in node["flags"] else 0)
        return w * 1.35 ** (c if "worse" in node["flags"] else -c if "better" in node["flags"] else 0)

    def go(self, to):
        a = self.s["active"]
        t = self.trees[a["tree"]]
        if a["off"].get("carry"):               # somebody who fainted does not walk off on their own later
            to = [(k, w) for k, w in to if "alone" not in t[k]["flags"]] or to
        name = self.rng.choices([k for k, _ in to], [self.lean(a, t[k], w) for k, w in to])[0]
        a["node"] = name
        if not a["stack"]:
            a["path"].append(name)
        w = t[name]["when"]
        if w == "0":
            self.arrive()
        elif w in "dlp":
            a["wait"] = {"for": w}
        elif w[0] == "v":
            a["wait"] = {"for": "v", "left": 150.0, "else": w[2:]}
        elif w in "bi":
            a["wait"] = {"for": w, "left": self.rng.uniform(150, 300), "long": 0.0}
        elif w in "ru":                         # until the time that was given, or until airport ops are off the runway
            a["wait"] = {"for": w, "left": max(20.0, a.get("until", 300.0) - a["age"]), "long": 0.0}
        else:
            lo, hi = w.split("-")
            a["wait"] = {"for": "time", "left": 60 * self.rng.uniform(float(lo), float(hi))}

    def turn(self, a, bad):
        """The condition changes: bad > 0 worse, < 0 better."""
        if bad > 0:
            a["sev"], a["trend"] = min(3, a["sev"] + 1), "worse"
            a["turns"][1] += 1
            a["worst"] = max(a["worst"], a["sev"])
            if a["off"]["who"] == "medic" and a["off"]["how"] != "ground":
                a["off"]["how"] = "stretcher"
            if a["sev"] == 3:
                self.carry(a)
        elif bad < 0:
            a["sev"], a["trend"] = max(1, a["sev"] - 1), "better"
            a["turns"][0] += 1

    def apt(self, texts):
        """Those that go with this story: what names the thing that burns, if there is one."""
        named = [t for t in texts if "{thing}" in (t if isinstance(t, str) else t[1])]
        return named if named and "thing" in self.s["active"]["words"] else [t for t in texts if t not in named]

    def arrive(self):
        """The next line is spoken."""
        a = self.s["active"]
        n = self.trees[a["tree"]][a["node"]]
        a["wait"], a["hurried"], a["quiet"], a["ping"] = None, False, 0.0, None
        bad = 1 if "worse" in n["flags"] else -1 if "better" in n["flags"] else 0
        self.say(n["by"], self.rng.choice(self.apt(n["text"])), worse=0 if a["stack"] else bad)
        if not a["stack"] and a["tree"][:2] != "f_":
            self.turn(a, bad)
        a["left"] = self.patience()
        a["hurt"] += "hurt" in n["flags"]
        if "alone" in n["flags"]:                   # nobody has to fetch them
            a["off"] = {"who": "", "count": 0, "how": "walk"}
        if "end" in n["flags"]:
            if a["stack"]:                          # the other conversation is over: back to the story
                a["tree"], a["node"], a["wait"] = a["stack"].pop()
            else:
                self.finish()
        elif n["next"]:
            self.go(n["next"])

    # ------------------------------------------------ news, other callers, and what comes back later
    def can_ask(self):
        a = self.s["active"]
        return bool(a and not a["end"] and not a["stack"] and a["ping"] is None and a["quiet"] > 40 and a["asked_news"] < 8 and self.extra[a["tree"]]["same"])

    def ask_news(self):
        """The pilot wants to know more: somebody goes and looks, which takes a moment."""
        if not self.can_ask():
            return False
        a = self.s["active"]
        a["ping"], a["quiet"] = self.rng.uniform(12, 40), 0.0
        a["asked_news"] += 1
        self.say("You", self.rng.choice(["Any news?", "How does it look now?", "Give me an update, please.", "Tell me more about it."]), True)
        self.unseen = False
        self.save()
        return True

    def update(self):
        """Better, worse or the same; never the same words twice if there are others."""
        a = self.s["active"]
        ex = self.extra[a["tree"]]
        if ex["settled"] & set(a["path"]) or self.ac_ground() and a["place"] in AIR:       # what was reported from the air is over
            text = self.rng.choice([x for x in QUIET if x not in a["used"][-3:]])
            a["used"].append(text)
            a.update(trend="same", quiet=0.0, ping=None, news=2 * self.rng.uniform(*NEWS[a["sev"]]))
            self.say(a["from"], text)
            return
        b, s, w = ODDS[a["sev"]]
        c = 1.5 ** (a["mood"] + 0.3 * (a["turns"][1] - a["turns"][0]))
        kind = self.rng.choices(["better", "same", "worse"], [b / c, s, w * c])[0]
        if kind == "worse" and ex["crisis"] and not a["crisis"] and a["sev"] == 3 and a["wait"] and a["wait"]["for"] in "dl" and not self.ac_ground() \
                and ex["crisis"] not in a["path"]:
            a["crisis"], a["node"] = True, ex["crisis"]         # it cannot wait until then: a new decision
            a["path"].append(ex["crisis"])
            self.arrive()
            return
        def new(kind):
            return [x for x in self.apt(ex[kind]) if x[1] not in a["used"]] or [x for x in ex[kind] if "{thing}" not in x[1] and x[1] not in a["used"]]
        fresh = new(kind)
        if not fresh and kind != "same":
            kind, fresh = "same", new("same")
        by, text = self.rng.choice(fresh or self.apt(ex["same"]))
        a["used"].append(text)
        self.say(by, text, worse={"better": -1, "same": 0, "worse": 1}[kind])
        self.turn(a, {"better": -1, "same": 0, "worse": 1}[kind])
        if kind == "same":
            a["trend"] = "same"
        a["quiet"], a["ping"], a["news"] = 0.0, None, self.rng.uniform(*NEWS[a["sev"]])

    def fits(self, ex, a, ph):
        marks = {a["course"], "called" if a["asked"] else "", "hurt" if a["hurt"] else "", "serious" if a["worst"] == 3 else "",
                 "worse" if a["turns"][1] > a["turns"][0] else "better" if a["turns"][0] > a["turns"][1] else "", "still" if a["still"] > 480 else "",
                 "sea" if (self.ac or {}).get("sea") else ""}
        return a["cat"] in ex["cats"] and (not ph or ph in ex["ph"]) and ex["needs"] <= marks

    def talk_fits(self, k):
        return not (self.cargo and k in PAX_TALK)

    def aside(self, a, ph):
        """Somebody else calls while the story waits. The story goes on afterwards where it was."""
        pool = [] if a["worst"] < 2 else [k for k, ex in self.extra.items() if ex["role"] == "aside" and k not in a["used"] and self.talk_fits(k) and self.fits(ex, a, ph)]
        if a["worst"] == 3:
            pool = [k for k in pool if k not in ("x_connect", "x_media")]       # tight connections and the press can wait
        if not pool:
            return False
        k = "x_stillup" if "x_stillup" in pool else self.rng.choice(pool)
        a["used"].append(k)
        a["asides"] += 1
        a["stack"].append([a["tree"], a["node"], a["wait"]])
        a["tree"] = k
        self.go([("open", 1)])
        return True

    def remember(self, tree, a, soon=None):
        """Something will come back, at the next place where it fits."""
        s, ex = self.s, self.extra[tree]
        if any(x["tree"] == tree and x["n"] == a["n"] for x in s["later"]):
            return
        s["later"].append({"tree": tree, "n": a["n"], "left": self.rng.uniform(*ex["delay"]), "flown": self.phase.flown, "dest": (self.plan or {}).get("dest_pos"),
                           "words": {**a["words"], "what": a["words"].get("what", a["title"])}})

    def scene(self, now):
        """now: who can be seen around the aircraft during an evacuation (tv, boats, heli, out). Each wants a word once, and not any more when they have left."""
        s = self.s
        s["later"] = [x for x in s["later"] if x.get("scene") in (None, *now)]
        if not now:
            self.met = set()
        for k, ex in self.extra.items():
            if ex["role"] == "scene" and k not in self.met and ex["needs"] <= now and self.talk_fits(k):
                self.met.add(k)
                s["later"].append({"tree": k, "n": None, "left": self.rng.uniform(*ex["delay"]), "flown": self.phase.flown, "dest": None, "scene": min(ex["needs"]), "words": {"what": "The evacuation"}})

    def consequences(self, a):
        """At the end of a story: who will want to talk about it?"""
        if a["cat"] == "fol" or len(self.s["later"]) > 3:
            return
        pool = [k for k, ex in self.extra.items() if ex["role"] == "after" and k not in ("f_call", "f_report") and self.talk_fits(k) and self.fits(ex, a, None)]
        want = self.rng.choices([0, 1, 2], {1: (0.85, 0.15, 0), 2: (0.35, 0.5, 0.15), 3: (0.1, 0.5, 0.4)}[a["worst"]])[0]
        for k in self.rng.sample(pool, min(want, len(pool))):
            self.remember(k, a)

    def come_back(self, x):
        ex = self.extra[x["tree"]]
        if x.get("dest") and self.ac and x["tree"] in ("f_whydivert", "f_whycontinue"):         # did it really go that way?
            there = math.hypot(*geo.Frame(*x["dest"]).xy(self.ac["lat"], self.ac["lon"])) < 12000
            if there == (x["tree"] == "f_whydivert"):
                return
        self.fire({"id": x["tree"], "cat": "fol", "ph": "".join(PHASES), "sev": ex["sev"], "title": ex["title"], "text": ex["text"], "tree": x["tree"], "by": ex.get("by")}, x["words"])

    def no_more(self):
        """The pilot does not want to hear about it again."""
        self.s["later"] = []
        self.save()

    def finish(self, why=None):
        """The story is over: a short report, and it stays on the card until it is closed."""
        a = self.s["active"]
        first = not a["end"]
        bad = sum(t["worse"] for t in a["talk"])
        mine = sum(t["me"] and t["by"] == "You" for t in a["talk"])
        a["end"] = why or ("It ended well" if bad < 0 else "It ended, with some trouble" if bad else "It is settled")
        a["stack"], a["wait"], a["ping"] = [], None, None
        m = max(1, round(a["age"] / 60))
        a["note"] = (f"{m} minute{'s' if m > 1 else ''}, {mine} decision{'s' if mine != 1 else ''} by you" + (", somebody else was hurt on the way" if a["hurt"] else "")
                     + (", services called" if a["asked"] else "") + ".")
        if first:
            self.consequences(a)
            self.keep_calm(a)
        a["done"] = 0.0

    def follow(self, a, dt, ph):
        """Time passes: lines arrive, and the crew decides when the pilot has no time to answer."""
        a["age"] += dt
        if a["end"]:
            a["done"] = a.get("done", 0.0) + dt
            if a["done"] > 1200 and not a["off"]["who"] or a["done"] > 5400:
                self.close()
            return
        w = a["wait"]
        before = len(a["talk"])
        if a["stack"] and ph and a["stack"][0][2] and a["stack"][0][2]["for"] in "dlp" and ph in {"d": "dip", "l": "ip", "p": "p"}[a["stack"][0][2]["for"]]:
            a["tree"], a["node"], w = a["stack"][0]             # the story itself goes on now: the other caller has to wait
            a["stack"], a["wait"] = [], w
        if not set(a["ph"]) & set(AIR) and ph and ph in AIR:            # a gate story must not follow the aircraft into the air
            self.say(a["from"], "We sorted that out on the ground, before departure.")
            self.finish()
        elif a["tree"] == "swept" and ph and ph in "ip" and not a["stack"]:
            self.say(a["from"], "They were off the runway again just before you came in.")
            self.finish()
        elif self.swept == "broken" and a["tree"] == "sweep" and not a["stack"]:
            self.say(a["from"], "The cars have left the runway for you. They'll check the rest of it once you're gone.")
            self.finish()
        elif w and ph:                                                  # nothing new on short final or during the take-off
            ground = ph in "goh" and not self.phase.flown
            a["quiet"] += dt
            if a["course"] == "land" and ph in "cr" and not a["stack"]:
                a["still"] += dt
            if w["for"] in "dlp":
                if ph in {"d": "dip", "l": "ip", "p": "p"}[w["for"]] or ground and (w["for"] != "p" or ph == "g"):
                    self.arrive()
                else:
                    a["news"] -= dt
                    if a["ping"] is not None:
                        a["ping"] -= dt
                    if a["ping"] is not None and a["ping"] <= 0:
                        self.update()
                    elif not a["stack"] and (a["still"] > 480 and "x_stillup" not in a["used"] and self.aside(a, ph)):
                        pass
                    elif a["news"] <= 0 and not a["stack"]:
                        if a["asides"] < 3 and a["quiet"] > 60 and self.rng.random() < 0.45 and self.aside(a, ph):
                            a["news"] = self.rng.uniform(*NEWS[a["sev"]])
                        elif self.extra[a["tree"]]["same"]:
                            self.update()
                        else:
                            a["news"] = 1e9
            elif w["for"] == "v" and (self.ac or {}).get("vs", 0) < -1000:
                self.arrive()
            elif w["for"] in "bi" and (self.aboard if w["for"] == "b" else self.looked):           # really on their way: until they are back outside
                w["long"] += dt
                if (self.aboard if w["for"] == "b" else self.looked) == "done" or w["long"] > 900:
                    if w["for"] == "b":
                        self.aboard = None
                    else:
                        self.looked = None
                    self.arrive()
            elif w["for"] == "r" and self.swept in ("busy", "done"):
                w["long"] += dt
                if self.swept == "done" or w["long"] > 1200:
                    self.arrive()
            else:
                w["left"] -= dt
                if a["ping"] is not None:
                    a["ping"] -= dt
                    if a["ping"] <= 0:
                        self.update()
                if a["wait"] is w and w["left"] <= 0:
                    if w["for"] == "v":
                        a["node"] = w["else"]
                    self.arrive()
        elif not w and ph:
            a["quiet"] += dt
            a["left"] -= 0.0 if self.hold else dt
            if a["ping"] is not None:
                a["ping"] -= dt
                if a["ping"] <= 0:
                    self.update()
                    a["left"] = max(a["left"], 60.0)            # news first, then time to think
            elif a["left"] < PATIENCE[a["sev"]] / 2 and not a["hurried"] and "patient" not in self.node()["flags"]:
                a["hurried"] = True
                said = [t["by"] for t in a["talk"] if not t["me"]]
                self.say(said[-1] if said else a["from"], self.rng.choice(HURRY[a["sev"]]))
            elif a["left"] <= 0:
                i = self.answers()
                if i:                                           # the first answer, or after a long wait for the pilot the last one
                    self.answer(i[-1 if "patient" in self.node()["flags"] else 0][0], a["from"] + " decided")
        if len(a["talk"]) != before:
            self.unseen = True
            self.sound = "urgent" if a["sev"] == 3 and (a["trend"] == "worse" or a["hurried"]) and not a["end"] else "message" if a["tree"][:2] in ("x_", "f_") else "chime"
            self.save()

    def handed_over(self):
        """The passengers were taken off the aircraft."""
        a = self.s["active"]
        if a and a["off"]["who"]:
            self.say("Ambulance crew" if a["off"]["who"] == "medic" else "Police", "We have them with us and are leaving now. Thank you for your help.")
            a["off"] = {"who": "", "count": 0, "how": "walk"}
            self.finish("Handed over" if not a["end"] else a["end"])
            self.unseen, self.sound = True, "message"
            self.save()

    def close(self, cancel=False):
        """cancel: the pilot wants it gone, now, and nothing of it comes back later."""
        a = self.s["active"]
        if a:
            if not cancel and not a["end"]:
                self.keep_calm(a)
            if cancel:
                if a["sev"] == 3 and a["cat"] != "fol":
                    self.s["grave"]["n"] = max(0, self.s["grave"]["n"] - 1)
                if (self.s["calm"] or {}).get("n") == a["n"]:
                    self.s["calm"] = None
                self.s["later"] = [x for x in self.s["later"] if x["n"] != a["n"]]
            end = "Cancelled by you" if cancel and not a["end"] else a["end"] or "Closed by you"
            a.setdefault("note", "")
            self.history.append({**{k: a[k] for k in ("n", "id", "tree", "node", "place", "cat", "kind", "title", "text", "time", "sev", "flight", "talk", "note")}, "end": end, **({"reported": True} if a.get("reported") else {})})
            if self.book and len(self.history) <= KEEP + 100:
                with self.book.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(self.history[-1], ensure_ascii=False) + "\n")
            else:
                self.write_book()
        self.s["active"], self.unseen = None, False
        if a and a["cat"] != "fol":
            self.s["since"] = 0.0
        self.save()

    # ------------------------------------------------ "this makes no sense"
    def report(self, n=None, why=""):
        """Keep an event that the pilot finds unrealistic, with everything needed to fix it: reports.txt, newest last."""
        a = self.s["active"]
        e = a if a and (n is None or a["n"] == n) else self.past(n) if n is not None else None
        if not e or e.get("reported"):
            return False
        e["reported"] = True
        why = WHY.get(why, "")
        if self.path:
            ac = self.ac or {}
            lines = [f"## {time.strftime('%Y-%m-%d %H:%M')}  {e['title']}  ({e['cat']}, severity {e['sev']})",
                     f"why: {why or 'not said'}", f"story: {e.get('id', '?')}   conversation: {e.get('tree', '?')} at {e.get('node', '?')}   began: {PHASES.get(e.get('place'), '?')}",
                     (f"now: {PHASES[self.last]}, " + ", ".join(f"{k} {round(ac[k]) if isinstance(ac[k], float) else ac[k]}" for k in ("agl", "vs", "gs", "ground", "engines") if k in ac)) if e is a else "reported afterwards, from the history",
                     f"flight: {e.get('flight') or '?'}", f"text: {e['text']}"] + [f"  {t['by']}: {t['text']}" for t in e["talk"]]
            with self.path.with_name("reports.txt").open("a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n\n")
        if e is a:
            self.save()
        else:
            self.write_book()
        return True

    def forget(self):
        self.history = []
        self.write_book()

    def pages(self, cat="", page=0, per=8):
        """Finished events, newest first."""
        rows = [e for e in reversed(self.history) if not cat or e["cat"] == cat]
        page = max(0, min(page, (len(rows) - 1) // per))
        return {"total": len(rows), "page": page, "pages": max(1, -(-len(rows) // per)), "cats": sorted({e["cat"] for e in self.history}),
                "rows": [{k: e.get(k) for k in ("n", "cat", "kind", "title", "time", "end", "flight", "sev")} for e in rows[page * per:page * per + per]]}

    def past(self, n):
        return next((e for e in reversed(self.history) if e["n"] == n), None)

    # ------------------------------------------------ the user's own plans
    def plan_event(self, when, cat=None, id_=None):
        """when: now, minutes as a number, or the letters of one or more parts of the flight: then one event comes in each of them.
        Another plan for the same part takes the place of the first one."""
        cat = cat if cat in CATS else None
        if when == "now":
            return self.fire(self.choose(cat, self.last, id_))
        story = next((x for x in self.all if x["id"] == id_), None) if id_ else None
        if id_ and not story:
            return False
        plans, new = self.s["planned"], []
        what = {"cat": cat, "id": id_, "what": story["title"] if story else CATS[cat][0] if cat else "Anything"}
        if isinstance(when, str) and when and set(when) <= set(PHASES):
            for k in PHASES:
                if k in when and (k in story["ph"] if story else any(k in x["ph"] and (not cat or x["cat"] == cat) and self.flies(x) and x["sev"] not in self.s["off_sev"] for x in self.all)):
                    new.append({**what, "when": k, "in": 0.0, "delay": self.rng.uniform(*SOON[k]), "label": PHASES[k]})
            plans = [p for p in plans if p["when"] not in [q["when"] for q in new]]
        else:
            m = max(1, min(600, float(when)))
            new.append({**what, "when": "time", "left": m * 60 * self.rng.uniform(0.85, 1.15), "label": ""})
        for p in new:
            p["n"] = max([q["n"] for q in plans], default=0) + 1
            plans = plans + [p]
        if new:
            self.s["planned"] = plans[-16:]
            self.save()
        return bool(new)

    def unplan(self, n=None):
        """One of the planned events, or all of them."""
        self.s["planned"] = [p for p in self.s["planned"] if n is not None and p["n"] != n]
        self.save()

    def snapshot(self):
        s, a = self.s, self.s["active"]
        act = None
        if a:
            act = {k: a[k] for k in ("n", "cat", "kind", "from", "sev", "title", "text", "units", "time", "asked", "alternates", "talk", "off", "end", "note", "trend")}
            act["off"] = {**a["off"], "cuffs": self.cuffs(a)}
            act["spot"] = a.get("spot", "")
            ask, patient = self.answers(), not a["end"] and "patient" in self.node()["flags"]
            ask = [(i, t, self.opener(self.node()["ask"][i]) or "") for i, t in ask]
            act.update(answers=ask, waiting=bool(a["wait"]), checking=a["ping"] is not None, can_ask=self.can_ask(), reported=bool(a.get("reported")),
                       soon=round(a["left"] / 60 + 0.4) if ask and a["sev"] > 1 and not patient else 0,
                       advice="" if a["end"] else "Change the route there, generate the plan again, and load it in the aircraft. Online, file it again too. Nobody presses you." if patient and any(x[2] for x in ask) else ADVICE[self.last] if self.ac_ground() and self.last in ADVICE and a["cat"] != "fol" else CATS[a["cat"]][4])
        return {"quiet": self.quiet(), "max3": s["max3"], "grave": s["grave"]["n"], "off_phases": s["off_phases"], "off_cats": s["off_cats"], "off_sev": s["off_sev"], "possible": self.possible() if s["off_phases"] or s["off_cats"] or s["off_sev"] else None, "log": [{k: e[k] for k in ("title", "time")} for e in self.history[-4:]][::-1], "active": act, "unseen": self.unseen, "rate": s["rate"], "pct": s.get("pct", 12), "hours": round(s["hours"], 1), "count": s["count"], "total": len(self.all),
                "dest": (self.plan or {}).get("dest") or "", "later": len(s["later"]), "place": self.last, "flight": s.get("flight", "auto"), "cargo": self.cargo, "place_name": PHASES[self.last], "history": len(self.history),
                "planned": [{"n": p["n"], "what": p["what"], "label": p["label"] or f"in about {max(1, math.ceil(p['left'] / 60))} min"}
                            for p in sorted(s["planned"], key=lambda p: (p["when"] != "time", "gohcrdip".find(p["when"]), p.get("left", 0)))]}
