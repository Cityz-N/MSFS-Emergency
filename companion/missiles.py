"""Missiles over areas of conflict, all of them intercepted high up, and a test missile that falls into the open sea (user, 2026-12-28).

For the stories it looks like roadworks.py: may, call, state, why, at, release, forget. Rules: nothing but the test missile comes further down than LOWEST, and that one only where there is water; all of it
is far from the pilot. The texts name the area and nobody else: these are real places where people live."""
from __future__ import annotations

import logging
import math
import random
from types import SimpleNamespace

import closer
import detour
import geo
import places
from people import Obj

log = logging.getLogger("missiles")
KINDS = {"raid", "splash"}
FT = 0.3048
CLOSER = 1 / 5                                  # everything is drawn that much smaller and closer, see closer.py
# what it is called, latitude, longitude, radius in nautical miles, what can be seen there
ZONES = [("the Gulf", 26.6, 52.3, 280.0, "raid"), ("Israel", 31.6, 35.0, 130.0, "raid"), ("Ukraine", 49.0, 32.0, 300.0, "raid"), ("the southern Red Sea", 15.0, 42.0, 260.0, "raid"),
         ("Cuba", 21.8, -79.6, 330.0, "raid"),
         ("the Sea of Japan", 40.2, 133.0, 220.0, "splash")]
SHUT = ("The whole area is closed to all traffic, and everybody inside has to leave it now.", "The whole airspace is closed, and so is this airport. Nobody takes off or lands until it's over.",
        "The whole airspace is closed, and so is {dest}. Nobody lands there until it's over.", "The airspace there is closed until it has come down.")
MANY = (8, 9, 10)                               # more of them (user, 2026-12-28)
AIRBORNE = 0.35                                 # so many of the interceptors come from fighters high up, out of sight (user, 2026-12-29)
FROM = 6000.0, 9000.0                           # metres up: there those begin
LAND = {"the Gulf": ((25.0, 55.6), (25.2, 51.2), (26.2, 49.8), (29.2, 47.6), (24.0, 53.6)), "Israel": ((31.4, 34.9), (32.6, 35.2)), "the southern Red Sea": ((15.4, 43.4), (14.0, 43.9), (15.2, 39.5), (17.0, 42.9))}          # open country behind the coast: there they are heading, and never arrive (user, 2026-12-29)
SHIPS = 3                                       # so many of the interceptors may come from warships, where their place is water
PIECE, LAID, LIFE = 2400.0, 10.0, 9.0         # metres of an interceptor's smoke in one model; its state once it is there; seconds until it has dissolved
HIGH, TOP, LOWEST = 20500.0, 12000.0, 7000.0    # metres above the ground: comes into sight; the interceptors meet them between these two
BITS, BURNT = 2, 4.5                            # glowing pieces after a hit, and seconds until they have burnt out
FLASH, PUFF = 1.6, 16.0                         # seconds
SEA, READY, WAIT, TRIES = 1.0, 4.0, 6.0, 7
LINGER = 0.5                                    # seconds that a missile is still seen after the hit: it was gone before the interceptor had reached it (user)
LATE = 34.0                                     # and to the test missile: that is announced early (user, 2026-12-29)
AFTER = 14.0                                    # seconds from the warning to the first one


def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def zone(ac):
    """The area where the pilot is, or None."""
    if not ac or ac.get("lat") is None:
        return None
    return next((z for z in ZONES if places.nm((ac["lat"], ac["lon"]), z[1:3]) < z[3]), None)


def shut(to, z):
    """Is that airport closed? Everything in the area is, to its edge (user, 2026-12-29: "nobody should go there")."""
    return places.nm(to, z[1:3]) < z[3]


def area(ac):
    """What is closed around the pilot, for detour.py. None: nothing is."""
    z = zone(ac)
    if not z or z[4] != "raid":
        return None
    others = [q for q in ZONES if q[4] == "raid" and q is not z]
    return detour.Area(z[1], z[2], z[3], lambda p: any(places.nm(p, q[1:3]) < q[3] for q in others))


def words(ac, plan=None):
    """For the stories: the area, and what is closed because of it. The airport where the pilot stands, or his destination, if that is in there as well."""
    z, to = zone(ac), (plan or {}).get("dest_pos")
    if not z:
        return None
    k = 3 if z[4] != "raid" else 1 if ac.get("ground") else 2 if to and shut(to, z) else 0
    return {"zone": z[0], "danger": z[4], "shut": SHUT[k]}


class Arc:
    """A ballistic way: over its highest point when it comes into sight, then steeper and steeper. long: seconds until the end; fast: metres per second over the ground."""

    def __init__(self, end, heading, long, fast):
        self.end, self.long, self.fast = end, long, fast
        self.dir, self.fall = (math.sin(heading), math.cos(heading)), 2.0 * (HIGH - end[2]) / long

    def at(self, left):
        """(east, north, up, degrees that it points down), so many seconds before the end."""
        t = max(0.0, min(self.long, left))
        return self.end[0] - self.dir[0] * self.fast * t, self.end[1] - self.dir[1] * self.fast * t, self.end[2] + self.fall * t * (1.0 - t / (2.0 * self.long)), math.degrees(math.atan2(self.fall * (1.0 - t / self.long), self.fast))


class Raid:
    """Where everything is, t seconds after the first one has come into sight. Metres to the east, north and up from the point below the middle."""

    def __init__(self, seed=0, hdg=90.0):
        r = random.Random(seed)
        self.all = []
        for i in range(r.choice(MANY)):
            come = math.radians(hdg + r.uniform(-7, 7))
            hit = r.uniform(-9000, 9000), r.uniform(-6500, 6500), r.uniform(LOWEST + 1200, TOP)
            arc = Arc(hit, come, r.uniform(23.0, 29.0), r.uniform(800.0, 980.0))
            slope = math.radians(arc.at(0.0)[3])
            v = math.hypot(arc.fast, arc.fall)
            way = math.sin(come) * math.cos(slope), math.cos(come) * math.cos(slope), -math.sin(slope)
            begin = i * r.uniform(2.2, 3.6)
            meet = begin + arc.long
            a = r.uniform(0, math.tau)
            low = r.uniform(*FROM) if r.random() < AIRBORNE else 0.0
            high = hit[2] - low
            n = math.ceil(math.hypot(high, r.uniform(7000, 9500) if low else r.uniform(3500, 6000)) / PIECE)          # whole pieces of smoke: the last one ends at the hit
            out = math.sqrt((n * PIECE) ** 2 - high ** 2)        # the interceptor starts so far beside the point below
            base = hit[0] + out * math.cos(a), hit[1] + out * math.sin(a), low
            up = math.dist(base, hit)
            bits = [(r.uniform(-150, 150), r.uniform(-150, 150), r.uniform(0.6, 1.0)) for _ in range(BITS)]
            self.all.append(SimpleNamespace(hit=hit, way=way, arc=arc, begin=begin, meet=meet, base=base, up=up, rise=up / 780.0, bits=bits, v=v, slope=math.degrees(slope), come=math.degrees(come)))
        self.first = min(0.0, *(m.meet - m.rise for m in self.all))
        self.last = max(m.meet for m in self.all) + LINGER
        self.pieces = [round(m.up / PIECE) for m in self.all]

    def climbed(self, m, t):
        """Metres that the interceptor has flown."""
        k = max(0.0, min(1.0, (t - m.meet + m.rise) / m.rise))
        return m.up * k ** 1.5

    def tilt(self, m):
        """(heading, how far down it points) of the interceptor's way."""
        d = [b - a for a, b in zip(m.base, m.hit)]
        return math.degrees(math.atan2(d[0], d[1])) % 360, -math.degrees(math.asin(d[2] / m.up))

    def at(self, t):
        t += self.first
        q = SimpleNamespace(heads=[], chasers=[], smoke=[], flashes=[], bits=[], puffs=[], done=t > self.last + max(LIFE, PUFF) + 2.0, over=t > self.last)
        for i, m in enumerate(self.all):
            if m.begin <= t < m.meet + LINGER:
                x, y, z, down = m.arc.at(m.meet - t)
                q.heads.append((i, x, y, z, 100.0 * smooth((t - m.begin) / 1.5) * (1.0 - smooth((t - m.meet) / LINGER)), down))
            s = self.climbed(m, t)
            if 0.0 < s < m.up:
                q.chasers.append((i, *(a + (b - a) * s / m.up for a, b in zip(m.base, m.hit)), 100.0 * smooth(s / 300.0)))
            for k in range(self.pieces[i]):
                at = k * PIECE
                if s <= at:
                    break
                full = m.meet - m.rise + m.rise * min(1.0, (at + PIECE) / m.up) ** (1 / 1.5)
                state = LAID * min(1.0, (s - at) / PIECE) if t <= full else LAID + (100 - LAID) * (t - full) / LIFE
                if state < 100:
                    q.smoke.append((i, k, *(a + (b - a) * at / m.up for a, b in zip(m.base, m.hit)), state))
            e = t - m.meet
            if 0 <= e < FLASH:
                q.flashes.append((i, *m.hit, 40.0 * smooth(e / 0.08) * (1 - smooth((e - 0.15) / (FLASH - 0.15)))))
            if 0 <= e < PUFF:
                q.puffs.append((i, *m.hit, 100.0 * (e / PUFF) ** 0.6))
            if 0 <= e < BURNT:
                for k, (x, y, z) in enumerate(m.bits):
                    f = 260.0 * (1 - math.exp(-e / 1.6))
                    q.bits.append((i * BITS + k, m.hit[0] + x * e + m.way[0] * f, m.hit[1] + y * e + m.way[1] * f, m.hit[2] - 9.0 * e * e * z - 30.0 * e, 55.0 * z * (1 - smooth((e - 2.0) / (BURNT - 2.0)))))
        return q


class Splash:
    """The test missile: down into the sea."""
    def __init__(self, seed=0, hdg=90.0):
        self.time = 30.0
        self.arc = Arc((0.0, 0.0, 0.0), math.radians(hdg), self.time, 850.0)

    def at(self, t):
        q = SimpleNamespace(head=None, plume=None, flash=None, over=t > self.time, done=t > self.time + 120.0)
        if 0 <= t < self.time:
            x, y, z, down = self.arc.at(self.time - t)
            q.head = x, y, z, 100.0 * smooth(t / 1.5), down
        e = t - self.time
        if 0 <= e < FLASH:
            q.flash = 34.0 * smooth(e / 0.1) * (1 - smooth((e - 0.2) / (FLASH - 0.2)))
        if 0 <= e < 120.0:
            q.plume = 45.0 * e / 14.0 if e < 14 else 45 + 55 * (e - 14) / 106.0
        return q


class Missiles:
    def __init__(self, engine):
        self.e, self.news = engine, []
        self.reset()

    def reset(self):
        self.phase, self.why, self.t, self.time, self.tried, self.told = None, "", 0.0, 0.0, 0, False           # coming, there, gone, no
        self.show = self.map = self.way = self.probe = self.high = None
        self.hdg, self.sets, self.bases, self.ships = 0.0, {}, [], []

    # ------------------------------------------------ for the stories
    def may(self):
        e = self.e
        z = zone(e.ac)
        return {z[4]} if z and not self.phase and not e.sky_busy() and not e.evac.on else set()

    def call(self, show):
        if show not in self.may():
            return False
        self.reset()
        self.news, self.show, self.phase = [], show, "coming"
        self.place()
        return True

    def place(self):
        """Ahead of the pilot, to be seen through the windscreen, and far enough away."""
        e, r = self.e, self.e.rng
        ac = e.ac
        here = ac["lat"], ac["lon"]
        look = ac["hdg"] + r.choice((-1, 1)) * (r.uniform(8, 22) + 14 * self.tried)
        far = r.uniform(56, 62) if not ac["ground"] else r.uniform(40, 48)          # further away (user, 2026-12-29); closer.py cannot do more than 75
        spots = [(places.nm(here, q) * 1.852, abs(geo.turn(look, places.bearing(here, q))), q) for q in LAND.get((zone(ac) or ("",))[0], ())]
        spots = [q for q in spots if (40 if ac["ground"] else 50) < q[0] < 63 and q[1] < 50]
        lat, lon = min(spots)[2] if spots and self.show == "raid" and self.tried == 0 else places.ahead(here, look, far / 1.852)
        self.hdg = (look + r.choice((-1, 1)) * r.uniform(70, 110)) % 360                    # they cross in front of him, and never come towards him
        back = places.bearing((lat, lon), here)
        goals = [places.bearing((lat, lon), q) for q in LAND.get((zone(ac) or ("",))[0], ()) if self.show == "raid"]
        goals = [h for h in goals if abs(geo.turn(h, back)) > 50.0]
        if goals:
            self.hdg = min(goals, key=lambda h: abs(abs(geo.turn(look, h)) - 90.0)) % 360
        self.map, self.high, self.time = geo.Frame(lat, lon), None, 0.0
        self.tried += 1
        self.probe = Obj("MX Meteor Flash", (0.0, 0.0), 0.0)
        if self.show == "splash":
            self.way = Splash(0, self.hdg)
            self.sets = {"head": [Obj("MX Missile Fifth", (0.0, 0.0), self.hdg)], "plume": [Obj("MX Impact Water Fifth", (0.0, 0.0), 0.0), Obj("MX Impact Steam Fifth", (0.0, 0.0), 90.0)], "flash": [Obj("MX Meteor Flash Fifth", (0.0, 0.0), 0.0)]}
            return
        w = self.way = Raid(r.random(), self.hdg)
        n = len(w.all)
        self.bases = [Obj("MX Meteor Flash", (0.0, 0.0), 0.0) for _ in range(n)]            # to know which of the interceptors start from water
        self.sets = {"heads": [Obj("MX Missile Fifth", (0.0, 0.0), m.come % 360) for m in w.all], "chasers": [Obj("MX Interceptor Fifth", (0.0, 0.0), w.tilt(m)[0]) for m in w.all],
                     "flashes": [Obj("MX Meteor Flash Fifth", (0.0, 0.0), 0.0) for _ in range(n)], "puffs": [Obj("MX Burst Smoke Fifth", (0.0, 0.0), 40.0 * i) for i in range(n)],
                     "bits": [Obj("MX Meteor Piece Fifth", (0.0, 0.0), m.come % 360) for m in w.all for _ in range(BITS)],
                     "smoke": [Obj("MX Interceptor Smoke Fifth", (0.0, 0.0), w.tilt(m)[0]) for i, m in enumerate(w.all) for _ in range(w.pieces[i])]}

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
        if self.phase in ("coming", "no"):
            self.clear_all()

    def take(self):
        out, self.news = self.news, []
        return out

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if not self.phase or self.phase == "no" or not e.ac or e.frame is None:
            return
        self.time += dt
        if self.high is None:
            g = self.probe.ground
            self.park()
            if self.time < READY or None in (g, *(o.ground for o in self.bases)) and self.time < WAIT:
                return
            if self.show == "raid" and g is not None and abs(g) < SEA and self.tried < TRIES:                 # over land: that is what they are aimed at, not at the sea (user, 2026-12-29)
                for o in self.everything():
                    o.dead = True
                self.place()
                return
            if self.show == "splash" and (g is None or abs(g) >= SEA):              # only where it is known to be water
                for o in self.everything():
                    o.dead = True
                if self.tried < TRIES:
                    self.place()
                else:
                    self.phase, self.why = "no", "room"
                return
            self.high, self.phase, self.t = g or 0.0, "there", -(LATE if self.show == "splash" else AFTER)
            for m, o in zip(self.way.all if self.bases else (), self.bases):
                if o.ground is not None and abs(o.ground) < SEA and m.base[2] == 0.0 and len(self.ships) < SHIPS:
                    self.ships.append(Obj("MX Warship Fifth", o.pos, e.rng.uniform(0, 360)))
                    self.ships[-1].map = m.base[:2]
                o.dead = True
            self.bases = []
            log.info("%s, %.0f km away", self.show, places.nm((e.ac["lat"], e.ac["lon"]), (self.map.lat, self.map.lon)) * 1.852)
        self.t += dt
        if self.t < 0.0:
            return self.park()
        q = self.way.at(self.t)
        if q.over and not self.told:
            self.told = True
            self.news.append("splashed" if self.show == "splash" else "allclear")
        self.put(q)
        if q.done:
            self.clear_all()

    def lay(self, o, x, y, up, state, pitch=0.0):
        p = self.e.frame.xy(*self.map.ll(x, y))
        if state > 0.0:
            closer.draw(self.e, o, p, (self.high or 0.0) + up / FT, CLOSER)
        else:
            closer.hide(self.e, o, p)
        o.pitch, o.state = pitch, round(state, 2)

    def park(self):
        """All of it waits in its place, and nothing of it is to be seen."""
        self.stand()
        for o in (o for objs in self.sets.values() for o in objs):
            self.lay(o, 0.0, 0.0, 0.0, 0.0)

    def stand(self):
        """What is on the ground or on the water."""
        spot = lambda x, y: self.e.frame.xy(*self.map.ll(x, y))
        self.probe.pos = spot(0.0, 0.0)
        for m, o in zip(self.way.all if self.bases else (), self.bases):
            o.pos = spot(*m.base[:2])
        for o in self.ships:
            closer.draw(self.e, o, spot(*o.map), 0.0, CLOSER)

    def put(self, q):
        w, s = self.way, self.sets
        self.stand()
        seen = {}
        if self.show == "splash":
            if q.head:
                seen["head"] = {0: q.head}
            if q.plume is not None:                             # the water, and smoke over it: the water alone was not seen (user)
                seen["plume"] = {k: (0.0, 0.0, 0.0, q.plume, 0.0) for k in (0, 1)}
            if q.flash is not None:
                seen["flash"] = {0: (0.0, 0.0, 20.0, q.flash, 0.0)}
        else:
            seen["heads"] = {i: tuple(x) for i, *x in q.heads}
            seen["chasers"] = {i: (*x, w.tilt(w.all[i])[1]) for i, *x in q.chasers}
            seen["flashes"], seen["puffs"] = ({i: (*x, 0.0) for i, *x in rows} for rows in (q.flashes, q.puffs))
            seen["bits"] = {i: (*x, 60.0) for i, *x in q.bits}
            before = [sum(w.pieces[:i]) for i in range(len(w.pieces))]
            seen["smoke"] = {before[i] + k: (*x, w.tilt(w.all[i])[1]) for i, k, *x in q.smoke}
        for name, objs in s.items():
            for i, o in enumerate(objs):
                if i in seen.get(name, ()):
                    x, y, up, state, pitch = seen[name][i]
                    self.lay(o, x, y, up, max(state, 0.01), pitch)
                elif o.state > 0.0:
                    o.dead = True                               # it has been, and is gone
                else:
                    self.lay(o, 0.0, 0.0, 0.0, 0.0)

    def everything(self):
        return [o for o in (self.probe, *self.bases, *self.ships, *(o for objs in self.sets.values() for o in objs)) if o]

    def objects(self):
        return [o for o in self.everything() if not o.dead] if self.phase else []

    def clear_all(self):
        for o in self.everything():
            o.dead = True
        self.reset()
