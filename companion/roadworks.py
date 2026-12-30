"""Roadworks on the pilot's taxiway, beside it, or on the runway (user, 2026-12-27): barriers, cones, a patch of dirt, an excavator that digs, a roller, a tipper, workers, and by night light towers.

The site is there before the pilot comes, never close to him, never where somebody real is, and always just before a taxiway that leads away: when the work is done they pack up and drive off
that way. For the stories it looks like strangers.py: may, call, state, why, at, release, forget. The models are made by build/works.py."""
from __future__ import annotations

import logging
import math
import time

import geo
import strangers
from people import Obj, Person

log = logging.getLogger("roadworks")
TAXI = {"works", "narrow"}                              # across the pilot's taxiway; beside it, just clear of his wings
ENDS = 45.0                                             # metres from the end of a closed runway to its cross
RUNWAY, FINAL = {"rwyworks"}, {"latework"}              # a closed runway with the lit cross; machines that are still on the runway in front of a landing
KINDS = TAXI | RUNWAY | FINAL
MARKS = 500.0                                           # metres between the yellow crosses that lie on a closed runway (user, 2026-12-30)


def marks(e, r, skip=()):
    """[metres behind the threshold] of the yellow crosses along a closed runway: at both ends and about every 500 m between, not across another runway, nor under the pilot's aircraft. skip: [(metres, room)]."""
    first, last = 110.0, r.length - 110.0
    n = max(1, round((last - first) / MARKS))
    out = []
    for i in range(n + 1):
        a = first + (last - first) * i / n
        p = geo.step(r.threshold, r.heading, a)
        other = any(abs(math.sin(math.radians(geo.turn(x.heading, r.heading)))) > 0.17 and -30.0 < x.local(p)[0] < x.length + 30.0 and abs(x.local(p)[1]) < x.width / 2 + 24.0 for x in e.airport.runways)
        if not other and all(abs(a - x) > room for x, room in skip) and (not e.ac or not e.ac["ground"] or e.craft.clearance(e.l(p)) > 18.0):
            out.append(a)
    return out


NEAR, FAR = 110.0, 1000.0                               # metres from the pilot's nose to a site on his way, at least and at most
BEFORE = 34.0                                           # metres from the middle of a site to the taxiway that leads away
PATIENT, AGAIN = 90.0, 5.0                              # seconds that a place is looked for, and between two looks
GONE = 700.0                                            # metres from the pilot: then it is taken away
FAST = {"truck": 7.5, "roller": 5.0, "excavator": 4.0}  # m/s
QUICK = 0.35                                            # so often it is only a quick repair
SHORT, LONG = 260.0, 420.0                              # metres to drive until they are off the runway: good enough, and the most
AWAY = 190.0                                            # metres that they drive on once they are off the pilot's way, until they are gone


class Machine:
    def __init__(self, kind, pos, hdg, state=0.0):
        self.kind, self.obj, self.path, self.s, self.v, self.wait = kind, Obj("MX Works " + kind.title(), pos, hdg % 360, 0.0, state), None, 0.0, 0.0, 0.0

    def drive(self, pts, wait):
        self.path, self.s, self.wait = geo.Path(geo.fillet([self.obj.pos, *pts], 7.0)), 0.0, wait

    def tick(self, dt):
        o = self.obj
        if not self.path:
            return
        self.wait -= dt
        if self.wait > 0:
            return
        left = self.path.length - self.s
        want = min(FAST[self.kind], 0.4 + 0.5 * max(0.0, left))
        p, h = self.path.pose(self.s, 2.5)
        off = geo.turn(o.hdg, h)
        want = 0.15 if abs(off) > 60 else want * (1 - abs(off) / 90)               # first it turns where it wants to go
        self.v += max(-2.0 * dt, min(0.9 * dt, want - self.v))
        self.s = min(self.path.length, self.s + self.v * dt)
        o.pos, o.speed = self.path.at(self.s), self.v
        o.hdg = (o.hdg + max(-28 * dt, min(28 * dt, off))) % 360
        if left < 0.5:
            o.dead = True


class Roadworks:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.phase, self.show, self.why, self.time, self.next = None, None, "", 0.0, 0.0                    # asked, there, leaving, gone, no
        self.spot, self.hdg, self.way, self.strip, self.exit = None, 0.0, None, None, []                    # its middle; the pilot's way there; the pilot's way or the runway that it blocks; the way out
        self.things, self.dirt, self.crosses, self.lamps, self.men, self.machines, self.patch = [], [], [], [], [], [], None
        self.kind = None                                    # placed by hand: "big" or "small"
        self.quick = False                                  # only a small patch of new asphalt, without excavator and heap (user, 2026-12-29)
        self.over = False                                   # the story does not need them any more
        self.packed, self.block, self.looked, self.count, self.rolled = None, False, 0.0, 0, 0.0

    # ------------------------------------------------ for the stories, as strangers.py
    def may(self):
        e = self.e
        if not e.airport or not e.ac or e.wild or e.afloat or not e.frame or self.phase or not e.config.get("strangers", True):
            return set()
        if not e.ac["ground"]:
            return set(FINAL) if e.final() is not None else set()
        if e.at_stand() and e.stopped or e.pushing or e.gs > 16 or e.airport.on_runway(e.pos, 10):
            return set()
        return TAXI | RUNWAY

    def call(self, show):
        if show not in self.may():
            return False
        self.reset()
        self.phase, self.show, self.next = "asked", show, 3.0 if self.e.live and self.e.ac["ground"] else 0.5
        return True

    @property
    def now(self):
        return self.phase

    @property
    def state(self):
        return "coming" if self.phase == "asked" else self.phase

    @property
    def at(self):
        return self.spot

    def passed(self):
        """The pilot has landed, or has flown past the other end of the runway: until then they stay (user, 2026-12-29)."""
        e = self.e
        return not self.strip or not e.ac or e.ac["ground"] or self.strip.local(e.pos)[0] > self.strip.length or geo.dist(e.pos, self.spot) > 24000.0

    def release(self):
        if self.show in FINAL and self.phase == "there" and not self.passed():
            self.over = True
            return
        if self.phase == "there" and self.show != "narrow":
            self.pack()

    def forget(self):
        """The story is over: they finish and go, and what stands beside the taxiway stays until the pilot is far away."""
        if self.phase == "asked" or self.phase == "no":
            self.reset()
        else:
            self.release()

    # ------------------------------------------------ where
    def plan(self):
        e, h = self.e, strangers.Scene(self.e.strangers, "across")
        k = strangers.SORTS["airliner"]
        self.why = "room"
        if self.show in TAXI:
            return self.on_taxiway(e, h, k)
        r, mine = h.runway()
        if not r or r.length < 1100.0 or h.landing(r):
            self.why = h.why
            return False
        mid = lambda x: geo.step(r.threshold, r.heading, x)
        places = [0.45, 0.55, 0.35, 0.65, 0.25] if self.show in RUNWAY else [0.3, 0.38, 0.46, 0.24, 0.55]
        # where a taxiway leaves is what counts: with none for a kilometre the roller would be on the runway for minutes (LFPG 27R)
        exits = [n - back for n, *_ in e.airport.runway_holds(r) for back in (190.0, 110.0) if 0.2 * r.length < n - back < 0.86 * r.length]
        best = None
        for a in [r.length * x for x in places] + sorted(exits, key=lambda a: abs(a - 0.42 * r.length)):
            if best and best[0] < SHORT:
                break
            if e.ac["ground"] and geo.dist(mid(a), e.pos) < 420.0:
                continue
            out = h.way_out(r, a + 12.0, 60.0)
            if not out or h.taken(geo.Path([mid(a - 80.0), mid(a + 80.0)]), 55.0, False):
                continue
            path = geo.Path(out)
            far = next((s for p, s in zip(path.pts, path.s) if abs(r.local(p)[1]) > r.width / 2 + 25.0), 9e9)
            if far < LONG and (best is None or far < best[0]):
                best = far, a, [p for p in out if r.local(p)[0] > a + 24.0]
        if not best:
            self.why = h.why if h.why == "taken" else "room"
            return False
        _, a, self.exit = best
        self.strip, self.hdg = r, r.heading
        if e.ac["ground"] and r.local(e.pos)[0] > a:        # seen from the other end
            self.hdg = r.heading
        self.spot = mid(a)
        return True

    def on_taxiway(self, e, h, k):
        """First as it should be; if there is no such place, with a shorter way out and in a gentle bend (user, 2026-12-29: there were never any)."""
        way = geo.Path(e.taxi_ahead(1300.0))
        no = {"bend": 0, "exit": 0, "somebody": 0}
        for bend, least, reach in ((9.0, 110.0, 9.0), (20.0, 60.0, 16.0)):
            if self.beside_exit(e, h, k, way, bend, least, reach, no):
                return True
        log.info("no place for roadworks (%s) at %s (%s): %.0f m of way ahead, %d taxiways lead off it, too much of a bend %d, no way out %d, somebody there %d", self.show, e.airport.icao, e.airport.source,
                 way.length, len(h.corners(way, 20.0, FAR, 16.0)), no["bend"], no["exit"], no["somebody"])
        return False

    def beside_exit(self, e, h, k, way, bend, least, reach, no):
        ap = e.airport
        lo = e.craft.nose + NEAR + 25.0 * e.gs
        half = e.craft.span / 2
        for d, i, v, a in h.corners(way, lo + BEFORE, FAR, reach):
            at = d - BEFORE
            hdg = geo.heading(way.at(at - 14.0), way.at(at + 14.0))
            if abs(geo.turn(hdg, geo.heading(way.at(at - 26.0), way.at(at)))) > bend:             # not in a bend
                no["bend"] += 1
                continue
            pts, long = h.along(v, geo.heading(ap.nodes[i], ap.nodes[v]), 420.0)
            if long < least or not h.off_way(way, [ap.nodes[i], *pts]):
                no["exit"] += 1
                continue
            out = [way.at(x) for x in range(int(at + 24.0), int(d - 4.0), 8)] + [ap.nodes[i], *pts]
            spots = [way.at(at)]
            if self.show == "narrow":                       # as far to the side as his wings need, on a side where there is nothing but grass
                spots = [geo.step(way.at(at), hdg + 90, s * (half + 17.0)) for s in ((-1, 1) if a > 0 else (1, -1))]
                spots = [q for q in spots if min(geo.dist(q, s.pos) - s.radius for s in ap.stands) > 30.0 and not ap.on_runway(q, 40)
                         and min((geo.seg_point(q, x, y)[0] for x, y, *_ in ap.lines if geo.dist(x, q) < 150 or geo.dist(y, q) < 150), default=99.0) > 15.0]
            for q in spots:
                box = geo.Path([geo.step(q, hdg, -16.0), geo.step(q, hdg, 16.0)])
                if h.taken(box, 45.0) or self.show == "works" and h.passes(k, way, d, geo.Path(out)) or geo.dist(q, e.pos) < lo:
                    no["somebody"] += 1
                    continue
                self.spot, self.hdg, self.way, self.exit = q, hdg, way, out
                return True
        self.why = h.why if h.why == "taken" else "room"
        return False

    # ------------------------------------------------ what stands there
    def w(self, f, r):
        return geo.to_world(self.spot, self.hdg, f, r)

    def put(self, title, f, r, turn=0.0, state=0.0):
        o = Obj("MX Works " + title, self.w(f, r), (self.hdg + turn) % 360, 0.0, state)
        self.things.append(o)
        return o

    def man(self, f, r, look, state):
        p = Person("MX Road Worker", self.w(f, r), geo.heading(self.w(f, r), self.w(*look)), speed=1.5, stand=state)
        p.tick(0.0)
        self.men.append(p)

    def begin(self):
        e, side = self.e, 1.0
        dark = bool(e.ac.get("night"))
        late, narrow = self.show in FINAL, self.show == "narrow"
        if narrow:                                          # its open side is away from the taxiway
            side = 1.0 if geo.to_local(self.way.at(0.0), self.hdg, self.spot)[1] > 0 else -1.0
        m = lambda kind, f, r, turn=0.0, state=0.0: self.machines.append(Machine(kind, self.w(f, r * side), self.hdg + turn, state)) or self.machines[-1]
        if late:
            for i in range(10):
                self.put("Cone", -14.0 + 7.0 * (i // 2), 6.0 if i % 2 else -6.0)
            m("truck", 6.0, -2.5)
            m("roller", -4.0, 2.5)
            m("excavator", 17.0, 3.0, 180.0, 1.0)
            self.lamps = [self.put("Light", -12.0, 8.5, 200.0), self.put("Light", 16.0, -8.5, 20.0), self.put("Light", 2.0, 9.5, 90.0)]          # by day as well: the pilot has to see them (user, 2026-12-29)
            self.man(-1.0, -4.5, (5.0, -2.0), 3.0)
            self.man(1.5, 5.0, (0.0, 0.0), 4.0)
            self.man(10.5, 0.5, (0.0, 0.0), 0.0)
        else:
            self.quick = self.kind == "small" or not self.kind and self.show == "works" and e.rng.random() < QUICK
            if self.quick:
                self.patch = self.put("Patch", 0.0, 0.6 * side, e.rng.uniform(-4, 4), 100.0)
            else:
                self.dirt = [self.put("Dirt", 0.0, 0.0, e.rng.uniform(0, 360), 100.0), self.put("Heap", 8.0, 7.6 * side, e.rng.uniform(0, 360), 100.0)]
            m("truck", 6.0, -7.6 * side)
            if not self.quick:
                m("excavator", 6.6, -1.0 * side, 180.0, 1.0)     # it swings to its right: there the truck stands
            m("roller", -8.5, 4.3)
            self.man(-2.8, -3.6 * side, (1.0, -1.0), 3.0)
            self.man(-4.6, 0.6 * side, (0.0, 0.5), 4.0)
            self.man(0.5, 9.4 * side, (0.0, 0.0), 3.0)
            self.man(-10.0, -7.0 * side, (-60.0, 0.0), 0.0)
            wide = 21.0 if self.strip else 10.5
            if narrow:
                for i in range(9):
                    self.put("Barrier", -12.0 + 3.0 * i, -11.5 * side, 90.0)
            else:
                for f in (-15.5, 15.5):
                    for i in range(int(2 * wide / 3.0) + 1):
                        self.put("Barrier", f, -wide + 3.0 * i)
            for i in range(7):
                for r in ((11.5 * side,) if narrow else (-wide - 0.6, wide + 0.6)):
                    self.put("Cone", -12.0 + 4.0 * i, r)
            if self.strip:
                r, a = self.strip, self.strip.local(self.spot)[0]          # one at each end, where it is seen by who wants to land or take off (user, 2026-12-29), and one on either side of the works
                real = strangers.real(e, own=True)
                ends = [(ENDS - a, 180.0), (r.length - ENDS - a, 0.0)]
                ends = [q for q in ends if abs(q[0]) > 160.0 and geo.dist(self.w(q[0], 0.0), e.pos) > e.craft.length and all(geo.dist(self.w(q[0], 0.0), p) > half + 15.0 for p, half in real)]
                self.crosses = [self.put("Cross", f, 0.0, turn) for f, turn in [(-62.0, 180.0), (62.0, 0.0), *ends]]
                for x in marks(e, r, [(a, 60.0)]):
                    self.put("X", x - a, 0.0)
        if dark and not late:
            self.lamps = [self.put("Light", -9.0, 9.4 * side, 200.0 if side > 0 else 160.0), self.put("Light", 12.0, -10.0 * side, 20.0 if side > 0 else -20.0)]
        self.count = len(self.things)
        way, clear = geo.Path(self.exit), None              # not farther than it has to be
        for p, s in zip(way.pts, way.s):
            off = abs(self.strip.local(p)[1]) - self.strip.width / 2 if self.strip else min(geo.dist(p, q) for q in self.way.pts[::4]) - e.craft.span / 2 - 5.0
            if off > 5.0:
                clear = clear or s
            else:
                clear = None
        if clear is not None:
            self.exit = [way.at(x) for x in range(0, int(min(way.length, clear + AWAY)), 8)]
        self.lane = [self.w(-8.5, 4.3 * side), self.w(4.0, 4.3 * side)]
        self.phase, self.block = "there", self.show != "narrow"
        log.info("roadworks (%s), %.0f m from the pilot, %d things", self.show, geo.dist(self.spot, e.pos), len(self.objects()))

    # ------------------------------------------------ and when it is done
    def pack(self):
        self.phase, self.packed = "leaving", 0.0
        self.away = 12.0 if self.show in FINAL else 31.0
        truck = next(m for m in self.machines if m.kind == "truck")
        for i, p in enumerate(self.men):
            p.stand = 0.0
            p.face = None
            side = 1.0 if geo.to_local(truck.obj.pos, truck.obj.hdg, p.obj.pos)[1] > 0 else -1.0
            door = geo.to_world(truck.obj.pos, truck.obj.hdg, 2.7, 1.8 * side)
            p.wait = 0.0
            p.go([door], lambda p=p: setattr(p.obj, "dead", True))
        for m in self.machines:
            if m.kind == "excavator":
                m.obj.state = 0.0
        self.queue = [o for o in self.things if o not in self.dirt + self.crosses + self.lamps + [self.patch]]

    def packing(self, dt):
        self.packed += dt
        t = self.packed
        gone = min(1.0, max(0.0, (t - 4.0) / (self.away - 6.0)))
        left = int(round(len(self.queue) * (1.0 - gone)))
        for o in self.queue[left:]:                         # one cone and barrier after the other
            o.dead = True
        for o in self.dirt:
            o.state = 100.0 * max(0.0, 1.0 - max(0.0, t - 3.0) / (self.away - 7.0))
            o.dead = o.dead or o.state <= 0.0
        if t > self.away - 4.0:
            for o in self.crosses:
                o.state = 1.0
        if t >= self.away:
            for o in self.things:
                o.dead = o is not self.patch                    # the new asphalt stays
            for p in self.men:                              # whoever is not in the truck yet rides along
                p.obj.dead = True
            order = {"truck": 0.0, "roller": 5.0, "excavator": 11.0}
            for m in self.machines:
                if not m.path:
                    m.drive(self.exit, order[m.kind])

    def roll(self, dt):
        """The roller goes to and fro beside the dirt."""
        m = next((m for m in self.machines if m.kind == "roller"), None)
        if not m or self.show in FINAL or m.path:
            return
        a, b = self.lane
        long = geo.dist(a, b)
        self.rolled += dt * 0.9
        t = self.rolled % (2 * long + 4.0)
        x = t if t < long else long if t < long + 2 else 2 * long + 2 - t if t < 2 * long + 2 else 0.0
        m.obj.pos = geo.lerp(a, b, x / long)
        m.obj.speed = 0.9 if t < long else 0.0 if t < long + 2 else -0.9 if t < 2 * long + 2 else 0.0

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if not self.phase:
            return
        if not e.ac or not e.airport or e.frame is None:
            return self.clear_all()
        self.time += dt
        if self.phase == "asked":
            if e.others:
                e.others.looking = time.time()              # who else is here?
            if self.time > self.next:
                if self.plan():
                    self.begin()
                elif self.why == "room" and self.show in TAXI and self.time < PATIENT:
                    self.next = self.time + AGAIN
                else:
                    self.phase = "no"
            return
        if self.phase == "no":
            return
        self.roll(dt)
        for p in self.men:
            p.tick(dt)
        if self.packed is not None:
            self.packing(dt)
        for m in self.machines:
            m.tick(dt)
        self.men = [p for p in self.men if not p.obj.dead]
        self.things = [o for o in self.things if not o.dead]
        self.machines = [m for m in self.machines if not m.obj.dead]
        if self.over and self.phase == "there" and self.passed():
            self.release()
        self.looked -= dt
        if self.looked <= 0.0:
            self.looked = 0.5
            self.block = self.show != "narrow" and self.blocks()
            if self.phase == "leaving" and not self.block:
                self.phase = "gone"
            far = geo.dist(self.spot, e.pos)
            if e.gs > 0.3 and far < 90.0 and any(e.craft.clearance(e.l(o.pos)) < 1.0 for o in self.objects() if o is not self.patch and not o.title.endswith("Works X")):          # before anything touches
                return self.clear_all()
            if self.kind:
                if self.phase == "gone" and not [o for o in self.objects() if o is not self.patch]:
                    self.clear_all()
                return                                      # it stays until he takes it away
            if far > (GONE if e.ac["ground"] and not self.strip else 4500.0 if e.ac["ground"] else 30000.0) or self.phase == "gone" and not self.objects():
                self.clear_all()

    def blocks(self):
        half = self.e.craft.span / 2 + 5.0
        spots = [o.pos for o in self.objects() if o is not self.patch]            # everybody may roll over the new asphalt
        if self.strip:
            r = self.strip
            return any(abs(r.local(p)[1]) < r.width / 2 + 6.0 for p in spots)
        pts = self.way.pts[::4]
        return any(min(geo.dist(p, q) for q in pts) < half for p in spots)

    def objects(self):
        if self.phase not in ("there", "leaving", "gone"):
            return []
        return [o for o in self.things + [m.obj for m in self.machines] + [p.obj for p in self.men] if not o.dead]

    def discs(self):
        """What our own vehicles have to drive around."""
        if self.phase not in ("there", "leaving"):
            return []
        return [(self.spot, 23.0 if self.strip and self.show not in FINAL else 15.0)] + [(o.pos, 4.0) for o in self.crosses]

    def clear_all(self):
        for o in self.things + [m.obj for m in self.machines] + [p.obj for p in self.men]:
            o.dead = True
        self.reset()

    def snapshot(self):
        return None if self.phase not in ("there", "leaving") else {"x": round(self.spot[0], 1), "y": round(self.spot[1], 1), "what": "Roadworks" + (" on runway " + self.strip.name if self.strip else " beside your taxiway" if self.show == "narrow" else " on your taxiway")}
