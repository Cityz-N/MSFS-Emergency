"""A rocket takes off from a real launch site near the pilot (user, 2026-12-28), and its smoke stays in the sky for minutes.

For the stories it looks like roadworks.py: may, call, state, why, at, release, forget. Where everything is at any moment is in ascent.py, the models are made by build/rocket_models.py. All places are
kept in metres from the pad and turned into latitude and longitude, so it does not matter where the pilot's own map begins, nor that it changes on the way."""
from __future__ import annotations

import logging
import math

import ascent
import closer
import geo
import places
from people import Obj

log = logging.getLogger("launch")
KINDS = {"rocket"}
COUNT = 90.0                        # seconds from the announcement to the lift-off
NEAR, NEAR_AIR, FAR = 3.0, 9.0, 70.0            # nautical miles from the pad: on the ground, in the air, and from where it is still worth looking
CLEAR = 6.0                         # nautical miles from its way over the ground, in the air
WAIT = 15.0                         # seconds for the simulator to say how high the ground is there
LOST = 140.0                        # nautical miles: then nobody sees anything of it any more
WINDY = 6.0                         # m/s: the smoke drifts no faster
FT = 0.3048
POINTS = ("north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west")


def site_near(ac):
    """The nearest launch site that the pilot can watch from here, or None."""
    if not ac or ac.get("lat") is None:
        return None
    here, best = (ac["lat"], ac["lon"]), None
    for s in ascent.SITES:
        d = places.nm(here, s[1:3])
        if not (NEAR if ac.get("ground") else NEAR_AIR) <= d <= FAR or best and best[0] < d:
            continue
        if not ac.get("ground") and beside(here, s) < CLEAR:
            continue
        best = d, s
    return best and best[1]


def beside(here, s):
    """Nautical miles between the pilot and the way of the rocket over the ground."""
    x, y = geo.Frame(s[1], s[2]).xy(*here)
    a, long = math.radians(s[4]), ascent.WAY[-1][2]
    t = max(0.0, min(long, x * math.sin(a) + y * math.cos(a)))
    return math.hypot(x - t * math.sin(a), y - t * math.cos(a)) / 1852


def words(ac):
    """For the story: {pad} and {where}, as the pilot sees it from here."""
    s = site_near(ac)
    if not s:
        return {"pad": "the launch site", "where": "a long way from you"}
    here = ac["lat"], ac["lon"]
    miles, brg = max(1, round(places.nm(here, s[1:3]))), places.bearing(here, s[1:3])
    if ac.get("ground"):
        return {"pad": s[0], "where": f"{miles} miles to the {POINTS[round(brg / 45) % 8]}"}
    hour = round(((brg - ac.get("hdg", 0.0)) % 360) / 30) % 12 or 12
    return {"pad": s[0], "where": f"{miles} miles away, at your {hour} o'clock"}


class Launch:
    def __init__(self, engine):
        self.e = engine
        self.news = []
        self.reset()

    def reset(self):
        self.lag, self.even = 0.0, 0.03                     # seconds behind the clock; how long a picture lasts, evened out
        self.phase, self.why, self.t, self.high = None, "", 0.0, None           # coming, there, gone
        self.site = self.map = self.way = self.rocket = self.table = self.probe = self.cloud = None
        self.k = 1.0                                        # how much closer, and smaller, it is drawn
        self.smoke, self.time, self.age, self.told = [], 0.0, 0.0, False

    # ------------------------------------------------ for the stories
    def may(self):
        e = self.e
        return set(KINDS) if e.ac and not self.phase and not e.sky_busy() and not e.evac.on and e.config.get("sights", True) and site_near(e.ac) else set()

    def call(self, show):
        if show not in self.may():
            return False
        self.reset()
        self.news = []
        e = self.e
        s = self.site = site_near(e.ac)
        self.map = geo.Frame(s[1], s[2])
        blows, kt = e.ac.get("wind") or (0.0, 0.0)
        v = min(WINDY, kt * 0.514444)
        a = math.radians(blows + 180)
        self.way = ascent.Launch(s[4], (v * math.sin(a), v * math.cos(a)))
        obj = lambda title: Obj(title, (0.0, 0.0), float(s[4]))
        self.k = closer.size(places.nm((e.ac["lat"], e.ac["lon"]), s[1:3]) * 1852 + ascent.WAY[-1][2] + 9000.0, (1 / 3, 1 / 9))
        word = closer.SIZES[self.k]
        self.probe = obj("MX Meteor Flash")                 # invisible, at the pad itself: how high is the ground there?
        self.table, self.rocket, self.cloud = obj(f"MX Launch Table {word}"), obj(f"MX Rocket {s[5]} {word}"), obj(f"MX Launch Cloud {word}")
        self.smoke = [obj(f"MX Launch Smoke {i} {word}") for i in range(len(ascent.PIECES))]
        self.phase, self.t = "coming", -COUNT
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
        """Nobody has been told yet: then there is none. Otherwise the rocket flies, whatever the pilot does meanwhile."""
        if self.phase == "coming":
            self.clear_all()

    def take(self):
        out, self.news = self.news, []
        return out

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if not self.phase or not e.ac or e.frame is None:
            return
        self.time += dt
        self.age += dt
        if self.phase == "coming":
            g = self.probe.ground
            if g is None and self.time < WAIT:
                return self.put(self.way.at(-COUNT))
            low = self.site[3]
            self.high = g if g is not None and abs(g - low) < 1500.0 and (g or low < 100) else float(low)
            self.phase = "there"
            log.info("rocket launch at %s, the ground is at %.0f ft (the simulator says %s)", self.site[0], self.high, g)
        # the pictures of the simulator do not come evenly: as large and far as this is, that was to be seen as a jitter (user, 2026-12-29)
        self.clock = self.t + self.lag + dt
        self.even += 0.06 * (dt - self.even)
        self.t += max(0.0, self.even + 0.05 * (self.clock - self.t - self.even))
        self.lag = self.clock - self.t if abs(self.clock - self.t) < 1.0 else 0.0
        if self.t >= 0.0 and not self.told:
            self.told = True
            self.news.append("liftoff")
        q = self.way.at(self.t)
        self.put(q)
        if q.done and self.phase == "there":
            self.phase = "gone"
        if q.done or self.age > 1.0 and self.far() > LOST:
            self.clear_all()

    def far(self):
        self.age = 0.0
        return places.nm((self.e.ac["lat"], self.e.ac["lon"]), self.site[1:3])

    def spot(self, o, east, north, up, seen=True):
        p = self.e.frame.xy(*self.map.ll(east, north))
        if seen:
            closer.draw(self.e, o, p, (self.high if self.high is not None else self.site[3]) + up / FT, self.k)
        else:
            closer.hide(self.e, o, p)

    def put(self, q):
        self.probe.pos = self.e.frame.xy(*self.map.ll(0.0, 0.0))
        self.spot(self.table, 0.0, 0.0, 0.0)
        self.spot(self.cloud, 0.0, 0.0, 0.0, bool(q.cloud))
        self.cloud.state = round(q.cloud or 0.0, 2)
        if q.rocket:
            e, n, up, tilt, flame = q.rocket
            self.spot(self.rocket, e, n, up)
            self.rocket.pitch, self.rocket.state = tilt, round(flame, 1)
        else:
            self.rocket.dead = True
        there = {p[0]: p for p in q.trail}
        for i, o in enumerate(self.smoke):
            if i in there:
                _, e, n, up, tilt, state = there[i]
                self.spot(o, e, n, up)
                o.pitch, o.state = tilt, round(state, 2) if state < ascent.GROWN else round(state * 10) / 10
            elif o.state > 0.0:
                o.dead = True                               # it has dissolved
            else:                                           # not yet there: it waits in its place, and nothing of it is seen
                e, n, up = self.way.spot(ascent.PIECES[i][0])
                self.spot(o, e, n, up, False)

    def objects(self):
        return [o for o in (self.probe, self.table, self.rocket, self.cloud, *self.smoke) if o and not o.dead] if self.phase else []

    def clear_all(self):
        for o in (self.probe, self.table, self.rocket, self.cloud, *self.smoke):
            if o:
                o.dead = True
        self.reset()

    def snapshot(self):
        """For the panel: what is about to happen, or does."""
        return {"site": self.site[0], "t": round(self.t)} if self.phase == "there" else None
