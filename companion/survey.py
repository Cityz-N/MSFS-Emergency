"""Something about the aircraft is not right: engineers and airport ops have a look at it.

The engineers work close to it: they crouch right beside the wheels and under the belly, look up at the flaps, the lights and the doors, shine into the
engines at the blades of the fan, and tell the pilot. Airport ops walk round it some metres away and look at the whole of it, each of them at a stretch of
their own. A big aircraft gets up to four of each. Once they are done they get in again, and those who came only for this drive home. Who has to see
the cockpit comes with stairs, like everybody else who goes on board (a job of "tech", see Engine.medical_start).

The fuselage is round: a few metres above the ground, there is room under its sides. Whoever works there goes in from beside it, and out the same way.

An order names the places: "wheels brakes flaps wing lights belly doors tail nose engine all cockpit", some of them. From the panel the pilot also says how many
people come, and changes that while they work: four fit into one vehicle. The others come once there is another one, which the pilot sends; with the first order
all the vehicles they need come at once."""
from __future__ import annotations

import heapq
import math
import re

import geo
import vehicle_access as access
import response
from people import Person

UP, DOWN, IN = 3.0, 4.0, 5.0            # how they look at something: over their heads, crouching, or bent into an engine (states of "MX Engineer", see build/crew.py)
SPIN = 40.0                             # seconds an engine that was shut down takes to stand still: nobody goes in front of it before
LONG = (9.0, 15.0)                      # seconds at each place
WAIT, GIVE_UP = 60.0, 240.0             # seconds they wait for the engines to stop, before they look at what can be reached; and before they leave it at that
KEEP = 0.25                             # metres they keep away from whatever stands there
CROUCH, HEAD = 1.3, 1.95                # as high as somebody who crouches, and somebody who stands, with some room above
REACH = 0.6                             # from their middle to what they work at, their arms stretched out
FOUR, SIX = ("B757", "B767", "A310", "A300"), ("B777",)             # wheels on one leg; every other airliner over 50 metres has four as well, the smaller ones two
AGENT = "MX Ops Agent"
FIT, PEOPLE = 4, 10                     # how many come in one vehicle; and at most, of each of the two
MANY = ((22, 2, 1), (36, 3, 2), (52, 4, 3), (999, 4, 4))            # aircraft up to so many metres long: engineers, and people of airport ops
WORDS = (("brakes", r"brake"), ("wheels", r"wheel|gear|tyre|tire|chock|landing(?! light)|hydraulic|steer"), ("flaps", r"flap|slat|aileron|spoiler"), ("lights", r"\blights\b|lamp|strobe|beacon"),
         ("fuselage", r"fuselage"), ("doors", r"\bdoor|\bseal\b|slide|window|ladder|truck|scratch|\bdent\b|pressur"), ("engine", r"\bengines?\b|blade|cowling|\boil\b"), ("tail", r"\btail|rudder|elevator|\bapu\b|auxiliary"), ("wing", r"wing|fuel|tank|\bice\b"),
         ("nose", r"\bnose\b(?! (wheel|gear))|\bprobe|speed|\btubes\b|radar|lightning|\bhail"), ("belly", r"hydraulic (leak|fluid)|belly|under the floor|panel|underneath"),
         ("cockpit", r"warning|screen|computer|battery|radio|message|controller|cockpit|\bfans\b|sunshade"))


def guess(text):
    """What to look at, from the words of a story."""
    out = [k for k, w in WORDS if re.search("(?i)" + w, text)]
    return " ".join(out[:3]) or "all"


def blades(q):
    """Is this place in front of an engine?"""
    return q[0].startswith(("Fan", "Propeller"))


def the(name):
    """'Flaps, left wing' in a sentence."""
    low = name if name.isupper() else (name[:1].lower() + name[1:]).replace("under the belly", "belly").replace(", inner part", "").replace(", outer part", "")
    return low if low[-1:].isdigit() else "the " + low


def in_the_way(p, q, solid):
    """Does the straight way from p to q lead through something, or past it closer than KEEP?"""
    f0, f1, r0, r1 = min(p[0], q[0]) - KEEP, max(p[0], q[0]) + KEEP, min(p[1], q[1]) - KEEP, max(p[1], q[1]) + KEEP
    for poly, a, b, c, d in solid:
        if a < f1 and b > f0 and c < r1 and d > r0:
            if any(geo.seg_cross(p, q, poly[i - 1], poly[i]) for i in range(len(poly))):
                return True
            if any(geo.seg_point(v, p, q)[0] < KEEP < min(geo.dist(v, p), geo.dist(v, q)) for v in poly):
                return True
    return False


def detour(a, b, solid):
    """The shortest way from a to b, a left out, round the corners of what stands between them. None: there is none."""
    if not in_the_way(a, b, solid):
        return [b]
    first = [s for s in solid if in_the_way(a, b, [s])]
    for some in (first, solid):
        nodes = [b]
        for poly, *_ in some:
            for v in poly:
                near = [(v[0] + 0.6 * math.cos(k * math.pi / 4), v[1] + 0.6 * math.sin(k * math.pi / 4)) for k in range(8)]
                q = max(near, key=lambda q: geo.poly_dist(q, poly))
                if all(geo.poly_dist(q, s[0]) > KEEP for s in solid):
                    nodes.append(q)
        heap, done = [(geo.dist(a, b), 0.0, -1, [])], set()
        while heap:
            _, far, i, way = heapq.heappop(heap)
            if i == 0:
                return way
            if i in done:
                continue
            done.add(i)
            p = nodes[i] if i > 0 else a
            for k, q in enumerate(nodes):
                if k not in done and not in_the_way(p, q, solid):
                    d = far + geo.dist(p, q)
                    heapq.heappush(heap, (d + geo.dist(q, b), d, k, [*way, q]))
    return None


class Survey:
    def __init__(self, engine):
        self.e, self.ran = engine, -99.0         # ran: when the engines were last seen running
        self.called = set()                     # vehicles that came only for this: they drive home afterwards
        self.reset()

    def reset(self):
        self.on, self.vans, self.cars, self.homing = False, [], [], []          # their vehicles, of the engineers and of airport ops; homing: [vehicle, who gets in, until when], once it is over
        self.leaves = getattr(self, "leaves", set())                # vehicles that drive away as soon as their people are in
        self.off, self.out, self.done = set(), set(), set()         # people who go back to their vehicle; vehicles whose people have got out; names of the places they have been at
        self.whole, self.cut, self.who = False, False, "both"      # all of the aircraft; and: the vehicle was called away
        self.men, self.ops, self.rounds = 2, 1, {}                      # how many; and the ops: {id: [person, places still to go to, the one they look from now, seconds left there]}
        self.todo, self.at, self.seen, self.of = [], {}, 0, 0           # places left; who is where: {id: [person, place, seconds left there, the way out from under the aircraft]}
        self.stage, self.event, self.since, self.cockpit, self.warned, self.back, self.checked = "", None, 0.0, False, False, None, 0.0

    @property
    def van(self):
        return self.vans[0] if self.vans else None

    @property
    def car(self):
        return self.cars[0] if self.cars else None

    @property
    def agents(self):
        return [p for u in self.cars for p in self.crew(u)]

    # ------------------------------------------------ the places
    def edge(self, r, share):
        """How far ahead a place on the wing is, share of its depth behind the front edge, r metres from the middle."""
        c = self.e.craft
        le, sweep, chord, tip = c.wing_le, c.wing_shape[1], c.wing_shape[2], c.wing_shape[3]
        k = max(0.0, abs(r) - c.width / 2) / max(1.0, c.span / 2 - c.width / 2)
        return le - sweep * k - (chord + (tip - chord) * k) * share

    def leg(self):
        """(half the length, half the width) of a main leg with its wheels."""
        c = self.e.craft
        if c.length < 22:
            return 0.3, 0.2
        return (2.1 if c.key in SIX else 1.4, 0.85) if c.length > 50 or c.key in FOUR + SIX else (0.55, 0.6)

    def nose_leg(self):
        return (0.3, 0.15) if self.e.craft.length < 22 else (0.45, 0.4 if self.e.craft.length > 50 else 0.3)

    def above(self, r):
        """How high the fuselage is over the ground, r metres from its middle."""
        c = self.e.craft
        w = c.width / 2
        return 99.0 if abs(r) >= w else min(d[2] for d in (*c.doors, *c.right_doors)) - 0.43 * c.width + w - math.sqrt(w * w - r * r)

    def under(self, high):
        """How close to the middle somebody that high can get under it: 0, there is room everywhere."""
        w = self.e.craft.width / 2
        return next((k * 0.05 for k in range(int(w / 0.05) + 1) if self.above(k * 0.05) >= high), w)

    def places(self, what):
        """[(name, (ahead, right), what they look at, how, where they go under the aircraft or None)]"""
        c, e, out = self.e.craft, self.e, []
        what = set(re.split(r"[\s,]+", what)) - {""}
        if "all" in what:
            what |= {"nose", "wheels", "wing", "belly", "tail", "blades"}
        w, half, (long, wide) = c.width / 2, c.span / 2, self.leg()

        def add(name, f, r, look, how):
            out.append((name, (f, r), look, how))
        word = lambda s: "left" if s < 0 else "right"
        legs = [(k, *v) for k, v in c.legs.items()]
        for k, name, f, r in legs:
            s = -1 if r < 0 else 1
            if "wheels" in what:
                at = f + (0.75 if long > 1 else 0.0)            # at the front one of several wheels
                add(name, at, r + s * (wide + REACH), (at, r), DOWN)
            if "brakes" in what:
                add("Brakes, " + name[:1].lower() + name[1:], f - long - REACH, r + 0.25 * s, (f, r + 0.25 * s), DOWN)
        if c.nose_gear is not None and what & {"wheels", "nose"}:
            add("Nose wheel", c.nose_gear, self.nose_leg()[1] + REACH, (c.nose_gear, 0.0), DOWN)
        for s in (-1, 1):
            if "flaps" in what:
                r = s * (w + (half - w) * 0.30)
                add(f"Flaps, {word(s)} wing", self.edge(r, 1.0) - 0.4, r, (self.edge(r, 0.6), r), UP)
            if "fuselage" in what:
                add(f"Fuselage, {word(s)}", c.wing_le + 2.5, s * (w + 1.5), (c.wing_le + 2.5, s * w), UP)
            if "wing" in what and ("left" not in what or s < 0) and ("right" not in what or s > 0):
                r = s * (w + (half - w) * 0.45)
                add(f"{word(s).capitalize()} wing", self.edge(r, 0.5), r, (self.edge(r, 0.0), r + s), UP)
                for part, share in (("inner", 0.25), ("outer", 0.78)):          # from ahead of the wing, up at its front edge
                    r = s * (w + (half - w) * share)
                    add(f"Leading edge, {word(s)} wing, {part} part", self.edge(r, 0.0) + 0.7, r, (self.edge(r, 0.15), r), UP)
            if "lights" in what:
                add(f"Lights, {word(s)} wing tip", self.edge(half, 0.3), s * (half + 0.8), (self.edge(half, 0.3), s * half), UP)
            if "belly" in what:
                f, tall = c.wing_te - 3.0 if s < 0 else c.wing_le + 2.5, self.above(0.5) >= HEAD
                add(f"Under the belly, {word(s)}", f, s * (0.5 if tall else self.under(CROUCH) + KEEP + 0.1), (f + 0.6 * s, 0.0), UP if tall else DOWN)
            if "tail" in what and s > 0:
                add("Tail", c.tail + 5.0, s * (w * 0.7 + 0.7), (c.tail + 2.0, 0.0), UP)
        if "nose" in what:
            add("Nose", c.nose - 2.6, -(w * 0.75 + 0.6), (c.nose - 2.2, 0.0), UP)
        if "lights" in what:
            add("Lights at the nose", c.nose - 1.6, w * 0.65 + 0.6, (c.nose - 2.0, 0.0), UP)
        if "cargo_frame" in what:
            import doorset
            holds = doorset.holds(c)
            if holds:
                _, f, r, *_ = holds[0]
                side = -1 if r < 0 else 1
                add("Cargo door frame", f, side * (max(w, abs(r)) + 1.3), (f, r), UP)
            else:
                f = c.nose - 0.70 * (c.nose - c.tail)
                add("Lower fuselage near the cargo opening", f, w + 1.4, (f, w), UP)
        if "sill" in what:
            f, r, *_ = c.rear_door() if "rear" in what else c.front_door()
            add("Panel below the door sill", f, (-1 if r < 0 else 1) * (max(w, abs(r)) + 1.3), (f, r), UP)
        if "nosegear" in what:
            if c.nose_gear is None:
                add("Forward lower fuselage", c.nose - 2, w + 1.5, (c.nose - 2, 0), UP)
            else:
                f = c.nose_gear
                add("Nose gear and attachments", f, self.nose_leg()[1] + REACH, (f, 0), DOWN)
        if "cowling" in what:
            number = next((int(n) for n in what if n.isdigit()), 0)
            for i, (f, r, h) in enumerate(c.engines, 1):
                if i == number or not 1 <= number <= len(c.engines):
                    add(f"Engine {i} cowling", f, r + (-1 if r < 0 else 1) * (c.fire_size("eng") * 0.6 + 0.8), (f, r), UP)
            if not c.engines:
                add("Engine installation", c.wing_le, w + 1.5, (c.wing_le, w), UP)
        if "doors" in what:
            for name, (f, r, *_) in (("Front door", c.front_door()), ("Rear door", c.rear_door()), ("Front right door", c.front_door(1))):
                s = -1 if r < 0 else 1
                add(name, f - 0.6, s * (abs(r) + 1.2), (f, 0.0), UP)
        if "engine" in what:
            for i, (f, r, h) in enumerate(c.engines):
                s = -1 if r < 0 else 1
                add(f"Engine {i + 1}", f + 1.0, r + s * (e.craft.fire_size("eng") * 0.6 + 0.6), (f - 0.5, r), UP)
        for i, (f, r, h) in enumerate(c.engines if what & {"engine", "blades"} else ()):
            if h < 5:                                           # the one in the fin of an MD-11: nobody gets there without a lift
                how, front = UP if h > (1.8 if c.props else 2.75) else IN, c.intake(i + 1)
                add(("Propeller" if c.props else "Fan blades") + f", engine {i + 1}" * (len(c.engines) > 1), front + (0.9 if how == UP else 0.55), r, (front - 1.0, r), how)
        good = []
        for name, at, look, how in sorted(out, key=lambda q: not blades(q)):          # the engines first: where places are too close to each other, theirs counts
            at = self.beside(at, how)
            if at and not any(geo.dist(at, g[1]) < 1.4 for g in good):
                good.append((name, at, look, how, self.way_in(at)))
        return good

    def ring(self, every=1):
        """Where airport ops look at the whole aircraft from, once round it: [((ahead, right), what they look at, how)]"""
        c, out = self.e.craft, []
        w, half, gap = c.width / 2, c.span / 2, 3.0 if c.length < 22 else 5.0
        fin = max([abs(r) for _, r in c.hull[2]] or [half * 0.35]) if len(c.hull) > 2 else half * 0.35
        side = [((c.nose + gap * 0.3, w + gap * 1.5), (c.nose - 3.0, 0.0), 0.0),
                ((self.edge(half * 0.7, 0.0) + gap + 2.0, half * 0.72), (self.edge(half * 0.5, 0.3), half * 0.5), UP),
                ((self.edge(half, 0.5), half + gap * 0.7), (c.wing_le, w), 0.0),
                ((self.edge(half * 0.7, 1.0) - gap - 2.0, half * 0.66), (self.edge(half * 0.5, 0.8), half * 0.5), UP),
                ((c.tail + 3.0, fin + gap * 0.9), (c.tail + 4.0, 0.0), UP)]
        whole = [((f, -r), (a, -b), how) for (f, r), (a, b), how in side] + [((c.tail - gap * 1.5, 0.0), (c.tail, 0.0), UP)] + side[::-1]
        for at, look, how in whole[::every]:
            at = self.beside(at, UP)
            if at:
                out.append((at, look, how))
        return out

    def way_in(self, q):
        """Where somebody goes under the fuselage to get to q: beside it, with nothing in between. None: q is not under it."""
        body, solid = self.e.craft.hull[0], self.solid(False)
        if geo.poly_dist(q, body) > 0.45:
            return None
        s = -1 if q[1] < 0 else 1
        for df in (0.0, -1.0, 1.0, -2.0, 2.0, -3.5, 3.5):
            p = next(p for p in ((q[0] + df, q[1] + s * 0.1 * k) for k in range(120)) if geo.poly_dist(p, body) > 0.75)
            if self.e.lines.room(p) > 0.4 and not in_the_way(q, p, solid):
                return p
        return None

    def beside(self, q, how):
        """The nearest place to q where somebody has room: under a low wing nobody has, and under the fuselage only who crouches, or everybody if it is high."""
        s, solid = -1 if q[1] < 0 else 1, self.solid(False)
        away = self.e.craft.nose - 1.0, s * (self.e.craft.span / 2 + 6)
        tall, body = CROUCH if how == DOWN else HEAD, self.e.craft.hull[0]

        def free(p):
            if any(geo.poly_dist(p, x[0]) <= KEEP for x in solid) or geo.poly_dist(p, body) < 0.3 and self.above(p[1]) < tall:
                return False
            p = self.way_in(p) or p
            return self.e.lines.room(p) > 0.3 and detour(p, away, solid) is not None          # and can get there
        for d in range(0, 21):
            for f, r in ((0, s), (-1, 0), (1, 0), (-0.7, 0.7 * s), (0.7, 0.7 * s)):
                p = q[0] + 0.2 * d * f, q[1] + 0.2 * d * r
                if free(p):
                    return p
        return None

    def near(self, q):
        """May somebody go there now: no engine that runs, no flames, no vehicle on that spot."""
        e = self.e
        p = e.w(*q)
        return not (e.ac["engines"] and e.engine_zone(q, True)) and all(geo.dist(p, x) > r for x, r in e.fires.discs()) \
            and not any(abs(f) < u.spec["len"] / 2 + 0.5 and abs(r) < 1.7 for u in e.units if not u.hidden and u.v < 0.6 for f, r in [geo.to_local(u.pos, u.hdg, p)])

    def kept(self, q):
        """Does a vehicle stand on that spot, or is one on its way there?"""
        e = self.e
        return any(abs(f) < u.spec["len"] / 2 + 0.8 and abs(r) < 1.9 for u in e.units if not u.hidden and not u.leaving
                   for f, r in [geo.to_local(e.place_of(u), u.goal_hdg if u.moving and u.goal else u.hdg, e.w(*q))])

    # ------------------------------------------------ orders
    def order(self, what="all", men=2, ops=1, send=False):
        """From the panel: so many engineers and so many of airport ops look at these places, from now on. Nobody at all: that is enough.
        send: with as many vehicles as they need, else only the first one comes by itself. Returns the same as start()."""
        e = self.e
        men, ops = (max(0, min(PEOPLE, int(n))) for n in (men, ops))
        if not men and not ops:
            self.stop()
            return True
        if self.on and e.stopped:
            if self.back is not None:           # they were about to leave: once more, then
                self.done, self.seen = set(), 0
            if not men and self.vans:
                for u in list(self.vans):
                    self.release(u)
                self.todo, self.at, self.done, self.cockpit = [], {}, set(), False
                self.of = len(self.ring(1 if ops > 1 else 2))
            if not ops:
                for u in list(self.cars):
                    self.release(u)
                self.rounds = {}
        come = self.start(what, self.event if self.on else None, "both" if men and ops else "engineer" if men else "ops", men, ops)
        if send and come:
            for kind, n in (("engineer", self.men if men else 0), ("ops", self.ops if ops else 0)):
                if math.ceil(n / FIT) > sum(u.kind == kind for u in e.around):
                    new = e.ensure_units({kind: math.ceil(n / FIT)}, False, self.event or 0)
                    self.called |= {u for u in new if u.kind == kind}
                    e.station(new)
        return come

    def claim(self, rows, more):
        """More vehicles for these. Their people may have been on the way back into them: they stay out."""
        for u in more:
            self.leaves.discard(u)
            for p in u.crew:
                if id(p) in self.off:
                    p.way, p.done = [], None
                    self.off.discard(id(p))
        self.homing = [x for x in self.homing if x[0] not in more]
        rows += more

    def fetch(self, kind, event):
        """One of their vehicles that has nothing else to do, or a new one."""
        e = self.e
        free = lambda: [u for busy in [e.teams()] for u in e.around if u.kind == kind and u not in busy][:1]
        if not free():
            new = e.ensure_units({kind: sum(u.kind == kind for u in e.around) + 1}, False, event or 0)
            self.called = {u for u in self.called if not u.obj.dead} | {u for u in new if u.kind == kind}
            e.station(new)
        return free()

    def start(self, what="all", event=None, who="both", men=None, ops=None):
        """who: "engineer", "ops" or both. men, ops: how many of each, else as many as this aircraft needs.
        True: they come. None: not yet, the aircraft still moves. False: nobody can come to it here."""
        e = self.e
        if not e.ac or not e.ac["ground"] or not e.airport or e.wild or e.afloat or e.evac.on or e.evac.wait:
            return False
        if not e.stopped:
            return None
        if who == "ops":
            return self.only_ops(event, ops)
        cockpit, outside, wish = "cockpit" in what, self.places(what), (men, ops)
        if not self.on:
            for _, team, _ in self.homing:          # on their way back to the van: here is more to do
                for p in team:
                    p.way, p.done = [], None
            self.reset()
        self.on, self.event, self.since, self.cockpit, self.back, self.who = True, event, e.clock, cockpit, None, who
        if wish[0] is None:                     # a story: on top of what they look at already
            self.todo = [q for q in outside if q[0] not in {p[0] for p in self.todo}] + self.todo
        else:                                   # the pilot: these, and nothing else
            now = {x[1][0] for x in self.at.values() if x[1]}
            self.todo, self.seen = [q for q in outside if q[0] not in self.done | now], sum(q[0] in self.done for q in outside)
        self.of = self.seen + len(self.todo) + sum(x[1] is not None for x in self.at.values())
        self.stage = "The engineers are on the way"
        whole = self.whole = self.whole or "all" in what
        men, ops = (e.most(n) for n in next(m for m in MANY if e.craft.length <= m[0])[1:])
        if wish[0] is None:
            self.men, self.ops = max(self.men, men if whole else min(men, round(len(self.todo) / 1.5))), max(self.ops, ops if whole else min(ops, 2))
        else:
            self.men, self.ops = min(wish[0], e.most(PEOPLE)), min(wish[1], e.most(PEOPLE))
        e.mission = e.mission or {"where": "now", "want": {}, "label": "", "phase": "onscene"}
        e.mission["phase"], e.parked_at = "onscene", e.pos
        if self.todo and not self.van:
            busy = e.teams()
            free = [u for u in e.around if u.kind == "engineer" and u not in busy and u.leaving is None]
            have = sum(u.kind == "engineer" for u in e.around)
            new = e.ensure_units({"engineer": have + (not free), "ops": int(who != "engineer")}, False, event or 0)
            self.called = {u for u in self.called if not u.obj.dead} | {u for u in new if u.kind in ("engineer", "ops")}
            e.station(new)
            busy = e.teams()
            self.vans = [u for u in e.around if u.kind == "engineer" and u not in busy][:1]
            self.cars = (self.cars or [u for u in e.around if u.kind == "ops" and u not in busy][:1]) if who != "engineer" else []
        elif who != "engineer" and not self.cars and wish[0] is not None:
            self.claim(self.cars, self.fetch("ops", event))
        if cockpit and not any(m["who"] == "tech" for m in e.jobs) and not any(q[2] == "tech" for q in e.queue):
            old = set(e.units)
            self.cockpit = bool(e.medical_start(0, "walk", "tech"))
            self.called |= {u for u in e.units if u not in old and u.kind == "engineer"}
        if not self.vans and not self.cars and not self.cockpit:
            self.reset()
            return False
        return True

    def only_ops(self, event, ops=None):
        """Nobody but airport ops: they walk all the way round the aircraft."""
        e = self.e
        if self.on:                             # somebody looks at it already
            if ops is not None:
                self.ops, self.who, self.back = min(ops, e.most(PEOPLE)), "ops", None
                if not self.cars:
                    self.claim(self.cars, self.fetch("ops", event))
            return True
        self.reset()
        self.on, self.event, self.since, self.who, self.whole = True, event, e.clock, "ops", True
        self.ops = e.most(next(m for m in MANY if e.craft.length <= m[0])[2]) if ops is None else min(ops, e.most(PEOPLE))
        e.mission = e.mission or {"where": "now", "want": {}, "label": "", "phase": "onscene"}
        e.mission["phase"], e.parked_at = "onscene", e.pos
        new = e.ensure_units({"ops": 1}, False, event or 0)
        self.called = {u for u in self.called if not u.obj.dead} | set(new)
        e.station(new)
        self.cars = [u for u in e.around if u.kind == "ops"][:1]
        self.stage, self.of = "Airport ops are on the way", len(self.ring(1 if self.ops > 1 else 2))
        if not self.car:
            self.reset()
            return False
        return True

    def ops_alone(self, dt):
        """True: airport ops are not done yet."""
        e, car = self.e, self.present(self.cars)
        if not car:
            self.cut = True
            return False
        if car.moving or car.hidden:
            self.since = e.clock
            return True
        self.adjust()
        if not self.rounds:                     # crews are switched off
            return e.clock - self.since < 45
        self.look_ahead(self.agents)
        self.walk_round(dt, bool(e.ac["engines"]))
        self.seen = max(self.seen, self.of - sum(len(x[1]) + bool(x[2]) for x in self.rounds.values()))
        self.stage = car.label
        if self.back is None and not any(x[1] or x[2] for x in self.rounds.values()):
            self.back = e.clock
        return self.back is None or e.clock - self.back < 90 and (e.clock - self.back < 12 or any(x[0].way for x in self.rounds.values()))

    def team(self):
        """Vehicles that are needed where they stand."""
        return {*self.vans, *self.cars} if self.on else set()

    def present(self, rows):
        """Those of these vehicles that are still here stay in the list. Returned: the first one whose people can work, else the first one; None: all are gone."""
        rows[:] = [u for u in rows if not u.obj.dead and not u.leaving and u in self.e.units]
        return next((u for u in rows if not u.moving and not u.hidden and u in self.out), rows[0] if rows else None)

    def stop(self, why=None):
        """It is over. Everybody walks back and gets in, if there is time for that; otherwise they are gone at once, as the vehicles have to follow or to make room."""
        if not self.on:
            return
        e = self.e
        if why:
            e.note(f"{why}: " + ("airport ops go back to their car" if self.who == "ops" else "the engineers go back to their van"), "warn")
        calm, homing = bool(e.ac and e.stopped and not e.evac.on and not e.evac.wait), self.homing
        for u in (*self.vans, *self.cars):
            homing += self.pack_up(u, calm)
        self.reset()
        self.homing = homing

    def pack_up(self, u, calm=True):
        """The people of this vehicle go back to it. Returned: what homing has to know about them."""
        e, ops = self.e, u in self.cars
        team, late = self.crew(u), [p for p in u.crew if id(p) in self.off and not p.obj.dead]          # late: they are on their way back already
        here = calm and not u.obj.dead and not u.leaving and not u.moving and not u.hidden
        if not u.leaving and not u.moving:
            u.label = "In position"
        goes = here and self.only_for_this(u)
        for i, p in enumerate(team):
            out = (self.at.get(id(p)) or [None] * 4)[3]
            if here and (ops or i > 1 or goes):
                self.get_back(u, p, i)
                continue
            p.stand, p.face = 0.0, None
            if here:                            # the two who came with a van stay outside, as with every other vehicle
                if out or p.way:
                    p.go(self.way(u, p, geo.to_world(u.pos, u.hdg, u.spec["len"] / 2 + 2.0, (-1.2, 0.3)[i]), None, False) or [])
            elif ops or i > 1:
                p.obj.dead = True
                u.crew = [x for x in u.crew if x is not p]
            elif out:                           # from under the aircraft, whatever comes next
                p.go([e.w(*out)])
        return [(u, (team if goes or ops else team[2:]) + late, e.clock + 90.0)] if here and (goes or ops or late or len(team) > 2) else []

    def get_back(self, u, p, i):
        """Somebody goes back to the vehicle, and gets in."""
        e = self.e
        p.stand, p.face = 0.0, None
        p.go(self.way(u,p,self.door(u,i),None,False) or [self.door(u,i)],
             lambda:access.enter(u,p,lambda:self.get_in(u,p)))

    def release(self, u):
        """This vehicle is not needed any more, the others go on."""
        for p in self.crew(u):
            self.hand_over(p)
        self.homing += self.pack_up(u)
        for rows in (self.vans, self.cars):
            if u in rows:
                rows.remove(u)

    def called_away(self, u):
        """The pilot sends it home. True: it leaves by itself, once its people are in."""
        if not self.on or u not in self.team():
            return False
        if u in self.called:                    # also if it came for a story
            u.event = None
        if u in self.cars and (len(self.cars) > 1 or self.vans):
            self.ops = min(self.ops, FIT * (len(self.cars) - 1))
            self.release(u)
            if not self.cars:
                self.rounds, self.who = {}, "engineer"
        elif u in self.vans and len(self.vans) > 1:
            self.men = min(self.men, FIT * (len(self.vans) - 1))
            self.release(u)
        else:
            self.stop("Stopped")
        if any(x[0] is u for x in self.homing) and u in self.called:
            self.leaves.add(u)
            return True
        return False

    def going(self, u):
        """Is it on its way home already, and only waits for its people?"""
        return u in self.leaves and not u.obj.dead and not (self.on and u in self.team())

    def hand_over(self, p):
        """What somebody still had to look at is for the others."""
        job, round_ = self.at.get(id(p)), self.rounds.pop(id(p), None)
        if job and job[1]:
            self.todo.append(job[1])
            job[1] = None
        rest = round_ and [*round_[1], *([round_[2]] if round_[2] else [])]
        if rest and self.rounds:
            min(self.rounds.values(), key=lambda x: len(x[1]))[1].extend(rest)

    def only_for_this(self, u):
        """Did it come only to look at the aircraft? Those of a story wait for its end."""
        return u in self.called and not (u.event is not None and u.event == self.e.event)

    def crew(self, u):
        return [p for p in u.crew if not p.prop and not p.obj.dead and id(p) not in self.off] if u else []

    def folk(self):
        return [p for u in self.vans for p in self.crew(u)] + self.agents

    # ------------------------------------------------ out of their vehicle, and into it
    def door(self, u, i):
        """Where the one with this number gets out: beside the cab, left and right, or out of the rear of the van."""
        e, half = self.e, u.spec["len"] / 2
        ways = [(half * 0.45, -1.9), (half * 0.45, 1.9)] if u.kind == "engineer" else [(0.6, -1.7), (0.6, 1.7), (-0.5, -1.7), (-0.5, 1.7)]
        ways = ways[i % len(ways):] + ways[:i % len(ways)]
        if u.kind == "engineer" and i > 1:
            ways = [(-half - 0.9, (-0.4, 0.4, 0.0)[i % 3])] + ways
        for q in ways:
            p = geo.to_world(u.pos, u.hdg, *q)
            if e.lines.room(e.l(p)) > 0.3 and not e.engine_zone(e.l(p)):
                return p
        return geo.to_world(u.pos, u.hdg, *ways[0])

    def get_in(self, u, p):
        p.obj.dead = True
        self.off.discard(id(p))
        u.crew = [x for x in u.crew if x is not p]
        if not u.crew:                          # its doors close
            u.flags = 0
            u.aim()

    def go_home(self):
        """Once everybody is in: the vehicles that came only for this leave."""
        e = self.e
        for x in list(self.homing):
            u, team, until = x
            if u.obj.dead or u.leaving or u.moving or not e.stopped:            # something else came up, and with it they were taken in already
                self.homing.remove(x)
                self.leaves.discard(u)
                continue
            if any(not p.obj.dead for p in team) and e.clock < until:
                continue
            self.homing.remove(x)
            for p in team:
                self.get_in(u, p)
            if self.only_for_this(u) and u not in e.teams():
                self.called.discard(u)
                self.leaves.add(u)
                u.label = "Leaving"
                e.after(3.0, lambda u=u: self.drive_off(u))
            else:
                self.leaves.discard(u)

    def drive_off(self, u):
        if not (u.leaving or u.moving or u.obj.dead or self.on and u in self.team()):
            self.e.leave(u, "Returning to base")
        self.leaves.discard(u)

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if e.ac and e.ac["engines"]:
            self.ran = e.clock
        if self.homing:
            self.go_home()
        if not self.on:
            return
        if not e.ac or not e.stopped or e.evac.on or e.afloat:
            return self.stop("The aircraft moved" if e.ac and not e.evac.on else "The aircraft is evacuated")
        inside = any(m["who"] == "tech" for m in e.jobs) or any(q[2] == "tech" for q in e.queue)
        self.cockpit = self.cockpit and inside
        outside = self.around(dt) if self.vans else bool(self.cars or self.who == "ops") and self.ops_alone(dt)
        if not outside and not self.cockpit:
            if not self.cut:
                e.note(("Airport ops" if self.who == "ops" else "The engineers") + " have seen what they wanted to see")
            self.stop()

    def around(self, dt):
        """Those on foot. True: they are not done yet."""
        e, van = self.e, self.present(self.vans)
        if not van:
            self.cut = True
            return False
        self.present(self.cars)
        if van.moving or van.hidden or not van.crew and van not in self.out:
            here = not van.moving and not van.hidden
            self.since = self.since if here else e.clock
            if here and e.config["crew"] and e.clock - self.since > 6:         # they had got in again already
                self.out.add(van)
            if here and e.clock - self.since > 45:          # nobody gets out: crews are switched off
                self.vans = []
                return False
            return True
        self.adjust()
        men, running = [p for u in self.vans if not u.moving and not u.hidden for p in self.crew(u)], bool(e.ac["engines"])
        self.look_ahead(self.folk())
        self.walk_round(dt, running)
        if running and self.todo and e.clock - self.since < WAIT and not any(x[1] for x in self.at.values()):
            self.tell("Waiting for the engines to stop")
            if not self.warned:
                self.warned = True
                e.note("The engineers wait until the engines are off", "warn")
            return True
        for p in men:
            job = self.at.setdefault(id(p), [p, None, 0.0, None])
            if running and (e.engine_zone(job[1][1], True) if job[1] else not p.way and e.engine_zone(e.l(p.obj.pos), True)):         # somebody started them: away from there at once, that place has to wait
                self.todo += [job[1]] * bool(job[1])
                p.stand, p.face, job[1] = 0.0, None, None
                u = self.whose(p)
                p.go(self.way(u, p, geo.to_world(u.pos, u.hdg, u.spec["len"] / 2 + 2.0, -1.2), None, False) or [])
                job[3] = None
            if p.way:
                continue
            if job[1]:                                      # stands there and looks
                job[2] -= dt
                self.inspect_pair(p,job[1],job[2])
                if job[2] > 0:
                    continue
                self.seen += 1
                self.done.add(job[1][0])
                p.stand, p.face, job[1] = 0.0, None, None
            if self.back is None:
                self.next_place(p, job)
        if self.back is None and (not self.todo or running and e.clock - self.since > GIVE_UP) and not any(x[1] for x in self.at.values()):
            if self.todo:
                e.note("The engineers could not look at everything: the engines are running", "warn")
            self.back, self.todo = e.clock, []
            self.tell("Talking about it")
            self.gather(van, men)                           # back at their van, together
        if self.back is None:
            now = [x[1][0] for x in self.at.values() if x[1] and not x[0].way]
            if now:                                         # only where somebody is by now
                self.stage = "Inspecting " + the(now[0]) + f" and {len(now) - 1} more" * (len(now) > 1)
            elif self.todo or any(x[1] for x in self.at.values()):
                self.stage = "Walking to the aircraft" if not self.seen else "On to the next part"
            self.tell(self.stage)
            return True
        busy = any(p.way for p in men) or any(p.way or x[1] or x[2] for x in self.rounds.values() for p in x[:1])
        return e.clock - self.back < 90 and (busy or e.clock - self.back < 12)

    def tell(self, stage):
        self.stage = stage
        for u in self.vans:
            if not u.moving and not u.hidden:
                u.label = stage

    def whose(self, p):
        """The vehicle that somebody came with."""
        return next((u for u in (*self.vans, *self.cars) if any(x is p for x in u.crew)), self.van or self.car)

    def gather(self, u, team):
        """Beside their vehicle in a small circle, and they talk about what they saw."""
        e, n = self.e, len(team)
        wide, half = 0.55 + 0.17 * n, u.spec["len"] / 2
        spots = []
        for f, r in ((half + 1.4 + wide, 0.0), (-half - 2.2 - wide, 0.0), (0.0, 1.9 + wide), (0.0, -1.9 - wide)):
            mid = geo.to_world(u.pos, u.hdg, f, r)
            spots.append((mid, [geo.step(mid, u.hdg + 200 + 360 / max(1, n) * i, wide if n > 1 else 0.0) for i in range(n)]))
        solid = self.solid()
        free = lambda q: e.lines.room(e.l(q)) > 0.4 and not e.engine_zone(e.l(q)) and all(geo.poly_dist(e.l(q), s[0]) > KEEP for s in solid)
        mid, spots = next((x for x in spots if all(free(q) for q in x[1])), spots[0])

        def there(p, i):
            p.face, p.stand = geo.heading(p.obj.pos, mid if n > 1 else e.pos), 2.0 if i % 2 == 0 and n > 1 else 0.0
        left = list(spots)
        for i, p in enumerate(team):
            q = min(left, key=lambda q: geo.dist(q, p.obj.pos))
            left.remove(q)
            p.go(self.way(u, p, q, None, False) or [], lambda p=p, i=i: there(p, i))

    def quota(self, u):
        """How many of those who are wanted come with this vehicle."""
        rows, n = (self.vans, self.men) if u in self.vans else (self.cars, self.ops)
        return max(0, min(FIT, n - FIT * rows.index(u))) if u in rows else 0

    def adjust(self):
        """As many people as are wanted get out of their vehicles, one after the other; who is not wanted any more goes back. More than fit into one vehicle: the
        others come with the next one of that kind, if there is one."""
        e = self.e
        if not e.config["crew"] or self.back is not None:
            return
        for x in [x for x in self.rounds.values() if x[0].obj.dead]:
            self.hand_over(x[0])
        for x in [x for x in self.at.values() if x[0].obj.dead and x[1]]:              # got in just when there was more to do: what he was to look at is for the others (else they waited for him for ever)
            self.hand_over(x[0])
        for kind, rows, n in (("engineer", self.vans, self.men), ("ops", self.cars, self.ops)):
            if rows and len(rows) * FIT < n:
                busy = e.teams()
                self.claim(rows, [u for u in e.around if u.kind == kind and u not in busy][:math.ceil(n / FIT) - len(rows)])
            for u in rows[max(1, math.ceil(n / FIT)):]:
                self.release(u)
        new = []
        for u in (*self.vans, *self.cars):
            if u.moving or u.hidden or u.leaving:
                continue
            ops = u in self.cars
            if ops or u.crew:
                self.out.add(u)
            elif u not in self.out:             # the first two of the engineers come by themselves
                continue
            here, n = self.crew(u), self.quota(u)
            for i, p in reversed(list(enumerate(here))[n:]):
                self.hand_over(p)
                self.off.add(id(p))
                self.get_back(u, p, i)
            for i in range(len(here), n):
                p = Person(AGENT if ops else ("MX Engineer", "MX Engineer 2")[i % 2], self.door(u, i), u.hdg, speed=1.45 if ops else 1.5)
                p.wait = 0.8 + 1.3 * (i - len(here) if here else i if ops else max(0, i - 2))
                access.exit_vehicle(u,p)
                new.append((u, p))
            if ops and n > len(here):
                e.get_out(u, False)
        for u, p in new:
            u.crew.append(p)
            e.people.append(p)
        fresh = [p for p in self.agents if id(p) not in self.rounds]
        if fresh:
            self.share_round(fresh)

    def share_round(self, fresh):
        """The way round the aircraft in stretches: one for each of airport ops who has none yet."""
        e, car = self.e, self.whose(fresh[0])
        if any(x[1] for x in self.rounds.values()):         # half of what the busiest of the others still has to do
            for p in fresh:
                x = max(self.rounds.values(), key=lambda x: len(x[1]))
                k = (len(x[1]) + 1) // 2
                self.rounds[id(p)] = [p, x[1][k:], None, 0.0]
                x[1] = x[1][:k]
        else:
            todo, n = self.ring(1 if self.whole and self.ops > 1 else 2), len(fresh)
            if todo:
                me = e.l(car.pos)
                k = min(range(len(todo)), key=lambda k: geo.dist(todo[k][0], me))         # the first of them starts with the stretch beside the car
                todo = todo[k:] + todo[:k]
            for i, p in enumerate(fresh):
                self.rounds[id(p)] = [p, todo[len(todo) * i // n:len(todo) * (i + 1) // n], None, 0.0]
        for u in self.cars:
            if not u.moving and not u.hidden:
                u.label = "Walking round the aircraft"

    def walk_round(self, dt, running):
        """Airport ops: from one place to the next, some metres from the aircraft. Who has seen everything on their stretch goes back to the car."""
        e, car = self.e, next((u for u in self.cars if not u.moving and not u.hidden), None)
        if not car:
            return
        for x in self.rounds.values():
            p, todo, now, left = x
            if p.obj.dead:
                continue
            if running and now and e.engine_zone(now[0], True) or running and not p.way and e.engine_zone(e.l(p.obj.pos), True):
                p.stand, p.face, x[2] = 0.0, None, None
                p.go(self.way(car, p, self.door(car, 0), None, False) or [])
            if p.way or p.wait > 0:
                continue
            if x[2]:
                x[3] -= dt
                self.report(p, x[3])
                if x[3] > 0:
                    continue
                p.stand, p.face, x[2] = 0.0, None, None
            if self.back is not None:
                x[1] = todo = []
            while todo:
                q = min(todo, key=lambda q: geo.dist(e.w(*q[0]), p.obj.pos))
                todo.remove(q)
                way = self.way(car, p, e.w(*q[0]), None) if self.near(q[0]) and not self.kept(q[0]) else None
                if way is not None:
                    x[2], x[3] = q, e.rng.uniform(7.0, 12.0)
                    p.go(way, lambda p=p, q=q: (setattr(p, "face", geo.heading(p.obj.pos, e.w(*q[1]))), setattr(p, "stand", q[2])))
                    break
        if self.rounds and not any(x[1] or x[2] for x in self.rounds.values()) and car.label != "Talking about it":
            for u in self.cars:
                u.label = "Talking about it" if not u.moving else u.label
            self.gather(car, [x[0] for x in self.rounds.values()])

    def inspect_pair(self,p,q,left):
        # Keep the existing inspection duration and the assigned component.
        look=self.e.w(*q[2])
        p.face=geo.heading(p.obj.pos,look)
        if left>5.2:
            arc=10 if q[3]==IN else 7 if q[3]==DOWN else 3
            if q[0].lower().startswith("brakes") and left<7:
                arc=0
            p.face=(p.face+arc*math.sin((left-5.2)*1.8)*min(1.,left-5.2))%360
        # A nearby colleague can illuminate the same part while one records it.
        for other,part,remaining,_ in self.at.values():
            if (other is p or not part or other.way or other.obj.dead or other.wait>0
                    or geo.dist(other.obj.pos,p.obj.pos)>3.5):
                continue
            if left>5.2 and 0<remaining<=5.2 and geo.dist(p.obj.pos,self.e.w(*part[2]))<4:
                p.face=geo.heading(p.obj.pos,self.e.w(*part[2]))
                p.stand=part[3]
                if remaining<.85:
                    p.face=geo.heading(p.obj.pos,other.obj.pos)
                return
            if 0<left<.85 and remaining>5.2 and geo.dist(other.obj.pos,look)<4:
                p.face=geo.heading(p.obj.pos,other.obj.pos)
                response.act(p,"point",1-left/.85)
                return
        if left>5.2:
            p.stand=q[3]
        self.report(p,left)

    @staticmethod
    def report(p, left):
        # Use the final seconds of the existing stop, without extending dispatch.
        if 3.6 < left <= 5.2:
            response.act(p,"point",(5.2-left)/1.6)
        if 0 < left <= 3.6:
            p.stand = 8 + .4 * (1 - left/3.6) - p.shift

    def next_place(self, p, job):
        """To the place nearest to this one. Who finds none stands by."""
        e = self.e
        me, taken = e.l(p.obj.pos), [x[1] for x in self.at.values() if x[1]]
        for q in sorted(self.todo, key=lambda q: geo.dist(q[1], me) + 14 * any(geo.dist(q[1], t[1]) < 4 for t in taken)):
            if not self.near(q[1]) or blades(q) and e.clock - self.ran < SPIN:
                continue
            way = self.way(self.whose(p), p, e.w(*q[1]), q[4])
            if way is None:
                continue
            self.todo.remove(q)
            job[1], job[2], job[3] = q, e.rng.uniform(*LONG), q[4]

            def there():
                p.face = geo.heading(p.obj.pos, e.w(*q[2]))
                p.stand = q[3]
            p.go(way, there)
            return

    def way(self, u, p, b, under, strict=True):
        """From where they are to b, in the world. Out from under the aircraft first, and in again beside b if that is under it. None: there is no safe way."""
        e, out = self.e, (self.at.get(id(p)) or [None] * 4)[3]
        first = [e.w(*out)] if out else []
        a = first[0] if first else p.obj.pos
        way = e.lines.path(u, a, e.w(*under) if under else b, strict)
        return None if way is None else [*first, *self.past(a, way), *([b] if under else [])]

    def solid(self, vehicles=True, moved=None):
        """What nobody walks through, seen from the aircraft: its body where it is low, engines and wheels, a low wing, and every vehicle, there already or on its way there.
        moved: (vehicle, place, heading), as if that one stood there."""
        e, c = self.e, self.e.craft
        box = lambda f, r, a, b: [(f + a, r + b), (f + a, r - b), (f - a, r - b), (f - a, r + b)]
        k = self.under(CROUCH)                  # only that much of the fuselage is too low
        out = [[(f, max(-k, min(k, r))) for f, r in c.hull[0]]] * (k > 0) + [list(h) for h in e.lines.walls()[1:]] + [box(f, r, *self.leg()) for _, f, r in c.legs.values()]
        if c.nose_gear is not None:
            out.append(box(c.nose_gear, 0.0, *self.nose_leg()))
        for x in e.units if vehicles else ():
            if not x.hidden:
                at, h, n = *(moved[1:] if moved and x is moved[0] else (e.place_of(x), x.goal_hdg if x.moving and x.goal else x.hdg)), x.spec["len"] / 2
                out.append([e.l(geo.to_world(at, h, f, r)) for f, r in ((n, 1.0), (n, -1.0), (-n, -1.0), (-n, 1.0))])
        return [(poly, min(q[0] for q in poly), max(q[0] for q in poly), min(q[1] for q in poly), max(q[1] for q in poly)) for poly in out if len(poly) > 2]

    def past(self, a, way):
        """The same way, but round the corners of everything that stands there: the map for people on foot is too coarse close to it."""
        e, solid, out = self.e, self.solid(), []
        for b in way:
            out += [*(e.w(*q) for q in (detour(e.l(a[:2]), e.l(b[:2]), solid) or [b])[:-1]), b]
            a = b
        return out

    def look_ahead(self, men):
        """Once a second: a vehicle has come to stand in somebody's way."""
        e = self.e
        if e.clock < self.checked + 1.0:
            return
        self.checked, solid = e.clock, self.solid() if any(p.way for p in men) else []
        for x in self.rounds.values():
            if x[2] and self.kept(x[2][0]):                 # it wants to stand where one of airport ops goes to, or looks from: on to the next place
                x[0].way, x[0].done, x[2], x[0].face, x[0].stand = [], None, None, None, 0.0
        for p in men:
            if p.way and p.wait <= 0 and in_the_way(e.l(p.obj.pos), e.l(p.way[0][:2]), solid):
                p.way = [w if len(w) > 2 else (*w, 0.0) for w in self.past(p.obj.pos, p.way)]

    # ------------------------------------------------ for the others
    def doing(self, p):
        """What somebody of them talks about now: "wheel", "up", "fan", "talk" ..., None if it is not one of them."""
        if not self.on:
            return None
        if id(p) in self.rounds:
            return "look" if any(x[1] or x[2] for x in self.rounds.values()) else "talk"
        job = self.at.get(id(p))
        if not job:
            return None
        return "talk" if self.back is not None else ("fan" if job[1][0].startswith("Fan") else "up" if job[1][3] == UP else "wheel") if job[1] else "look"

    def seats(self, kind, rows):
        """How many vehicles there are for them, with those that are still on the way."""
        busy = {u for m in self.e.jobs for u in m["team"]}
        return sum(u in rows or u.kind == kind and u not in busy and not self.going(u) for u in self.e.around)

    def snapshot(self):
        return {"stage": self.stage, "seen": self.seen, "of": self.of, "cockpit": self.cockpit, "men": self.men if self.vans or self.cockpit else 0, "ops": self.ops if self.cars else 0,
                "wait": [max(0, n - FIT * self.seats(kind, rows)) if rows else 0 for kind, rows, n in (("engineer", self.vans, self.men), ("ops", self.cars, self.ops))]} if self.on else None
