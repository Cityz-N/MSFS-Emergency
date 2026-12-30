"""Flames, smoke and steam: on the aircraft (engines, wings, brakes, APU), on the ground beside it, or where a story happens.

A fire grows, burns until water has been on it for a while, and then steams for a moment. What it looks like is made by build/fire.py;
here is only where it burns, how big it is, and when it is out. Fuel that leaks out of a wing is one of them (kind "fuel"): its puddle grows until
foam covers it, then the leak is closed. In the air all this is only shown while that is switched on: see fly(). Smoke on board (kind "inside")
is seen from outside only where a door is open, until firefighters went in and put the fire out; inside there is a little of it in the aisle, see cabin.py."""
from __future__ import annotations

import json
import math
import re

import doorset
import geo

GROWS = 18.0                        # seconds from the first flame to the full fire
# and of water until it is out, by where it burns: fuel and oil feed an engine, a wing and the APU for long, a brake is soon cooled down
DROWNS = {"eng": 120.0, "wing": 130.0, "apu": 95.0, "gnd": 70.0, "body": 45.0, "gear": 27.0, "brake": 24.0}
SPREADS, COVERS = 70.0, 35.0        # seconds until a puddle of fuel is as big as it gets, and of foam until it is covered
CLOSES, DRIES = 45.0, (75.0, 105.0) # seconds until a covered leak is closed; and after that until puddle and foam begin to go, and are gone
SOAKS = 65.0                        # and of water through an open cargo door until a fire in the hold is out
TITLES = {"flames": "MX Flames", "smoke": "MX Smoke", "steam": "MX Steam", "grey": "MX Smoke Grey"}
BACKWARDS = {"flames": "MX Flames Back", "smoke": "MX Smoke Trail"}             # an engine: the air that goes through and past it takes them along
MOST = 6                            # fires at once: each one is two or three objects for the simulator
SMOKY = 3                           # of these have their own smoke: it is what costs most to draw, and close to each other it is one cloud anyway

# Which stories show a fire, and where. By title; the first that fits. place: a part of the aircraft (side: left or right as the story says,
# or as it falls), or "spot": where the story happens. size: a share of what the part would have when fully on fire. "air": only while it flies
STORIES = [
    (r"(?i)^tailpipe fire", "eng_1", "flames", 0.55), (r"(?i)^wheel on fire", "brake_l", "flames", 1.0), (r"(?i)^brake caught fire", "brake", "flames", 0.7),
    (r"(?i)^hot brakes", "brake", "smoke", 0.9), (r"(?i)^flames under the wing", "gnd", "flames", 0.8),
    (r"(?i)^apu fire (light flickers|bottle)", "apu", "smoke", 0.6), (r"(?i)^apu fire", "apu", "flames", 0.9),
    (r"(?i)^fuel (spill|seems to be leaking|leaking|trail|under the wing|drips|hose)|^fluid under the wing|^tank overflow", "leak", "fuel", 1.0),
    (r"(?i)^flames from an engine", "eng", "flames", 0.7, "air"), (r"(?i)^engine fire warning", "eng", "smoke", 0.6, "air"),
    (r"(?i)^fire at the next stand|^aircraft on fire", "spot", "flames", 4.5), (r"(?i)^fire in a waste container", "spot", "flames", 1.8),
    (r"(?i)^grass fire", "spot", "flames", 4.0), (r"(?i)^smoke over the taxiway", "spot", "smoke", 7.0), (r"(?i)^fire in the terminal", "spot", "smoke", 3.0),
]


# Fires on board, by the conversation of the story: how much of the smoke comes out at the cabin doors, and at the cargo doors
SIDE = re.compile(r"(?i)\b(?:on|to|from|at) (?:the|your) (left|right)\b|\b(left|right)(?=(?: hand)?[ -](?:main|wing|engine|side|gear|brake|wheel|tyre|tire))")      # not "right behind you"
INSIDE = {"fire": (1.0, 0.0), "fumes": (1.0, 0.0), "hold": (0.45, 1.0), "cg_smoke": (1.0, 1.0)}
SMOKES = re.compile(r"(?i)smok|\bfire\b|flame|(?<!of )burning(?! smell)|\bhaze|smoulder|melted")
THICK = {1: 0.25, 2: 0.55, 3: 1.0}  # by how bad the story is
LIGHT, HEAVY = 0.45, 0.8            # what the pilot lights; from here on it is so thick that everybody has to get off
PARTS = ("front", "middle", "rear")
AHEAD, AFT = re.compile(r"(?i)\b(?:forward|front|cockpit|flight deck|first rows?|business)\b"), re.compile(r"(?i)\b(?:aft|rear|last rows?|back of the (?:cabin|aircraft)|bulk)\b")
DOORS = 3                           # with smoke, at once
ON_BOARD = {"cabin": "Smoke in the cabin", "hold": "Smoke in the cargo hold"}


def hot(key):
    """A brake or a wheel: it glows and smokes more than it burns."""
    return key.startswith(("brake", "gear", "body"))


def drowns(f):
    """Seconds of water until fire f is out. Only smoke, or a smaller fire, is out sooner; one beside the aircraft by its size."""
    long = 18.0 * f.size if f.at else next((s for k, s in DROWNS.items() if f.key.startswith(k)), 45.0)
    if f.key.startswith(("eng", "wing")) and f.size < 1.5:              # a small aircraft
        long *= max(0.35, f.size / 1.5)
    return max(12.0, long * (0.6 if f.kind == "smoke" else 1.0) * f.share)


class Fire:
    def __init__(self, key, name, size, kind="flames", at=None, event=None):
        self.key, self.name, self.size, self.kind, self.at, self.event = key, name, size, kind, at, event
        self.level, self.wet, self.steam, self.share = 0.10, False, 0.0, 1.0           # share: of the size it would have when that part is fully on fire
        self.out = None                 # seconds since the last flame; None: still burning
        self.fades = False              # goes out by itself: the story is over
        self.soaked = 0.0               # seconds the water still runs after that
        self.again = 0.0                # not before this time do the trucks start by themselves
        self.foam = 0.0                 # how much of the ground under it is covered
        self.pool, self.flow = None, 0.0        # fuel: where its puddle is, and how strongly it runs
        self.covered, self.closes = None, CLOSES        # seconds since the foam covers it; how long it takes until somebody closed it
        self.team = None                # the hazmat truck whose crew is at it
        self.truck = None               # the fire truck that is about to come, once its people on foot are back
        self.crew = False               # smoke that is only there because firefighters went on board
        self.want, self.vents, self.doors = 1.0, (1.0, 0.0), {}         # smoke on board: how thick it gets, where it comes out, {door: [how much, place]}
        self.part = "middle"            # smoke on board: in which part of the cabin, or over which hold
        self.soak, self.asked = 0.0, set()              # in a hold: how much of it is out; what the pilot was told about its door
        self.objs = {}

    @property
    def target(self):
        """What the water is aimed at."""
        return "hold" if self.kind == "inside" else self.key


class Fires:
    def __init__(self, engine, data):
        d = json.loads((data / "fire.json").read_text(encoding="utf-8"))
        self.e, self.all, self.widths, self.haze = engine, {}, sorted(w / 100 for w in d["widths"]), sorted(w / 100 for w in d["haze"])
        self.puddles, self.blankets, self.backs = sorted(d["puddles"]), sorted(d["foam"]), sorted(w / 100 for w in d["back"])
        self.begun = set()              # numbers of the stories whose fires were lit
        self.left = []                  # puddles that the aircraft has rolled away from: [object, seconds left]
        self.was, self.speed, self.beat = None, (0.0, 0.0), 0.03         # in the air: the last place, metres per second east and north, seconds between two pictures

    def foams(self, key):
        """Burning or leaking fuel gets foam, everything else water."""
        return key.startswith(("leak", "gnd", "wing"))

    def cover(self, key, t):
        """Foam has to lie on all of it: (metres to the side of the middle, height above the ground) that is aimed at, at the moment t. Mostly it sweeps over
        the ground, and every now and then it goes up to where the fuel runs out, or to the wing that burns."""
        f, targets = self.all.get(key), self.e.craft.targets()
        size = (f.size * (max(0.25, f.level) ** 0.5 if f.kind == "fuel" else 1.0)) if f else self.e.craft.fire_size(key)
        top = targets["wing" + key[4:]][3] if key[:4] in ("leak", "wing") and "wing" + key[4:] in targets else 0.3
        top = top if key.startswith("wing") else max(0.3, top * 0.62)            # under the wing, not over it
        a = math.sin(2 * math.pi * t / 19) + (0.55 if key.startswith("wing") else -0.15)
        up = max(0.0, min(1.0, 0.5 + a * 1.6))
        up = up * up * (3 - 2 * up)
        return size * 0.36 * math.sin(2 * math.pi * t / 8.5) * (1 - 0.75 * up), 0.15 + (top - 0.15) * up

    def outside(self):
        """Those with a place that can be pointed at."""
        return [f for f in self.all.values() if f.kind != "inside"]

    def flying(self):
        """Is something to be shown on the aircraft in the air?"""
        return bool(self.all and self.e.ac and not self.e.ac["ground"] and self.e.config.get("air"))

    def aloft(self):
        """Those that go on burning when the aircraft takes off: on its engines, wings and APU. As they are now, for afterwards."""
        out = {}
        for k, f in self.all.items():
            if f.out is None and not f.fades and f.kind != "inside" and not f.at and not hot(k) and not k.startswith("gnd"):
                n = out[k] = Fire(k, f.name, f.size, f.kind, None, f.event)
                n.level, n.share = f.level, f.share
        return out

    # ------------------------------------------------ lighting and putting out
    def light(self, key, kind="flames", share=1.0, event=None):
        """A part of the aircraft, or the ground beside it, catches fire."""
        e = self.e
        if key in ON_BOARD:
            return self.smoke_inside(share, INSIDE["hold"] if key == "hold" else self.vents(), event, key)
        t = e.craft.targets().get(key)
        if not t or not e.ac or not e.ac["ground"] and not (e.config.get("air") and not hot(key) and not key.startswith("gnd")):
            e.note("Only on the ground", "warn")
            return False
        if key.startswith("leak"):
            kind = "fuel"
        old = self.all.get(key)
        if old and old.out is None:
            if kind == "flames":
                old.kind = kind
            return True
        if sum(f.out is None for f in self.all.values()) >= e.most(MOST):
            e.note("Enough fires" + (" while other aircraft are looked after too" if e.part < 1 else " for one aircraft") + ": put one out first", "warn")
            return False
        if old:
            self.remove(key)
        size = e.craft.fire_size(key) * share
        if key.startswith("gnd"):
            e.craft.spots[key] = self.free_ground(key, size)
        self.all[key] = Fire(key, t[0], size, kind, None, event)
        self.all[key].share = 0.5 + 0.5 * min(1.0, share)
        if key.startswith(("gnd", "leak")) and e.ac["ground"]:
            self.make_room(self.place(self.all[key])[0], size)
        return True

    def vents(self):
        """Out of which doors smoke in the cabin comes: what is the cabin of others is full of cargo in a freighter."""
        return (1.0, 1.0) if self.e.craft.freighter else (1.0, 0.0)

    def on_board(self):
        return any(f.kind == "inside" for f in self.all.values())

    def smoke_inside(self, share=1.0, vents=(1.0, 0.0), event=None, key="cabin"):
        """Something burns in the cabin or in a hold. Nobody outside sees it before a door opens."""
        if not self.e.ac or not self.e.ac["ground"]:
            self.e.note("Only on the ground", "warn")
            return False
        f = self.all.get(key)
        if not f or f.out is not None:
            if f:
                self.remove(key)
            f = self.all[key] = Fire(key, "Smoke on the main deck" if key == "cabin" and self.e.craft.freighter else ON_BOARD[key], 1.0, "inside", None, event)
        f.want, f.vents = share, vents
        return True

    def board(self, key, thick=None, part=None):
        """The pilot's own smoke in the cabin or in a hold: light or thick, and where. Tells whether it is there."""
        f = self.all.get(key)
        burns = bool(f and f.out is None and not f.fades)
        if not burns and not self.smoke_inside(1.0 if thick else LIGHT, INSIDE["hold"] if key == "hold" else self.vents(), None, key):
            return False
        f = self.all[key]
        if burns and thick is not None:
            f.want, f.crew = 1.0 if thick else LIGHT, False
        f.part = part if part in PARTS and not (key == "hold" and part == "middle") else f.part if burns else "rear" if key == "hold" else "middle"
        return True

    def thick(self):
        """Smoke on board that nobody can stay in."""
        return [f for f in self.all.values() if f.kind == "inside" and f.out is None and not f.fades and f.want >= HEAVY]

    def smoky(self, fwd):
        """Is a door so far ahead of the reference point in thick smoke? The cabin has three parts; smoke from a hold comes up above it."""
        rows = self.thick()
        if not rows:
            return False
        c = self.e.craft
        a, b = c.front_door()[0], c.rear_door()[0]
        if a - b < 8.0:                         # a small one: it is everywhere, or nowhere
            return False
        part = "front" if fwd > a - (a - b) / 3 else "rear" if fwd < b + (a - b) / 3 else "middle"
        return any(f.part == part for f in rows)

    def for_crew(self):
        """Firefighters go on board, so there is something to be found there: its smoke comes out of the door that they open."""
        f = self.all.get("cabin")
        if not self.e.config.get("flames", True) or any(q and q.out is None and not q.fades for q in (f, self.all.get("hold"))):
            return
        if f:                               # it was out, and it still smells
            f.out, f.fades, f.want, f.event = None, False, max(0.5, f.want), None
        elif not self.smoke_inside(0.65, self.vents()):
            return
        self.all["cabin"].crew = True

    def crew_gone(self):
        """They turned back: smoke that was only there for them thins out."""
        f = self.all.get("cabin")
        if f and f.crew and f.out is None:
            f.fades = True

    def fought(self):
        """Firefighters inside have found it."""
        here = [f for f in self.all.values() if f.kind == "inside" and f.out is None]
        for f in here:
            f.out = 0.0
        if here:
            self.e.note("The fire on board is out")

    # ------------------------------------------------ in the hold
    def below(self, after=0.0):
        """What burns behind a cargo door: in the hold, or on the main deck of a freighter. after: also if it is out, for so many seconds."""
        return next((f for f in (self.all.get("hold"), self.all.get("cabin")) if f and f.vents[1] >= 1.0 and not f.fades and (f.out is None or f.out < after)), None)

    def doorway(self):
        """The open cargo door where firefighters work: the same one as long as it stays open. They leave when it shuts, or when an engine starts."""
        e, c, f = self.e, self.e.craft, self.below(6.0)
        if not f and not c.bay:
            return
        now = [q for q in e.open_doors().values() if q[3]] if f and e.stopped and not e.ac["engines"] else []
        if c.bay and any(abs(q[0] - c.bay[0]) < 1.0 and q[1] * c.bay[1] > 0 for q in now):
            return
        if c.bay:
            e.stop_water("hold")
        near = [e.l(u.pos) for u in e.around if u.spec.get("fire") and not u.hidden] or [(0.0, 0.0)]
        best = min(now, key=lambda q: (round(q[2]) * (1 if f.key == "hold" else -1), min(geo.dist(q[:2], x) for x in near)), default=None)
        c.bay = best and (best[0], math.copysign(max(abs(best[1]), c.width / 2) + 0.1, best[1]), best[2] + 0.55)

    def into_hold(self):
        """Fire trucks that are here send two of their people to the open cargo door: with a hose each, or with extinguishers where no hose gets to."""
        e, f = self.e, self.below()
        if not f or f.level < 0.25 or e.clock < f.again or e.evac.on and e.evac.left:           # everybody off first
            return
        f.again = e.clock + 3.0
        trucks = [u for u in e.around if u.spec.get("fire") and not u.hidden and not u.moving]
        if not trucks:
            return
        if not e.craft.bay:
            shut = bool(doorset.holds(e.craft))
            why = "engines" if e.ac["engines"] else "shut" if shut else "none"
            if f.key == "hold" and why not in f.asked:
                f.asked.add(why)
                e.note({"engines": "Fire in the hold: the firefighters can go to it once the engines are off", "shut": "Fire in the hold: open a cargo door, then the firefighters can get at it",
                        "none": "Fire in the hold: no cargo door is known on this aircraft. Send the firefighters on board"}[why], "warn")
            return
        team, u = e.lines.team("hold"), e.hoses.get("hold")
        if len(team) >= 2 or e.lines.fight(f, bool(team or u and not u.moving)) or team or u:
            return
        if any(x not in e.hoses.values() and not e.lines.busy(x) for x in trucks) and not e.hose("hold"):         # none stands close enough: one of them drives there
            e.lines.fight(f)

    def hold_now(self):
        """For the panel: where the firefighters can work, or whether a cargo door has to be opened first."""
        e, c, f = self.e, self.e.craft, self.below()
        if not f:
            return None
        return {"door": "open" if c.bay else "shut" if doorset.holds(c) else "none", "fwd": c.bay and round(c.bay[0], 1), "right": c.bay and round(c.bay[1], 1)}

    def light_at(self, p, name, size, kind="flames", event=None):
        """Somewhere on the airport."""
        self.all["spot"] = Fire("spot", name, size, kind, (float(p[0]), float(p[1])), event)
        self.make_room(p, size)

    def put_out(self, key=None):
        """At once, without water."""
        for k in [key] if key else list(self.all):
            if k in self.all:
                self.remove(k)
                self.e.stop_water(k) if k in self.e.hoses else None

    def remove(self, key):
        for o in self.all.pop(key).objs.values():
            o.dead = True
        if not self.all:
            for o, _ in self.left:
                o.dead = True
            self.left = []

    def over(self, n, cancelled=False):
        """The story is over: what still burns goes out by itself."""
        for f in self.all.values():
            if n is not None and f.event == n and f.out is None:
                f.fades = True

    def free_ground(self, key, size):
        """Where the pool burns: behind the outer wing, but not where a vehicle stands or is going to stand."""
        e, c = self.e, self.e.craft
        f0, r0 = c.ground_spot(key)
        s = 1 if r0 > 0 else -1
        best = None
        for df in (0, -3, -6, -9, 3):
            for dr in (0, 3, -3, 6):
                f, r = f0 + df, r0 + s * dr
                if abs(r) < c.width / 2 + size / 2 + 2:
                    continue
                room = min((geo.dist(e.w(f, r), u.goal if u.moving and u.goal else u.pos) for u in e.units if not u.leaving), default=99.0)
                cost = abs(df) + abs(dr) + max(0.0, size / 2 + 8 - room) * 5
                if best is None or cost < best[0]:
                    best = (cost, (f, r))
        return best[1]

    def make_room(self, p, size):
        """Nobody keeps standing in the flames."""
        for u in self.e.units:
            if not u.leaving and not u.hidden and geo.dist(u.goal if u.moving and u.goal else u.pos, p) < size / 2 + 6 and u not in self.e.hoses.values():
                self.e.move_aside(u, "Moving away from the fire", [p])

    # ------------------------------------------------ stories
    def follow(self, a):
        """a: the open event, or None. A story with flames lights them, once."""
        e = self.e
        n = a["n"] if a and not a.get("end") else None
        if n is None or not e.config.get("flames", True) or not e.ac or not e.ac["ground"] and not e.config.get("air"):
            return
        up = not e.ac["ground"]
        if a.get("tree") in ("tugfire", "tugfail"):         # see tugfire.py
            return
        if n in self.begun:
            for f in self.all.values():
                if f.event == n and f.kind == "smoke" and a.get("trend") == "worse":        # it catches fire after all
                    f.kind = "flames"
                elif f.event == n and f.kind == "flames" and a.get("trend") == "better" and up:
                    f.kind = "smoke"
                elif f.event == n and f.kind == "inside":
                    f.want = THICK[a.get("sev", 3)]
            return
        row = next((r for r in STORIES if re.search(r[0], a["title"])), None)
        words_ = a["title"] + " " + (a.get("text") or "")
        inside = not row and a.get("sev", 1) > 1 and a.get("tree") in INSIDE and SMOKES.search(words_) and not re.search(r"(?i)\bno smoke", words_)
        if up and (inside or row and row[1] in ("spot", "gnd", "brake", "brake_l")):       # on the ground, then
            return
        self.begun.add(n)
        if inside:
            key = "hold" if a["tree"] == "hold" else "cabin"
            if self.smoke_inside(THICK[a["sev"]], INSIDE[a["tree"]], n, key):
                self.all[key].part = "front" if AHEAD.search(words_) else "rear" if AFT.search(words_) else ("front", "rear")[n % 2] if key == "hold" else "middle"
            return
        if not row or len(row) > 4 and not up:
            return
        _, place, kind, share, *_ = row
        words = a.get("words") or {}
        said = SIDE.search(a.get("text") or "")
        said = said and (said[1] or said[2]).lower()
        side = str(a.get("sided") or said or words.get("side") or ("left", "right")[n % 2])[0]
        many = len(e.craft.engines)
        eng = max(1, min(many, int(words.get("eng") or 1)))
        if said and f"ngine {eng}" not in a["text"] and many:            # "flames on the left": not the engine drawn by lot
            eng = 1 if side == "l" else many
        if place == "spot":
            a["at"] = a.get("at") or (e.pick_spot(a["spot"]) if a.get("spot") else None)
            if a["at"]:
                self.light_at(a["at"], a["title"], share, kind, n)
            return
        key = {"brake": "brake_" + side, "gnd": "gnd_" + side, "leak": "leak_" + side, "eng": f"eng_{eng}"}.get(place, place)
        self.light(key, kind, share, n)

    # ------------------------------------------------ every frame
    def place(self, f):
        """(world point, height, heading the flames lean to)."""
        e = self.e
        if f.kind == "inside":
            return None
        if f.at:
            return f.at, getattr(f, "rise", 0.0), e.wind_to
        t = e.craft.targets().get(f.key)
        if not t:
            return None
        fwd, right, h = e.craft.fire_base(f.key)
        back = e.gs > 8 or f.key == "apu" or f.key.startswith("eng")
        return e.w(fwd, right), h, (e.hdg + 180) % 360 if back else e.wind_to

    def watered(self, f):
        """Is somebody's water on it right now?"""
        e = self.e
        if f.at:
            return any(u.jet and not u.jet.dead and u.scene and geo.dist(u.scene["at"], f.at) < 6 for u in e.fleet)
        u = e.hoses.get(f.key)
        return bool(u and u.jet and not u.jet.dead) or e.lines.power(f) > 0

    def effort(self, f):
        """How much is done against a fire: 1 is the cannon of one truck. The hands help it, or do it alone."""
        u, hands = self.e.hoses.get(f.key), self.e.lines.power(f)
        return 1.0 + 0.4 * hands if f.at or u and u.jet else max(0.2, hands)

    def rest(self, key=None):
        """The pilot turned the water off: nobody starts again by himself for a while."""
        for f in self.all.values():
            if key in (None, f.key):
                f.again = self.e.clock + 90.0

    def send(self, key):
        """The pilot wants firefighters at this very fire, whoever is here or not (user, 2026-12-30)."""
        e, f = self.e, self.all.get(key)
        if not f or f.out is not None:
            return e.note("Nothing burns there any more", "warn")
        if not e.ac["ground"] or not e.airport:
            return e.note("Only on the ground", "warn")
        if key == "cabin":
            return e.medical_start(0, "walk", "board")
        f.again, f.first = 0.0, True
        trucks = [u for u in e.around if u.spec.get("fire")]
        name = f.name[:1].lower() + f.name[1:] if not f.name.startswith("APU") else f.name
        if [u for u in trucks if not u.moving and not u.hidden] and e.stopped:
            return self.into_hold() if key == "hold" else e.hose(key, True)
        if not trucks:
            e.more({"where": "now", "units": {"crash": 2}})
        e.note(f"Firefighters are on their way: {name}" + ("" if e.stopped else ". They start once you have stopped"))

    def attack(self):
        """Fire trucks that are here and free go to work by themselves."""
        e = self.e
        if not e.stopped or e.salute or not e.mission or e.mission["phase"] == "leaving":
            return
        for f in sorted(self.all.values(), key=lambda f: (f.key in e.hoses) + len(e.lines.team(f.key)) - getattr(f, "first", False)):          # first where nobody is yet
            if f.out is None and not f.at and not f.fades and f.kind != "inside" and f.level > 0.25 and e.clock > f.again and f.covered is None \
                    and not (f.kind == "smoke" and f.key.startswith("brake")):            # brakes that only smoke cool down by themselves
                f.again = e.clock + 6.0
                if f.truck and f.key not in e.hoses and f.truck in e.around and e.lines.busy(f.truck) and not f.truck.moving:           # it comes as soon as its people are back
                    f.again = e.clock + 1.0
                    continue
                f.truck = None
                if f.key in e.hoses:                    # a small one: somebody with an extinguisher helps
                    if hot(f.key) and not any(not x.outlet for x in e.lines.team(f.key)) and e.lines.fight(f):
                        return
                elif any(u.spec.get("fire") and not u.hidden and not u.moving and u not in e.hoses.values() and not e.lines.busy(u) for u in e.around):
                    e.hose(f.key)
                    return
                else:                                   # all the trucks are busy
                    team = e.lines.team(f.key)
                    free = [u for u in e.around if u.spec.get("fire") and not u.hidden and not u.moving and u not in e.hoses.values() and all(x.key == f.key or x.stage == "back" for x in e.lines.all if x.u is u)]
                    if free and team and f.size >= 1.6 and f.level > 0.4 and e.lines.power(f) < 0.6:          # one of them has only its people at this fire, and they get nowhere
                        f.truck = free[0]
                        e.lines.recall(f.truck)
                        return
                    if len(team) < (1 if f.size < 1.6 else 3) and e.lines.fight(f):
                        return
        self.into_hold()

    def tick(self, dt):
        e = self.e
        self.doorway()
        if not self.all:
            return
        if not e.ac or not e.ac["ground"] and not e.config.get("air"):
            if self.on_board():
                self.begun = set()              # it is still on board when the aircraft lands again
            self.put_out()
            return
        for row in list(self.left):
            row[1] -= dt
            if row[1] <= 0:
                row[0].dead = True
                self.left.remove(row)
        if not e.ac["ground"]:
            self.fly(dt)
            return
        self.was = None
        if dt > 0:
            self.attack()
        black = sorted((f for f in self.all.values() if f.out is None and f.kind not in ("fuel", "inside")), key=lambda f: (f.kind != "smoke", not f.key.startswith("eng"), -f.size))[:self.e.most(SMOKY)]
        for f in list(self.all.values()):
            if f.kind == "inside":
                self.inside(f, dt)
                continue
            where = self.place(f)
            if where is None:                       # another aircraft was loaded
                self.remove(f.key)
                continue
            f.wet = self.watered(f)
            for k in [k for k in f.objs if k.startswith("behind")]:         # it has landed
                f.objs.pop(k).dead = True
            if f.kind == "fuel":
                self.leak(f, where, dt)
                continue
            if f.wet and (f.at and f.kind == "flames" or self.foams(f.key) and f.key.startswith("gnd")):
                f.foam = min(1.0, f.foam + dt / 16.0)
            if f.wet and e.ac["ground"] and f.out is None:
                e.wet.pour(where[0], f.size, dt)
            if f.out is not None:
                f.out += dt
                f.steam = max(0.0, min(f.steam, (28.0 - f.out) / 14.0))
                if f.soaked > 0 and f.out > f.soaked:
                    f.soaked = 0.0
                    if f.at:
                        for u in e.fleet:
                            if u.scene and geo.dist(u.scene["at"], f.at) < 6 and u.jet:
                                u.jet.dead, u.jet = True, None
                                u.aim()
                                u.label = "At the scene: " + u.scene["what"]
                    elif f.key in e.hoses:
                        e.stop_water(f.key)
                if f.out > (DRIES[1] if f.foam > 0.05 else 28.0):
                    self.remove(f.key)
                    continue
            elif f.fades:
                f.level -= dt / 9.0
            elif f.wet:                             # a hose from close by helps
                f.level -= dt / drowns(f) * (0.6 + 0.9 * (1 - f.level)) * self.effort(f)            # it holds on at first and gives in at the end
                f.steam = min(1.0, f.steam + dt / 6.0)
            else:
                f.level = min(1.0, f.level + dt / GROWS)
                f.steam = max(0.0, f.steam - dt / 8.0)
            if f.out is None and f.level <= 0.03:
                f.level, f.out, f.soaked = 0.0, 0.0, 6.0
                if not f.fades:
                    e.note(f"The fire is out: {f.name[:1].lower() + f.name[1:] if not f.name.startswith('APU') else f.name}")
            self.show(f, *where, f in black)

    def inside(self, f, dt):
        """Smoke on board comes out under the top edge of every open door and rises along the fuselage. Once the fire is out it thins, sooner with open doors."""
        e = self.e
        if f.out is not None:
            f.out += dt
        elif f.fades:
            f.out = 0.0
        help_ = e.lines.power(f) if e.craft.bay and self.below(6.0) is f else 0.0
        f.wet = help_ > 0
        f.steam = max(0.0, min(1.0, f.steam + (dt / 5.0 if f.wet else -dt / 8.0)))
        if f.wet and f.out is None:
            f.soak += dt * help_ / SOAKS
            if f.soak >= 1.0:
                f.out, f.soak = 0.0, 0.0
                e.note("The fire in the hold is out" if f.key == "hold" else "The fire on the main deck is out")
        goal = f.want * (1.0 - 0.6 * f.soak) if f.out is None else 0.0
        pace = 12.0 if goal > f.level else 40.0 if any(d[0] > 0.3 for d in f.doors.values()) else 80.0
        f.level += max(-dt / pace, min(dt / pace, goal - f.level))
        if f.out is not None and f.level <= 0.02:
            self.remove(f.key)
            return
        now = e.open_doors()
        for k, place in now.items():
            f.doors.setdefault(k, [0.0, place])[1] = place
        for k, d in list(f.doors.items()):
            d[0] = max(0.0, min(1.0, d[0] + (dt / 2.5 if k in now else -dt / 3.0)))
            if d[0] <= 0.0:
                del f.doors[k]
        other = self.all.get("hold" if f.key == "cabin" else "cabin")

        def mine(cargo):
            """Smoke from both: at each door only the thicker one."""
            a = f.vents[cargo] * f.level, f.key == "cabin"
            return f.vents[cargo] > 0 and (not other or a > (other.vents[cargo] * other.level, not a[1]))
        most = sorted((k for k in f.doors if mine(f.doors[k][1][3])), key=lambda k: (-f.vents[f.doors[k][1][3]], -f.doors[k][0]))[:2 if other else DOORS]
        within = e.cabin.smoke() if f.vents[0] > 0 and (f.key == "cabin" or not other) else []          # and a little of it in the cabin itself
        for k in set(f.objs) - set(most) - {q[0] for q in within} - {"steam"}:
            f.objs.pop(k).dead = True
        for k, p, h, level, along in within:
            self.put(f, k, "MX Smoke Cabin", p, h, along, 99.0 * min(1.0, f.level * f.vents[0]) * (1.0 if k == "in 0" else 0.8))
            if k in f.objs:
                f.objs[k].alt = level
        for k in most:
            how, (fwd, right, sill, cargo) = f.doors[k]
            side = 1 if right > 0 else -1
            out = (e.hdg + 90 * side) % 360
            lean = e.wind_to if abs(geo.turn(out, e.wind_to)) < 80 else out          # never into the fuselage
            self.put(f, k, "MX Smoke Grey " + ("180" if cargo else "110"), e.w(fwd, right + 0.35 * side), sill + (1.6 if cargo else 1.35), lean, 99.0 * how * min(1.0, f.level * f.vents[cargo]))
        if e.craft.bay and f.steam > 0:
            fwd, right, h = e.craft.bay
            self.put(f, "steam", f"MX Steam {round(min(self.widths, key=lambda w: abs(w - 1.2)) * 100)}", e.w(fwd, right), h + 0.3, (e.hdg + math.copysign(90, right)) % 360, 80.0 * f.steam)
        elif "steam" in f.objs:
            f.objs.pop("steam").dead = True

    def leak(self, f, where, dt):
        """Fuel runs out of a wing. The puddle grows; foam covers it; then the leak is closed, by the hazmat crew if they are here."""
        e, (p, h, lean) = self.e, where
        if f.pool and geo.dist(f.pool, p) > 3.0:            # the aircraft rolls on: this puddle stays behind
            for k in ("puddle", "foam"):
                if k in f.objs:
                    self.left.append([f.objs.pop(k), 60.0])
            f.pool, f.level, f.foam, f.covered, f.team = None, 0.0, 0.0, None, None
        if e.gs < 0.5 and f.pool is None and f.out is None:
            f.pool, f.level = p, 0.12
        f.flow = min(1.0, f.flow + dt / 2.0) if f.out is None else max(0.0, f.flow - dt / 4.0)
        rest = 1.0
        if f.out is not None:
            f.out += dt
            rest = 1.0 - max(0.0, f.out - DRIES[0]) / (DRIES[1] - DRIES[0])
            if rest <= 0.03:
                self.remove(f.key)
                return
        elif f.fades:
            f.out = 0.0
        elif f.pool:
            f.level = min(1.0, f.level + dt / SPREADS * (1.0 if f.foam < 0.5 else 0.3))
            if f.wet:
                f.foam = min(1.0, f.foam + dt / COVERS * self.effort(f))
            here = [u for u in e.around if u.kind == "hazmat" and not u.moving and not u.hidden and any(not q.prop for q in u.crew)]
            alone = here and f.key not in e.hoses and not any(u.spec.get("fire") for u in e.around)         # nobody brings foam
            if f.covered is None and (f.foam >= 1.0 or alone):
                f.covered = 0.0
                if f.foam >= 1.0:
                    e.note(f"Foam covers the fuel: {f.name[:1].lower() + f.name[1:]}")
                    e.after(4.0, lambda: f.key in e.hoses and self.all.get(f.key) is f and e.stop_water(f.key))
            if f.covered is not None:
                f.covered += dt
                if f.team is None and here and not e.ac["engines"] and self.all.get(f.key) is f:
                    self.close_it(f, min(here, key=lambda u: geo.dist(u.pos, f.pool)))
                if f.covered > f.closes:
                    f.out = 0.0
                    e.note(("The hazmat crew has closed the leak: " if f.team else "The leak is closed: ") + f.name[:1].lower() + f.name[1:])
        near = next((w for w in self.puddles if w >= f.size - 0.05), self.puddles[-1])
        wide = next((w for w in self.blankets if w >= f.size * 1.15 - 0.05), self.blankets[-1])
        self.put(f, "stream", "MX Fuel Stream", p, h, 0.0, 99.0 * f.flow)
        self.put(f, "puddle", f"MX Fuel Puddle {near}", f.pool, 0.035, 0.0, 99.0 * f.size / near * f.level ** 0.5 * rest ** 0.5)
        self.put(f, "foam", f"MX Foam Blanket {wide}", f.pool, 0.045, 40.0, 99.0 * min(1.0, f.size * 1.15 / wide) * f.foam ** 0.6 * f.level ** 0.4 * rest ** 0.5)

    def close_it(self, f, u):
        """The hazmat crew walks up to the edge of the foam and works there. The engines are off: only the fuselage, the engines and the wheels are in the way."""
        e, c = self.e, self.e.craft
        f.team, longest = u, 0.0
        solid = [c.hull[0], *c.hull[3:]]

        def open_way(pts):
            for a, b in zip(pts, pts[1:]):
                n = max(4, int(geo.dist(a, b) / 1.5))
                for k in range(1, n + 1):
                    x = geo.lerp(a, b, k / n)
                    if any(geo.poly_dist(x, h) < 0.8 for h in solid) or any(geo.dist(x, w[1:]) < 1.3 for w in c.legs.values()):
                        return False
            return True
        for i, q in enumerate(q for q in u.crew if not q.prop):
            at, best = e.l(q.obj.pos), None
            for via in ([], [(c.tail - 3, 0.0)], [(c.nose + 4, 0.0)]):          # straight there, or around the tail or the nose
                came = e.w(*(via[-1] if via else at))
                for a in (14 - 28 * i, 40 - 80 * i, 70 - 140 * i, 100 - 200 * i, 28 * i - 14, 80 * i - 40, 140 * i - 70):
                    to = e.l(geo.step(f.pool, geo.heading(f.pool, came) + a, f.size / 2 * f.level ** 0.5 + 0.5))
                    way = [at, *via, to]
                    if open_way(way):
                        long = sum(geo.dist(a, b) for a, b in zip(way, way[1:]))
                        if best is None or long < best[0]:
                            best = long, way[1:]
                        break
            if best:
                q.go([e.w(*x) for x in best[1]])
                q.face = geo.heading(e.w(*best[1][-1]), f.pool)
                longest = max(longest, best[0] / q.speed)
        f.closes = f.covered + longest + 30.0

    def put(self, f, k, title, p, h, hdg, state):
        """One object of a fire: there while its state is more than nothing."""
        o = f.objs.get(k)
        if state <= 2.0 or p is None:
            if o:
                o.dead = True
                del f.objs[k]
            return
        if o is None:
            o = f.objs[k] = self.e.effect(title, p, hdg, h)
        o.pos, o.h, o.state = p, h, round(min(99.0, state) * 2) / 2

    def fly(self, dt):
        """In the air the simulator offers no way to fix anything to an aircraft: every picture, each part is put where the aircraft will be when that
        picture is drawn. Whether that is close enough depends on how evenly the simulator runs."""
        e = self.e
        ac, c = e.ac, e.craft
        if dt > 0:
            if self.was and geo.dist(self.was, e.pos) < 400 * dt + 20:
                v = ((e.pos[0] - self.was[0]) / dt, (e.pos[1] - self.was[1]) / dt)
                k = min(1.0, dt * 6)
                self.speed = tuple(a + (b - a) * k for a, b in zip(self.speed, v)) if math.hypot(*self.speed) > 1 else v
            self.beat += (min(0.1, dt) - self.beat) * 0.1
            self.was = e.pos
        lead = self.beat * float(e.config.get("air_lead", 1.0))
        at = (e.pos[0] + self.speed[0] * lead, e.pos[1] + self.speed[1] * lead)
        fast, climb = max(1.0, math.hypot(*self.speed)), ac.get("vs", 0.0) * 0.00508
        track = math.degrees(math.atan2(*self.speed)) % 360 if fast > 20 else e.hdg
        up, roll, base = math.radians(ac.get("pitch", 0.0)), math.radians(-ac.get("bank", 0.0)), c.datum()       # roll: right side down
        for f in list(self.all.values()):
            if f.kind == "inside":              # the doors are closed up here
                for k in list(f.objs):
                    f.objs.pop(k).dead = True
                continue
            if hot(f.key) or f.at or f.key.startswith("gnd"):
                self.remove(f.key)
                continue
            if f.out is not None or f.fades:
                f.level -= dt / 6.0
                if f.level <= 0.03:
                    self.remove(f.key)
                    continue
            else:
                f.level = min(1.0, f.level + dt / 8.0)
            for k in [k for k in f.objs if not k.startswith("behind")]:
                f.objs.pop(k).dead = True
            fwd, right, h = c.fire_base(f.key)
            z = h - base
            flat, high = z * math.sin(roll) + right * math.cos(roll), z * math.cos(roll) - right * math.sin(roll)
            ahead, high = fwd * math.cos(up) - high * math.sin(up), fwd * math.sin(up) + high * math.cos(up)
            p = geo.to_world(at, e.hdg, ahead, flat)
            state = 99.0 * f.level * (min(1.0, max(0.35, f.size / 3.0)) if f.kind != "fuel" else 1.0)
            for k, title, on in (("behind_fuel", "MX Behind Fuel", f.kind == "fuel"), ("behind_smoke", "MX Behind Smoke", f.kind != "fuel"), ("behind_flames", "MX Behind Flames", f.kind == "flames")):
                self.put(f, k, title, p, 0.0, track, state if on else 0.0)
                if k in f.objs:
                    o = f.objs[k]
                    o.hdg, o.pitch, o.alt = track, -math.degrees(math.atan2(climb, fast)), (ac.get("alt") or 0.0) + (high + climb * lead) * 3.28084

    def show(self, f, p, h, lean, black=True):
        small = 0.5 if hot(f.key) else 1.0                  # a brake: small flames, and wide grey smoke over them
        high = f.size * small * (1.45 if f.size * small > 1 else 1.25)
        want = {"flames": f.level if f.kind == "flames" and f.out is None else 0.0,
                "smoke": (f.level ** 0.7 if f.kind == "flames" else min(1.0, f.level * 1.6)) * (1.0 - 0.55 * f.steam) if f.out is None and black else 0.0,       # water makes steam of it
                "steam": f.steam}
        if hot(f.key):
            want["grey"] = min(1.0, want.pop("smoke") * 1.25)
        engine = f.key.startswith("eng")
        out = self.e.craft.outlet(int(f.key[4:]) - 1) if engine else None
        for kind, level in want.items():
            o = f.objs.get(kind)
            if level <= 0.02:
                if o:
                    o.dead = True
                    del f.objs[kind]
                continue
            size = f.size * (1.3 if kind == "steam" else 1.6 if kind == "grey" else small)
            names, there = (BACKWARDS, self.backs) if engine and kind in BACKWARDS else (TITLES, self.haze if kind == "grey" else self.widths)
            w = next((x for x in there if x >= size - 0.02), there[-1])
            if o is None:
                o = f.objs[kind] = self.e.effect(f"{names[kind]} {round(w * 100)}", p, lean)
            o.state = round(min(99.0, 99.0 * level * min(1.0, size / w)) * 2) / 2
            o.pos, o.hdg = p, (o.hdg + max(-2.0, min(2.0, geo.turn(o.hdg, lean)))) % 360
            o.h = h + (high * 0.40 * level if kind in ("smoke", "grey") and f.kind == "flames" else 0.0)
            if out and kind == "smoke":                     # out of the end of the engine
                o.pos, o.h = self.e.w(*out[:2]), out[2]
        rest = 1.0 - max(0.0, (f.out or 0.0) - DRIES[0]) / (DRIES[1] - DRIES[0])
        big, small_ = self.blankets[-1], self.blankets[0]          # wider than what burns, or it would be hidden under it; and patches around it, one after the other, as it runs off
        across = min(big, f.size * 2.2 + 2.0)
        self.put(f, "foam", f"MX Foam Blanket {big}", p, 0.07, 40.0, 99.0 * across / big * f.foam ** 0.6 * max(0.0, rest) ** 0.5)
        for i in range(4):
            much = max(0.0, min(1.0, f.foam * 2.2 - 0.35 - 0.25 * i))
            self.put(f, f"foam{i}", f"MX Foam Blanket {small_}", geo.step(p, 40.0 + 97.0 * i, across * (0.52 + 0.07 * (i % 2))), 0.075 + 0.005 * i, 70.0 * i, 99.0 * (0.75 - 0.12 * (i % 3)) * much ** 0.6 * max(0.0, rest) ** 0.5)

    def objects(self):
        return [o for f in self.all.values() for o in f.objs.values()] + [o for o, _ in self.left]

    def sounds(self):
        return [(f"f{o.id}", "flames", "flames", o.pos, (0.0, 0.0), 1.12 - 0.05 * f.size) for f in self.all.values() for k, o in f.objs.items() if k == "flames"]

    def discs(self):
        """Ground that vehicles keep off: (point, radius)."""
        out = []
        for f in self.all.values():
            if f.out is None and (f.at or f.key.startswith(("gnd", "leak"))):
                p = self.place(f)
                if p:
                    out.append((f.pool or p[0], f.size / 2 + 2.5))
        return out

    def snapshot(self):
        return {k: {"name": f.name, "level": round(f.level, 2), "wet": f.wet, "out": f.out is not None, "kind": f.kind, "foam": self.foams(k), "mine": f.event is None, "called": bool(getattr(f, "first", False) and f.out is None and any(u.spec.get("fire") for u in self.e.around)),
                    **({"thick": f.want >= HEAVY, "part": f.part} if f.kind == "inside" else {})} for k, f in self.all.items()}
