"""Something falls from the sky (user, 2026-12-28): a meteor that breaks apart and burns out high up, one that reaches the sea or the ground, or a satellite that breaks into glowing pieces.

For the stories it looks like roadworks.py: may, call, state, why, at, release, forget. Nobody knows of it before: the story begins when it is seen. The way is a straight line, worked out as Fall.at(t);
the models are made by build/fall_models.py. All places are metres from the point on the ground below the end of its way, turned into latitude and longitude as in launch.py.

Real ones glow 80 to 120 km up, where nobody sees them from a cockpit in the simulator. Here they come into sight at 67,000 ft and break apart between 40,000 and 20,000 ft (user, 2026-12-28)."""
from __future__ import annotations

import logging
import math
import random
from types import SimpleNamespace

import closer
import geo
import places
from people import Obj

log = logging.getLogger("fall")
KINDS = {"meteor", "impact", "reentry"}
FT = 0.3048
CLOSER = 1 / 5                      # everything is drawn that much smaller and closer, see closer.py
PIECE = 1200.0                      # metres of trail in one model
LAID = 10.0                         # state of a piece when all of it is there
LIFE = {"meteor": 6.5, "impact": 6.5, "reentry": 6.5}                # seconds until a piece has dissolved: the oldest first, so the trail goes from its beginning towards the meteor (user, 2026-12-29)
SMALLER = 0.42                      # the dust and the flash on land: nobody is to be frightened (user, 2026-12-29)
HIGH, APART, BURST, LOW = 20500.0, 12200.0, 8000.0, 6300.0          # metres up: comes into sight; begins to break apart; the last of the meteor has burnt out; the last of the satellite has burnt out
SEA = 1.0                           # feet: ground as low as that is water
READY = 4.0                         # seconds for the simulator to make all of it
WAIT = 6.0                          # seconds for the simulator to say how high the ground is there
PARTS = 9                           # glowing pieces of the satellite
FLASH, CLOUD = 2.5, 45.0           # seconds of the flash; of the dust or the water


def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


class Fall:
    """Where everything is, t seconds after it has come into sight. Metres along its way over the ground (0: its end), to the right of it, and up."""

    def __init__(self, kind, seed=0):
        r = random.Random(seed)
        self.kind = kind
        if kind == "reentry":
            self.slope, self.v, self.low = 20.0, 1500.0, LOW            # slow, and in many pieces
        elif kind == "meteor":
            self.slope, self.v, self.low = 30.0, 2800.0, BURST
        else:
            self.slope, self.v, self.low = 50.0, 2300.0, 0.0
        a = math.radians(self.slope)
        self.dir = math.cos(a), -math.sin(a)
        self.long = (HIGH - self.low) / math.sin(a)
        # the one that reaches the ground is slowed down by the air
        self.slow = 0.62 if kind == "impact" else 0.12
        self.time = self._when(self.long)
        first = (HIGH - APART) / (HIGH - self.low)
        self.bits = [] if kind == "impact" else [(r.uniform(first, first + 0.6 * (1 - first)), r.uniform(-1, 1), r.uniform(-1, 1), r.uniform(0.55, 1.0), r.uniform(0.86, 1.0)) for _ in range(PARTS)]          # breaks off at; to the side; up; size; burns out at
        self.count = int(self.long / PIECE)
        self.lead = self.long - self.count * PIECE              # whole pieces, and the last one ends where it ends: never below the ground (user, 2026-12-28)
        self.life = LIFE[kind]

    def _when(self, s):
        """v falls evenly with the way: v (1 - slow s / long)."""
        k = self.slow / self.long
        return -math.log(1 - k * s) / (k * self.v)

    def flown(self, t):
        if t >= self.time:
            return self.long
        k = self.slow / self.long
        return (1 - math.exp(-k * self.v * max(0.0, t))) / k

    def spot(self, s):
        return (s - self.long) * self.dir[0], 0.0, self.low - (s - self.long) * -self.dir[1]

    def at(self, t):
        q = SimpleNamespace(head=None, trail=[], bits=[], flash=None, cloud=None, done=False)
        s = self.flown(t)
        k = s / self.long
        if t < self.time:
            size = smooth(k / 0.25) * (0.75 + 0.25 * k)
            if self.kind == "reentry":
                size *= 1 - 0.75 * smooth((k - 0.6) / 0.35)
            elif self.kind == "meteor":                          # no explosion: it wears away, and is gone (user, 2026-12-28)
                size *= 1 - smooth((k - 0.45) / 0.55)
            q.head = (*self.spot(s), 100.0 * size)
        for i in range(self.count):
            at = self.lead + i * PIECE
            if s <= at:
                break
            late = t - self._when(min(self.long, at + PIECE))
            state = LAID * min(1.0, (s - at) / PIECE) if late <= 0 else LAID + (100 - LAID) * late / self.life
            if state < 100:
                q.trail.append((i, *self.spot(at), state))
        if self.bits:
            for i, (off, x, y, size, out) in enumerate(self.bits):
                if off < k and t < self.time * out + 0.0:
                    m = (k - off) * self.long                           # so far since it broke off: it falls back, sinks and drifts apart
                    f, _, up = self.spot(s - 0.20 * m * (1.3 - size))
                    q.bits.append((i, f, 0.16 * m * x, up + 0.07 * m * y - 0.03 * m, 100.0 * size * smooth((k - off) / 0.04) * smooth((self.time * out - t) / 0.8)))
        end = t - self.time
        if self.kind == "impact" and 0 <= end < FLASH:
            q.flash = (*self.spot(self.long), 32.0 * smooth(end / 0.12) * (1 - smooth((end - 0.25) / (FLASH - 0.25))))
        if self.kind == "impact" and 0 <= end < CLOUD:
            q.cloud = 45.0 * end / 14.0 if end < 14 else 45 + 55 * (end - 14) / (CLOUD - 14)
        q.done = t > self.time + max(self.life, CLOUD if self.kind == "impact" else 0.0) + 1.0
        return q


def target(e, kind, rng):
    """(latitude, longitude, heading of its way): where it ends, so that the pilot sees it through the windscreen."""
    ac = e.ac
    here = ac["lat"], ac["lon"]
    air = not ac["ground"]
    look = ac["hdg"] + rng.choice((-1, 1)) * rng.uniform(8, 24)
    far = {"meteor": (26, 36) if air else (18, 28), "impact": (38, 48) if air else (16, 24), "reentry": (34, 44) if air else (28, 38)}[kind]
    lat, lon = places.ahead(here, look, rng.uniform(*far) / 1.852)
    way = (look + rng.choice((-1, 1)) * (90 if kind == "reentry" else rng.uniform(75, 115))) % 360
    if kind == "reentry":                                   # it crosses in front of the pilot, half of it on each side
        lat, lon = places.ahead((lat, lon), way, 19.0 / 1.852)
    return lat, lon, way


class Falling:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.phase, self.why, self.t, self.time = None, "", 0.0, 0.0            # coming, there, gone
        self.show = self.map = self.way = self.probe = self.high = None
        self.hdg, self.water = 0.0, False
        self.head = self.flash = self.cloud = self.fume = None
        self.trail, self.bits = [], []

    # ------------------------------------------------ for the stories
    def may(self):
        e = self.e
        return set(KINDS) if e.ac and e.ac.get("lat") is not None and not self.phase and not e.sky_busy() and not e.evac.on and e.config.get("sights", True) and abs(e.ac["lat"]) < 80 else set()

    def call(self, show):
        if show not in self.may():
            return False
        self.reset()
        e = self.e
        lat, lon, self.hdg = target(e, show, e.rng)
        self.map, self.show, self.way = geo.Frame(lat, lon), show, Fall(show, e.rng.random())
        w = self.way
        self.probe = Obj("MX Meteor Flash", (0.0, 0.0), 0.0)                       # stands where it ends: from it comes how high the ground is, and whether it is water
        self.head = Obj("MX Meteor Fifth", (0.0, 0.0), self.hdg)
        self.trail = [Obj("MX Meteor Trail Fifth", (0.0, 0.0), self.hdg) for _ in range(w.count)]
        self.bits = [Obj("MX Meteor Piece Fifth", (0.0, 0.0), self.hdg) for _ in range(PARTS)] if show != "impact" else []
        self.flash = None if show != "impact" else Obj("MX Meteor Flash Fifth", (0.0, 0.0), 0.0)
        self.phase = "coming"
        return True

    @property
    def now(self):
        return self.phase

    @property
    def state(self):
        return self.phase

    @property
    def flying(self):
        """The engine needs a map, also far from any airport."""
        return self.phase is not None

    @property
    def at(self):
        return self.probe.pos if self.probe and self.e.frame else None

    def release(self):
        pass

    def forget(self):
        if self.phase == "coming" and self.t <= 0.0:
            self.clear_all()

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if not self.phase or not e.ac or e.frame is None:
            return
        self.time += dt
        if self.high is None:
            g = self.probe.ground
            self.put(self.way.at(0.0))
            if self.time < READY or g is None and self.time < WAIT:           # the simulator needs a moment to have all of it ready
                return
            self.high, self.water = g or 0.0, g is not None and abs(g) < SEA
            if self.show == "impact":
                self.cloud = Obj("MX Impact Water Fifth" if self.water else "MX Impact Dust Fifth", (0.0, 0.0), self.hdg)
                self.fume = Obj("MX Impact Steam Fifth", (0.0, 0.0), self.hdg + 90.0) if self.water else None          # smoke over the water as well: the water alone was not seen (user)
            log.info("%s, %.0f km away, ends over %s", self.show, places.nm((e.ac["lat"], e.ac["lon"]), (self.map.lat, self.map.lon)) * 1.852, "water" if self.water else "land")
            return
        self.t += dt
        q = self.way.at(self.t)
        self.put(q)
        # it is told once it is over: before, everybody only looks
        if self.phase == "coming" and self.t > self.way.time * (0.45 if self.show == "reentry" else 1.0) + 1.0:
            self.phase = "there"
        if q.done:
            self.clear_all()

    def lay(self, o, f, r, up, state, pitch=0.0):
        a = math.radians(self.hdg)
        p = self.e.frame.xy(*self.map.ll(f * math.sin(a) + r * math.cos(a), f * math.cos(a) - r * math.sin(a)))
        if state > 0.0:
            closer.draw(self.e, o, p, (self.high or 0.0) + up / FT, CLOSER)
        else:
            closer.hide(self.e, o, p)
        o.pitch, o.state = pitch, round(state, 2)

    def put(self, q):
        w = self.way
        self.probe.pos = self.e.frame.xy(self.map.lat, self.map.lon)
        if q.head:
            self.lay(self.head, *q.head, w.slope)
        else:
            self.head.dead = True
        there = {x[0]: x for x in q.trail}
        for i, o in enumerate(self.trail):
            if i in there:
                self.lay(o, *there[i][1:], w.slope)
            elif o.state > 0.0:
                o.dead = True
            else:
                self.lay(o, *w.spot(w.lead + i * PIECE), 0.0, w.slope)
        there = {x[0]: x for x in q.bits}
        for i, o in enumerate(self.bits):
            if i in there:
                self.lay(o, *there[i][1:], w.slope)
            elif o.state > 0.0:
                o.dead = True
            else:
                self.lay(o, *(q.head[:3] if q.head else w.spot(w.long)), 0.0, w.slope)
        if self.flash:
            if q.flash:
                self.lay(self.flash, *q.flash[:3], q.flash[3] * (1.0 if self.water else SMALLER))
            elif self.flash.state > 0.0 or self.t > w.time + FLASH:
                self.flash.dead = True
            else:
                self.lay(self.flash, *w.spot(w.long), 0.0)
        for o in (self.cloud, self.fume):
            if not o:
                continue
            if q.cloud is not None:
                self.lay(o, 0.0, 0.0, 0.0, q.cloud * (1.0 if self.water else SMALLER))
            elif self.t > w.time:
                o.dead = True
            else:
                self.lay(o, 0.0, 0.0, 0.0, 0.0)

    def objects(self):
        return [o for o in (self.probe, self.head, self.flash, self.cloud, self.fume, *self.bits, *self.trail) if o and not o.dead] if self.phase else []

    def clear_all(self):
        for o in (self.probe, self.head, self.flash, self.cloud, self.fume, *self.bits, *self.trail):
            if o:
                o.dead = True
        self.reset()
