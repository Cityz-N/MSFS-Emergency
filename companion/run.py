"""MSFS Emergency companion. "MSFS Emergency.exe" is this program, built by build/build_exe.py.

    python companion/run.py            connect to Microsoft Flight Simulator (icon next to the clock, settings page in the browser)
    python companion/run.py --sim      no simulator: a pretend aircraft, for trying the panel in a browser
                                       (--airport LFPG --stand "Gate K 44" --type A320)
The panel talks to http://127.0.0.1:8802
"""
from __future__ import annotations

import argparse
import collections
import gc
import json
import logging
import logging.handlers
import math
import os
import re
import sqlite3
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import airport as airports  # noqa: E402
import edition  # noqa: E402
import geo  # noqa: E402
from aircraft import Aircraft  # noqa: E402
from engine import Engine  # noqa: E402
from audio import Player  # noqa: E402
from ears import Ears  # noqa: E402
from hangar import Hangar  # noqa: E402
import events  # noqa: E402
import groups  # noqa: E402
import keyhook  # noqa: E402
import gatefinder  # noqa: E402
import items  # noqa: E402
import notams  # noqa: E402
import others  # noqa: E402
import panelwatch  # noqa: E402
import resume  # noqa: E402
import simbrief  # noqa: E402
import tarmac  # noqa: E402
import simstart  # noqa: E402
import testfield  # noqa: E402
import updates  # noqa: E402
import vehicles  # noqa: E402
import retarget  # noqa: E402
import beached  # noqa: E402
import crossing  # noqa: E402
import fall  # noqa: E402
import darkness  # noqa: E402
import floating  # noqa: E402
import laser  # noqa: E402
import launch  # noqa: E402
import missiles  # noqa: E402
import regions  # noqa: E402
import placed  # noqa: E402
import roadworks  # noqa: E402
import strangers  # noqa: E402
import voices  # noqa: E402
import weather  # noqa: E402
from diversions import Book, suitable  # noqa: E402
from look import Look  # noqa: E402

PORT = 8802
VERSION = "4.5.0"
PANEL = (HERE if getattr(sys, "frozen", False) else HERE.parent) / "panel" / "html_ui" / "InGamePanels" / "MEPanel"      # the exe carries its own copy
WEB = HERE / "web"
PAGES = {"/settings": "settings.html", "/settings.js": "settings.js", "/settings.css": "settings.css", "/app.ico": "app.ico", "/app.png": "app.png"}
TYPES = {".ico": "image/x-icon", ".png": "image/png", ".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".ttf": "font/ttf", ".svg": "image/svg+xml"}
SITES = {"simbrief": "https://dispatch.simbrief.com/options/latest"}        # "Edit Flight" in SimBrief's own menu: the latest plan, ready to change
VIEWS = ("setup", "behaviours", "vehicles", "sound", "events", "simbrief", "history", "look", "browser", "positions", "trouble")         # parts of the settings page
NEEDS = ("dispatch", "more", "follow", "form", "unit", "resume", "hose", "salute", "works", "medical", "fire", "evacuate", "rescue", "tug", "escort")        # commands that move vehicles
log = logging.getLogger("app")


class FakeSim(threading.Thread):
    """A pretend aircraft at a real airport."""
    connected = True

    def __init__(self, engine, lock, commands, args):
        super().__init__(daemon=True)
        self.e, self.lock, self.commands = engine, lock, commands
        engine.craft.set_type(args.type)
        c = engine.craft
        c.holds = [(c.nose - c.length * k, c.width / 2, 2.0 - c.datum()) for k in (0.24, 0.72)] if c.length > 28 else []
        lnm = airports.lnm_path()
        engine.airport = airports.from_lnm(lnm, args.airport) if lnm and args.airport != "TEST" else testfield.field()
        self.book, self.year = None if lnm and args.airport != "TEST" else Book(known=testfield.NEAR), None
        engine.gsx = [{"title": "FSDT_Passenger_CASUAL_F_0027", "walk": (176, 274), "idle": (0, 100), "stoop": 526, "sits": ("FSDT_Passenger_CASUAL_F_0027_SEATED", None, -0.51, 0.38, 1.32)}]
        engine.cuffed = [{"title": "MX Cuffed CASUAL_M_0026", "walk": (155, 260), "idle": (0, 140), "stoop": None, "sits": ("FSDT_Passenger_CASUAL_M_0026_SEATED", None, -0.247, 0.38, 1.32)}]
        ap = engine.airport
        s = ap.stand(args.stand) or next((s for s in ap.stands if s.type in (8, 9, 10)), ap.stands[0])
        self.p, self.h, self.gs, self.path, self.s, self.target = s.pos, s.heading, 0.0, None, 0.0, 0.0
        self.engines, self.brake, self.door, self.hold, self.speed = True, True, False, False, 1.0
        self.diag = {"errors": [], "simulated": True}
        self.hook = lambda ac, dt: None
        self.weather = {"warm"}
        for x in ap.stands:
            x.jetway = x.type in (8, 9, 10)
        self.ground, self.agl, self.vs = True, 0.0, 0.0
        self.air = testfield.Traffic(engine, self.p)
        engine.others.driver = self
        self.jet, engine.jetway.toggle = [0, 0.0], self.move_jetway           # as the simulator counts: 0 at rest, 7 docked; seconds in that step
        self.sea = {}                           # on the water: {"water": True, "height": ...}

    def door_of(self, no, i, open_):
        """The pretend traffic has no doors that move."""

    def watch(self, no, on):
        if on:
            self.e.others.shape(no, [])

    def run(self):
        last = time.time()
        while True:
            time.sleep(1 / 30)
            now = time.time()
            dt, last = (now - last) * self.speed, now
            with self.lock:
                while self.commands:
                    self.commands.popleft()()
                while dt > 0:
                    d = min(dt, 0.05)
                    dt -= d
                    if self.path:
                        left = self.path.length - self.s
                        want = min(self.target, max(0.0, left * 0.15))
                        self.gs += max(-2 * d, min(1.0 * d, want - self.gs))
                        self.s += self.gs * d
                        self.p, self.h = self.path.pose(self.s, 14)
                        if left < 1.5:
                            self.path, self.gs = None, 0.0
                    lat, lon = self.e.airport.frame.ll(*self.p)
                    ac = {"lat": lat, "lon": lon, "hdg": self.h, "gs": self.gs / 0.514444, "ground": self.ground, "engines": self.engines,
                          "brake": self.brake and self.gs < 0.1, "door": self.door, "doors": [(*q, True) for q in self.e.craft.holds[:1] if self.hold], "agl": self.agl, "vs": self.vs, "cam": 2, "weather": self.weather, "nowhere": True, **self.sea}
                    self.e.tick(ac, d)
                    self.hook(ac, d)
                    self.air.tick(d)
                    self.e.others.tick(d)
                    self.towed(d)
                    self.dock(d)

    def move_jetway(self):
        self.jet = [4 if self.jet[0] == 7 else 1, 0.0]

    def dock(self, d):
        """The jetway of the pretend stand: about as slow as a real one."""
        st, self.jet[1] = self.e.jetway.here(), self.jet[1] + d
        if self.jet[0] not in (0, 7) and self.jet[1] > 5:
            self.jet = [(self.jet[0] + 1) % 8 if self.jet[0] not in (3, 6) else 7 if self.jet[0] == 3 else 0, 0.0]
        if st:
            self.e.jetway.told([(st.id, self.jet[0])])
        elif self.gs > 1:
            self.jet = [0, 0.0]

    def towed(self, d):
        """The tug moves the pretend aircraft."""
        t = self.e.tug.push() if not self.brake else None
        if t:
            self.path, self.gs = None, abs(t[0])
            self.p = geo.step(geo.step(self.p, self.h, t[0] * d), self.h + 90, t[1] * d)
            self.h = (self.h + t[2] * d) % 360
        elif not self.path and self.ground:
            self.gs = 0.0

    def control(self, q):
        """Test page only: move the pretend aircraft."""
        do = q.get("do")
        if do == "taxi":
            ap = self.e.airport
            s = ap.stand(q.get("stand"))
            if s:
                r = ap.route([(d, i) for d, i in ap.access(self.p)], ap.access(s.pos))
                pts = [ap.nodes[i] for i in r][: -3 if q.get("short") else None]
            else:
                pts = self.e.taxi_ahead(900)[1:]
            back = geo.step(self.p, self.h, 20)
            self.path, self.s, self.target, self.brake = geo.Path(geo.fillet([self.p, back] + pts, 25)), 0.0, float(q.get("speed", 8)), False
        elif do == "stop":
            self.path, self.gs, self.brake = None, 0.0, True
        elif do == "place":
            r = self.e.airport.runway(q.get("runway"))
            self.p, self.h, self.path, self.gs = geo.step(r.threshold, r.heading, float(q.get("along", 1500))), r.heading, None, 0.0
        elif do == "fly":                       # hang in the air on the approach
            r = self.e.airport.runway(q.get("runway"))
            self.p, self.h, self.path = geo.step(r.threshold, r.heading, -1000 * float(q.get("km", 30))), r.heading, None
            self.ground, self.agl, self.vs, self.gs, self.brake = False, float(q.get("agl", 9000)), float(q.get("vs", 0)), 120.0, False
        elif do == "land":
            self.ground, self.agl, self.vs, self.gs, self.brake = True, 0.0, 0.0, 0.0, False
            self.p = geo.step(self.e.airport.runway(q.get("runway")).threshold, self.h, 1800)
        elif do == "speed":
            self.speed = float(q.get("x", 1))
        elif do == "weather":
            self.weather, self.air_ = set(q.get("words") or []), q.get("numbers") or {}
            if q.get("there") is not None:
                self.there = q["there"]
        elif do == "water":                     # the doors that many metres above it
            c = self.e.craft
            self.sea, self.path, self.gs = {"water": True}, None, 0.0
            c.line = (float(q.get("h", 1.0)), 0.0)
        elif do == "wild":                      # in a field, kilometres away from the airport
            self.p, self.path, self.gs, self.sea = geo.step(self.p, 40, 1000 * float(q.get("km", 7))), None, 0.0, {}
        elif do == "crowd":
            self.air.crowd(int(q.get("n", 75)))
        elif do == "engines":
            self.engines = bool(q.get("on"))
        elif do == "brake":
            self.brake = bool(q.get("on"))

    def open_door(self, cargo=False):
        if cargo:
            self.hold = True
            return bool(self.e.craft.holds)
        self.door = True
        return True


def ac_down(e):
    return bool(e.ac and e.ac["ground"])


class App:
    def __init__(self, args):
        self.lock = threading.RLock()
        self.keys = keyhook.KeyCapture(lambda: not args.sim and self.engine.config.get("hold_keys", True))               # for the search field of the panel
        self.commands = collections.deque()
        folder = HERE if args.sim else Path.home() / "AppData" / "Roaming" / "MSFSEmergency"
        folder.mkdir(exist_ok=True)
        self.engine = Engine(Aircraft(), None if args.sim else folder / "config.json")
        self.others = others.Others(self.engine)
        if args.sim:
            self.sim = FakeSim(self.engine, self.lock, self.commands, args)
        else:
            from simlink import SimLink
            self.sim = SimLink(self.engine, self.lock, self.commands, folder / "airports.json")
            self.sim.found_sim = self.found_sim
        self.garage = vehicles.Garage(VERSION) if edition.SHARED else None
        self.updates = updates.Updates(VERSION)
        if not args.sim:
            self.found_sim()
        self.look = Look(self.engine.config)
        self.director = events.Director(None if args.sim else folder / "events.json", db=airports.lnm_path())
        self.director.finder = self.sim.book.alternates if self.sim.book else None
        self.director.fixes = self.sim.airways.rows if getattr(self.sim, "airways", None) else (lambda: ())
        self.held = (None, False)
        self.reports, self.told, self.near_gates = weather.Reports(), (None, False), {}
        self.reports.on = bool(self.engine.config.get("metar", True)) and not args.sim
        self.simbrief = simbrief.SimBrief(str(self.engine.config.get("simbrief") or ""))
        self.halted = None                      # the event because of which GSX has been told to pause
        self.last_sim, self.crews, self.crews_at = 0.0, {}, 0.0
        self.args, self.with_sim = args, {"available": False, "on": False} if args.sim else simstart.status()
        if self.with_sim.get("on"):
            try:
                simstart.update()
            except Exception:                   # never a reason not to start
                log.exception("exe.xml update")
        self.link, self.linked, self.map_version = gatefinder.Link(), None, 0
        if not args.sim or args.gatefinder:
            self.link.start()
        self.resume = resume.Resume(self, None if args.sim else folder / "resume.json")
        self.sim.hook = self.hook
        self.player = Player(self.engine, self.director, self.lock)
        self.engine.ears = Ears(self.sim)
        if not args.mute:
            self.engine.ears.start()
            self.sim.hangar = Hangar(self.sim)
            self.sim.hangar.start()
            self.player.start()
        vp = getattr(args, "voice_program", "")
        program = [sys.executable, "-X", "utf8", vp] if vp.endswith(".py") else [vp] if vp else None
        self.voices = voices.Voices(self, getattr(args, "voice_folder", "") or folder, program)
        self.watch, self.run_id = panelwatch.PanelWatch(), int(time.time())
        self.seen_by = {"sim": 0.0, "web": 0.0}         # when the panel was last open in the simulator, and in a browser
        self.voices.start()
        self.sim.start()

    @property
    def full(self):
        """With vehicles and people, or only the events."""
        return not self.garage or bool(self.engine.config.get("cars", True))

    def found_sim(self):
        """What there is for the simulator that is running (or for the first one installed, until one is)."""
        e = self.engine
        e.gsx = vehicles.passengers(self.sim.root)
        extra = self.garage.dressed(self.sim.year) if self.garage and e.gsx else {}
        e.cuffed = extra.get("cuffed", [])
        sits = vehicles.seated(self.sim.root) if e.gsx else {}
        native = {g["title"].split("_Passenger_")[-1]: g for g in e.gsx}
        for g in e.cuffed:
            source = native.get(g["title"].split()[-1])
            if source and tuple(g["walk"]) == source["walk"]:
                g.update(source, title=g["title"])
        for g in [*e.gsx, *e.cuffed]:
            g["sits"] = sits.get("FSDT_Passenger_" + g["title"].split()[-1].replace("FSDT_Passenger_", ""))
        retarget.attach(e.gsx, extra.get("motion"))
        log.info("GSX emergency rigs active: %d", sum("motion" in g for g in e.gsx))
        made = self.garage and self.garage.made(self.sim.year)
        lack = {"crash", "stairs", "ops"} - set(made["made"] if made else ()) if self.garage else set()
        files = bool(self.garage and any(s["base"] for s in self.garage.sims))
        e.native = lack - ({"stairs"} if files or self.sim.year != 2024 else set())      # the simulator's own ones, as they are; its stairs do not reach a door by themselves
        e.missing = lack - e.native
        e.lacking = "Press Make the extras in the settings, with the simulator closed" if files else "The ones of MSFS were not found on this PC"
        log.info("%d GSX passengers found, %d of them can sit in a vehicle, %d in handcuffs%s", len(e.gsx), len(sits), len(e.cuffed), ", no " + " ".join(sorted(e.missing)) if e.missing else "")

    def hook(self, ac, dt):
        """After every engine tick, on the simulator thread with the lock held."""
        d, ap = self.link.data, self.engine.airport
        flown = self.director.phase.flown
        key = (id(d), ap and ap.icao, flown, ac["ground"])
        if key != self.linked:
            self.linked, self.link.flying, hint = key, not ac["ground"], {}
            if d and ap:
                sides = ("arrival", "departure") if flown or not ac["ground"] else ("departure", "arrival")
                a = next((d["airports"][(ap.icao, s)] for s in sides if (ap.icao, s) in d["airports"]), None)
                if a:
                    rw = ap.runway(a["runway"])
                    hint = {"stand": gatefinder.match_stand(ap, a["gate"]), "runway": rw.name if rw else None, "route": [ap.frame.xy(*p) for p in a["route"]]}
            if hint.get("route") != self.engine.hint.get("route"):
                self.map_version += 1
            self.engine.hint = hint
            if d and d["dest"] and d["dest_pos"]:
                self.sim.dest = (d["dest"], *d["dest_pos"])
        sb = self.flight_plan(ac)
        plan = {**sb, **{k: d[k] for k in ("dest", "origin", "dest_pos") if d and d.get(k)}}
        plan["freighter"] = sb["freighter"] if sb else bool(simbrief.FREIGHTER.search(self.engine.craft.title or ""))
        if ac["ground"]:
            self.sb_air = None                              # one more look once airborne, on every flight
            if self.simbrief.due():
                self.simbrief.fetch()
        elif self.simbrief.user and getattr(self, "sb_air", None) is not True:
            self.sb_air = self.sb_air or time.time()
            if time.time() - self.sb_air > 120 and not self.simbrief.busy:       # 2 minutes after take-off: a plan changed at the last minute
                self.simbrief.fetch()
                self.sb_air = True
        e, pos, place = self.engine, self.engine.pos, ""
        if ap and ac["ground"] and ac["gs"] < 45:
            place = "stand" if e.at_stand() else "runway" if ap.on_runway(pos) or self.holding(ap, pos) else ""
        w, here = self.director.weather, set(ac.get("weather") or ())
        if sb.get("dest_metar"):
            self.reports.give(sb["dest"], sb["dest_metar"])
        w["there"] = self.reports.ask(plan.get("dest")) if not ac["ground"] or not flown else None
        if ap and ac["ground"] and ac.get("agl", 0) < 100:          # thunder is not among the simulator's readings
            here |= (self.reports.ask(ap.icao) or set()) & {"storm"}
        if ac.get("night"):
            here |= {"dark"}
        w["here"] = here if "weather" in ac else None
        air = ac.get("air") or {}
        here_ = {**(self.reports.numbers.get(ap.icao, {}) if ap and ac["ground"] else {}), **{k: v for k, v in air.items() if k in ("temp", "wind") or k == "vis" and v and v < 9000}}
        self.director.real = {"there": self.reports.numbers.get(plan.get("dest")) or {}, "here": here_}
        if time.time() - self.crews_at > 1.0:                       # who is behind us, beside us, ahead of us?
            self.crews_at, self.crews = time.time(), others.crews(ac, self.others.rows, e.craft.length)
        self.notams(ac, sb, ap, flown)
        self.director.acting = self.acting()
        if hasattr(e.craft, "every_door"):
            plan["doors"] = [f"{i+1}L" for i, _ in enumerate(e.craft.every_door())]
        if ap and e.final() is not None:
            assigned = ap.landing_runway(e.pos, e.hdg)
            if assigned:
                plan["landing_runway"] = str(assigned.name)
        self.director.tick(ac, dt, {**plan, "crews": self.crews, "span": e.craft.span, "engines": len(e.craft.engines), "apu": e.craft.has_apu(), "final": e.final(), "off": e.stray if e.gs < 1.5 else None, "push": e.pushing and (not e.berth or geo.dist(e.berth["pos"], e.pos) > 6.0), "touch": e.touched, "launch": launch.words(ac) if launch.site_near(ac) else None, "danger": self.danger(ac, plan), "coast": bool(ap and not ap.wild and ap.alt_ft < beached.LOW), "crossing": bool(ap and not ap.wild and crossing.any_crossing(ap))}, place)
        self.grant()
        self.resume.tick()

    def notams(self, ac, sb, ap, flown):
        """The real NOTAMs of the plan: what dispatch reads out about the departure airport and the destination, and what is shown at the airport where the aircraft is."""
        rows = sb.get("notams") or {} if self.engine.config.get("notams", True) else {}
        if self.full and ap and not ap.wild:
            self.engine.closed.give(ap.icao, rows.get(ap.icao, []))
        elif not rows or not ap:
            self.engine.closed.give("", [])
        d, now, clock = self.director, time.time(), ac.get("zulu")
        key = (sb.get("made"), bool(rows), flown, ac["ground"], round(self.engine.craft.span), int(now // 60))
        if key == getattr(self, "notams_at", None):
            return
        self.notams_at, left = key, (d.eta() or 0.0) * 60.0
        say = lambda k, more=0.0: notams.notes(rows.get(sb.get(k)), self.engine.craft.span, now + more, None if clock is None else clock + more)
        d.notams = {"out": (sb.get("origin"), sb.get("made"), say("origin")), "in": (sb.get("dest"), sb.get("made"), say("dest", left))} if rows else {}

    def flight_plan(self, ac):
        """The SimBrief plan, if it is for this flight: not days old, and the aircraft near its departure or destination, or flying."""
        p = self.simbrief.plan
        if not p or p["made"] and time.time() - p["made"] > 2 * 86400:
            return {}
        if ac["ground"]:
            ends = [x for x in (p["origin_pos"], p["dest_pos"]) if x]
            if ends and min(math.hypot(*geo.Frame(*x).xy(ac["lat"], ac["lon"])) for x in ends) > 150000:
                return {}
        return p

    def holding(self, ap, pos):
        """Stopped at a holding point counts as "ready for departure"."""
        if self.engine.gs > 1:
            return False
        key = (id(ap), round(pos[0]), round(pos[1]))
        if key != self.held[0]:
            near = min((geo.dist(pos, ap.nodes[h[2]]) for r in ap.runways for h in ap.runway_holds(r)), default=1e9)
            self.held = (key, near < self.engine.craft.nose + 15)
        return self.held[1]

    def grant(self):
        """Vehicles asked for in an answer, and the end of an escort."""
        d, e = self.director, self.engine
        while d.opens:
            url = SITES.get(d.opens.pop(0))
            if url:
                threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
                e.note("Opened in your browser. Come back here when the route is changed")
        self.pushback()
        while d.wish and not e.tugfire.rolling:
            want, a = e.real(d.wish.pop(0)), d.s["active"]
            if not self.full:                   # only told, never shown
                if a:
                    a["asked"] = True
                continue
            here = [u.kind for u in e.fleet]
            if e.standby == want or ac_down(e) and all(here.count(k) >= n for k, n in want.items()) or self.call(a, want):
                if a:
                    a["asked"] = True
        if e.handed:
            e.handed = False
            d.handed_over(*getattr(e, "handover_details", ()))
        self.board()
        self.look_round()
        self.look_for_bag()
        self.sweep()
        self.follow_event()
        self.escort()
        self.strangers()
        d.scene(self.around() if self.full else set())

    def around(self):
        """Who is there during an evacuation and may want a word with the captain."""
        e, ev = self.engine, self.engine.evac
        if not ev.on or ev.packing:
            return set()
        wet = bool(ev.sea.on)
        there = {"tv": bool(e.news.teams), "boats": wet and e.rescue.saved > 0, "heli": not wet and any(x.obj and x.phase != "leaving" for x in e.rescue.medical), "out": not wet and ev.done and ev.count > 0}
        return {"evac", *(k for k, v in there.items() if v)}

    def board(self):
        """An answer sends firefighters on board: they go as soon as the aircraft stands. Where that cannot be seen, the story goes on by its own clock."""
        d, e = self.director, self.engine
        a = d.s["active"]
        now = (a or {}).get("board")
        if not now or a["end"]:
            d.aboard = None
        elif now == "asked":
            if a.get("carried"):                    # they have been in there before: that one is outside already
                a["thing"], a["carried"] = None, False
                a["words"].pop("thing", None)
            go = e.board_start(a.get("thing")) if self.full else False
            d.aboard = None if go is False else "busy"
            a["board"] = "in" if go else "" if go is False else now
        elif not any(m["who"] == "board" for m in e.jobs):
            a["board"], d.aboard, a["carried"] = "", "done", bool(a.get("thing"))

    def thing(self):
        """What firefighters bring out when the pilot sends them in: what the story is about, or anything. None: nothing they could carry."""
        a = self.director.s["active"] if not self.others.at else None
        if a and not a["end"] and (a["cat"] == "fir" or a["tree"] == "fire"):
            return a.get("thing")
        return items.some(self.engine.rng)

    def look_round(self):
        """An answer sends engineers and airport ops to look at the aircraft: they start as soon as it stands."""
        d, e = self.director, self.engine
        a = d.s["active"]
        now = (a or {}).get("inspect")
        if not now or a["end"]:
            d.looked = None
        elif now == "was":                          # they have looked at it before the pilot asked
            a["inspect"], d.looked = "", "done"
        elif now != "busy":
            go = e.survey.start(now, a["n"]) if self.full else False
            d.looked = None if go is False else "busy"
            a["inspect"] = "busy" if go else "" if go is False else now
        elif not e.survey.on:
            a["inspect"], d.looked = "", "done"

    def look_for_bag(self):
        """An answer has a bag taken out of the hold: a loader and its carts come, if there is room."""
        d, b = self.director, self.engine.bags
        a = d.s["active"]
        now = (a or {}).get("bag")
        if not now or a["end"]:
            d.bagged = None
        elif now == "was":
            a["bag"], d.bagged = "", "done"
        elif now == "asked":
            n = b.call() if self.full else None
            a["bag"], d.bagged = ("", None) if n is None else ("busy", "busy")
            if n is not None:
                a["words"]["bags"] = n - 1          # besides the one that is looked for
        elif b.state in ("done", "no"):
            a["bag"], d.bagged = "", "done"

    def sweep(self):
        """A story about something on the runway: airport ops drive along it at once, and get out of the way when the pilot lines up there."""
        d, e = self.director, self.engine
        a = d.s["active"]
        now = (a or {}).get("sweep")
        if not now or a["end"]:
            d.swept = None
            return
        if now == "asked":
            now = "busy" if self.full and e.sweep_rwy.start(a["finds"], a["n"]) else "told"
        elif now == "busy" and not e.sweep_rwy.on:
            now = "broken" if e.sweep_rwy.broken else "done"
        elif now == "told" and self.lined_up():
            now = "broken"
        a["sweep"], d.swept = now, now

    def escort(self):
        """Fighter jets that a story asks for, and what the story hears of them."""
        d, q = self.director, self.engine.escort
        d.fly = self.full and not self.engine.jetless and (q.on or bool(self.engine.ac) and not q.why_not())
        w, d.scramble = d.scramble, None
        a = d.s["active"]
        if w and a:
            if not d.fly or not q.call(w["many"], a["n"], w["seconds"], w["beside"]):
                a["jets"] = False
            elif w["look"]:
                q.look(75.0)
        d.company = any(j.phase != "coming" for j in q.there)
        for x in q.news:
            if a and a.get("jets") and q.event == a["n"]:
                d.tell.append(x)
            elif x == "left":
                self.engine.note("The jets leave you here. Have a good landing")
        q.news = []
        if not q.on:
            d.tell = [x for x in d.tell if x in ("left", "clear")]

    def danger(self, ac, plan):
        """The area of conflict that the pilot is in, and whether its stories may come by chance."""
        z = missiles.words(ac, plan)
        return {**z, "chance": bool(self.engine.config.get("conflicts"))} if z else None

    def acting(self):
        """What can really be shown now of what a story is about."""
        e = self.engine
        return e.strangers.may() | e.tarmac.may() | e.works.may() | e.laser.may() | e.launch.may() | e.falling.may() | e.missiles.may() | e.crossing.may() | e.floating.may() | e.darkness.may() | e.beached.may() if self.full else set()

    def sight(self):
        """Where the thing is that the story is about: "about 10 miles to the north-west of us"."""
        e = self.engine
        q = next((x for x in (e.falling, e.missiles, e.launch, e.floating, e.laser) if x.phase and x.at), None)
        if not q or e.frame is None or not e.ac:
            return self.director.sight if self.director.s["active"] else ""          # it is gone, and the story still talks about it
        nm, h = geo.dist(q.at, e.pos) / 1852.0, geo.heading(e.pos, q.at)
        side = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")[int((h + 22.5) % 360 // 45)]
        return f"just to the {side} of us" if nm < 1.5 else f"about {round(nm) if nm < 10 else 5 * round(nm / 5)} miles to the {side} of us"

    def strangers(self):
        """Another aircraft that a story is about: put in its place, and what the story hears of it."""
        d, e, a = self.director, self.engine, self.director.s["active"]
        d.acting = self.acting()
        d.steps += e.tarmac.take()
        for x in e.launch.take():
            if a and a["tree"] == "launch" and not a["end"]:
                d.steps.append(x)
            else:                                   # that conversation is over already
                e.note("Lift-off! Look outside")
        for x in e.missiles.take():
            if a and a["tree"] in ("missiles", "missiletest") and not a["end"]:
                d.steps.append(x)
            else:
                e.note("All missiles were intercepted. The sky is clear again" if x == "allclear" else "The missile has come down in the open sea")
        d.sight = self.sight()
        d.db = getattr(self.sim, "lnm", None) or d.db           # the library for the simulator that is running
        d.surprise, d.selfstart = bool(e.config.get("surprise")), bool(e.config.get("selfstart", True))
        kind = d.stage or d.casting and d.casting[0]["show"] or next((x["cast"] for x in (a, d.s["held"]) if x and x.get("show") and not x["end"]), "")
        q = e.tarmac if kind in tarmac.KINDS else e.works if kind in roadworks.KINDS else e.laser if kind in laser.KINDS else e.launch if kind in launch.KINDS else e.falling if kind in fall.KINDS else e.missiles if kind in missiles.KINDS else e.crossing if kind in crossing.KINDS else e.floating if kind in floating.KINDS else e.darkness if kind in darkness.KINDS else e.beached if kind in beached.KINDS else e.strangers
        for other_ in (e.tarmac, e.works, e.strangers, e.laser, e.launch, e.falling, e.missiles, e.crossing, e.floating, e.darkness, e.beached):
            if other_ is not q:
                other_.forget()
        w, d.stage = d.stage, None
        if w and d.casting:
            q.forget()
            if not (q.call(w, d.casting[0]["text"]) if q is e.tarmac else q.call(w)):
                d.actor, d.actor_why = "no", "room"
                return
        mine = next((x for x in (a, d.s["held"]) if x and x.get("show") and not x["end"]), None)
        if not d.casting and not mine:
            q.forget()
            d.actor = None
        elif q.now or q.state == "coming":          # the passenger on the apron is only somebody once it is known who else is parked here
            d.actor, d.actor_why = q.state, q.why
            if q is e.floating:
                d.balloon_watch = q.runway_watch()
            if d.casting and q is e.darkness and q.state == "there":
                d.casting[1] = {**(d.casting[1] or {}), "light_extent": q.extent()}
            if d.casting and q is e.floating:           # on which side the pilot sees it
                d.casting[1] = {**(d.casting[1] or {}), "side": "right" if q.side > 0 else "left"}
            if d.casting:                               # close enough to see it? Somebody on foot is smaller
                far = geo.dist(q.at, e.pos) - e.craft.nose if q.at else 1e9
                d.close_by = far < (90.0 if q is e.tarmac else 175.0) or q is not e.tarmac and e.gs < 0.5 and far < 260.0 and d.casting[2] > 60.0
                if q is e.strangers and d.casting[0]["show"] in strangers.RUNWAY and e.ac["ground"]:         # from the holding point, and before anybody takes off towards it
                    r = q.now and q.now.strip
                    a_, side = r.local(e.pos) if r else (0.0, 9e9)
                    out = abs(side) - r.width / 2 if r and -150.0 < a_ < r.length + 150.0 else 9e9
                    d.close_by = d.close_by or out < 5.0 or out < 130.0 and e.gs < 1.5
            if d.free and not d.casting:
                q.release()
        elif not w and d.casting:                       # "Despawn everything" while it was on its way: its story is not wanted either
            d.casting = None
        elif not w:
            d.actor = "gone"
            if q is e.floating:
                d.balloon_watch = None
            if q is e.darkness and mine:
                mine["lights_restored"] = getattr(q, "restored", False)
        while d.refused:
            self.engine.note("{}: left out, because {}".format(*d.refused.pop(0)))
        if d.pull:
            d.pull = False
            self.engine.tug.order("call")

    def pushback(self):
        """What the answers say about the tug: it fails, another one comes, it brings the aircraft back."""
        d, e, a = self.director, self.engine, self.director.s["active"]
        n = a["n"] if a and a["tree"] in ("stoppush", "contact") and len(a["path"]) > 1 and self.full else None         # answered: GSX stops as well, and goes on when the way is free
        if n and n != self.halted and not e.tug.u and not a["end"]:
            self.halted = n
            if e.pushing:
                e.gsx_wish = "pause"
        if n and n == self.halted and a["end"] and a["tree"] == "stoppush" and e.gsx_paused:
            e.gsx_wish, e.gsx_paused = "go", False
        if d.blaze:
            burns, d.blaze = d.blaze == "fire", None
            if self.full and a:
                e.tugfire.call(burns, a["n"])
        if d.newtug or d.back:
            do, d.newtug, d.back = "home" if d.back else "call", False, False
            if self.full:
                e.tug.back_home = False
                if e.tug.order(do) and do == "home":
                    d.towed = "busy"
        if d.towed == "busy" and (e.tug.back_home or not e.tug.u and not e.tug.homing):
            d.towed = "done"
        f = e.fires.all.get("spot") if e.tugfire.phase and e.tugfire.burns else None
        d.burning = "busy" if e.tugfire.sought and e.tugfire.burns or f and f.out is None else "done" if e.tugfire.phase else None
        if e.tugfire.phase and not any(x and x["tree"] in ("tugfire", "tugfail") and not x["end"] for x in (a, d.s["held"])):
            e.tugfire.release()

    def fighters(self, do, q):
        """The pilot's own order."""
        e = self.engine
        if do == "home":
            e.escort.home()
        elif do == "look":
            e.escort.look()
        elif do == "own":
            e.escort.paint(q.get("colour"))
        elif do == "fly":
            e.escort.fly(**{k: q[k] for k in ("form", "colour") if k in q})
        elif do == "tint":
            e.escort.tint(q.get("jet"), q.get("colour"))
        elif e.jetless:
            e.note("This simulator has no fighter jets", "warn")
        elif not e.escort.call(q["many"] if type(q.get("many")) is int else 2, form=q.get("form")):
            e.note(e.escort.why_not() or "Not now", "warn")
        else:
            e.escort.fly(**{k: q[k] for k in ("colour",) if k in q})

    def lined_up(self):
        e = self.engine
        return bool(e.airport and e.ac and e.ac["ground"] and e.airport.on_runway(e.pos, 3))

    def fetch(self, q):
        """Passengers off the aircraft. Who fainted, or worse, is always carried."""
        e = self.others.who()
        who, how, a = q.get("who", "medic"), q.get("how", "walk"), self.director.s["active"] if e is self.engine else None
        if a and a["off"]["who"] == "medic" and a["off"].get("carry") and who in ("medic", "fire") and how != "ground":
            who, how = "medic", "stretcher"
        serious = None if not a or a["off"]["who"] != "medic" or a["sev"] == 2 else a["sev"] == 3
        n, things = int(q.get("count", 1)), max(0, min(3, int(q.get("items") or 0)))
        if n > 0 or not things:
            e.medical_start(n, how, who if who != "board" else "medic", q.get("exit"), bool(q.get("cuffs")), serious)
        for k in range(things):                 # one after the other; the first one is what the story is about, if it is about one
            own = a.get("thing") if a and not a["end"] and not k and not a.get("carried") else None
            e.medical_start(0, "walk", "board", q.get("exit") if n <= 0 else None, item=own or items.some(e.rng, True))

    def call(self, a, want):
        """The services for an event: to the aircraft, or to the place where it happens."""
        e = self.engine
        if not a:
            return e.ask_on_arrival(want)
        if a.get("cast") in tarmac.KINDS and e.tarmac.now:
            return e.tarmac.hunt(want, a["n"])
        if a["tree"] == "tugfire" and e.tugfire.at and ac_down(e):
            a["at"] = list(e.tugfire.at)
            return e.attend(a["at"], "Fire at the pushback tug", want, a["n"], True)
        if a.get("spot") and ac_down(e) and not (a["spot"] == "runway" and self.lined_up()):         # nobody drives onto the runway in front of a pilot who is ready to go
            a["at"] = a.get("at") or a.get("show") and e.strangers.at or e.pick_spot(a["spot"])
            if a["at"]:
                return e.attend(a["at"], a["title"], want, a["n"], a.get("burns", False))
        return e.ask_on_arrival(want, a["n"], a["sev"] == 3)

    def follow_event(self):
        """Tell the engine which event is going on, and when it is over: its vehicles then leave by themselves."""
        a, e = self.director.s["active"], self.engine
        n, over = (a["n"], bool(a["end"]) and not a["off"]["who"]) if a and a["cat"] != "fol" else (None, False)
        was, done = self.told
        while self.director.dropped:
            e.event_over(self.director.dropped.pop())
        if self.director.passes:                                    # whoever is there stays for the one that goes on
            (old, new), self.director.passes = self.director.passes, None
            for u in e.units:
                u.event = new if u.event == old else u.event
            if e.mission and e.mission.get("event") == old:
                e.mission["event"] = new
            e.event_over(old)
        waits = (self.director.s["held"] or {}).get("n")            # its vehicles stay
        if was is not None and was != n and not done and was != waits:
            last = self.director.past(was)
            e.event_over(was, bool(last and last["end"] == "Cancelled by you"))
        if n is not None and over and (was != n or not done) and waits is None:
            e.event_over(n)
        self.told = (n, over)
        e.event = n if n is not None and not over else None
        if self.full:
            e.fires.follow(a if n is not None and not over else None)
            if n is not None and not over and a.get("evac"):
                self.evacuate(a.pop("evac"), None, n)

    def state(self):
        with self.lock:
            who = self.others.who()
            s = who.snapshot()
            s["others"] = self.others.snapshot()
            if who is not self.engine:          # the messages, and what the pilot's own flight is doing, stay the same
                s.update(tug=self.engine.tug.snapshot(), notices=self.engine.notices[-4:], standby=self.engine.standby, wait_at=self.engine.wait_at if self.engine.standby else None, wild=self.engine.wild, escort=self.engine.escort.snapshot() if self.engine.ac else None)
                s["who"] = {"id": self.others.at, "name": who.name, "how": who.how()}
            s["asks"] = [{"id": u.obj.id, "name": u.name, "runway": u.asks["runway"], "who": getattr(x, "name", None) if x is not self.engine else None} for x in self.others.engines() for u in x.units if u.asks]        # vehicles that wait before a runway, whichever aircraft they are for
            s["out"] = sum(len(e.units) for e in self.others.engines())
            s["events"] = self.director.snapshot()
            if self.director.hushed:            # not on the map either
                s.update(strangers=[], walker=None, works=None, placed=self.engine.placed.snapshot())
            if self.director.surprise and (self.director.s["active"] or {}).get("jets") and not self.director.company:
                s["escort"] = None              # nor the jets, before they are there
            s["look"] = self.look.snapshot()
            s["resume"] = self.resume.snapshot()
            s["loose"] = any(x.units or x.fires.all or x.evac.on or x.jobs or x.rescue.on or x.escort.flying for x in self.others.engines())       # something that "Despawn everything" removes
            s["map"] = self.map_version
            s["seats"] = int((self.director.plan or {}).get("pax") or 0) * (who is self.engine) or s["seats"]
            s["cargo"] = self.director.cargo if who is self.engine else who.craft.freighter
        c = self.engine.config
        s["program"] = {"open_page": bool(c.get("open_page")), "metar": bool(c.get("metar", True)), "hold_keys": bool(c.get("hold_keys", True)), "quit_with_sim": bool(c.get("quit_with_sim")), "updates": bool(c.get("updates", True)), "new": self.updates.new, "with_sim": self.with_sim, "panel_reset": c.get("panel_reset", 0),
                        "gatefinder": bool(self.link.data), "sound": self.player.error or "", "known": len(self.sim.book.known) if self.sim.book else None}
        s["simbrief"] = {**self.simbrief.snapshot(), "used": "made" in self.director.plan}
        s["voice"] = self.voices.snapshot()
        s["full"], s["vehicles"] = self.full, {**self.garage.snapshot(), "on": self.full} if self.garage else None
        s.update(version=VERSION, run=self.run_id, connected=bool(self.sim.connected), icao=getattr(self.sim, "want_icao", None))
        return s

    def inspect(self, what, who="both", men=None, ops=None, send=False):
        """The pilot's own order: engineers, airport ops or both look at the aircraft. men, ops: so many of each, from now on."""
        e = self.others.who()
        if what == "stop":
            return e.survey.stop("Stopped")
        if isinstance(men, int) and isinstance(ops, int):
            who = "both" if men and ops else "ops" if ops else "engineer"
            if e.survey.order(what[:80], men, ops, send) is True:
                return
        elif e.survey.start(what[:80], who=who if who in ("engineer", "ops") else "both") is True:
            return
        e.note(("Airport ops" if who == "ops" else "Engineers") + " only come to an aircraft that stands at an airport, with nobody on the slides", "warn")

    def arrival(self, icao=""):
        """Runways and stands of the airport where the services have to wait: the destination, or another one."""
        with self.lock:
            ap, dest = self.engine.airport, str((self.director.plan or {}).get("dest") or "")
            icao = "".join(c for c in str(icao).upper() if c.isalnum())[:5] or dest or (ap.icao if ap else "")
            if not (ap and ap.icao == icao):
                ap = self.near_gates.get(icao)
        if icao and not (ap and ap.source == "simulator"):              # first as it is in this simulator, wherever it is; then as Little Navmap knows it
            ap = (self.sim.layout(icao) if self.sim.connected and hasattr(self.sim, "layout") else None) or ap
            lnm = getattr(self.sim, "lnm", None) or airports.lnm_path()
            if not ap and lnm:
                try:
                    ap = airports.from_lnm(lnm, icao)
                except Exception:
                    log.exception("arrival airport")
            self.near_gates = {icao: ap}
        out = {"icao": icao, "dest": dest, "runways": [], "stands": [], "chosen": self.engine.wait_at if self.engine.wait_at.get("icao") == icao else {}}
        if ap:
            gates = sorted((s for s in ap.stands if s.type not in (12, 13)), key=lambda s: (s.name.split()[:-1], len(s.name), s.name))
            out.update(name=ap.name, runways=[r.name for r in ap.runways], stands=[s.name for s in gates])
        return out

    def wait(self, q):
        """Where the services will wait for the landing. Without a runway or a gate: found out on the approach."""
        e = self.engine
        e.wait_at = {k: str(q[k])[:40] for k in ("icao", "runway", "stand") if q.get(k)}
        if isinstance(q.get("stop"), bool):
            e.wait_at["stop"] = q["stop"]
        if e.standby:
            e.note("The services will wait at " + " and ".join(x for x in ("runway " + e.wait_at["runway"] if e.wait_at.get("runway") else "", e.wait_at.get("stand", "")) if x)
                   if e.wait_at.get("runway") or e.wait_at.get("stand") else "The services will wait where you land")

    def nearby(self):
        """The three nearest airports around an aircraft that came down somewhere else."""
        ac = self.engine.ac
        if not ac:
            return []
        try:
            return suitable(self.sim.book.known, (ac["lat"], ac["lon"]), 10, least=1, near=True) if self.sim.book else events.alternates(self.director.db, ac["lat"], ac["lon"], 10, least=1, near=True)
        except sqlite3.Error:
            return []

    def map(self):
        """The airport and aircraft drawing for the panel; fetched when one of them changes."""
        with self.lock:
            ap, craft = self.engine.airport, self.others.who().craft.summary()
            if not ap or ap.wild:                           # on the water or in open country: what is around it
                return {"icao": None, "craft": craft, "route": [], "lines": [], "runways": [], "stands": [], "bare": True, "near": self.nearby()}
            gates = sorted((s for s in ap.stands if s.type not in (12, 13)), key=lambda s: ([c for c in s.name.split()[:-1]], len(s.name), s.name))
            return {"icao": ap.icao, "name": ap.name, "craft": craft, "route": [[round(x), round(y)] for x, y in self.engine.hint.get("route") or []],
                    "lines": [[round(a[0]), round(a[1]), round(b[0]), round(b[1]), k, round(w)] for a, b, k, w, _ in ap.lines],
                    "runways": [{"name": r.name, "x": round(r.threshold[0]), "y": round(r.threshold[1]), "hdg": round(r.heading, 2),
                                 "len": round(r.length), "w": round(r.width), "holds": len(ap.runway_holds(r))} for r in ap.runways],
                    "stands": [{"name": s.name, "x": round(s.pos[0]), "y": round(s.pos[1])} for s in gates]}

    def do(self, q):
        """Commands run between two frames, on the simulator thread."""
        cmd = q.get("cmd")
        with self.lock:
            e = self.others.who() if cmd in others.ORDERS else self.engine
        acts = {
            "dispatch": lambda: e.dispatch(q, mine=True), "more": lambda: e.more(q), "follow": e.follow_all, "form": lambda: (e.moves.loose(), e.form_up()), "jetway": e.jetway.order, "unit": lambda: e.order_one(q.get("id"), str(q.get("do")), q.get("at")), "dismiss": lambda: e.dismiss_one(q["id"]) if isinstance(q.get("id"), int) else e.dismiss_kind(str(q["kind"]), q["count"] if type(q.get("count")) is int and q["count"] > 0 else None) if q.get("kind") else e.dismiss(), "keep": e.keep, "allow": lambda: self.others.who().allow(None, str(q["kind"])) if q.get("kind") else [x.allow(q["id"] if type(q.get("id")) is int else None) for x in self.others.engines()], "wait": lambda: self.wait(q), "clear": lambda: (self.resume.before(), e.clear()), "resume": self.resume.back, "kept": lambda: self.engine.forget_places(str(q.get("type") or "")), "stopping": lambda: e.plan_stop(q.get("on")),
            "hose": lambda: (e.fires.rest(str(q.get("target"))) if not q.get("on", True) else None, e.hose(str(q.get("target")), bool(q.get("on", True)))), "water_off": lambda: (e.fires.rest(), e.stop_water()), "fire": lambda: self.fire(q),
            "evacuate": lambda: e.evac.cannot_stop() if q.get("rear") and e.evac.wait else self.evacuate("rear" if q.get("rear") else q.get("side"), q.get("count"), None, bool(q.get("bare"))), "pack": e.evac.pack,
            "rescue": lambda: (e.rescue.send_home(q["who"], q.get("i")) if q.get("who") else e.rescue.home()) if q.get("go") == "home" else e.rescue.call(q),
            "escort": lambda: self.fighters(str(q.get("do") or "call"), q),
            "tug": lambda: e.tug.order(str(q.get("do")), bool(q.get("hold")), str(q["to"])[:40] if q.get("to") else None),
            "salute": lambda: e.salute_water(q["spray"]) if "spray" in q else self.salute_home(e) if q.get("home") else e.start_salute(str(q.get("where") or "ahead"), q.get("at"), bool(q.get("hand"))),
            "works": lambda: self.works(q),
            "medical": lambda: self.fetch(q), "board": lambda: e.medical_start(0, "walk", "board", q.get("exit"), item=self.thing()), "inspect": lambda: self.inspect(str(q.get("what") or "all"), str(q.get("who") or "both"), q.get("engineers"), q.get("ops"), q.get("send") is True),
            "event": lambda: self.event(q), "look": lambda: (self.look.change(q), e.save()), "medical_stop": lambda: e.end_medical("Stopped", q.get("id")),
            "door": lambda: self.door(bool(q.get("cargo"))), "doors": lambda: self.engine.doors.order(q), "door_go": lambda: [m.update(hold="go") for m in e.jobs if m["step"] == 5 and q.get("id") in (None, m["id"])],
            "tune": lambda: e.set_tune(q.get("h"), q.get("d"), q.get("f")), "spot": lambda: e.set_spot(str(q.get("target")), None if q.get("back") else q),
            "slide": lambda: e.set_slide(str(q.get("door") or "all"), None if q.get("back") else q), "config": lambda: self.config(q), "airport": lambda: self.airport(q),
            "page": lambda: self.page(q.get("view")), "program": lambda: self.program(q), "vehicles": lambda: self.vehicles(q), "voice": lambda: self.voices.change(q),
            "other": lambda: self.other(q),
            "fake": lambda: getattr(self.sim, "control", lambda q: None)(q),
        }
        if cmd not in acts:
            return False
        if cmd in NEEDS and not self.full:
            e.note("Vehicles and people are switched off, see the settings", "warn")
            return True

        def run():
            try:
                no = e.refuses(cmd, q) if e is not self.engine else None
                if no:
                    e.note(no, "warn")
                    return
                acts[cmd]()
                if cmd in ("dispatch", "more", "medical") or cmd == "salute" and "spray" not in q and not q.get("home") or q.get("do") == "help":
                    self.director.sound = "radio"
            except Exception:
                log.exception("command %s", cmd)
                e.note("Something went wrong with that, see the log", "warn")
        if cmd in ("look", "config", "program", "page", "event", "vehicles", "voice", "wait"):      # needs nothing from the simulator: works in its menus and without it too
            with self.lock:
                run()
                self.grant()
        else:
            self.commands.append(run)
        return True

    def fire(self, q):
        """Flames on a part of the aircraft or on the ground: light one, put one out, or all of them."""
        f, t = self.others.who().fires, str(q.get("target") or "")
        if q.get("send"):
            return f.send(str(q["send"]))
        if q.get("on", True) and t in ("cabin", "hold"):
            f.board(t, q.get("thick") if isinstance(q.get("thick"), bool) else None, q.get("part"))
        elif q.get("on", True) and t:
            f.light(t)
        else:
            f.put_out(t or None)

    def works(self, q):
        """Roadworks by hand, on the map. Always at the airport where the pilot's own aircraft is."""
        e = self.engine
        if q.get("remove") is not None:
            e.placed.remove(None if q["remove"] == "all" else int(q["remove"]))
        elif q.get("turn") is not None:
            e.placed.turn(int(q["turn"]), float(q.get("to") or 0.0), q.get("done", True) is not False)
        elif q.get("order") is not None:
            e.placed.order(int(q["order"]), str(q.get("do") or ""), q.get("at"))
        elif isinstance(q.get("at"), list) and len(q["at"]) == 2:
            why = e.placed.place(q["at"], str(q.get("kind") or "works"))
            e.note(why or placed.KINDS[q.get("kind") or "works"] + ": placed", *(["warn"] if why else []))

    @staticmethod
    def salute_home(e):
        """The trucks of the salute go; if they came only for it, nothing else is left."""
        e.end_salute()
        if e.mission and e.mission.get("salute_only"):
            e.dismiss()

    def evacuate(self, side=None, count=None, event=None, bare=False):
        """count: a number, or everybody on board: as many as SimBrief says, else as many as such an aircraft carries. side "rear", alone or with one of the others: an engine cannot be shut down."""
        d, e = self.director, self.others.who() if event is None else self.engine
        own = e is self.engine
        everybody = int((d.plan or {}).get("pax") or 0) * own or None
        n = int(count) if isinstance(count, (int, float)) and count > 0 else None
        way = str(side or "auto").split()
        e.evac.order(way[-1], min(n, everybody) if n and everybody else n or everybody, d.cargo if own else e.craft.freighter, event, "rear" in way, bare)

    def vehicles(self, q):
        """The vehicles on or off, and the extras that are made here from what is on this PC."""
        g, c = self.garage, self.engine.config
        if not g:
            return
        if isinstance(q.get("on"), bool):
            c["cars"] = q["on"]
            if not self.full:
                self.commands.append(self.engine.clear)
        self.engine.save()
        if q.get("do") in ("make", "remove"):
            if g.busy:
                return
            g.busy, g.part, g.error = True, 0, ""
            threading.Thread(target=self.workshop, args=(q["do"],), daemon=True).start()
        elif not g.busy:
            g.look()

    def setup(self):
        """Is everything in place for the vehicles? What is wrong comes with what to do about it. And a report without names."""
        g, rows = self.garage, []
        if not g:
            return {"rows": [], "report": ""}
        if not g.busy:
            g.look()

        def row(ok, what, text):
            rows.append({"ok": ok, "what": what, "text": text, "year": year})
        year = 0
        running, connected = self.sim.connected or vehicles.sim_running(), bool(self.sim.connected)
        if not g.sims:
            row(False, "Simulator", "MSFS was not found on this PC. Start it once, then check again")
        homes = [(vehicles.community(s["root"]) / vehicles.OWN / "manifest.json").is_file() for s in g.sims]
        for s, own in zip(g.sims, homes):
            year = s["year"]
            y, usual, real = f"MSFS {year}", s["root"] / "Community", vehicles.community(s["root"])
            there = real.is_dir()
            row(there, f"{y}: Community folder", (str(real) + (", linked" if os.path.normcase(str(real)) != os.path.normcase(str(usual)) else "")) if there else f"{real} does not exist. Start the simulator once, then check again")
            row(True if own else None if any(homes) else False, f"{y}: MSFS Emergency", "in the Community folder" if own else "not in this Community folder. Put the msfs-emergency folder there if you want the panel and the vehicles in this simulator")
            m = s["made"]
            stale = bool(m and m.get("content", 1) < vehicles.CONTENT)
            how = ("close the simulator and " if running else "") + "press "
            row(False if stale else True if m else None, f"{y}: extras",
                "from an older version, not used any more. To have the stairs and the airport fire truck back, " + how + "Make them again" if stale else
                "made" if m else "not made yet: they are optional. For stairs that reach your door, " + how + "Make the extras" if s["base"] or s["gsx"] else "nothing to make them from: MSFS's own vehicles are not on this PC")
            row(True if s["gsx"] else None, f"{y}: GSX", "found, its passengers are used too" if s["gsx"] else "not found. It is optional: without it all passengers are our own")
        year = 0
        on = bool(self.engine.config.get("cars", True))
        row(True if on else None, "Use the vehicles and people", "on" if on else "off. Turn it on in Setup")
        lost = [u for u in list(self.engine.units) if u.obj.failed]
        if lost:
            row(False, "In the simulator", "it did not find some vehicles. Restart the simulator: it only finds new ones when it starts. If you link add-ons one by one, link msfs-emergency and msfs-emergency-vehicles")
        else:
            row(True if connected else None, "In the simulator", "connected" if connected else "it is running, but not connected yet. Load a flight and check again" if running else "not running. That is fine for making the extras")
        ok, said = self.watch.verdict(connected)
        row(ok, "The panel in the simulator", said)
        v = self.voices.snapshot() if getattr(self, "voices", None) else None
        if v:                                   # optional: only an error counts as a problem
            row(False if v["error"] else (True if v["on"] else None) if v["there"] else None, "Voices",
                v["error"] if v["error"] else ("installed and on" if v["on"] else "installed, switched off. Turn on Speak the messages") if v["there"] else
                "not downloaded. They are optional: Download voices, in Voices and sound")
        return {"rows": rows, "report": self.papers(rows)}

    def papers(self, rows):
        """The check and the end of the log, to post in public: without the Windows and SimBrief names."""
        lines = [f"MSFS Emergency {VERSION}, Windows {sys.getwindowsversion().build}"] + [f"[{'ok' if r['ok'] else '??' if r['ok'] is None else 'NO'}] {r['what']}: {r['text']}" for r in rows]
        if self.garage.error:
            lines.append("message: " + self.garage.error)
        lines += ["", "What the panel did:"] + (self.watch.lines() or ["nothing heard from it"])
        f = next((h.baseFilename for h in logging.getLogger().handlers if hasattr(h, "baseFilename")), None)
        if f:
            try:
                log_ = Path(f).read_text(encoding="utf-8", errors="replace").splitlines()
                lines += ["", "End of the log:"] + [x[:300] for x in log_ if "in the simulator's list" not in x and " panel: " not in x][-60:]
            except OSError:
                pass
        text = re.sub(r"(?i)([\\/]users[\\/]+)[^\\/'\"\n]+", r"\1(name)", "\n".join(lines))
        for name in (Path.home().name, os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", ""), str(self.engine.config.get("simbrief") or "")):
            if len(name) > 2:
                text = re.sub(rf"(?i)(?<!\w){re.escape(name)}(?!\w)", "(name)", text)
        return text

    def workshop(self, do):
        g = self.garage
        try:
            log.info("extras: %s, %s", do, [(s["year"], str(vehicles.community(s["root"])), s["gsx"], bool(s["base"]), bool(s["made"])) for s in g.sims])
            g.make() if do == "make" else g.remove()
            with self.lock:
                self.found_sim()
            log.info("extras: %s finished, there are some now: %s", do, bool(g.made()))
        except ValueError as ex:
            log.warning("vehicles: %s", ex)
            g.error = str(ex)
        except Exception as ex:
            log.exception("vehicles")
            g.error = f"That did not work: {ex}"
        g.busy = False

    def page(self, view=""):
        """The settings, or with "panel" the panel itself, in the user's browser."""
        threading.Thread(target=webbrowser.open, args=(f"http://127.0.0.1:{self.args.port}/" + ("" if view == "panel" else "settings") + (f"#{view}" if view in VIEWS else ""),), daemon=True).start()

    def program(self, q):
        """How the companion itself starts and stops."""
        c = self.engine.config
        for k in ("open_page", "quit_with_sim", "updates"):
            if isinstance(q.get(k), bool):
                c[k] = q[k]
        if q.get("panel_reset"):
            c["panel_reset"] = int(c.get("panel_reset", 0)) + 1
        if isinstance(q.get("with_sim"), bool) and not self.args.sim:
            try:
                simstart.set_enabled(q["with_sim"])
            except ValueError as e:
                self.engine.note(str(e), "warn")
            self.with_sim = simstart.status()
        self.engine.save()

    def sim_gone(self):
        """True once the sim was there and has been closed for a while."""
        now = time.time()
        if self.sim.connected:
            self.last_sim = now
        return bool(self.engine.config.get("quit_with_sim")) and bool(self.last_sim) and now - self.last_sim > 25

    def other(self, q):
        """The aircraft around: one is picked, or let go, or chosen for the next orders."""
        o, no = self.others, q.get("id")
        if not isinstance(no, int):
            return
        if not self.full:
            self.engine.note("Vehicles and people are switched off, see the settings", "warn")
        elif q.get("do") == "drop":
            o.drop(no)
        elif no == 0:
            o.at = 0
        else:
            o.pick(no)

    def door(self, cargo=False):
        if self.others.at:                      # they open by themselves there
            return
        if not self.sim.open_door(cargo):
            self.engine.note("This aircraft only opens its doors from its own tablet", "warn")

    def airport(self, q):
        if self.engine.units:
            self.engine.note("Dismiss the vehicles before changing airport", "warn")
            return
        code = str(q.get("icao") or "").strip().upper()[:5]
        if isinstance(self.sim, FakeSim):
            return
        if self.engine.wild:
            self.engine.airport = None
        self.sim.want_icao = code or None
        self.sim.bad.discard(code)
        self.sim.tried.discard(code)
        self.engine.mission = None

    def event(self, q):
        d, do = self.director, q.get("do")
        a = d.s["active"]
        if do == "plan":
            if q.get("when", "now") == "now" and str(q.get("id") or "").startswith("haz-rocket-launch") and not d.plan.get("launch"):
                self.engine.note(f"Rockets take off when you are {launch.NEAR_AIR:.0f} to {launch.FAR:.0f} nm from a launch site, such as Cape Canaveral, Kourou or Baikonur", "warn")
            elif q.get("when", "now") == "now" and str(q.get("id") or "").startswith("haz-missile") and q["id"] in ("haz-missiles-in-the-air", "haz-missile-test-over-the-sea") and (d.plan.get("danger") or {}).get("danger") != ("raid" if q["id"] == "haz-missiles-in-the-air" else "splash"):
                self.engine.note("This one is only for " + ("the Gulf, Israel, Ukraine and the southern Red Sea" if q["id"] == "haz-missiles-in-the-air" else "the Sea of Japan"), "warn")
            elif not d.plan_event(q.get("when", "now"), q.get("cat"), q.get("id"), int(q.get("many") or 1), q.get("exact") is True):
                self.engine.note(f"No story like that fits here ({events.PHASES[d.last].lower()}){', as serious as you want them' if 0 < len(d.s['off_sev']) < 3 else ''}. Choose another one, or plan it for later.", "warn")
            elif d.hushed:
                self.engine.note("It will be there when you least expect it")
            elif d.casting and not d.casting[2]:
                self.engine.note("The passenger is on the way: the story begins once they are on the apron" if d.casting[0]["show"] in tarmac.KINDS else "The workers are getting ready: the story begins once they are there" if d.casting[0]["show"] in roadworks.KINDS else "The rocket is being set up: the story begins in a few seconds" if d.casting[0]["show"] in launch.KINDS else "The story begins in a few seconds" if d.casting[0]["show"] in missiles.KINDS | floating.KINDS else "Look at the sky ahead of you: the story begins when it has come down" if d.casting[0]["show"] in fall.KINDS else "The story begins when you see the laser" if d.casting[0]["show"] in laser.KINDS else "The other aircraft is on its way: the story begins once it is there")
        elif do == "cancel":
            d.unplan(q.get("n"))
        elif do == "pause":
            d.pause(q.get("on"))
            self.engine.note("Events are paused: nothing new happens until you press the button again" if d.paused else "Events go on")
        elif do == "rate":
            d.set_rate(q.get("rate"), q.get("pct"))
        elif do == "limit":
            d.set_limit(q.get("n"))
        elif do == "pick":
            d.set_off(q.get("phases"), q.get("cats"), q.get("sev"))
        elif do == "flight" and q.get("flight") in events.FLIGHTS:
            d.s["flight"] = q["flight"]
            d.save()
        elif do == "simbrief":
            if isinstance(q.get("user"), str):
                self.simbrief.set_user(q["user"])
                self.engine.config["simbrief"] = self.simbrief.user
                self.engine.save()
            self.simbrief.when = 0.0
            self.simbrief.fetch()
        elif do == "repeat":
            d.s["repeat"] = q.get("on") is True
            d.save()
        elif do == "seen":
            d.unseen = False
        elif do == "answer" and a:
            d.answer(int(q.get("i", -1)))
        elif do == "forget":
            d.forget()
        elif do == "close" and a:
            d.close()
        elif do == "stop" and a:                # cancelled: the services it asked for on arrival go too
            if a["asked"] and self.engine.standby:
                self.engine.standby = None
            d.close(cancel=True)
        elif do == "skip":
            if d.can_skip() is False:
                w = a["wait"]["for"]
                self.engine.note({"time": "Waiting for the drone check", "r": "Airport ops are still on the runway", "w": "The other aircraft is still in the way", "t": "The tug is still pulling you", "e": "The fire is still burning", "z": "You are still in that region", "o": "You are still in that region"}.get(w, "They are waiting for your landing") + ": the next response comes after that", "info")
            d.skip()
        elif do == "news":
            d.ask_news()
        elif do == "no_more":
            d.no_more()
        elif do == "report":
            n = q.get("n")
            if d.report(n if isinstance(n, int) else None, str(q.get("why") or "")):
                self.engine.note("Thank you. The event was saved to the list of things to fix")
        elif do == "unhelp":
            self.engine.standby = None
            if a:
                a["asked"] = False
                d.save()
        elif do == "help" and a and a["units"] and not self.full:
            a["asked"] = True
        elif do == "help" and a and a["units"]:
            a["asked"] = bool(self.call(a, a["units"]))
            d.save()

    def config(self, q):
        for k, kind in (("siren", int), ("volume", int), ("runway_entry", bool), ("flames", bool), ("air", bool), ("rescue", bool), ("news", bool), ("buses", bool), ("jets", bool), ("smoke_glow", int), ("strangers", bool), ("surprise", bool), ("selfstart", bool), ("sights", bool), ("conflicts", bool), ("notams", bool), ("talk", int), ("livery", str), ("region", str), ("crew", bool), ("wing_walkers", bool), ("autoform", bool), ("gap", int), ("away", int)):
            if k in q:
                self.engine.config[k] = kind(q[k])
        if isinstance(q.get("instant"), bool):
            self.engine.set_instant(q["instant"])
        if isinstance(q.get("hold_keys"), bool):
            self.engine.config["hold_keys"] = q["hold_keys"]
        if isinstance(q.get("metar"), bool):
            self.engine.config["metar"] = q["metar"]
            self.reports.on = q["metar"] and not self.args.sim
        self.engine.config["gap"] = max(20, min(120, self.engine.config["gap"]))
        self.engine.config["smoke_glow"] = max(0, min(300, self.engine.config["smoke_glow"]))
        self.engine.config["away"] = max(300, min(3000, self.engine.config["away"]))
        for k in ("volume", "talk", "siren"):
            self.engine.config[k] = max(0, min(100, self.engine.config[k]))
        if self.engine.config["region"] not in regions.CHOICES:
            self.engine.config["region"] = ""
        if self.engine.config["livery"] not in ("", "Yellow", "Blue"):
            self.engine.config["livery"] = ""
        self.engine.save()


def valid_command(q):
    def finite(x):
        if isinstance(x, list):
            return all(map(finite, x))
        if isinstance(x, dict):
            return all(map(finite, x.values()))
        return not isinstance(x, float) or math.isfinite(x)

    if not isinstance(q, dict) or not finite(q) or not isinstance(q.get("cmd", ""), str):
        return False
    if q.get("cmd") == "fire" and "send" in q:
        return isinstance(q["send"], str) and 0 < len(q["send"]) <= 128
    if q.get("cmd") != "works":
        return True
    keys = [k for k in ("remove", "order", "turn") if k in q]
    if len(keys) > 1:
        return False
    if keys:
        key = keys[0]
        if key == "remove" and q[key] == "all":
            return True
        if type(q[key]) not in (int, str) or not re.fullmatch("[0-9]{1,20}", str(q[key])):
            return False
        if key == "remove":
            return True
        if key == "turn":
            return type(q.get("to")) in (float, int) and abs(q["to"]) <= 360 and type(q.get("done", True)) is bool
        if q.get("do") != "taxi":
            return q.get("do") in ("takeoff", "stop", "go", "help")
    at = q.get("at")
    return (isinstance(at, list) and len(at) == 2 and
            all(type(v) in (float, int) and abs(v) <= 1000000 for v in at) and
            isinstance(q.get("kind", "works"), str))


def handler(app):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        timeout = 8

        def allowed(self):
            # Browser clients must be local to this port or the simulator UI.
            port = self.server.server_port
            hosts = {f"{h}:{port}" for h in ("localhost", "127.0.0.1")}
            if port == 80:
                hosts.update(("localhost", "127.0.0.1"))
            if len(self.headers.get_all("Host", [])) != 1 or self.headers["Host"].lower() not in hosts:
                return False
            origins = self.headers.get_all("Origin", [])
            if not origins:
                return self.headers.get("Sec-Fetch-Site") not in ("cross-site", "same-site")
            if len(origins) != 1:
                return False
            o = origins[0].lower()
            return o in {"http://" + h for h in hosts} or bool(re.fullmatch(r"coui://[a-z0-9._-]+", o))

        def reply(self, code, body, kind="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body, separators=(",", ":")).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if self.allowed() and self.headers.get("Origin"):
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self):
            self.reply(204 if self.allowed() else 403, b"")

        def do_GET(self):
            p = unquote(urlparse(self.path).path)
            if p.startswith("/api/") and not self.allowed():
                return self.reply(403, {"ok": False})
            if p == "/api/state":
                see = parse_qs(urlparse(self.path).query).get("see", [""])[0]
                if see and "by=web" not in urlparse(self.path).query:
                    app.watch.polled()
                if see:                     # from the panel: is it, or the pop-up, open in front of the pilot? It may be open in a browser too, and one must not answer for the other
                    app.seen_by["web" if "by=web" in urlparse(self.path).query else "sim"] = time.monotonic() if see == "1" else 0.0
                    app.voices.seen = max(app.seen_by.values())
                    if see == "1":
                        app.others.looking = time.time()
                return self.reply(200, app.state())
            if p == "/api/map":
                return self.reply(200, app.map())
            if p == "/api/arrival":
                return self.reply(200, app.arrival(parse_qs(urlparse(self.path).query).get("icao", [""])[0]))
            if p == "/api/keys":                # what was typed since then: only while the search field has the cursor
                n = parse_qs(urlparse(self.path).query).get("since", ["0"])[0]
                return self.reply(200, app.keys.poll(int(n) if n.isdigit() else 0))
            if p == "/api/find":                # what the pilot types to find an event; nothing of it is kept
                d = app.director
                d.rows = getattr(d, "rows", None) or groups.index(d.all, d.tree_of)
                return self.reply(200, groups.find(parse_qs(urlparse(self.path).query).get("q", [""])[0][:60], [r for r in d.rows if not r[0]["small"] or d.little()]))
            if p == "/api/stands":
                with app.lock:
                    return self.reply(200, app.engine.tug.choices())
            if p == "/api/groups":
                return self.reply(200, groups.menu([x for x in app.director.all if not x["small"] or app.director.little()]))
            if p == "/api/scenarios":
                return self.reply(200, {k: {"name": c[0], "list": [[x["id"], x["title"], x["ph"], x["sev"]] for x in app.director.all if x["cat"] == k and (not x["small"] or app.director.little())]} for k, c in events.CATS.items() if k != "fol"})
            if p == "/api/reports":
                f = app.director.path and app.director.path.with_name("reports.txt")
                return self.reply(200, {"text": f.read_text(encoding="utf-8") if f and f.exists() else ""})
            if p == "/api/history":
                q = parse_qs(urlparse(self.path).query)
                with app.lock:
                    if "n" in q and q["n"][0].isdigit():
                        return self.reply(200, app.director.past(int(q["n"][0])) or {})
                    page = q.get("page", ["0"])[0]
                    return self.reply(200, app.director.pages(q.get("cat", [""])[0], int(page) if page.isdigit() else 0))
            if p == "/api/setup":
                return self.reply(200, app.setup())
            if p == "/api/places":
                with app.lock:
                    e = app.engine
                    c = e.craft
                    return self.reply(200, {"type": e.type_name(), "nose": c.nose, "length": c.length, "span": c.span, "width": c.width, "hull": c.summary()["hull"], "places": e.drawn(), "kept": e.remembered(),
                                            "spots": e.config["spots"].get(e.type_name(), {}), "slides": e.slide_spots(), "stairs": e.tune(), "doors": e.doors.snapshot(), "has_slides": e.evac.slides(), "fires": e.fires.snapshot(), "ready": bool(e.ac)})
            if p == "/api/diag":
                return self.reply(200, {**app.sim.diag, "sound": app.player.error or "ok", "gatefinder": bool(app.link.data), "aircraft": app.engine.craft.summary(), "gsx": len(app.engine.gsx), "motion": sum("motion" in g for g in app.engine.gsx)})
            if p in PAGES:
                f = WEB / PAGES[p]
                return self.reply(200, f.read_bytes(), TYPES[f.suffix])
            f = (PANEL / ("MEPanel.html" if p == "/" else p.lstrip("/"))).resolve()
            if PANEL.resolve() in f.parents and f.is_file():
                return self.reply(200, f.read_bytes(), TYPES.get(f.suffix, "application/octet-stream"))
            self.reply(404, {"ok": False})

        def do_POST(self):
            p = urlparse(self.path).path
            if not self.allowed() or p not in ("/api/do", "/api/panel", "/api/keys"):
                return self.reply(403, {"ok": False})
            try:
                lengths = self.headers.get_all("Content-Length", [])
                if "Transfer-Encoding" in self.headers or len(lengths) != 1 or not re.fullmatch("[0-9]{1,6}", lengths[0]):
                    return self.reply(400, {"ok": False})
                size = int(lengths[0])
                if size > 20000:
                    return self.reply(413, {"ok": False})
                if self.headers.get_content_type() != "application/json":
                    return self.reply(415, {"ok": False})
                body = self.rfile.read(size)
                if len(body) != size:
                    return self.reply(400, {"ok": False})
                q = json.loads(body.decode("utf8"))
                if not valid_command(q):
                    return self.reply(400, {"ok": False})
                if p == "/api/keys":
                    on = app.keys.set_capture(isinstance(q, dict) and q.get("on") is True)
                    return self.reply(200, {"ok": True, "active": on, "seq": app.keys.seq})
                ok = isinstance(q, dict) and (app.watch.take(q) if p == "/api/panel" else app.do(q))
            except (ValueError, RecursionError, OverflowError, TimeoutError):
                ok = False
            self.reply(200 if ok else 400, {"ok": bool(ok)})
    return H


class Tidy:
    """Vehicles, crews and their ways point at each other: Python only finds them when it looks for such rings, and by itself it does so rarely (up to 80 MB later).
    So it is told to, once they have left, and every five minutes while there are always some."""
    REST, LONG = 4.0, 300.0

    def __init__(self, busy, clock=time.monotonic):
        self.busy, self.clock = busy, clock
        self.used, self.last, self.at = False, clock(), clock()     # used: there was something since the last time; last: when; at: when something was still there

    def look(self):
        now = self.clock()
        if self.busy():
            self.used, self.at = True, now
        if self.used and (now - self.at >= self.REST or now - self.last >= self.LONG):
            self.used, self.last = False, now
            gc.collect()
            return True
        return False

    def run(self):
        while True:
            time.sleep(1.0)
            try:
                self.look()
            except RuntimeError:                    # a list changed while it was looked at: next second
                pass


def tray(app, srv):
    """The icon next to the clock. Returns when the companion should end."""
    from tray import TrayIcon
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def tip():
        n = sum(len(e.units) for e in app.others.engines())
        return "MSFS Emergency: " + ("waiting for the simulator" if not app.sim.connected else f"{n} vehicles out" if n else a["title"] if (a := app.director.s["active"]) and not a["end"] else "ready")

    def get():
        webbrowser.open(updates.PAGE)

    def menu():
        return [*([(f"Get version {app.updates.new}", get, True), None] if app.updates.new else []), ("Settings", app.page, True), ("Open the panel in the browser", lambda: app.page("panel"), True), ("Open the log folder", lambda: os.startfile(Path.home() / "AppData" / "Roaming" / "MSFSEmergency"), True),
                None, ("Remove all vehicles", lambda: app.do({"cmd": "clear"}), any(e.units for e in app.others.engines())), ("Quit", lambda: icon.quit(), True)]
    icon = TrayIcon(str(WEB / "app.ico"), tip, menu, app.page, lambda: icon.quit())

    def watch():
        while not app.sim_gone():
            time.sleep(2)
        log.info("the simulator was closed")
        icon.quit()
    threading.Thread(target=watch, daemon=True).start()
    if app.engine.config.get("open_page"):
        app.page()
    text = None
    if edition.SHARED and app.engine.config.get("updates", True):
        app.updates.look()
        if app.updates.done.wait(2.5) and app.updates.new:      # mostly known at once: then it is the one notification at the start
            text, icon._on_balloon = app.updates.text(), get
        else:
            app.updates.told = lambda: icon.tell(app.updates.text(), get)
            if app.updates.new:                                 # it came in between
                app.updates.told()
    icon.run(text or "Running in the tray, next to the clock. Open the panel from the MSFS toolbar; right-click this icon for the settings, or for the panel in your browser.")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sim", action="store_true")
    ap.add_argument("--airport", default="LFPG", help="TEST: a small made-up one")
    ap.add_argument("--stand", default="")
    ap.add_argument("--type", default="A320")
    ap.add_argument("--mute", action="store_true", help="no sounds")
    ap.add_argument("--gatefinder", action="store_true", help="with --sim: use GateFinder too")
    ap.add_argument("--no-tray", action="store_true", help="no icon next to the clock; Ctrl+C ends it")
    ap.add_argument("--voice-program", default="", help="for tests: this instead of the downloaded voice program")
    ap.add_argument("--voice-folder", default="", help="for tests: where the voices are kept")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument(simstart.FROM_SIM, action="store_true", help="started by MSFS (exe.xml): if it runs already, end quietly")
    args = ap.parse_args()
    out = [] if sys.stderr is None else [logging.StreamHandler()]
    if not args.sim:
        d = Path.home() / "AppData" / "Roaming" / "MSFSEmergency"
        d.mkdir(exist_ok=True)
        out.append(logging.handlers.RotatingFileHandler(d / "companion.log", maxBytes=800000, backupCount=1, encoding="utf-8"))
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s", handlers=out)
    threading.excepthook = lambda a: log.error("the part \"%s\" has ended", getattr(a.thread, "name", "?"), exc_info=(a.exc_type, a.exc_value, a.exc_traceback))       # there is no window that would show it
    ThreadingHTTPServer.allow_reuse_address = False      # a second copy should fail, not share the port
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", args.port), None)
    except OSError:
        log.error("Port %d is in use: the companion is probably already running.", args.port)
        if not args.sim and not args.from_sim and sys.stderr is None:         # started a second time from its icon: show the page of the first one. Not when MSFS starts it
            webbrowser.open(f"http://127.0.0.1:{args.port}/settings")
        sys.exit(1)
    app = App(args)
    srv.RequestHandlerClass = handler(app)
    tidy = Tidy(lambda: any(e.units or e.evac.on or e.jobs for e in app.others.engines()))
    threading.Thread(target=tidy.run, daemon=True).start()
    log.info("MSFS Emergency %s on http://127.0.0.1:%d%s", VERSION, args.port, " (pretend aircraft)" if args.sim else "")
    if args.sim or args.no_tray:
        try:
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
    else:
        tray(app, srv)
    app.sim.stopping = True
    with app.lock:
        app.resume.before()                     # "Resume last events" can bring it back
        app.resume.closed = True
        app.director.shut()
    app.voices.close()
    app.player.shutdown()
    if not args.sim:
        app.sim.join(3)         # lets the vehicles disappear from the sim


if __name__ == "__main__":
    main()
