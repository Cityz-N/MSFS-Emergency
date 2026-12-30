"""Another aircraft takes off or lands on a runway that crosses the pilot's own (user, 2026-12-28): while he lands, or while he waits to take off.

For the stories it looks like strangers.py: may, call, state, why, at, release, forget. Only where two runways really cross. It is timed so that it is over the crossing well before the pilot gets there,
and it is gone before it could ever touch him. How high the runway is comes from five points along it: the simulator is asked."""
from __future__ import annotations

import logging
import math
import time

import geo
import strangers
from people import Obj

log = logging.getLogger("crossing")
DEPART, ARRIVE = {"xdepart", "gdepart"}, {"xarrive", "garrive"}         # x...: in front of a landing. g...: in front of a take-off
AIR, GROUND = {"xdepart", "xarrive"}, {"gdepart", "garrive"}
KINDS = AIR | GROUND
#          m/s2 on the runway, m/s when it lifts off, degrees it climbs, m/s over the threshold
FLIES = {"airliner": (2.0, 74.0, 8.0, 70.0), "bizjet": (2.4, 60.0, 9.0, 58.0), "prop": (1.8, 31.0, 5.0, 32.0)}
QUICK = 21.0                                                # m/s after a landing, as long as the crossing is still ahead
START, TOUCH, BRAKE, ROLL = 40.0, 380.0, 1.9, 9.0           # metres: where it lines up; where it touches down; m/s2 and m/s after that
ROUND = 1300.0                                              # metres: how round it goes from the ground into its climb
STEP = 0.1
CLOSEST = 4.8                                               # nautical miles before the runway: any nearer it would come too late
ROLLS = 0.9                                                 # nautical miles before the runway where the pilot is when a take-off begins to roll (user, 2026-12-28)
OVER = 0.45                                                 # so far out is the pilot when it goes over the crossing: a landing one, less than 2 miles (user, 2026-12-28)
NOTICE = 45.0                                               # seconds before the crossing the tower speaks up, in front of a landing: not minutes before (user, 2026-12-29: still a little too soon)
SAID = 4.1                                                  # nautical miles: by then at the latest, for he has to be able to go around in good time
HOLD = 20.0                                                 # seconds from the word of the tower to the crossing, at least, for who waits on the ground
POINTS = 5
FT = 0.3048


def meets(r, x):
    """Where two runways cross: (metres along the first, along the second), or None."""
    t = math.radians(geo.turn(r.heading, x.heading))
    if abs(math.sin(t)) < 0.34:
        return None
    f, s = r.local(x.threshold)
    along = -s / math.sin(t)
    mine = f + along * math.cos(t)
    return (mine, along) if 0.0 <= along <= x.length and 0.0 <= mine <= r.length else None


def crossings(ap, r):
    """[(the other runway from one of its ends, metres along the pilot's, along the other)]"""
    return [(x, *m) for x in ap.runways if x is not r for m in [meets(r, x)] if m]


def any_crossing(ap):
    """Do any two runways cross here? Kept with the airport: they do not move."""
    got = getattr(ap, "_crossing", None)
    if got is None:
        got = ap._crossing = any(meets(a, b) for i, a in enumerate(ap.runways) for b in ap.runways[i + 1:])
    return got


def departure(sort, far=16000.0):
    """[(metres along the runway, metres high, m/s, pitch)] every STEP seconds, from the moment it lets go of its brakes."""
    a, vr, up, _ = FLIES[sort]
    s, v, out, lift, slope = START, 0.0, [], None, math.tan(math.radians(up))
    while s < far:
        d = 0.0 if lift is None else s - lift
        high = d * d / (2 * ROUND) if d < slope * ROUND else slope * d - slope * slope * ROUND / 2
        nose = 0.0 if lift is None else min(up + 2.0, 2.0 + d / 45.0) if d > 0 else 0.0
        out.append((s, high, v, -nose))
        if v < vr:
            v = min(vr, v + a * STEP)
        else:
            lift = s if lift is None else lift
            v = min(vr * 1.25, v + 0.5 * STEP)
        s += v * STEP
    return out


def arrival(sort, before, end, over=0.0):
    """The same for a landing, from so many metres before the runway to the end of its way. over: it does not dawdle before it is over the crossing."""
    v = FLIES[sort][3]
    s, out, slope = -before, [], math.tan(math.radians(3.0))
    while s < end - 1.0:
        d = TOUCH - s
        high = 0.0 if d <= 0 else slope * d if d > 260.0 else slope * d * (0.55 + 0.45 * d / 260.0)
        nose = 2.5 if d > 260.0 else 2.5 + 2.5 * (1 - d / 260.0) if d > 0 else max(0.0, 5.0 + d / 40.0)
        out.append((s, high, v, -nose))
        if d <= 0:
            v = max(ROLL if s > over else min(v, QUICK), v - BRAKE * STEP)
        s += v * STEP
    return out + [(end, 0.0, 0.0, 0.0)]


def passes(table, along):
    """Seconds after which it is there."""
    return next((i * STEP for i, q in enumerate(table) if q[0] >= along), len(table) * STEP)


class Crossing:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.phase, self.why, self.show, self.time, self.t, self.late = None, "", None, 0.0, 0.0, 0.0                # coming, there, gone, no
        self.strip = self.own = self.obj = self.path = None                     # the other runway, the pilot's, the aircraft, its way after the landing
        self.sort, self.table, self.cross, self.probes, self.rest = "", [], (0.0, 0.0), [], 0.0

    # ------------------------------------------------ for the stories
    def may(self):
        e = self.e
        if self.phase or not e.config.get("strangers", True) or not e.airport or not e.ac or e.wild or e.afloat or not e.frame or len(e.strangers.missing) >= len(strangers.SORTS) or not any_crossing(e.airport):
            return set()
        if not e.ac["ground"]:
            return set(AIR) if (e.final() or 0.0) >= CLOSEST else set()
        return set(GROUND) if self.waiting() else set()

    def waiting(self):
        """The runway on which the pilot stands, or before which he waits, or None."""
        e = self.e
        if e.gs > 6.0:
            return None
        r, on = strangers.Scene(e.strangers, "standing").runway()
        if not r:
            return None
        a, x = r.local(e.pos)
        return r if on is not None or -150.0 < a < r.length + 150.0 and abs(x) < r.width / 2 + 140.0 else None

    def call(self, show):
        if show not in self.may():
            return False
        self.reset()
        self.show = show
        self.phase = "coming" if self.plan() else "no"
        return True

    @property
    def now(self):
        return self.phase

    @property
    def state(self):
        """ready: it stands on its runway, or is on its way in, and nobody has said a word about it."""
        return "coming" if self.phase == "ready" else self.phase

    @property
    def at(self):
        return self.obj.pos if self.obj else None

    @property
    def wanted(self):
        return self.phase in ("coming", "ready", "there", "gone")

    def release(self):
        pass

    def forget(self):
        """Nobody waits for it any more. What is on its way goes on."""
        if self.phase in ("no", "coming", "ready"):
            self.clear_all()

    # ------------------------------------------------ which runway, and when
    def plan(self):
        e, h = self.e, strangers.Scene(self.e.strangers, "standing")
        air = self.show in AIR
        r = e.airport.landing_runway(e.pos, e.hdg) if air else self.waiting()
        self.why = "alone"                                  # no other runway crosses this one: the story does not happen
        if not r:
            return False
        mine = r.local(e.pos)[0]
        blows, kt = e.ac.get("wind") or (0.0, 0.0)
        found = [q for q in crossings(e.airport, r) if air or q[1] > mine + 170.0]
        for x, ar, ax in sorted(found, key=lambda q: -kt * math.cos(math.radians(geo.turn(q[0].heading, blows))) + e.rng.uniform(0, 6)):
            sort = next((k for k, q in strangers.SORTS.items() if e.craft.span >= q["least"] and k not in e.strangers.missing and self.fits(k, x, ax)), None)
            if not sort:
                continue
            if h.landing(x) or any(-200.0 < x.local(p)[0] < x.length + 200.0 and abs(x.local(p)[1]) < 60.0 + half for p, half in strangers.real(e)):
                self.why = "taken"
                continue
            self.strip, self.own, self.sort, self.cross = x, r, sort, (ar, ax)
            self.course(h, mine)
            return True
        return False

    def fits(self, sort, x, ax):
        a, vr, _, vt = FLIES[sort]
        if self.show in DEPART:
            return x.length > START + vr * vr / (2 * a) * 1.2 and ax > START + 250.0
        return x.length > TOUCH + (vt * vt - ROLL * ROLL) / (2 * BRAKE) + 150.0 and ax < 2600.0

    def course(self, h, mine):
        """Its whole way, and the moment when it begins."""
        e, x, ax = self.e, self.strip, self.cross[1]
        k = strangers.SORTS[self.sort]
        mid = lambda a: geo.step(x.threshold, x.heading, a)
        # seconds until it is to be over the crossing
        left = (-mine / 1852 - OVER) * 1852 / max(30.0, e.gs * 1.0) if self.show in AIR else HOLD + 6.0
        if self.show in DEPART:
            self.path, self.table = geo.Path([mid(0.0), mid(20000.0)]), departure(self.sort)
            wait = (-mine / 1852 - ROLLS) * 1852 / max(30.0, e.gs * 1.0) if self.show in AIR else left - passes(self.table, ax)
        else:
            slow = TOUCH + (FLIES[self.sort][3] ** 2 - ROLL * ROLL) / (2 * BRAKE)
            slow = max(slow, ax + 190.0)                    # it leaves the runway behind the crossing, not before
            off = h.way_out(x, slow, 60.0)
            far = [p for p in off or () if x.local(p)[0] > slow] or [mid(x.length - 60.0)]
            self.path = strangers.smooth([mid(-9000.0), mid(-3000.0), mid(0.0), mid(slow)] + far, k["radius"])
            end = self.path.length - 9000.0
            near = passes(arrival(self.sort, 0.0, end, ax), ax)
            before = max(900.0, min(8500.0, (left - near) * FLIES[self.sort][3]))
            self.table = arrival(self.sort, before, end, ax)
            wait = left - passes(self.table, ax)
        self.t = -max(3.0, wait) if self.show in DEPART else -max(0.0, wait)
        name = e.strangers.title(self.sort)
        self.obj = Obj(name[0], mid(START), x.heading)
        self.obj.plane, self.obj.livery = self.sort, name[1]
        self.probes = [Obj("MX Meteor Flash", mid(x.length * i / (POINTS - 1)), 0.0) for i in range(POINTS)]
        self.put(0.0)

    # ------------------------------------------------ every frame
    def ground(self, a):
        """Feet above the sea, so many metres along its runway. Until the simulator has said so: as high as the pilot stands or flies above."""
        ac = self.e.ac
        spare = ac["alt"] - ac["height"] / FT if ac.get("alt") is not None and ac.get("height") is not None else 0.0
        q = [spare if o.ground is None else o.ground for o in self.probes]
        x = max(0.0, min(POINTS - 1.001, a / self.strip.length * (POINTS - 1)))
        return q[int(x)] + (q[int(x) + 1] - q[int(x)]) * (x - int(x))

    def put(self, t):
        i = max(0.0, min(len(self.table) - 1.001, t / STEP))
        a, b = self.table[int(i)], self.table[int(i) + 1]
        s, high, v, pitch = (p + (q - p) * (i - int(i)) for p, q in zip(a, b))
        o, k = self.obj, strangers.SORTS[self.sort]
        off = 0.0 if self.show in DEPART else 9000.0
        o.pos = self.path.at(s + off)
        if self.show in DEPART or s < TOUCH:
            o.hdg = self.strip.heading
        else:
            want = geo.heading(self.path.at(s + off + k["main"]), self.path.at(s + off + k["gear"]))
            o.hdg = (o.hdg + max(-1.6, min(1.6, geo.turn(o.hdg, want)))) % 360
        o.speed, o.pitch = v, pitch
        o.alt = self.ground(s) + ((o.rest or k["h"]) + high) / FT
        self.s = s

    def tick(self, dt):
        e = self.e
        if not self.phase or self.phase == "no":
            return
        if not e.ac or not e.airport or e.frame is None:
            return self.clear_all()
        self.time += dt
        if e.others:
            e.others.looking = time.time()
        if self.obj.failed:
            e.strangers.missing.add(self.sort)
            return self.stop("no", "room")
        if self.phase == "coming":
            self.late += dt
            made = not e.live or self.obj.sim_id is not None
            if not made or self.time < 1.0 or None in [o.ground for o in self.probes] and self.time < 5.0:
                if self.late > 25.0:
                    return self.stop("no", "room")
                self.t += dt if self.t < -3.0 else 0.0      # the time that this takes is not lost
                return self.put(0.0)
            self.phase = "ready"
            log.info("%s on runway %s, crosses %s after %.0f m, there in %.0f s", self.sort, self.strip.name, self.own.name, self.cross[1], passes(self.table, self.cross[1]) - self.t)
        self.t += dt
        if self.t > 0.0:
            self.put(self.t)
        if self.phase == "ready" and (self.show in GROUND or passes(self.table, self.cross[1]) - self.t < NOTICE or (e.final() or 0.0) < SAID):
            self.phase = "there"
        if self.phase == "there" and self.s > self.cross[1] + 170.0:
            self.phase, self.time = "gone", 0.0
        high = e.ac.get("alt")
        away = geo.dist(self.obj.pos, e.pos)
        if away < 110.0 + e.craft.span / 2 and (e.gs > 3.0 or not e.ac["ground"]) and (high is None or abs(high - self.obj.alt) * FT < 90.0):
            log.info("taken away, too close to the pilot's aircraft")
            return self.stop("gone", "")
        done = self.t / STEP >= len(self.table) - 1
        if self.phase == "gone" and (away > 12000.0 or done and (away > 2500.0 or self.time > 150.0)):
            self.clear_all()

    def stop(self, phase, why):
        for o in (self.obj, *self.probes):
            o.dead = True
        self.phase, self.why, self.probes = phase, why, []
        if phase == "gone":
            self.clear_all()

    def objects(self):
        return [o for o in (self.obj, *self.probes) if o and not o.dead] if self.phase else []

    def clear_all(self):
        for o in (self.obj, *self.probes):
            if o:
                o.dead = True
        self.reset()

    def snapshot(self):
        o = self.obj
        if not o or o.dead or self.phase not in ("ready", "there", "gone"):
            return []
        k = strangers.SORTS[self.sort]
        x, y = geo.step(o.pos, o.hdg, (k["nose"] + k["tail"]) / 2)
        return [{"id": o.id, "x": round(x, 1), "y": round(y, 1), "hdg": round(o.hdg), "len": round(k["nose"] - k["tail"]), "span": round(k["span"])}]
