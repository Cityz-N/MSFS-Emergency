"""What the pilot puts somewhere himself, with a tap on the map (user, 2026-12-29: "we could just use the map to display any asset"): roadworks, barriers, a broken-down van, an aircraft, the crosses of a
closed runway, and the edge lights of a runway that go out. It belongs to no story, stays until he takes it away, and the stories and our vehicles keep clear of it.

The water salute is placed on the map too, but it is the engine's own one, see Engine.salute_water."""
from __future__ import annotations

import logging
import math
import threading

import crossing
import darkness
import geo
import roadworks
import strangers
from hazards import Fire
from people import Obj

log = logging.getLogger("placed")
CARS = ("crash", "engine", "ambulance", "police", "command", "hazmat", "ops", "engineer", "bus", "tv", "stairs", "tug")       # a parked vehicle is "car-" and one of these
CAR_NAMES = {"crash": "Airport fire truck", "engine": "City fire engine", "ambulance": "Ambulance", "police": "Police car", "command": "Command car", "hazmat": "Hazmat truck", "ops": "Airport ops",
             "engineer": "Service van", "bus": "Passenger bus", "tv": "TV van", "stairs": "Mobile stairs", "tug": "Tug"}
KINDS = {"works": "Roadworks", "small": "Small repair", "barriers": "Barriers", "van": "Broken-down van", "airliner": "Airliner", "bizjet": "Business jet", "prop": "Light aircraft",
         "closed": "Closed runway", "dark": "Runway lights out", "fire": "Fire", "smoke": "Smoke", "fuel": "Fuel or oil", "runner": "Running passenger", "bag": "Suitcase", **{"car-" + k: v for k, v in CAR_NAMES.items()}}
STRIP = {"closed", "dark"}                                  # for a whole runway: wherever it is tapped
MOST, PLANES = 20, 4                                        # how many things at once, and how many of them aircraft: each one costs the simulator a lot
ON, NEAR_LINE = 14.0, 120.0                                 # metres from a taxiway: on it, and still turned like it
ROOM = {"works": 30.0, "small": 30.0, "barriers": 14.0, "van": 12.0, "airliner": 34.0, "bizjet": 18.0, "prop": 12.0, "fire": 9.0, "smoke": 6.0, "fuel": 1.0, "runner": 20.0, "bag": 2.0}          # metres from the pilot's aircraft to its middle
HALF = {"works": 18.0, "small": 14.0, "barriers": 9.0, "van": 5.0, "airliner": 18.0, "bizjet": 10.0, "prop": 6.0, "fire": 4.0, "bag": 1.0}
CAR = 5.0                                                   # the same for a vehicle
# who comes with one press: what they are told, the vehicles, is there something to put out
HELP = {"fire": ("the fire", {"crash": 2}, True), "smoke": ("the smoke", {"crash": 2}, True), "fuel": ("the fuel on the ground", {"hazmat": 1, "crash": 1}, False), "bag": ("the lost suitcase", {"ops": 1}, False)}
NEARBY = 4000.0                                             # metres: a parked vehicle that is no farther away comes before one from the depot
TAIL = 80.0                                                 # metres of straight path behind an aircraft, for its main wheels
ENDS_IN = 12000.0                                           # metres: that far away one that has taken off is gone


class Thing:
    """turned: can the pilot turn it?"""
    turned = True

    def __init__(self, e, kind, p, hdg):
        self.e, self.kind, self.spot, self.hdg, self.dead, self.name = e, kind, p, hdg % 360, False, KINDS[kind]
        self.rows = []
        self.make()

    def w(self, f, r):
        return geo.to_world(self.spot, self.hdg, f, r)

    def make(self):
        if self.kind == "van":
            self.rows = [Obj("MX Service Van", self.spot, self.hdg)] + [Obj("MX Works Cone", self.w(f, r), self.hdg) for f, r in ((-6.5, -1.6), (-6.5, 1.6), (6.0, 0.0))]
        else:
            self.rows = [Obj("MX Works Barrier", self.w(0.0, -7.5 + 3.0 * i), self.hdg) for i in range(6)] + [Obj("MX Works Cone", self.w(0.0, r), self.hdg) for r in (-10.0, 10.0)]

    live = True                                             # is it cheap to turn, so that it follows the slider?

    def turn(self, to):
        """To that heading: the same things, moved round the middle."""
        by, self.hdg = geo.turn(self.hdg, to), to % 360
        a = math.radians(by)
        for o in self.objects():
            x, y = o.pos[0] - self.spot[0], o.pos[1] - self.spot[1]
            o.pos, o.hdg = (self.spot[0] + x * math.cos(a) + y * math.sin(a), self.spot[1] - x * math.sin(a) + y * math.cos(a)), (o.hdg + by) % 360

    def take_away(self):
        for o in self.objects():
            o.dead = True
        self.rows = []

    def tick(self, dt):
        pass

    def more(self):
        """For the panel: what else can be done with it."""
        return {}

    def planes(self):
        return []

    def objects(self):
        return [o for o in self.rows if not o.dead]

    def discs(self):
        return [(self.spot, HALF[self.kind])] if self.kind in HALF else []

    def touched(self):
        """The pilot rolls into it: before anything touches it is gone."""
        e = self.e
        return e.gs > 0.3 and geo.dist(self.spot, e.pos) < 90.0 and any(e.craft.clearance(e.l(o.pos)) < 1.0 for o in self.objects())


class Works(Thing):
    """Roadworks, large or small. On a runway with the lit crosses."""

    def __init__(self, e, kind, p, hdg, strip=None):
        self.strip = strip
        super().__init__(e, kind, p, hdg)
        if strip:
            self.name, self.turned = f"Roadworks on runway {strip.name}", False

    def make(self):
        q, p, h = roadworks.Roadworks(self.e), self.spot, self.hdg
        q.kind, q.show, q.strip = "small" if self.kind == "small" else "big", "rwyworks" if self.strip else "works", self.strip
        q.spot, q.hdg, q.way, q.exit = p, h, geo.Path([geo.step(p, h, -60.0), geo.step(p, h, 60.0)]), [geo.step(p, h, x) for x in range(24, 200, 8)]
        q.begin()
        self.site = q

    live = False

    def turn(self, to):
        self.hdg = to % 360
        self.site.clear_all()
        self.make()

    def tick(self, dt):
        self.site.tick(dt)
        self.dead = not self.site.phase

    def objects(self):
        return self.site.objects()

    def take_away(self):
        self.site.clear_all()

    def discs(self):
        return self.site.discs()

    def touched(self):
        return False                                        # it looks after that itself


_route_slots = threading.BoundedSemaphore(PLANES)


from placed_air import Aircraft, strangers_ways






class Closed(Thing):
    """A lit cross at each end of a runway."""
    turned = False

    def __init__(self, e, kind, strip):
        self.strip = strip
        super().__init__(e, kind, geo.step(strip.threshold, strip.heading, strip.length / 2), strip.heading)
        self.name = f"Runway {strip.name} closed"

    def make(self):
        r, e = self.strip, self.e
        self.rows = [Obj("MX Works Cross", p, h % 360) for x, h in ((roadworks.ENDS, r.heading + 180), (r.length - roadworks.ENDS, r.heading)) for p in [geo.step(r.threshold, r.heading, x)] if e.craft.clearance(e.l(p)) > 25.0]
        self.rows += [Obj("MX Works X", geo.step(r.threshold, r.heading, a), r.heading) for a in roadworks.marks(e, r)]

    def discs(self):
        return [(o.pos, 6.0) for o in self.objects() if o.title.endswith("Cross")]

    def touched(self):
        e = self.e
        for o in self.objects():                            # only the one that he comes too close to
            if o.title.endswith("Cross") and e.gs > 0.3 and (e.ac["ground"] or e.ac.get("agl", 1e9) < 250) and geo.dist(o.pos, e.pos) < 150.0 and e.craft.clearance(e.l(o.pos)) < 14.0:
                o.dead = True
        return not self.objects()


class Dark(Thing):
    """The edge lights of a runway go out, and come back on when he takes it away."""
    turned = False

    def __init__(self, e, kind, strip):
        self.strip = strip
        super().__init__(e, kind, geo.step(strip.threshold, strip.heading, strip.length / 2), strip.heading)
        self.name = f"Lights of runway {strip.name} out"

    def make(self):
        self.lights = darkness.Darkness(self.e)
        self.lights.by_hand(self.strip)

    def tick(self, dt):
        self.lights.tick(dt)
        self.dead = not self.lights.phase or self.lights.phase == "no"

    def objects(self):
        return self.lights.objects()

    def take_away(self):
        self.lights.clear_all()

    def discs(self):
        return []

    def touched(self):
        return False


class Blaze(Thing):
    """A fire or smoke somewhere on the ground. It is one of the engine's own fires (hazards.py), so everybody who puts out fires can put it out."""
    turned = False
    count = 0

    def make(self):
        e = self.e
        Blaze.count += 1
        self.key = f"put{Blaze.count}"
        e.fires.all[self.key] = Fire(self.key, "Fire on the ground" if self.kind == "fire" else "Smoke on the ground", 3.0, "flames" if self.kind == "fire" else "smoke", (float(self.spot[0]), float(self.spot[1])))
        e.fires.make_room(self.spot, 3.0)

    def tick(self, dt):
        self.dead = self.key not in self.e.fires.all

    def take_away(self):
        if self.key in self.e.fires.all:
            self.e.fires.remove(self.key)

    def objects(self):
        return []                                           # the engine gives them to the simulator

    def touched(self):
        return False

    def more(self):
        f = self.e.fires.all.get(self.key)
        return {"does": "" if not f else "out" if f.out is not None else "being put out" if f.wet else ""}


class Puddle(Thing):
    """Fuel or oil on the ground. Wheels may roll through it."""
    turned = False

    def make(self):
        self.rows = [Obj("MX Fuel Puddle 8", self.spot, 0.0, 0.035, 55.0)]

    def touched(self):
        return False


class Bag(Thing):
    def make(self):
        self.rows = [Obj("MX Suitcase", self.spot, self.hdg, 0.0, float(self.e.rng.randrange(5)))]


class Runner(Thing):
    """A passenger who runs over the apron, see tarmac.py."""
    turned = False

    def make(self):
        self.ok = self.e.tarmac.place(self.spot)

    def tick(self, dt):
        t = self.e.tarmac
        self.dead = not self.ok or t.phase in (None, "gone", "no") or t.by_hand is not self.ok
        if t.now:
            self.spot = t.now.obj.pos
        elif t.phase == "no":
            self.e.note("There is no room for a passenger there", "warn")

    def take_away(self):
        t = self.e.tarmac
        if self.ok and t.by_hand is self.ok and t.phase not in (None, "gone", "no"):
            t.vanish("gone")

    def discs(self):
        return []

    def touched(self):
        return False

    def more(self):
        return {"does": {"hunted": "the police is after him", "stopped": "has stopped", "held": "is held", "led": "is led away"}.get(self.e.tarmac.phase, "")}


class Car(Thing):
    """A vehicle that waits where the pilot has put it. Whenever one of its kind is needed close by, this one comes first (user, 2026-12-30: "those can be used instantly if needed in an emergency")."""

    def make(self):
        from engine import KINDS as ALL, Unit
        e, self.sort = self.e, self.kind[4:]
        self.unit = None
        if self.sort == "tug":                              # drives only for the pilot's own aircraft: it starts from here, see tug.py
            self.rows = [Obj(ALL["tug"]["title"], self.spot, self.hdg)]
            self.rows[0].ahead = strangers.FORK
            return
        self.unit = Unit(self.sort, 0, self.spot, self.hdg, e.model(self.sort))
        self.unit.label = "Parked"
        self.rows = [self.unit.obj]

    def discs(self):
        q = 2.7
        return [(self.w(x, 0.0), 3.0) for x in (-q, q)]

    def more(self):
        return {"does": "ready"}


class Placed:
    def __init__(self, engine):
        self.e, self.all = engine, []

    # ------------------------------------------------ for the others
    @property
    def solid(self):
        """[(where, half its size)] of what an aircraft must not be sent through."""
        return [(q.spot, HALF[q.kind]) for q in self.all if q.kind in HALF and not (isinstance(q, Aircraft) and q.job == "fly")]

    def planes(self):
        return [p for q in self.all for p in q.planes()]

    def objects(self):
        return [o for q in self.all for o in q.objects()]

    def discs(self):
        return [d for q in self.all for d in q.discs()]

    def take(self, kind, at):
        """The parked vehicle of that kind that is the nearest to there, for whoever needs one. It is the engine's from then on."""
        best = min(((geo.dist(q.spot, at), i, q) for i, q in enumerate(self.all) if isinstance(q, Car) and q.unit and q.sort == kind and not q.unit.obj.failed), key=lambda x: x[:2], default=None)
        if not best or best[0] > NEARBY:
            return None
        self.all.remove(best[2])
        return best[2].unit

    def take_tug(self, titles, at):
        """(where, heading, title) of a tug that waits somewhere here."""
        q = min((q for q in self.all if isinstance(q, Car) and q.sort == "tug" and q.rows and q.rows[0].title in titles), key=lambda q: geo.dist(q.spot, at), default=None)
        if not q or geo.dist(q.spot, at) > NEARBY:
            return None
        self.all.remove(q)
        q.take_away()
        return q.spot, q.hdg

    @property
    def wanted(self):
        """Does MSFS 2024 have to say which aircraft it has?"""
        return any(isinstance(q, Aircraft) for q in self.all)

    # ------------------------------------------------ orders
    def line(self, p):
        """(distance, nearest point, heading) of the taxiway next to p, or None."""
        best = None
        for a, b, *_ in self.e.airport.lines:
            if min(geo.dist(a, p), geo.dist(b, p)) > NEAR_LINE + geo.dist(a, b):
                continue
            d, _, q = geo.seg_point(p, a, b)
            if d < NEAR_LINE and geo.dist(a, b) > 1.0 and (best is None or d < best[0]):
                best = d, q, geo.heading(a, b)
        return best

    def place(self, at, kind="works"):
        """Why it cannot be there, or None: it is there."""
        e = self.e
        if kind not in KINDS:
            return "Unknown"
        if not e.airport or not e.ac or e.wild or e.afloat or not e.frame:
            return "This needs an airport"
        if len(self.all) >= MOST:
            return f"{MOST} things are the most: take one away first"
        p = float(at[0]), float(at[1])
        if kind in STRIP:
            return self.on_strip(p, kind)
        if kind in strangers.SORTS and sum(isinstance(q, Aircraft) for q in self.all) >= PLANES:
            return f"{PLANES} aircraft are the most: take one away first"
        if kind in e.strangers.missing:
            return f"This simulator has no aircraft for that ({KINDS[kind].lower()})"
        car = kind.startswith("car-")
        if car and (kind[4:] in e.missing or e.wild):
            return f"There is no {KINDS[kind].lower()} on this PC yet: see Vehicles in the settings"
        half, room = CAR if car else HALF.get(kind, 0.0), 9.0 if car else ROOM[kind]
        strip, near, stand = e.airport.on_runway(p, 0.0), self.line(p), e.airport.stand_at(p)
        if strip and kind == "works":                       # across the runway, with the crosses
            along = strip.local(p)[0]
            if not 80.0 < along < strip.length - 80.0:
                return "Too close to the end of the runway"
            p, hdg = geo.step(strip.threshold, strip.heading, along), strip.heading
        elif strip:
            hdg = strip.heading
        elif kind in strangers.SORTS and stand and geo.dist(p, stand.pos) < max(12.0, stand.radius):
            p, hdg = stand.pos, stand.heading               # parked, as the stand is meant
        elif near and near[0] < ON:
            p, hdg = near[1], near[2]
        else:                                               # on the apron or beside the pavement: turned like the taxiway next to it
            hdg = near[2] if near else e.hdg
        if not kind in strangers.SORTS and kind not in ("works", "small", "barriers"):
            p = float(at[0]), float(at[1])                  # exactly where it was tapped
        if e.craft.clearance(e.l(p)) < room:
            return "Too close to your aircraft"
        if any(geo.dist(p, o) < r + half + 4.0 * bool(half) for o, r in strangers.real(e, own=True)) and half:
            return "Another aircraft is there"
        taken = self.solid + [(q.obj.pos, 20.0) for s in e.strangers.all if (q := s.plane)] + ([(e.works.spot, 18.0)] if e.works.spot else [])
        if half and any(geo.dist(p, o) < r + half for o, r in taken) or car and any(isinstance(q, Car) and geo.dist(p, q.spot) < 7.0 for q in self.all):
            return "Something is there already"
        if kind in ("fire", "smoke") and sum(f.out is None for f in e.fires.all.values()) >= 6:
            return "Enough fires: put one out first"
        if kind == "runner" and not e.tarmac.may():
            return "There is a passenger on the apron already" if e.tarmac.now else "Not now: only while you stand or taxi slowly, not on a runway"
        if kind in ("works", "small"):
            q = Works(e, kind, p, hdg, strip if kind == "works" and strip else None)
        else:
            q = (Aircraft if kind in strangers.SORTS else Car if car else {"fire": Blaze, "smoke": Blaze, "fuel": Puddle, "bag": Bag, "runner": Runner}.get(kind, Thing))(e, kind, p, hdg)
        self.all.append(q)
        return None

    def on_strip(self, p, kind):
        e = self.e
        strip = e.airport.on_runway(p, 60.0)
        if not strip:
            return "Tap a runway"
        name = e.airport.strip_name(strip)
        if any(q.kind == kind and e.airport.strip_name(q.strip) == name for q in self.all):
            return "That is done already"
        if kind == "dark" and not e.ac.get("night"):
            return "The lights can only be put out at night: black covers stand over them"
        q = (Closed if kind == "closed" else Dark)(e, kind, strip)
        if kind == "dark" and q.lights.phase == "no":
            return "This runway is too short for that"
        self.all.append(q)
        return None

    def find(self, id_):
        return next((q for q in self.all if id(q) == id_), None)

    def turn(self, id_, to, done=True):
        """From the slider: what is cheap to move follows it, the rest turns when it is let go."""
        q = self.find(id_)
        if q and q.turned and (done or q.live):
            q.turn(float(to))

    def order(self, id_, do, at=None):
        """What a thing is told to do: an aircraft taxis, takes off, stops or goes on; help is sent to a fire and the like."""
        q, e = self.find(id_), self.e
        if not q:
            return
        if isinstance(q, Aircraft):
            if do == "taxi" and at:
                q.taxi((float(at[0]), float(at[1])))
            elif do == "takeoff":
                q.depart()
            elif do in ("stop", "go"):
                q.stop(do == "stop")
        elif do == "help":
            if isinstance(q, Runner):
                return e.tarmac.hunt({"police": 4, "ops": 1}, None)
            what, want, wet = HELP[q.kind]
            if not e.ac["ground"]:
                return e.note("They can only be sent while you are on the ground", "warn")
            e.attend(q.spot, what, want, None, wet, getattr(q, "key", "spot"))
            e.note("On the way to " + what)

    def remove(self, id_=None):
        for q in list(self.all) if id_ is None else [q for q in self.all if id(q) == id_]:
            if id_ is not None and isinstance(q, Dark) and q.lights.phase == "there":
                q.lights.repair(0.5)                        # they flicker, and are back on
                continue
            q.take_away()
            q.dead = True
        self.all = [q for q in self.all if not q.dead]

    # ------------------------------------------------ every frame
    def tick(self, dt):
        if not self.all:
            return
        e = self.e
        if not e.ac or not e.airport or e.frame is None:
            return self.remove()
        for q in self.all:
            q.tick(dt)
            if not q.dead and q.touched():
                q.dead = True
            if q.dead:
                q.take_away()
        self.all = [q for q in self.all if not q.dead]

    def snapshot(self):
        out, n = [], {}
        for q in self.all:
            out.append({"id": id(q), "kind": q.kind, "what": q.name, "x": round(q.spot[0], 1), "y": round(q.spot[1], 1), "hdg": round(q.hdg) % 360, "turn": q.turned, "help": q.kind in HELP or q.kind == "runner", **q.more()})
        return out
