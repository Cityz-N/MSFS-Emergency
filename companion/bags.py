"""A bag has to come out of the hold (user, 2026-12-28): nobody knows where it lies, so most of the others come out before it is found, and that takes as long as it takes.

Small aircraft: a belt loader, and two handlers who carry one bag after the other to the apron and leave them there, scattered (user, 2026-12-28). Big ones: a high loader brings the containers down until
it is the right one, and that one is emptied by hand in the same way. Everything on the apron is a function of one clock: once the bag is found the clock runs backwards, faster, and all the others go in again.

For run.py: call, state ("coming", "busy", "done", "no"), count, tick, objects, discs, clear_all. The models: build/baggage.py, with the same measures."""
from __future__ import annotations

import logging
import math

import doorset
import geo
import response
import strangers
from people import Obj, Person

log = logging.getLogger("bags")
BELT, FOOT, TILT = 7.2, (-3.6, 0.85), 20.0              # how long the belt is; its lower end, behind the middle of the loader and above the ground; how steep it can be
CART = {"long": 2.9, "floor": 0.50, "holds": 24, "pitch": 3.55}
DOLLY = {"long": 1.9, "floor": 0.50, "pitch": 2.55}
BOX = (2.0, 1.62, 1.53)                                 # a container: across, high, along the aircraft
PLATE, SCISSOR = (0.62, 3.70), 4.6                      # the platform of the high loader, lowest and highest
SORTS = (((0.44, 0.26, 0.68), "black"), ((0.40, 0.24, 0.62), "blue"), ((0.46, 0.28, 0.72), "red"), ((0.38, 0.22, 0.56), "grey"), ((0.44, 0.27, 0.66), "orange"), ((0.42, 0.25, 0.64), "dark"))
GAP, SPEED, HAND = 5.0, 0.62, 2.0                       # seconds from one bag to the next; metres per second on the belt; seconds until it is off the belt and in his hand
WALK, LAY, STRIDE = 1.7, 0.8, 1.4                       # the handlers: metres per second, seconds to put it down, metres for two steps
CARRIES = 3.0                                           # state of a handler who walks with a bag in his right hand
MEN, REACH, LANE = 2, 4.9, 2.4                          # how many; metres to the farthest bag; how far beside the loader they come and go
BLOCK, SLIDE, LOWER, ROLL = 36.0, 8.0, 17.0, 24.0       # seconds for a container; until it is on the platform, down, on its dolly
BACK = 1.35                                             # loading again is so much faster
NEAR, WIDE = 0.25, 4.6                                  # metres between the fuselage and the loader; an aircraft that is wider has containers
FAR = 42.0                                              # metres from where they come
MOST, LEAST = 40, 8                                     # bags that lie on the apron at most; so many places for each handler at least
EDGE = 1.0                                              # metres to the aircraft at least, for what does not have to touch it


class Bags:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.phase, self.t, self.time, self.count, self.found = None, 0.0, 0.0, 0, False         # drive, walk, out, in, leave
        self.big, self.right, self.which, self.side, self.way, self.bend = False, 0, 0, 1, 1, (15.0, 19.0)
        self.f = self.r = self.sill = self.lean = 0.0
        self.loader, self.men, self.trains, self.bags, self.boxes, self.prize, self.spots = None, [], [], {}, [], None, []

    # ------------------------------------------------ for run.py
    @property
    def state(self):
        return "no" if not self.phase else "done" if self.found else "coming" if self.phase in ("drive", "walk") else "busy"

    def why_not(self):
        e = self.e
        if not e.airport or not e.ac or not e.ac.get("ground") or e.wild or e.afloat or not e.frame:
            return "not at an airport"
        if not e.at_stand() or not e.stopped or e.pushing or e.ac.get("engines"):
            return "not parked"
        return "" if not self.phase else "already there"

    def call(self):
        """They set off. How many bags come out first, or None: no room, or not parked."""
        why = self.why_not()
        if why:
            log.info("no search for a bag: %s", why)
            return None
        self.reset()
        e, c = self.e, self.e.craft
        self.big = c.width > WIDE
        places = [(q[1], q[2], q[3]) for q in doorset.holds(c)] or [(c.nose - 0.70 * (c.nose - c.tail), c.width * 0.49, doorset.below(c, 0.0)), (c.nose - 0.26 * (c.nose - c.tail), c.width * 0.49, doorset.below(c, 0.0))]
        for f, r, sill in sorted(places, key=lambda q: (q[1] < 0, abs(q[0] - c.nose * 0.3))):
            for way in ((1, -1) if f > 0 else (-1, 1)):
                self.f, self.r, self.side, self.sill, self.way = f, abs(r), -1 if r < 0 else 1, min(sill, PLATE[1] if self.big else FOOT[1] + BELT * math.sin(math.radians(TILT))), way
                for self.bend in ((15.0, 19.0), (11.0, 17.0), (8.0, 15.0), (6.0, 13.0)) if self.big else ((0.0, 0.0),):             # the nearer to the door they turn in, the easier it is to stay clear of the wing
                    if self.room():
                        self.begin()
                        return self.count
        log.info("no room beside the cargo doors for a loader")
        self.reset()
        return None

    # ------------------------------------------------ where: a metres out from the door, b metres along the aircraft towards its nose
    def w(self, a, b=0.0):
        return self.e.w(self.f + b, self.side * (self.r + a))

    @property
    def inward(self):
        return (self.e.hdg - 90.0 * self.side) % 360

    def measure(self):
        """Where everything stands, in metres from the door: the loader's middle, the end from which things are taken, the handlers, the line of the train."""
        if self.big:
            line = NEAR + 5.6 + 0.35 + 1.05
            return NEAR + 2.8, NEAR + 5.6, line + 1.05 + 0.65, (line,)
        self.lean = math.degrees(math.asin(max(0.0, min(1.0, (self.sill - FOOT[1]) / BELT))))
        flat = BELT * math.cos(math.radians(self.lean))
        return NEAR + flat + FOOT[0], NEAR + flat, NEAR + flat + 0.75, ()

    def post(self, m):
        """Where a handler stands while he takes a bag."""
        return self.w(self.hand, 0.62 * (1 if m == 0 else -1))

    def track(self, line):
        """The way of a train: in from outside, along the aircraft, out again."""
        s = self.way
        a, z = self.bend
        return geo.Path(geo.fillet([self.w(FAR, -s * a), self.w(line, -s * a), self.w(line, s * z), self.w(FAR, s * z)], 4.5))

    def room(self):
        e, c = self.e, self.e.craft
        self.middle, self.end, self.hand, self.lines = self.measure()
        others = [(p, r) for p, r in strangers.real(e) if geo.dist(p, e.pos) > 15.0] + [(p, 3.0) for p in response.parked(e)] + [(u.pos, u.spec["len"] / 2) for u in e.units if not u.hidden and not u.obj.dead]
        clear = lambda p, wide: all(geo.dist(p, q) > r + wide for q, r in others)
        for a in range(3, int(FAR), 3):
            if a > 4 and c.clearance(e.l(self.w(a))) < EDGE + 1.0 or not clear(self.w(a), 2.2):
                return False
        for line in self.lines:
            way = self.track(line)
            for x in range(0, int(way.length), 3):
                p = way.at(x)
                if c.clearance(e.l(p)) < EDGE + 0.8 or not clear(p, 1.6):
                    return False
        self.spots = self.scatter(lambda p: c.clearance(e.l(p)) > EDGE and clear(p, 0.8))
        return min(len(q) for q in self.spots) >= LEAST

    def scatter(self, free):
        """Where the bags are put down, for each handler on his own side, the farthest first: so nobody walks through those that lie there already."""
        out = []
        for m in range(MEN):
            side, got = 1 if m == 0 else -1, []
            tries = [self.w(self.hand + 1.0 + 4.2 * (k * 0.754877 % 1.0), side * (0.5 + 4.2 * (k * 0.569840 % 1.0))) for k in range(520)]
            for p in sorted(tries, key=lambda p: geo.dist(p, self.post(m)) // 0.5):          # the nearest first: nobody walks further than he has to (user, 2026-12-29)
                if geo.dist(p, self.post(m)) <= REACH and all(geo.dist(p, q) > 0.80 for q in got) and free(p):
                    got.append(p)
                if len(got) == MOST // MEN:
                    break
            out.append(sorted(got, key=lambda p: -geo.dist(p, self.post(m))))
        return out

    # ------------------------------------------------ what comes
    def begin(self):
        r = self.e.rng
        late = lambda n: max(3, round(n * max(r.random(), r.random(), r.random(), 0.15)))         # nobody knows where it is: mostly nearly all of them have to come out (user)
        self.right = r.choice((0, 1, 1, 2, 2, 3)) if self.big else 0
        most = 2 * min(len(q) for q in self.spots) + 1                                             # the one they look for has a place of its own
        self.which = late(min(most, CART["holds"] - 1 if self.big else r.randint(26, MOST)))       # the how-manieth it is
        self.count = self.right * 26 + self.which
        self.places = [None] * self.which
        for m in range(MEN):                                                                       # those that are needed: the nearer ones
            mine = [i for i in range(self.which - 1) if i % MEN == m]
            for i, p in zip(mine, self.spots[m][len(self.spots[m]) - len(mine):]):
                self.places[i] = p
        self.places[-1] = self.w(self.hand + 0.35, 2.3 * (1 if (self.which - 1) % MEN == 0 else -1))
        self.loader = Obj("MX High Loader" if self.big else "MX Belt Loader", self.w(FAR), self.inward)
        self.trains = []
        for line in self.lines:
            long, way = DOLLY["pitch"], self.track(line)
            units = [Obj("MX Baggage Tractor", self.w(FAR), 0.0)] + [Obj("MX Container Dolly", self.w(FAR), 0.0) for _ in range(self.right + 1)]
            first = DOLLY["long"] / 2 + 0.62 + 1.62                          # from the middle of the first one to that of the tractor
            here = next(x / 4 for x in range(int(way.length * 4)) if geo.dist(way.at(x / 4), self.w(line)) < 0.3)
            self.trains.append({"way": way, "units": units, "gaps": [-first] + [k * long for k in range(len(units) - 1)], "here": here, "s": -first - 1.0, "v": 0.0, "off": 0.0, "pitch": long})
        self.men = [Person("MX Baggage Handler", self.w(FAR + 1.0, LANE * (1 if m == 0 else -1)), self.inward, speed=1.6) for m in range(MEN)]
        for m, p in enumerate(self.men):
            side = 1 if m == 0 else -1
            p.go([self.w(self.hand + 3.0, LANE * side), self.post(m)])
            p.face, p.moved = self.inward, 0.0
        self.boxes = [Obj("MX Baggage Container", self.w(-2.0), self.turned, self.sill) for _ in range(self.right + 1)] if self.big else []
        self.phase = "drive"
        self.drive(0.0)
        log.info("looking for a bag: %s, number %d, %.1f m ahead of the middle, sill %.1f m", f"container {self.right + 1}" if self.big else "belt loader", self.which, self.f, self.sill)

    @property
    def turned(self):
        """A container's open side looks away from the aircraft."""
        return (self.inward + 90.0) % 360

    @staticmethod
    def ease(x, a, b):
        t = max(0.0, min(1.0, (x - a) / (b - a)))
        return t * t * (3 - 2 * t)

    def drive(self, dt):
        """Everything rolls to its place. True: all stand."""
        there = True
        left = geo.dist(self.loader.pos, self.w(self.middle))
        if left > 0.02:
            go = min(left, min(2.6, 0.25 + 0.4 * left) * dt)
            self.loader.pos, self.loader.speed = geo.lerp(self.loader.pos, self.w(self.middle), go / left), go / max(dt, 1e-3)
            there = left < 0.05
        else:
            self.loader.speed = 0.0
        ready = left < 0.05                                         # the train crosses the way of the loader: it waits until that one stands
        for t in self.trains:
            left = t["here"] - t["s"]
            if not ready:
                there = False
                self.line_up(t)
                continue
            t["v"] = min(t["v"] + 0.8 * dt, 3.4, 0.2 + 0.45 * max(0.0, left)) if left > 0.01 else 0.0
            t["s"] = min(t["here"], t["s"] + t["v"] * dt)
            there &= left < 0.05
            self.line_up(t)
        return there

    def line_up(self, t):
        s = t["s"] + t["off"]
        for o, gap in zip(t["units"], t["gaps"]):
            p, h = t["way"].pose(s - gap, 1.9)
            o.pos, o.hdg, o.speed = p, h, t["v"]
            o.under = not 0.0 <= s - gap <= t["way"].length       # not there yet, or gone already: one after the other

    # ------------------------------------------------ the clock
    def starts(self, i):
        """When the i-th bag sets off: at the door, or in the container."""
        return i * GAP + ((self.right + 1) * BLOCK - 4.0 if self.big else 0.0)

    @property
    def ride(self):
        return 0.0 if self.big else BELT / SPEED

    def far(self, i):
        """Seconds from the loader to where that bag is put down."""
        return geo.dist(self.post(i % MEN), self.places[i]) / WALK

    @property
    def full(self):
        """When the right one stands on the apron."""
        i = self.which - 1
        return self.starts(i) + self.ride + HAND + self.far(i) + LAY

    def scene(self, t, dt=0.0, back=False):
        """Everything as it is at this moment of the clock. back: it runs backwards, and they look where they go."""
        if self.big:
            self.containers(t)
        on, last = {}, self.which - 1
        does = [(self.post(m), self.inward, None) for m in range(MEN)]              # where each handler is, where he looks, how much of taking a bag is done
        for i in range(self.which):
            x, m = t - self.starts(i), i % MEN
            if x < 0.0:
                break
            if x < self.ride:
                on[i] = (*self.on_belt(x * SPEED), -self.lean, self.inward)
                continue
            u, home, there, far = x - self.ride, self.post(m), self.places[i], self.far(i)
            out = geo.heading(home, there)
            face = out + 180.0 * back                                       # where he looks while he carries it: it is always in his right hand
            beside = lambda p, h: geo.step(p, h + 90.0, 0.36)
            lies = (beside(there, out), 0.02, 0.0, (out + (i * 67 % 70) - 35.0 if i != last else out) % 360)
            if u < HAND:                                                    # off the belt, and down to his side
                k = u / HAND
                begin = (self.w(self.hand - 0.62, 0.62 * (1 if m == 0 else -1)), 1.15 - 0.5 * min(1.0, i / CART["holds"])) if self.big else self.on_belt(BELT)
                a, b = self.ease(k, 0.12, 0.45), self.ease(k, 0.5, 0.95)
                front, side = geo.step(home, self.inward, 0.62), beside(home, self.inward)
                p = geo.lerp(geo.lerp(begin[0], front, a), side, b)
                on[i] = (p, begin[1] + (1.0 - begin[1]) * a + (0.27 - 1.0) * b, -self.lean * (1.0 - a), self.inward)
                does[m] = home, self.inward, k
            elif u < HAND + far:
                p = geo.lerp(home, there, (u - HAND) / far)
                h = self.inward + geo.turn(self.inward, face) * self.ease(u - HAND, 0.0, 0.5)
                on[i], does[m] = (beside(p, h), 0.27, 0.0, h), (p, face, CARRIES)
            elif u < HAND + far + LAY:
                k = self.ease(u - HAND - far, 0.0, LAY * 0.8)
                on[i], does[m] = (geo.lerp(beside(there, face), lies[0], k), 0.27 - 0.25 * k, 0.0, face + geo.turn(face, lies[3]) * k), (there, face, None)
            else:
                on[i] = lies
                k = (u - HAND - far - LAY) / far
                if k < 1.0:
                    does[m] = geo.lerp(there, home, k), out + 180.0 * (not back), None
        if self.found:                                                      # that one stays outside
            on.pop(last, None)
        for i, q in on.items():
            o = self.bags.get(i)
            if o is None or o.dead:
                o = self.bags[i] = Obj("MX Suitcase", q[0], self.inward, 0.0, float((i * 7 + self.count) % len(SORTS)))
            o.pos, o.h, o.pitch, o.hdg = q[0], q[1], q[2], q[3] % 360
        for i in [i for i in self.bags if i not in on]:
            self.bags.pop(i).dead = True
        if not self.big:
            self.loader.state = 100.0 * self.lean / TILT
        for m, (p, h, k) in zip(self.men, does):
            m.directed = True
            gone = geo.dist(m.obj.pos, p)
            m.moved += gone
            turn, most = geo.turn(m.obj.hdg, h), 330.0 * dt
            m.obj.pos, m.obj.h, m.obj.speed = p, 0.0, 0.0
            m.obj.hdg = (m.obj.hdg + max(-most, min(most, turn))) % 360
            m.obj.state = CARRIES if k == CARRIES else 9.0 + 0.40 * min(0.999, k) if k is not None else 1.0 + 0.4 * (m.moved / STRIDE % 1.0) if gone > 0.25 * WALK * dt else 0.0
        for q in self.trains:
            q["v"] = 0.0
            self.line_up(q)

    def on_belt(self, a):
        """(Where, how high): a metres from the door down the belt."""
        down = math.radians(self.lean)
        return self.w(NEAR + a * math.cos(down)), FOOT[1] + (BELT - a) * math.sin(down) + 0.03

    def containers(self, t):
        """One after the other out of the door, down, and onto its dolly; the last one is opened."""
        low, dollies = PLATE[0], self.trains[0]
        plate, dollies["off"] = low, 0.0
        for j, o in enumerate(self.boxes):
            x = t - j * BLOCK
            if j:
                dollies["off"] += dollies["pitch"] * self.ease(x, -10.0, -3.0)
            if x < 0.0:
                if j == 0 or x > -9.0:
                    plate = max(plate, low + (self.sill - low) * (1.0 if j == 0 else self.ease(x, -9.0, -1.0)))
                o.pos, o.h, o.state = self.w(-2.2), self.sill, 0.0
                o.under = True                                      # still inside
                continue
            o.under = False
            h = self.sill + (low - self.sill) * self.ease(x, SLIDE + 0.5, LOWER)
            if x < ROLL + 0.5:
                plate = h
            a = -2.2 + (self.middle + 1.2 + 2.2) * self.ease(x, 0.0, SLIDE) if x < LOWER else self.middle + 1.2 + (self.lines[0] - self.middle - 1.2) * self.ease(x, LOWER + 0.3, ROLL)
            o.pos, o.h, o.hdg = self.w(a), h if x < LOWER else low + (DOLLY["floor"] - low) * self.ease(x, LOWER + 3.0, ROLL), self.turned
            o.state = 0.0
            if x > ROLL:                                            # it rides on its dolly from here
                p, _ = dollies["way"].pose(dollies["here"] + sum(dollies["pitch"] * self.ease(t - i * BLOCK, -10.0, -3.0) for i in range(1, len(self.boxes))) - j * dollies["pitch"], 1.9)
                o.pos = p
                if j == self.right and x > BLOCK - 7.0:
                    o.state = 1.0
        self.loader.state = 100.0 * (plate - PLATE[0]) / (PLATE[1] - PLATE[0])

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if not self.phase:
            return
        if not e.ac or not e.airport or e.frame is None or e.pushing or not e.stopped:
            return self.clear_all()                                 # the aircraft moves: nothing may stand beside it
        self.time += dt
        if self.phase == "drive":
            if self.big:
                self.containers(-1.0)
            for m in self.men:
                m.tick(dt)
            if self.drive(dt):
                self.phase = "walk"
        elif self.phase == "walk":
            for m in self.men:
                m.tick(dt)
            if self.big:
                self.containers(-1.0)
            else:                                                   # the belt goes up to the door
                self.loader.state = min(100.0 * self.lean / TILT, self.loader.state + 20.0 * dt)
            if not any(m.way for m in self.men) and (self.big or self.loader.state >= 100.0 * self.lean / TILT):
                self.phase, self.t = "out", -1.5
        elif self.phase == "out":
            self.t += dt
            self.scene(min(self.t, self.full), dt)
            if self.t > self.full + 2.0:
                self.found, self.prize = True, self.bags.pop(self.which - 1, None)
                self.phase, self.t = "in", self.full
                log.info("the bag was found after %.0f s", self.time)
        elif self.phase == "in":
            self.t -= dt * BACK
            self.scene(self.t, dt, True)
            if self.t < -1.0:
                self.phase = "leave"
                for m, p in enumerate(self.men):
                    side = 1 if m == 0 else -1
                    p.directed, p.stand, p.face = False, 0.0, None
                    p.go([self.w(self.hand + 3.0, LANE * side), self.w(FAR + 1.0, LANE * side)], lambda p=p: setattr(p.obj, "dead", True))
        elif self.phase == "leave":
            for m in self.men:
                m.tick(dt)
            self.leave(dt)

    def leave(self, dt):
        """The train first: the loader has to go backwards through where it stood."""
        for t in self.trains:
            t["v"] = min(3.6, t["v"] + 0.7 * dt)
            t["s"] += t["v"] * dt
            self.line_up(t)
            for o in self.boxes:
                o.dead = True
            if t["s"] - t["gaps"][-1] > t["way"].length:
                for o in t["units"]:
                    o.dead = True
        out = geo.dist(self.loader.pos, self.w(FAR))
        if out <= 0.3:
            self.loader.dead = True
        elif all(t["s"] - t["gaps"][-1] - t["here"] > 5.5 for t in self.trains) and all(geo.dist(self.w(self.hand + 3.0), m.obj.pos) > 1.5 * LANE or m.obj.dead for m in self.men):
            down = self.loader.state
            self.loader.state = max(0.0, down - 14.0 * dt)
            if self.big or down < 40.0:
                go = min(out, 1.6 * dt)
                self.loader.pos, self.loader.speed = geo.lerp(self.loader.pos, self.w(FAR), go / out), -1.6
        if self.prize and self.loader.dead:
            self.prize.dead = True
        if self.loader.dead and all(o.dead for t in self.trains for o in t["units"]) and all(m.obj.dead for m in self.men):
            self.clear_all()

    # ------------------------------------------------
    def everything(self):
        return [o for o in [self.loader, self.prize, *(m.obj for m in self.men), *self.bags.values(), *self.boxes, *(o for t in self.trains for o in t["units"])] if o]

    def objects(self):
        return [o for o in self.everything() if not o.dead and not o.under] if self.phase else []

    def discs(self):
        """What our own vehicles have to drive around."""
        if not self.phase:
            return []
        return [(self.loader.pos, 3.2), (self.w(self.hand + 3.0), 5.0)] + [(o.pos, 2.0) for t in self.trains for o in t["units"] if not o.dead]

    def clear_all(self):
        for o in self.everything():
            o.dead = True
        self.reset()

    def snapshot(self):
        return {"state": self.state, "big": self.big} if self.phase else None
