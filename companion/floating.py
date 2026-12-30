"""A hot air balloon that has broken loose, with nobody on board (user, 2026-12-28). Drones are stories only: they are too small to be seen (user).

For the stories it looks like roadworks.py: may, call, state, why, at, release, forget. The models are made by build/floating_models.py. All places are metres from where it began, turned into latitude
and longitude, as in launch.py. Nothing of it ever touches the pilot's aircraft: what would come too close is taken away."""
from __future__ import annotations

import logging
import math

import geo
from people import Obj

log = logging.getLogger("floating")
PASS, FIELD, RUNWAY = {"balloonpass", "balloonspass"}, {"balloonfield", "balloonsfield"}, {"balloonfinal"}          # beside the pilot in the air; over the airport while he is on the ground; in front of a landing
KINDS = PASS | FIELD | RUNWAY
LOW = 15000.0                                               # feet above the ground: higher up there is none
NEAR = 330.0                                                # metres beside him
READY = 1.5
AXIS = 330.0                                                # metres beside the approach: from there on nobody has to go around any more
TOUCH = 110.0                                               # metres: closer to the pilot's wing tips it is gone
SEVERAL = (3, 5)                                            # of them, when a whole festival has broken loose (user, 2026-12-28)
ROUND, ABOVE, HASTE = 85.0, 18.0, 52.0                      # the police helicopter: metres around the balloon, and above it; m/s on its way there (user, 2026-12-28)
LOOKS = ("MX Hot Air Balloon", "MX Hot Air Balloon 2")
FT = 0.3048


class Thing:
    def __init__(self, title, x, y, z, hdg=0.0):
        self.obj, self.x, self.y, self.z = Obj(title, (0.0, 0.0), hdg), x, y, z
        self.sway = self.obj.id * 1.7


class Floating:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.phase, self.why, self.show, self.time = None, "", None, 0.0          # coming, there, gone, no
        self.map, self.all, self.probe, self.base, self.strip = None, [], None, None, None          # base: feet above the sea from which z counts
        self.side, self.wind, self.seen = 1.0, (0.0, 0.0), False
        self.police, self.turned = None, 0.0
        self.orbit = False

    # ------------------------------------------------ for the stories
    def may(self):
        e, ac = self.e, self.e.ac
        if self.phase or not ac or ac.get("lat") is None or not e.config.get("sights", True) or e.evac.on:
            return set()
        if ac["ground"]:
            return set(FIELD) if e.airport and e.frame and not e.wild and not e.afloat and e.gs < 16.0 else set()
        out = {k for k in PASS if ac.get("alt") is not None and 700.0 < ac.get("agl", 0.0) < LOW and ac.get("gs", 0.0) > 55.0}
        return out | (RUNWAY if (e.final() or 0.0) >= 4.0 else set())

    def call(self, show):
        if show not in self.may():
            return False
        self.reset()
        e, ac = self.e, self.e.ac
        self.show, self.phase, self.side = show, "coming", e.rng.choice((-1.0, 1.0))
        self.map = geo.Frame(ac["lat"], ac["lon"])          # (0, 0) is where the pilot is now
        blows, kt = ac.get("wind") or (0.0, 0.0)
        a, v = math.radians(blows + 180), min(kt * 0.514444, 12.0 if show in PASS else 5.0)
        self.wind = v * math.sin(a), v * math.cos(a)
        ok = getattr(self, "put_" + show.replace("balloons", "balloon"))()
        if ok and show.startswith("balloons"):                  # the others around it, at other heights
            t, r = self.all[0], e.rng
            for i in range(r.randint(*SEVERAL) - 1):
                a, d = math.radians(e.hdg) + (0.9 + 1.3 * i) * (1 if self.side > 0 else -1), r.uniform(130.0, 420.0)
                self.all.append(Thing(LOOKS[(i + 1) % len(LOOKS)], t.x + self.side * d * abs(math.cos(a)) * math.cos(math.radians(e.hdg)) + d * math.sin(a), t.y - self.side * d * abs(math.cos(a)) * math.sin(math.radians(e.hdg)) + d * math.cos(a), max(45.0, t.z + r.uniform(-60.0, 110.0)), r.uniform(0, 360)))
        return ok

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
        return self.all[0].obj.pos if self.all and self.e.frame else None

    def release(self):
        pass

    def forget(self):
        if self.phase in ("coming", "no"):
            self.clear_all()

    # ------------------------------------------------ where it begins
    def ahead(self, f, r):
        return geo.to_world((0.0, 0.0), self.e.hdg, f, r)

    def spot(self, p):
        """From the map of the airport to ours."""
        return self.map.xy(*self.e.frame.ll(*p))

    def put_balloonpass(self):
        v, ac = self.e.ac["gs"] * 0.514444, self.e.ac
        self.base = 0.0
        far = max(3000.0, min(6500.0, 40.0 * v))
        t = far / v
        x, y = self.ahead(far, self.side * NEAR)         # there when the pilot comes past: until then the wind carries it along
        up = ac["alt"] * FT + max(-9.0, min(9.0, ac.get("vs", 0.0) * 0.00508)) * t - 12.0
        self.all = [Thing(self.e.rng.choice(LOOKS), x - self.wind[0] * t, y - self.wind[1] * t, up)]
        return True

    def put_balloonfinal(self):
        """It drifts right across the approach: in the middle of it when the pilot would come by (user, 2026-12-28)."""
        e = self.e
        r = self.strip = e.airport.landing_runway(e.pos, e.hdg)
        if not r:
            return False
        out = min(-r.local(e.pos)[0] - 3200.0, 4400.0)
        cross = geo.to_local((0.0, 0.0), r.heading, self.wind)[1]
        self.side = math.copysign(1.0, cross) if abs(cross) > 0.8 else self.side
        drift = max(3.6, min(5.0, abs(cross)))
        there = max(20.0, (-r.local(e.pos)[0] - out) / max(30.0, e.gs))                  # seconds until he is there
        x, y = self.spot(geo.step(geo.step(r.threshold, r.heading, -out), r.heading + 90, -self.side * min(AXIS - 15.0, drift * there)))
        a = math.radians(r.heading + 90)
        self.wind = self.side * drift * math.sin(a), self.side * drift * math.cos(a)
        self.over(*self.spot(r.threshold))
        self.all = [Thing(e.rng.choice(LOOKS), x, y, out * math.tan(math.radians(3.0)) + 20.0)]
        return True

    def put_balloonfield(self):
        e = self.e
        if math.hypot(*self.wind) < 2.0:
            a = math.radians(e.hdg + 90.0 * self.side)
            self.wind = 2.5 * math.sin(a), 2.5 * math.cos(a)
        x, y = self.ahead(520.0, 0.0)
        t = 70.0                                            # it is right ahead of the pilot after that many seconds
        self.over(x, y)
        self.all = [Thing(e.rng.choice(LOOKS), x - self.wind[0] * t, y - self.wind[1] * t, 150.0)]          # twice as high as before (user, 2026-12-29)
        return True

    def over(self, x, y):
        """How high the ground is there, the simulator says."""
        self.probe = Obj("MX Meteor Flash", self.e.frame.xy(*self.map.ll(x, y)), 0.0)
        self.foot = x, y

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if not self.phase or self.phase == "no" or not e.ac or e.frame is None:
            return
        if self.show in RUNWAY | FIELD and not e.airport:
            return self.clear_all()
        self.time += dt
        if self.probe:
            self.probe.pos = e.frame.xy(*self.map.ll(*self.foot))
        if self.base is None:
            g = self.probe.ground
            if self.time < READY or g is None and self.time < 6.0:
                return self.place()
            ac = e.ac
            self.base = g if g is not None else ac["alt"] - ac["height"] / FT if ac.get("alt") is not None and ac.get("height") is not None else 0.0
        here = self.map.xy(e.ac["lat"], e.ac["lon"])
        high = ((e.ac.get("alt") or self.base) - self.base) * FT
        self.balloon(dt, here, high)
        self.place()
        for t in self.all:
            f, r = geo.to_local(here, e.hdg, (t.x, t.y))
            room = TOUCH
            if (e.gs > 0.5 or not e.ac["ground"]) and e.craft.tail - room < f < e.craft.nose + room and abs(r) < e.craft.span / 2 + room and abs(t.z - high) < room + 6.0:
                log.info("taken away, too close to the pilot's aircraft")
                t.obj.dead = True
        self.all = [t for t in self.all if not t.obj.dead]
        if not self.all and self.phase != "no":
            self.clear_all()

    def balloon(self, dt, here, high):
        """With the wind, slowly turning, a little up and down. Nobody is there to do anything about it."""
        t, e = self.all[0], self.e
        for q in self.all:
            q.x, q.y = q.x + self.wind[0] * dt, q.y + self.wind[1] * dt
            q.z += 0.35 * math.sin(0.11 * self.time + q.sway) * dt
            q.obj.hdg = (q.obj.hdg + 2.2 * dt) % 360
            q.obj.pitch, q.obj.bank = 1.6 * math.sin(0.55 * self.time + q.sway), 1.6 * math.cos(0.47 * self.time + q.sway)
        if self.show in FIELD:
            self.watch(dt, t)
        far = math.hypot(t.x - here[0], t.y - here[1])
        if self.show == "balloonfinal":
            r = self.strip
            aside = r.local(e.frame.xy(*self.map.ll(t.x, t.y)))[1] * self.side          # on its way out: it comes from the other side
            if self.phase == "coming":
                self.phase = "there"
            elif self.phase == "there" and aside > AXIS:
                self.phase = "gone"
        elif self.phase == "coming" and (self.show in FIELD and self.time > 6.0 or self.show in PASS and far < 3000.0):
            self.phase = "there"
        elif self.phase == "coming" and self.time > 90.0:                # the pilot has turned away from it
            self.phase, self.why = "no", "room"
            for q in self.all:
                q.obj.dead = True
            return
        self.seen = self.seen or far < 3500.0
        if self.phase != "coming" and (far > (9000.0 if not e.ac["ground"] else 5000.0) and self.seen or self.time > 900.0):
            self.phase = "gone"
            for q in self.all:
                q.obj.dead = True

    def runway_watch(self):
        """Current and projected runway incursions in the airport frame. None means unknown."""
        e = self.e
        if self.show != "balloonsfield" or self.phase != "there" or not self.all or not e.frame or not e.airport or not e.airport.runways:
            return None
        escort = bool(self.police and not self.police.obj.failed and (not e.live or self.police.obj.sim_id is not None) and self.orbit)
        # Intersect 45 seconds of drift with each runway and a small margin around its edges.
        for b in self.all:
            p = e.frame.xy(*self.map.ll(b.x, b.y))
            for r in e.airport.runways:
                start, end = 0.0, 45.0
                for pos, speed, lo, hi in zip(r.local(p), geo.to_local((0, 0), r.heading, self.wind),
                                              (-60, -r.width/2 - 60), (r.length+60, r.width/2 + 60)):
                    if abs(speed) < 1e-6:
                        if not lo <= pos <= hi:
                            end = -1
                    else:
                        x, y = (lo-pos)/speed, (hi-pos)/speed
                        start, end = max(start, min(x,y)), min(end, max(x,y))
                if start <= end:
                    return True, escort
        return False, escort

    def watch(self, dt, t):
        """A police helicopter comes and circles around it, always looking at it."""
        if self.time < 8.0:
            return
        # Keep the rotor above the highest basket/envelope in the group,
        # even while flying in through the downwind side of the formation.
        highest = max(b.z for b in self.all)
        radius = max(ROUND, (highest - t.z + 34.0) / 0.466)
        height = t.z + radius * 0.466
        if not self.police:
            a = math.atan2(self.wind[0], self.wind[1])
            self.police = Thing("MX Helicopter Police", t.x + 2600.0 * math.sin(a), t.y + 2600.0 * math.cos(a), height + 20.0, (math.degrees(a) + 180) % 360)
            log.info("a police helicopter comes to the balloon")
        p = self.police
        here, middle = (p.x + self.wind[0]*dt, p.y + self.wind[1]*dt), (t.x, t.y)
        far = geo.dist(here, middle)
        # Blend the inbound leg into a left orbit. ES_Aim sweeps from
        # forward (0) to port (100), as on the search-and-rescue helicopter.
        gap = far - radius
        blend = min(1.0, max(0.0, 1.0 - gap / 95.0))
        blend = blend * blend * (3 - 2*blend)
        tangential = 6.5 * blend
        radial = max(-4.0, min(HASTE, 0.16 * gap))
        a = geo.heading(middle, here) - math.degrees(tangential * dt / max(30.0, far))
        p.x, p.y = geo.step(middle, a, max(30.0, far - radial * dt))
        p.z += max(-4.0 * dt, min(4.0 * dt, height - p.z))
        self.orbit = gap <= 25.0
        o = p.obj
        want = (a + 180.0 + blend * 90.0) % 360
        turn = max(-24.0 * dt, min(24.0 * dt, geo.turn(o.hdg, want)))
        o.hdg = (o.hdg + turn) % 360
        lean = 6.0 * radial / HASTE
        o.pitch += max(-3.0 * dt, min(3.0 * dt, lean - o.pitch))
        bank = math.degrees(math.atan2(tangential**2, 9.81 * max(30.0, far)))
        o.bank += max(-6.0 * dt, min(6.0 * dt, bank - o.bank))
        aim = max(0.0, min(100.0, geo.turn(a + 180.0, o.hdg) / .9))
        o.state += max(-30.0 * dt, min(30.0 * dt, aim - o.state))
        o.speed = math.hypot(radial, tangential)

    def place(self):
        for t in (*self.all, *([self.police] if self.police else [])):
            t.obj.pos = self.e.frame.xy(*self.map.ll(t.x, t.y))
            base = self.base if self.base is not None else (self.e.ac.get("alt") or 0.0)
            t.obj.alt = base + t.z / FT

    def objects(self):
        return [o for o in (self.probe, *(t.obj for t in self.all), *([self.police.obj] if self.police else [])) if o and not o.dead] if self.phase else []

    def clear_all(self):
        for o in (self.probe, *(t.obj for t in self.all), *([self.police.obj] if self.police else [])):
            if o:
                o.dead = True
        self.reset()

