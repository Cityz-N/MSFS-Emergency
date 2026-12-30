"""Aircraft on the ground that a story is about: one that took the wrong turn and stands nose to nose with the pilot, one whose tail is still over the taxiway, one on the runway.

The simulator makes them out of its own traffic (see simlink.py and hangar.py), and they are put in their place in every picture, like the vehicles. A story asks for a scene (call), and is
told once everything is in place (state). It says when they may go (release), and nobody says that the way is free before it is. Where there is no room, there is no scene: the story is told with
words only. Where somebody real is (VATSIM, AI, another player), where one would begin, stop or drive in between, the story does not happen at all (user, 2026-12-26), see why.
They never go through the pilot's aircraft: too close, they are gone."""
from __future__ import annotations

import logging
import math
import time

import geo
from aircraft import Aircraft
from airport import AIRCRAFT, PATH, TAXI
from people import Obj, Person

log = logging.getLogger("strangers")
#                titles in MSFS 2020 (in MSFS 2024 the simulator is asked, see hangar.py); metres from its origin: nose, tail, nose wheel, main wheels; its height at rest; between the main wheels;
#                how wide the pilot's wings are at least; m/s straight on and in bends; how round it turns; how close it comes to the pilot's nose; whether it needs a tug to go back
SORTS = {
    "airliner": dict(titles=tuple(f"Generic Airliner Twin Engines Asobo 0{i}" for i in range(4)), nose=22.9, tail=-26.0, span=36.0, gear=14.3, main=-1.2, h=3.06, track=7.8, least=24.0, taxi=7.5, bends=3.4, radius=28.0, turns=16.0, gap=90.0, tug=True),
    "bizjet": dict(titles=tuple(f"Generic Private Jet Asobo 0{i}" for i in range(3)), nose=8.5, tail=-9.0, span=19.8, gear=7.0, main=-0.3, h=1.37, track=3.4, least=13.6, taxi=7.0, bends=3.0, radius=15.0, turns=22.0, gap=55.0, tug=False),
    "prop": dict(titles=tuple(f"Generic Piston Single Engine Asobo 0{i}" for i in range(3)), nose=3.1, tail=-5.9, span=10.1, gear=2.4, main=-0.3, h=1.36, track=4.6, least=0.0, taxi=5.0, bends=2.0, radius=8.0, turns=30.0, gap=35.0, tug=False),
}
TAXIWAY = {"facing", "across", "stalled", "skid"}                                      # nose to nose; its tail in the way; slid off in the bend
RUNWAY = {"standing", "gear", "beside", "overrun"}                          # before a departure: it stands there; its main gear has collapsed; next to the runway; past its end
FINAL = {"stopped", "slow", "cross", "lined", "nose", "tyre", "beside", "overrun"}         # in front of a landing
PUSH = {"passing"}                                                          # behind the pilot who is being pushed back
FIXED = {"gear", "nose", "tyre"}                                            # cannot drive: a tug has to pull it
TUG, FORK = "ASO_Pushback_Blue", 2.4
CABLE, REEL, WINCHED = "MX Winch Cable", 34.0, 1.0                           # behind the main wheels: metres to the tug that winches it out of the grass (as in build/winch.py), and m/s
PUSHED, PULLED = 1.8, 3.2                                                   # m/s behind a tug: backwards, and off a runway
AHEAD = 1600.0                                                              # metres of the pilot's way that are looked at
GONE, OUT_OF_SIGHT = 700.0, 2500.0                                          # metres from the pilot: then it is taken away once it is out of the way; and in any case, once it may go
PATIENT, AGAIN = 90.0, 5.0                                                  # seconds that a place is looked for while the pilot taxis on, and between two looks
SHOULDER = 10.0                                                             # metres of pavement beside a taxiway, beyond its width on the map: after that there is grass
TRIES = 3                                                                   # so often it is tried again when the pilot takes another way than expected
CLOSE = 4.0                                                                 # metres between it and the pilot's aircraft: before they touch it is gone


def real(e, below=300.0, own=False):
    """The aircraft of others on the ground or close to it: [(where, half its size)]."""
    mine = e.placed.solid if getattr(e, "placed", None) and not own else []           # and what the pilot has put there himself
    if not e.others or not e.frame:
        return mine
    return mine + [(e.frame.xy(q["lat"], q["lon"]), (q.get("span") or 36.0) / 2) for q in e.others.rows.values() if q["agl"] < below]


def smooth(pts, radius):
    """A way for an aircraft: round in the corners, and without the kinks of the airport's map."""
    p = geo.Path(geo.fillet(pts, radius))
    w = int(max(2.0, radius * 0.3))
    q, n = p.pts, len(p.pts)
    sx, sy = [0.0], [0.0]
    for x, y in q:
        sx.append(sx[-1] + x)
        sy.append(sy[-1] + y)
    out = []
    for i in range(n):
        k = min(w, i, n - 1 - i)
        out.append(((sx[i + k + 1] - sx[i - k]) / (2 * k + 1), (sy[i + k + 1] - sy[i - k]) / (2 * k + 1)))
    return geo.Path(out)


class Plane:
    """One of them, on its way along a path. Its nose wheel and its main wheels are on it."""

    def __init__(self, e, sort, path, s, title):
        k = SORTS[sort]
        self.e, self.k, self.sort = e, k, sort
        self.path, self.s, self.goal, self.v = path, s, s, 0.0
        self.fast = k["taxi"]
        self.now = {"off": 0.0, "twist": 0.0, "pitch": 0.0, "bank": 0.0, "sink": 0.0}               # metres to the right of its path, degrees to the right, nose down, left wing down, metres into the ground
        self.want, self.pace = dict(self.now), {"off": 0.5, "twist": 1.5, "pitch": 1.0, "bank": 1.0, "sink": 0.1}
        self.pivot = None                                   # degrees it has turned round on the spot
        self.extra = []                                     # what belongs to its scene: a van in front of it, and who works on that
        self.winch = None                                   # {"obj", "cable", "left"}: a tug behind it, that many metres from its place; see fetch_winch
        self.tug = None                                     # {"obj", "path", "s"}: on its way to the nose wheel, or there
        name, livery = title
        self.obj = Obj(name, path.at(s), 0.0, k["h"])
        self.obj.plane, self.obj.livery = sort, livery
        self.craft = Aircraft()                             # its outline, for the vehicles that drive around it
        self.craft.load("B757" if sort == "airliner" else "", "", k["span"], [], [])
        self.place()

    def w(self, f, r):
        return geo.to_world(self.obj.pos, self.obj.hdg, f, r)

    def hull(self):
        """The points that stick out: nose, tail, the tips of its wings and of its tailplane."""
        k = self.k
        half, wing, tail = k["span"] / 2, k["main"] - 0.08 * k["span"], k["tail"] * 0.92
        return [self.w(*q) for q in ((k["nose"], 0), (0, 0), (k["tail"], 0), (wing, half), (wing, -half), (tail, half * 0.36), (tail, -half * 0.36))]

    @property
    def stands(self):
        return abs(self.v) < 0.05 and self.pivot is None and abs(self.goal - self.s) < 0.2

    def braking(self):
        return self.v * abs(self.v) / 2.4

    def order(self, goal, fast=None):
        self.goal, self.fast = max(0.0, min(self.path.length, goal)), fast or self.k["taxi"]

    def lean(self, pace=None, **want):
        """Slowly to another attitude: the wing lifted up, or pulled back onto the pavement."""
        self.want.update(want)
        self.pace.update(pace or {})

    def held(self):
        """A vehicle, somebody on foot or a real aircraft is in its way."""
        if abs(self.v) < 0.05 and abs(self.goal - self.s) < 0.2:
            return False
        ahead, k = self.goal > self.s, self.k
        lo, hi = (k["nose"], k["nose"] + 22.0 + 4.0 * abs(self.v)) if ahead else (k["tail"] - 14.0, k["tail"])
        mine = (self.tug or self.winch or {}).get("obj")
        for q in [u.pos for u in self.e.everybody() if not u.hidden and u.obj is not mine] + [p.obj.pos for p in self.e.people if p.wait <= 0 and p.obj.on is None]:
            f, r = geo.to_local(self.obj.pos, self.obj.hdg, q)
            if lo < f < hi and abs(r) < k["span"] / 2 + 2.0:
                return True
        if self.e.gs > 0.3 or self.e.pushing:               # the pilot is still being pushed towards it: it waits
            c = self.e.craft
            for q in ((c.tail - 8.0, 0.0), (c.tail, c.span * 0.2), (c.tail, -c.span * 0.2), (c.wing_te - 4.0, c.span / 2), (c.wing_te - 4.0, -c.span / 2)):
                f, r = geo.to_local(self.obj.pos, self.obj.hdg, self.e.w(*q))
                if lo - 4.0 < f < hi + 10.0 and abs(r) < k["span"] / 2 + 14.0:
                    return True
        me = self.w((k["nose"] + k["tail"]) / 2, 0.0)
        for q, half in real(self.e):
            if geo.dist(q, me) < 4.0:                       # one that the pilot has placed: that is itself
                continue
            f, r = geo.to_local(self.obj.pos, self.obj.hdg, q)
            if lo - 5.0 < f < hi + half + 15.0 and abs(r) < k["span"] / 2 + half + 4.0:
                return True
        return False

    def turn_round(self):
        """Small ones turn on the spot, and go back the way they came."""
        self.pivot = 0.0

    def fetch_tug(self):
        """It comes from behind, under the wing, and turns in to the nose wheel. After winching the same one drives round to there."""
        k, side = self.k, -10.0
        w, self.winch = self.winch, None
        start = [w["obj"].pos, geo.step(w["obj"].pos, w["obj"].hdg, 9.0)] if w else []
        pts = start + [self.w(f, r) for f, r in ((k["tail"] - 25.0, side), (k["nose"] + 14.0, side), (k["nose"] + 23.0, side * 0.6), (k["nose"] + 21.0, 0.0), (k["gear"] + FORK, 0.0))]
        path = geo.Path(geo.fillet(pts, 6.0))
        p, h = path.pose(0.0, 4.0)
        o = w["obj"] if w else Obj(TUG, p, h)
        o.pos, o.hdg, o.ahead = p, h, FORK
        if w:
            w["cable"].dead = True
        self.tug = {"obj": o, "path": path, "s": 0.0}

    def fetch_winch(self):
        """A tug backs up on the pavement behind it, two cables go to the main wheels, and it is pulled out of the grass the way it got in (user, 2026-12-27)."""
        o, c = Obj(TUG, self.obj.pos, self.obj.hdg), Obj(CABLE, self.obj.pos, self.obj.hdg)
        o.ahead = FORK
        self.winch = {"obj": o, "cable": c, "left": 60.0, "tied": 0.0}
        self.haul(0.0)

    def haul(self, dt):
        w, o, c = self.winch, self.winch["obj"], self.winch["cable"]
        if w["left"] > 0.0:
            w["left"] = max(0.0, w["left"] - min(2.6, 0.3 + 0.5 * w["left"]) * dt)
        else:
            w["tied"] += dt
        gear, at = self.path.at(self.s + self.k["main"]), self.s + self.k["main"] - REEL
        q = self.path.at(at - w["left"])
        o.pos, o.hdg, o.speed = q, geo.heading(self.path.at(at - w["left"] + 3.0), self.path.at(at - w["left"] - 3.0)), 0.0 if w["left"] <= 0.0 and abs(self.v) < 0.05 else 1.5
        c.pos, c.hdg = gear, geo.heading(gear, q)

    @property
    def tied(self):
        """The cables are on: it takes them a moment."""
        return bool(self.winch and self.winch["tied"] > 14.0)

    @property
    def hooked(self):
        return bool(self.tug and self.tug["s"] >= self.tug["path"].length - 0.05)

    def tick(self, dt):
        if self.pivot is not None:
            self.pivot += min(180.0 - self.pivot, (24.0 if self.sort == "prop" else 14.0) * dt)
            if self.pivot >= 180.0:
                left = self.path.length - self.s
                self.path, self.pivot = geo.Path(self.path.pts[::-1]), None
                self.s = self.goal = left
        d = self.goal - self.s
        if self.pivot is None and (abs(d) > 0.02 or abs(self.v) > 0.02):
            sign = 1.0 if d >= 0 else -1.0
            most = WINCHED if self.winch and d < 0 else PUSHED if d < 0 else self.fast
            for x in range(int(self.k["main"]) - 6, int(self.k["gear"]) + 36, 6) if d > 0 else ():         # it brakes before a bend, and is slow until its last wheels are round
                if self.path.bend(self.s + x, 10.0) > 7.0:
                    most = min(most, math.sqrt(self.k["bends"] ** 2 + 1.6 * max(0.0, x - self.k["gear"])))
                    break
            most = 0.0 if self.held() else min(most, math.sqrt(1.4 * abs(d)) + 0.04)
            want = sign * most
            push = 0.6 if want * self.v >= 0 and abs(want) > abs(self.v) else 1.2
            self.v += max(-push * dt, min(push * dt, want - self.v))
            self.s += self.v * dt
            if (self.goal - self.s) * sign <= 0.02 and abs(self.v) < 0.6:
                self.s, self.v = self.goal, 0.0
        for key, to in self.want.items():
            self.now[key] += max(-self.pace[key] * dt, min(self.pace[key] * dt, to - self.now[key]))
        self.place(dt)
        if self.tug:
            self.carry(dt)
        if self.winch:
            self.haul(dt)

    def place(self, dt=None):
        k, o, n = self.k, self.obj, self.now
        back, front = self.path.at(self.s + k["main"]), self.path.at(self.s + k["gear"])
        h = geo.heading(back, front)
        p = geo.step(geo.step(back, h, -k["main"]), h + 90, n["off"])
        h = (h + n["twist"] + (self.pivot or 0.0)) % 360
        if dt is not None:                                  # never faster than its nose wheel turns it
            most = k["turns"] * dt
            h = (o.hdg + max(-most, min(most, geo.turn(o.hdg, h)))) % 360
        o.pos, o.hdg, o.speed = p, h, self.v
        o.pitch, o.bank = n["pitch"], n["bank"]
        rest = o.rest or k["h"]
        o.h = rest - n["sink"] - abs(math.sin(math.radians(n["bank"]))) * k["track"] / 2 + k["main"] * math.sin(math.radians(abs(n["pitch"])))

    def carry(self, dt):
        t, o = self.tug, self.tug["obj"]
        if not self.hooked:
            left = t["path"].length - t["s"]
            t["s"] = min(t["path"].length, t["s"] + min(5.5, 0.35 + 0.8 * left, 2.6 if t["path"].bend(t["s"], 6.0) > 15 else 9.0) * dt)
            o.pos, o.hdg = t["path"].pose(t["s"], 4.0)
            o.speed = 2.0 if left > 0.5 else 0.0
            return
        h = (self.obj.hdg + 180) % 360
        o.pos, o.hdg, o.speed = geo.step(self.w(self.k["gear"], 0), h, -FORK), h, -self.v

    def objects(self):
        w = self.winch
        return [self.obj] + [o for o in self.extra if not o.dead] + ([self.tug["obj"]] if self.tug and not self.tug["obj"].failed else []) + ([w["obj"]] + [w["cable"]] * (w["left"] <= 0.0 and w["tied"] > 6.0) if w and not w["obj"].failed else [])


class Scene:
    """One of them with its story, until it is out of sight."""

    def __init__(self, team, show, tries=0):
        self.behind, self.van = show == "stalled", None             # it stopped because of a van that has broken down in front of it (user, 2026-12-27: there was no visible reason)
        self.team, self.e, self.show, self.tries = team, team.e, "across" if self.behind else show, tries
        self.phase, self.time, self.late, self.since, self.left = "asked", 0.0, 0.0, 0.0, None              # asked, there, leaving, gone, no
        self.plane, self.way, self.strip, self.join, self.gate = None, None, None, 0.0, 0.0                 # the pilot's way, or the runway, that it blocks; where its path meets that way: metres on its own, and on the pilot's
        self.free, self.block, self.dead, self.looked, self.was = False, False, False, 0.0, False        # was: it has really been in the way
        self.out = self.round = None                        # where a tug pulls it to, and its way from there, see winched
        self.tours, self.stuck = [], 0.0                    # who looks after it, see lookover.py; seconds that it could not leave because somebody is in its way
        self.next = 3.0 if team.e.live and team.e.ac["ground"] else 1.2                # first a word from the simulator about who else is here
        self.why = "room"                                   # why there is no scene: "room" there is none, "taken" somebody real is there, "way" the pilot went another way

    # ------------------------------------------------ looking for a place
    def along(self, start, hdg, far):
        """On along the taxiways from there, always as straight as possible: (points, metres)."""
        ap = self.e.airport
        pts, cur, seen, d = [ap.nodes[start]], start, {start}, 0.0
        while d < far:
            nxt = [(abs(geo.turn(hdg, geo.heading(ap.nodes[cur], ap.nodes[v]))), v, m) for v, m, kind, _ in ap.adj[cur]
                   if v not in seen and kind in (TAXI, PATH) and not ap.on_runway(ap.nodes[v], 20)]
            nxt = [x for x in nxt if x[0] < 65]
            if not nxt:
                break
            _, v, m = min(nxt)
            hdg = geo.heading(ap.nodes[cur], ap.nodes[v])
            pts.append(ap.nodes[v])
            seen.add(v)
            cur, d = v, d + m
        return pts, d

    def corners(self, way, lo, hi, reach=9.0):
        """Where a taxiway leads off the pilot's way: [(metres along it, node, next node, degrees to the right)], the nearest first."""
        ap, out, seen, d = self.e.airport, [], set(), lo
        while d <= min(hi, way.length - 5.0):
            h = geo.heading(way.at(d - 3.0), way.at(d + 3.0))
            for _, i in ap.near(way.at(d), reach)[:3 if reach < 10.0 else 6]:
                if i in seen or ap.on_runway(ap.nodes[i], 30):
                    continue
                seen.add(i)
                for v, _, kind, _ in ap.adj[i]:
                    a = geo.turn(h, geo.heading(ap.nodes[i], ap.nodes[v]))
                    if kind in (TAXI, PATH) and 30.0 <= abs(a) <= 150.0:
                        out.append((d, i, v, a))
            d += 6.0
        return out

    def passes(self, k, way, d, *paths):
        """Does it come past the pilot, or over the part of his way before the place where it stands? Where his way makes a loop, that is right next to him."""
        room = (k["span"] + self.e.craft.span) / 2 + 12.0
        mine = [self.e.pos] + [way.at(x) for x in range(0, int(max(1.0, d - 160.0)), 12)]
        return any(geo.dist(q, m) < room for path in paths for q in path.pts[::8] for m in mine)

    def off_way(self, way, pts):
        """Does that taxiway really lead away from the pilot's way?"""
        far = [q for q in geo.resample(pts, 12.0) if geo.dist(q, pts[0]) > 75.0]
        return bool(far) and all(min(geo.dist(q, p) for p in way.pts[::6]) > 42.0 for q in far)

    def taken(self, path, room, units=True):
        """Is somebody real there: where it begins, where it stops, or on the way between? Or another one of ours, or a vehicle?"""
        e, pts = self.e, path.pts[::8] + path.pts[-1:]
        if any(min(geo.dist(q, p) for p in pts) < room + max(0.0, half - 18.0) for q, half in real(e)):
            self.why = "taken"
            return True
        mine = [s.plane.obj.pos for s in self.team.all if s is not self and s.plane]
        cars = [u.pos for u in e.everybody() if not u.hidden] if units else []
        return any(min(geo.dist(q, p) for p in pts) < room for q in mine) or any(min(geo.dist(q, p) for p in pts) < 14.0 for q in cars)

    def plan(self):
        e = self.e
        if not e.airport or not e.ac or e.wild or e.afloat or not e.frame:
            return False
        sort = next((k for k, q in SORTS.items() if e.craft.span >= q["least"] and k not in self.team.missing), None)
        if not sort:
            return False
        if self.show not in (TAXIWAY | RUNWAY | PUSH if e.ac["ground"] else FINAL):
            return False
        k = SORTS[sort]
        go = self.plan_facing if self.show == "facing" else self.plan_passing if self.show in PUSH else self.plan_skid if self.show == "skid" else self.plan_turning if self.show in TAXIWAY else self.plan_runway
        got = go(k)
        if not got:
            return False
        path, s = got
        self.time, self.why = 0.0, ""
        self.plane = Plane(e, sort, path, s, self.team.title(sort))
        return True

    def ahead(self, k, all_=0.0):
        """The pilot's way, and from where on somebody can turn into it in time."""
        way = geo.Path(self.e.taxi_ahead(AHEAD))
        return way, self.e.craft.nose + k["gap"] + k["nose"] - k["tail"] + 30.0 + self.e.gs * (30.0 + all_)

    def plan_facing(self, k):
        """Out of a taxiway ahead, onto the pilot's own, and towards him."""
        way, lo = self.ahead(k, 32.0)
        size = k["nose"] - k["tail"]
        for d, i, v, a in self.corners(way, lo, 1300.0):
            if abs(a) > 125.0:
                continue
            rest, long = self.along(v, geo.heading(self.e.airport.nodes[i], self.e.airport.nodes[v]), 280.0)
            pts = [self.e.airport.nodes[i], *rest]
            if long < size * 1.9 + 12.0 or not self.off_way(way, pts):
                continue
            path = smooth(pts[::-1] + [way.at(x) for x in self.steps_down(d - 10.0, 10.0)], k["radius"])
            self.join = self.nearest(path, pts[0])
            if self.taken(geo.Path([path.at(x) for x in range(0, int(min(path.length, self.join + 170.0)), 10)]), k["span"] / 2 + 32.0):
                continue
            self.way, self.gate = way, d
            return path, 0.0
        return None

    def plan_turning(self, k):
        """Towards the pilot from further ahead, and off to the side in front of him: it stops with its tail still in the way."""
        way, lo = self.ahead(k, 32.0)
        size = k["nose"] - k["tail"]
        for d, i, v, a in self.corners(way, lo, 1300.0):
            beyond = min(way.length - d - 5.0, 240.0)
            if abs(a) < 55.0 or beyond < size * 1.6:
                continue
            rest, long = self.along(v, geo.heading(self.e.airport.nodes[i], self.e.airport.nodes[v]), 520.0)
            pts = [self.e.airport.nodes[i], *rest]
            if long < size * 2.4 or not self.off_way(way, pts):
                continue
            path = smooth([way.at(x) for x in self.steps_down(d + beyond, d + 8.0)] + pts, k["radius"])
            self.join = self.nearest(path, pts[0])
            if self.taken(path, k["span"] / 2 + 32.0) or self.passes(k, way, d, path):
                continue
            self.way, self.gate = way, d
            self.side = -1.0 if geo.turn(geo.heading(path.at(self.join - 30.0), path.at(self.join)), geo.heading(path.at(self.join), path.at(self.join + 30.0))) > 0 else 1.0            # outwards in the bend
            return path, 0.0
        return None

    def pavement(self, at, far=190.0):
        """A function: how many metres a place is beyond the edge of all pavement that the map knows (below 0: on it). It knows lines and their widths, not the edges themselves."""
        ap = self.e.airport
        near = [(a, b, w / 2 + SHOULDER) for a, b, _, w, *_ in ap.lines if (abs(a[0] - at[0]) < 2 * far and abs(a[1] - at[1]) < 2 * far or geo.dist(a, b) > far) and geo.seg_point(at, a, b)[0] < far]
        stands = [(s.pos, s.radius + 20.0) for s in ap.stands if geo.dist(s.pos, at) < far + 80.0]
        strips = [r for r in ap.runways if abs(r.local(at)[1]) < far + 60.0]
        return lambda q: min([geo.seg_point(q, a, b)[0] - w for a, b, w in near] + [geo.dist(q, p) - r for p, r in stands] + [abs(r.local(q)[1]) - r.width / 2 - SHOULDER for r in strips], default=0.0)

    def plan_skid(self, k):
        """Towards the pilot, and into a taxiway in front of him, but too fast: it runs wide in the bend and stands on the grass, with its tail still in the way (user, 2026-12-27: it stood
        on the pavement of a wide junction). Afterwards it gets back onto that taxiway further on."""
        e, ap = self.e, self.e.airport
        way, lo = self.ahead(k, 32.0)
        size, half = k["nose"] - k["tail"], e.craft.span / 2 + 3.0
        for d, i, v, a in self.corners(way, lo, 1300.0):
            beyond = min(way.length - d - 5.0, 240.0)
            if not 45.0 <= abs(a) <= 135.0 or beyond < (size + REEL + 25.0 if k["tug"] else size * 1.3):
                continue
            corner, lane = ap.nodes[i], geo.heading(ap.nodes[i], ap.nodes[v])
            rest, long = self.along(v, lane, 520.0)
            pts = [corner, *rest]
            if long < size * 2.4 or not self.off_way(way, pts):
                continue
            wide, bare, line = geo.heading(way.at(d + 12.0), way.at(d)), self.pavement(corner), way.pts[::4]          # wide: straight on instead of round the bend
            branch, tries = geo.Path(pts), 0
            back = [branch.at(x) for x in range(int(size * 1.9) + 45, int(branch.length), 14)]
            for out in (22.0, 28.0, 34.0, 40.0, 48.0, 57.0):
                for on in (28.0, 36.0, 44.0, 52.0, 60.0):
                    g = geo.step(geo.step(corner, lane, on), wide, out)
                    if bare(g) < 1.5 or tries >= 12 or not back:
                        continue
                    tries += 1
                    path = smooth([way.at(x) for x in self.steps_down(d + beyond, d + 26.0)] + [g] + back, k["radius"] * 0.8)
                    for s in range(int(self.nearest(path, g)) - 9, int(self.nearest(path, g)) + 13, 3):
                        main, nose = path.at(s + k["main"]), path.at(s + k["gear"])
                        h = geo.heading(main, nose)
                        wheels = [geo.step(main, h + 90, x * k["track"] / 2) for x in (-1, 1)] + [nose]
                        tail = geo.step(path.at(s), h, k["tail"])
                        if min(map(bare, wheels)) > 0.5 and min(geo.dist(tail, q) for q in line) < half - 2.0:
                            around = smooth([way.at(x) for x in self.steps_down(d + beyond, d + 8.0)] + pts, k["radius"])
                            if self.taken(path, k["span"] / 2 + 32.0) or self.passes(k, way, d, path, around):
                                break
                            self.join, self.way, self.gate, self.spot = s, way, d, float(s)
                            if k["tug"]:                    # as far back as its nose wheel is on the pavement again, and from there round the bend as it should have gone
                                edge = next((x for x in range(0, s) if min(geo.dist(path.at(x), q) for q in way.pts[::2]) > 5.0), s - 20)
                                self.out = max(2.0, edge - k["gear"] - 4.0)
                                self.round = around
                            self.side = -1.0 if geo.turn(lane, wide) < 0 else 1.0
                            return path, 0.0
        return None

    def plan_passing(self, k):
        """Along the taxiway behind the pilot, from one side to the other, where he is being pushed to."""
        e, ap = self.e, self.e.airport
        tail, half = e.craft.tail, e.craft.span / 2
        best = None
        for d, i in ap.near(e.w(tail - 45.0, 0.0), 95.0):
            f, r = e.l(ap.nodes[i])
            if f > tail - 18.0 - k["span"] / 2 or abs(r) > 16.0 or ap.on_runway(ap.nodes[i], 40):
                continue
            ways = [v for v, _, kind, _ in ap.adj[i] if kind in (TAXI, PATH)]
            for v in ways:
                for w in ways:
                    if v == w:
                        continue
                    a, b = geo.heading(ap.nodes[i], ap.nodes[v]), geo.heading(ap.nodes[i], ap.nodes[w])
                    if abs(geo.turn(a + 180, b)) > 35 or abs(math.sin(math.radians(geo.turn(e.hdg, b)))) < 0.55:         # straight past, across the way he is pushed
                        continue
                    before, long = self.along(v, a, 190.0)
                    after, far = self.along(w, b, 620.0)
                    if long < 60.0 or far < 150.0:
                        continue
                    path = smooth([*before[::-1], ap.nodes[i], *after], k["radius"])
                    if min(e.craft.clearance(e.l(p)) for p in path.pts[::6]) < k["span"] / 2 + 9.0 or self.taken(path, k["span"] / 2 + 26.0, False):
                        continue
                    cost = abs(f - (tail - 55.0)) + abs(r)
                    if best is None or cost < best[0]:
                        best = cost, path, ap.nodes[i]
        if not best:
            return None
        _, path, at = best
        self.join = self.nearest(path, at)
        return path, max(0.0, self.join - half - k["nose"] - 75.0)              # it is there in ten seconds

    @staticmethod
    def steps_down(a, b, by=12.0):
        out = [a]
        while out[-1] - by > b:
            out.append(out[-1] - by)
        return out + [b] if a > b else out

    @staticmethod
    def nearest(path, p):
        return min(zip(path.pts, path.s), key=lambda q: geo.dist(q[0], p))[1]

    def runway(self):
        """(the runway, from the pilot's side; where the pilot is along it, or None)."""
        e, ap = self.e, self.e.airport
        if not e.ac["ground"]:
            return ap.landing_runway(e.pos, e.hdg), None
        on = next((r for r in ap.runways if r.under(e.pos, 3) and abs(geo.turn(e.hdg, r.heading)) < 90), None)
        if on:
            return on, on.local(e.pos)[0]
        told = ap.runway(e.hint.get("runway")) if e.hint.get("runway") else None
        return told or min(ap.runways, key=lambda r: abs(r.local(e.pos)[1]) + max(0.0, -r.local(e.pos)[0], r.local(e.pos)[0] - r.length), default=None), None

    def way_out(self, r, a, least=90.0):
        """Along the runway from there to the next taxiway, and away on that: points, or None."""
        ap, spare, bare = self.e.airport, None, None
        mid = lambda x: geo.step(r.threshold, r.heading, x)
        for at, _, node, away in [h for h in ap.runway_holds(r) if h[0] > a + least][:8]:
            starts = [(geo.dist(mid(a + 30.0), ap.nodes[i]), i) for _, i in ap.near(mid(a + 60.0), 90.0) if abs(r.local(ap.nodes[i])[1]) < 9.0 and r.local(ap.nodes[i])[0] > a + 12.0]
            got = ap.route(starts, [(0.0, node)], lambda p: r.local(p)[0] < a + 5.0 or r.local(p)[0] > at + 260.0, runway=1.0, only=AIRCRAFT) if starts else None
            if got:
                mids = [ap.nodes[i] for i in got]
            else:                                           # no lines on the runway itself: on the line of that taxiway, not across the corner (user, 2026-12-27: it drove through the grass)
                (n0, x0), turn = r.local(ap.nodes[node]), geo.turn(r.heading, away)
                off = n0 - x0 / math.tan(math.radians(turn)) if abs(math.sin(math.radians(turn))) > 0.25 else at - 70.0
                mids = [mid(max(a + 20.0, off if abs(off - n0) < 260.0 else at - 70.0)), ap.nodes[node]]
            if got and geo.Path(mids).length > 1.9 * (at - a) + 350.0:
                continue
            lane, long = self.along(node, away, 520.0)
            if long < 60.0:
                continue
            first = max(a + 10.0, r.local(mids[0])[0])
            pts = [mid(x) for x in range(int(a) - 40, int(first) - 8, 25)] + mids + lane[1:]
            bare = self.pavement(ap.nodes[node], 420.0)
            grass = max((bare(q) for q in geo.resample(pts, 12.0) if geo.dist(q, ap.nodes[node]) < 330.0), default=0.0)
            if self.e.ac["ground"] and any(geo.dist(q, self.e.pos) < 70.0 for q in pts):
                grass += 50.0                               # that would be past the pilot
            if grass < 4.0:
                return pts
            if spare is None or grass < spare[0]:
                spare = grass, pts
        return spare and spare[1]

    def crossing(self, r):
        """From one side of the runway to the other: points, and how many metres before the first holding point they begin. None: no taxiway leads straight across, there are only exits, as at the outer
        runways of LFPG (user, 2026-12-27)."""
        ap, holds = self.e.airport, self.e.airport.runway_holds(r)
        for a, side, node, away in sorted(holds, key=lambda h: abs(h[0] - 0.4 * r.length)):
            if not 350.0 < a < r.length - 200.0:
                continue
            for b, other, to, on in sorted((h for h in holds if h[1] != side and abs(h[0] - a) < 260.0), key=lambda h: abs(h[0] - a)):
                got = ap.route([(0.0, node)], [(0.0, to)], lambda p: not -200.0 < r.local(p)[0] - a < 460.0, runway=1.0, only=AIRCRAFT)
                before, long = self.along(node, away, 130.0)
                after, far = self.along(to, on, 420.0)
                over = got and [r.local(ap.nodes[i]) for i in got if abs(r.local(ap.nodes[i])[1]) < r.width / 2 + 60.0]
                straight = bool(over) and abs(over[-1][0] - over[0][0]) < 0.75 * abs(over[-1][1] - over[0][1]) + 8.0              # not down one fast exit and up another
                if straight and geo.Path([ap.nodes[i] for i in got]).length < 620.0 and long > 40.0 and far > 70.0:
                    return before[::-1] + [ap.nodes[i] for i in got[1:]] + after[1:], long
        return None

    def plan_runway(self, k):
        e, show = self.e, self.show
        r, mine = self.runway()
        if not r or r.length < 900.0:
            return None
        air = not e.ac["ground"]
        self.strip = r
        mid = lambda x, side=0.0: geo.step(geo.step(r.threshold, r.heading, x), r.heading + 90, side)
        if show in ("beside", "overrun"):
            a = r.length + 45.0 - k["tail"] if show == "overrun" else r.length * e.rng.uniform(0.42, 0.62)
            if mine is not None and a - mine < 600.0:
                a = min(r.length - 150.0, mine + 900.0)
            if mine is not None and a - mine < 600.0 or not air and geo.dist(mid(a), e.pos) < 350.0:
                return None
            path = geo.Path([mid(a - 60.0), mid(a + 200.0)])
            self.side = e.rng.choice((-1.0, 1.0))
            if self.taken(geo.Path([mid(a - 100.0), mid(a + 100.0)]), k["span"] / 2 + 40.0, False) or self.landing(r):
                return None
            return path, 60.0
        if show == "cross":
            got = self.crossing(r)
            if got:
                path = smooth(got[0], k["radius"])
                if self.taken(path, k["span"] / 2 + 35.0, False) or self.landing(r):
                    return None
                edge = next(s for p, s in zip(path.pts, path.s) if abs(r.local(p)[1]) < r.width / 2)
                return path, max(0.0, edge - k["nose"] - 12.0)          # just before it rolls onto the runway
            self.why = "uncrossed"                          # the story is about somebody who crosses: it does not happen here
            return None
        if show == "slow":
            exits = [h[0] for h in e.airport.runway_holds(r) if 700.0 < h[0] < r.length - 100.0]
            a = max(300.0, exits[0] - 430.0) if exits else 0.35 * r.length
        elif show == "lined":
            a = 30.0
        elif mine is not None:                              # the pilot is on the runway already
            a = min(r.length - 350.0, mine + max(900.0, min(1400.0, 0.45 * r.length)))
            if a - mine < 600.0:
                return None
        elif air:
            exits = [h[0] for h in e.airport.runway_holds(r) if 0.28 * r.length < h[0] < 0.75 * r.length]
            a = r.length * e.rng.uniform(0.3, 0.45)
            if exits and show == "stopped":                 # not far from a way out over the pavement: it is to be gone in time
                best = None
                for x in e.rng.sample(exits, min(6, len(exits))):
                    at = max(450.0, x - e.rng.uniform(170.0, 280.0))
                    pts = self.way_out(r, at)
                    if pts:
                        far = next((s for p, s in zip(*(lambda q: (q.pts, q.s))(geo.Path(pts))) if abs(r.local(p)[1]) > r.width / 2 + 25.0), 9e9)
                        if best is None or far < best[0]:
                            best = far, at
                a = best[1] if best else a
        else:
            a = min((r.length * x for x in (0.2, 0.3, 0.4, 0.5, 0.6)), key=lambda x: abs(geo.dist(mid(x), e.pos) - 1100.0))         # where he can see it, but not how it gets there
            if geo.dist(mid(a), e.pos) < 450.0:
                return None
        pts = self.way_out(r, a, 380.0 if show == "lined" else 90.0)
        if not pts or self.taken(geo.Path(pts), k["span"] / 2 + 35.0, False) or self.landing(r):
            return None
        path = smooth(pts, k["radius"])
        return path, self.nearest(path, mid(a))

    def landing(self, r):
        """Somebody real is on that runway, or about to land there."""
        e = self.e
        for q in e.others.rows.values() if e.others and e.frame else ():
            a, x = r.local(e.frame.xy(q["lat"], q["lon"]))
            if (-60.0 if q["ground"] else -9000.0) < a < r.length + 60.0 and abs(x) < (r.width / 2 + 0.4 * (q.get("span") or 36.0) if q["ground"] else 400.0) and q["agl"] < 3000:
                if e.ac["ground"] or a > r.local(e.pos)[0]:
                    self.why = "taken"
                    return True
        return False

    # ------------------------------------------------ every frame
    def tick(self, dt):
        self.time += dt
        if self.phase == "asked" and not self.plane:
            if self.e.others:
                self.e.others.looking = time.time()         # who else is here?
            if self.time > self.next:
                if self.plan():
                    self.begin()
                elif self.why == "room" and self.time < PATIENT and self.e.ac["ground"] and (self.show in TAXIWAY or self.show in PUSH and self.e.pushing):
                    self.next = self.time + (2.0 if self.show in PUSH else AGAIN)           # perhaps a little further on
                else:
                    self.phase, self.dead = "no", True
            return
        p = self.plane
        if p.obj.failed:
            self.team.missing.add(p.sort)
            return self.over("no")
        if self.e.live and p.obj.sim_id is None:            # MSFS 2024 may take a while the first time
            self.late += dt
            if self.late > 45.0:
                self.over("no")
            return
        self.looked -= dt
        if self.looked <= 0.0:
            self.looked, self.block = 0.4, self.blocks()
            self.was = self.was or self.block
        if self.free and self.distance() > (900.0 if not self.strip else 30000.0):               # nobody sees it any more
            return self.over("no" if self.phase in ("asked", "no") else "gone")
        p.tick(dt)
        if self.too_close():
            log.info("%s: taken away, too close to the pilot's aircraft", self.show)
            return self.over("gone")
        getattr(self, "run_" + self.phase)(dt)

    def over(self, phase):
        self.phase, self.dead = phase, True
        for o in self.plane.objects():
            o.dead = True

    def begin(self):
        """How it looks at first, and what it does by itself."""
        p, k, show = self.plane, self.plane.k, self.show
        if show in PUSH:
            p.v = 5.0
            p.order(p.path.length, 5.5)
        if show in TAXIWAY:
            if show != "facing":
                p.order(self.spot if show == "skid" else self.join - k["tail"] - 5.0)
                if self.behind:
                    self.break_down()
            return
        if show == "gear":
            p.now["bank"] = p.want["bank"] = self.e.rng.choice((-6.0, 6.0))
        elif show == "nose":
            p.now["pitch"] = p.want["pitch"] = 5.0
        elif show in ("beside", "overrun"):
            side = 0.0 if show == "overrun" else self.side * (self.strip.width / 2 + (11.0 if not self.e.ac["ground"] else 0.62 * k["span"] + 6.0))
            for q, v in (("off", side), ("twist", self.side * (24.0 if show == "beside" else 7.0)), ("sink", 0.35), ("bank", self.side * -1.5)):
                p.now[q] = p.want[q] = v
        elif show == "slow":
            p.v = 5.0
            p.order(p.path.length, 5.0)
        elif show == "cross":
            p.order(p.path.length, 4.6)
        p.place()
        self.phase, self.block = "there", True

    def distance(self):
        return geo.dist(self.plane.obj.pos, self.e.pos)

    def break_down(self):
        """A service van stands across the lane right in front of where it stops, and somebody works on it."""
        p = self.plane
        at = p.goal + p.k["nose"] + 9.0
        o = Obj("MX Service Van", p.path.at(at), geo.heading(p.path.at(at - 3.0), p.path.at(at + 3.0)) + 24.0)
        man = Person("MX Engineer", geo.to_world(o.pos, o.hdg, 3.4, 0.4), o.hdg + 180.0, stand=4.0)
        man.tick(0.0)
        self.van = {"obj": o, "man": man, "s": at, "from": at, "v": 0.0, "wait": 5.0}
        p.extra = [o, man.obj]

    def van_away(self, dt):
        """It runs again: he gets in, and it drives on ahead. True: the aircraft can follow."""
        v, path = self.van, self.plane.path
        o = v["obj"]
        if o.dead:
            return True
        v["man"].obj.dead = True
        v["wait"] -= dt
        if v["wait"] > 0:
            return False
        v["v"] = min(9.0, v["v"] + 1.5 * dt)
        v["s"] += v["v"] * dt
        want = geo.heading(path.at(v["s"] - 1.5), path.at(v["s"] + 1.5))
        o.pos, o.speed = path.at(v["s"]), v["v"]
        o.hdg = (o.hdg + max(-30.0 * dt, min(30.0 * dt, geo.turn(o.hdg, want)))) % 360
        if v["s"] >= path.length - 2.0:
            o.dead = True
        return o.dead or v["s"] - v["from"] > 40.0

    def quiet(self):
        """Its engines are shut down: people are going to walk around it."""
        self.plane.obj.quiet = True

    def run_asked(self, dt):
        """On its way to where it will stand in the way."""
        e, p, k = self.e, self.plane, self.plane.k
        x = self.nearest(self.way, e.pos)
        if geo.dist(self.way.at(x), e.pos) > 45.0 or not e.ac["ground"] or self.time > 170.0:         # the pilot went another way
            return self.give_up("way")
        if self.e.others:
            self.e.others.looking = time.time()
        rest = geo.Path([p.path.at(min(p.goal, p.s + d)) for d in range(0, int(max(12.0, p.goal - p.s)) + 1, 12)] + [p.path.at(p.goal)])
        if self.looked == 0.4 and self.taken(rest, k["span"] / 2 + 22.0, False) and self.why == "taken":              # somebody real has come there meanwhile
            return self.give_up("taken")
        if self.show == "facing":
            gap = min(k["gap"] + 10.0 * e.gs, 3.0 * k["gap"])
            stop = self.join + self.gate - (x + e.craft.nose + gap + k["nose"])
            whole = self.join - 0.7 * k["tail"]             # so far that it has turned towards the pilot, if that leaves half the distance
            if self.gate - (whole - self.join) - k["nose"] - x - e.craft.nose > 0.5 * k["gap"] + 4.0 * e.gs:
                stop = max(stop, whole)
            stop = min(stop, self.join - k["tail"] + (70.0 if k["tug"] else 40.0))              # not further towards the pilot than it needs: it has to go all the way back
            if p.s < self.join - k["nose"] - 20.0 and stop < self.join - 0.4 * k["tail"]:             # the pilot was faster: too late to turn in there
                return self.give_up("way")
            p.order(max(stop, p.s + p.braking()))
            if p.stands and self.block and (self.distance() < 420.0 or e.gs < 0.5 or self.time > 160.0):
                self.phase = "there"
            return
        if x + e.craft.nose + 1.2 * k["gap"] + 6.0 * e.gs > self.gate:           # the pilot is nearly there: he hears of it now, while it still turns
            self.phase = "there"
            return
        if self.show == "skid" and p.s > p.goal - 12.0 and not p.want["sink"]:           # its wheels go into the soft ground, and the tail comes round a little
            p.lean({"twist": 3.0, "sink": 0.12, "bank": 0.8}, twist=self.side * -7.0, sink=0.3, bank=self.side * -1.5)
        if p.stands and (self.distance() < 380.0 or e.gs < 0.5 or self.time > 160.0):             # told when the pilot comes near
            self.phase = "there"

    def give_up(self, why):
        """No scene any more: it stops where it is, or drives on if that takes it out of the way, and is taken away as soon as nobody is near."""
        p = self.plane
        self.free, self.why = True, why
        p.order(p.path.length if self.show != "facing" and why != "taken" else p.s + p.braking())
        if self.distance() > 250.0 or not self.plane.k["tug"]:
            return self.over("no")
        self.phase = "no"

    def run_no(self, dt):
        if self.distance() > 250.0:
            self.over("no")

    def run_there(self, dt):
        if self.show in ("cross", "slow", *PUSH) and self.was and not self.block:
            self.phase = "gone"
        elif self.free and not (self.show in ("across", "skid") and not self.plane.stands):
            if self.e.ac["ground"] is False and self.distance() > OUT_OF_SIGHT and self.show in FIXED | {"beside", "overrun"}:         # nobody sees how it is pulled away
                return self.over("gone")
            if self.left is None:
                lo, hi = (30.0, 55.0) if self.show in FIXED | {"skid"} else (12.0, 25.0) if self.show == "facing" else (3.0, 11.0)
                self.left = self.e.rng.uniform(lo, hi)
            self.left -= dt
            if self.left <= 0.0 and (not self.van or self.van_away(dt)):
                self.phase = "leaving"
                self.set_off()

    def set_off(self):
        p, k, show = self.plane, self.plane.k, self.show
        if show == "facing" and k["tug"]:
            p.fetch_tug()
        elif show == "facing":
            p.turn_round()
        elif show in FIXED:
            p.lean({"bank": 0.8, "pitch": 0.7}, bank=0.0, pitch=0.0)
            if k["tug"]:
                p.fetch_tug()
        elif show == "skid":                                # a tug pulls it out: it does not get out of the grass by itself (user, 2026-12-27)
            if k["tug"]:
                p.fetch_winch()
            else:
                p.lean({"twist": 0.4, "sink": 0.02, "bank": 0.15}, twist=0.0, sink=0.0, bank=0.0)
        elif show in ("beside", "overrun"):                 # pulled further into the grass, away from the runway
            p.lean({"off": 0.45}, off=(self.side or 1.0) * (self.strip.width / 2 + 0.62 * k["span"] + 10.0) if show == "beside" else 0.0)
        elif show == "lined":
            p.order(p.path.length, 14.0)
        elif show not in ("cross", "slow", *PUSH):
            p.order(p.path.length, 12.0 if show == "stopped" else None)

    def run_leaving(self, dt):
        p, k, show = self.plane, self.plane.k, self.show
        if self.van:
            self.van_away(dt)
        if show == "facing" and k["tug"]:
            if p.hooked and p.goal > 0.0:
                p.order(max(0.0, self.join - k["nose"] - self.e.craft.span / 2 - 45.0))
        elif show == "facing" and p.pivot is None and p.goal < p.path.length:
            p.order(p.path.length)
        elif show in FIXED and (p.hooked or not k["tug"]) and not p.now["bank"] and not p.now["pitch"]:
            p.order(p.path.length, PULLED)
        elif show == "skid" and not k["tug"]:
            p.order(p.path.length)
        elif show == "skid":
            self.winched(dt)
        self.make_way(dt)
        if not self.block:
            self.phase = "gone"
        elif self.distance() > OUT_OF_SIGHT and self.e.ac["ground"]:
            self.over("gone")

    def winched(self, dt):
        """Backwards out of the grass, then the cables come off, the tug drives round to its nose and tows it away: with that much grass in it nobody starts the engines (user, 2026-12-27)."""
        p = self.plane
        if self.out is None:
            return
        if p.tied and p.goal != self.out:
            p.lean({"twist": 0.4, "sink": 0.02, "bank": 0.15}, twist=0.0, sink=0.0, bank=0.0)
            p.order(self.out)
        elif p.tied and p.stands:
            self.since += dt
            if self.since > 6.0:
                self.since = 0.0
                p.fetch_tug()
        elif p.tug and p.hooked:
            self.since += dt
            if self.since > 8.0:
                self.out, self.since, here = None, 0.0, p.obj.pos
                p.path = self.round
                p.s = p.goal = self.nearest(self.round, here)
                p.order(p.path.length, PULLED)

    def make_way(self, dt):
        """The vehicles that helped it stand where it has to go: they leave first."""
        p = self.plane
        self.stuck = self.stuck + dt if abs(p.goal - p.s) > 1.0 and abs(p.v) < 0.05 and p.held() else 0.0
        if self.stuck > 5.0:
            self.stuck = 0.0
            e, k = self.e, p.k
            team = [u for u in e.fleet if u.scene and not u.leaving and -5.0 < geo.to_local(p.obj.pos, p.obj.hdg, u.pos)[0] < 75.0 and geo.dist(u.pos, p.obj.pos) < 85.0]
            if team:
                e.send_home(team)

    def run_gone(self, dt):
        """Out of the way. It drives on until nobody looks any more."""
        if self.tours:
            self.make_way(dt)
        if self.van:
            self.van_away(dt)
        self.since += dt
        d = self.distance()
        if d > GONE and (self.e.ac["ground"] or not self.strip) or self.since > 90.0 and self.e.ac["ground"] and d > 350.0 and self.plane.stands or self.since > 900.0 or not self.e.ac["ground"] and (d > 30000.0 or self.since > 90.0 and self.plane.stands and d > 20000.0):
            self.over("gone")

    # ------------------------------------------------ in the way?
    def blocks(self):
        p = self.plane
        if self.show in PUSH:                               # over the ground that he is pushed onto
            c = self.e.craft
            return any(c.tail - 230.0 < f < c.tail + 12.0 and abs(r) < c.span / 2 + 10.0 for f, r in map(self.e.l, p.hull()))
        if self.strip:
            r = self.strip
            return any(-60.0 < a < r.length + (60.0 if self.show != "overrun" else 0.0) and abs(x) < r.width / 2 + 4.0 for a, x in map(r.local, p.hull()))
        half = self.e.craft.span / 2 + 6.0
        pts = self.way.pts[::4]
        return any(min(geo.dist(q, x) for x in pts) < half for q in p.hull())

    def too_close(self):
        """Before the two touch. And who lands although it stands there does not hit it either."""
        e, p = self.e, self.plane
        d = self.distance()
        if d > 1600.0:
            return False
        if not e.ac["ground"] or e.gs > 25.0:
            f, r = e.l(p.obj.pos)
            low = e.ac["ground"] or e.ac.get("agl", 0.0) < 260.0 + 0.05 * d
            return bool(self.strip) and low and -60.0 < f < max(150.0, 9.0 * e.gs) and abs(r) < 0.5 * (e.craft.span + p.k["span"]) + 12.0
        return e.gs > 0.3 and d < 0.5 * (e.craft.length + p.k["nose"] - p.k["tail"]) + 40.0 and any(e.craft.clearance(e.l(q)) < CLOSE for q in p.hull())


class Strangers:
    """All of them. There is one scene at a time; the one before may still be on its way out."""

    def __init__(self, engine):
        self.e, self.all, self.now = engine, [], None
        self.missing = set()                                # sorts that this simulator does not have

    # ------------------------------------------------ for the stories
    def may(self):
        """The scenes that are possible at the moment."""
        e = self.e
        if not e.config.get("strangers", True) or not e.airport or not e.ac or e.wild or e.afloat or len(self.all) > 1 or len(self.missing) == len(SORTS):
            return set()
        if e.ac["ground"]:
            return (set() if e.at_stand() and e.stopped or e.pushing else TAXIWAY | RUNWAY) | (PUSH if e.pushing else set())
        return FINAL if e.final() is not None else set()

    def call(self, show):
        if show not in self.may():
            return False
        self.now = Scene(self, show)
        self.all.append(self.now)
        return True

    @property
    def state(self):
        """coming, there, leaving (still in the way), gone (out of the way), no (there is none); None: nobody asked."""
        s = self.now
        return None if not s else "coming" if s.phase == "asked" else s.phase

    @property
    def why(self):
        return self.now.why if self.now else ""

    @property
    def at(self):
        p = self.now and self.now.plane
        return p and tuple(p.w((p.k["nose"] + p.k["tail"]) / 2, 0.0))

    def release(self):
        """It may go."""
        if self.now:
            self.now.free = True

    def forget(self):
        """The story is over: nobody asks any more, and it goes by itself."""
        if self.now:
            self.now.free = True
            if self.now.phase == "asked" and not self.now.plane:
                self.now.dead = True
            elif self.now.phase == "asked":
                self.now.give_up("way")
        self.now = None

    # ------------------------------------------------ for the engine
    @property
    def wanted(self):
        return bool(self.all) or bool(self.e.crossing.wanted) or self.e.placed.wanted           # for hangar.py: does MSFS 2024 have to make one?

    def title(self, sort):
        known = self.e.planes.get(sort)
        return known or (self.e.rng.choice(SORTS[sort]["titles"]), "")

    def tick(self, dt):
        for s in self.all:
            if not self.e.ac or not self.e.airport or self.e.frame is None:
                s.dead = True
                if s.plane:
                    s.over("no")
            else:
                s.tick(dt)
        self.all = [s for s in self.all if not s.dead]
        s = self.now
        if s and s.phase == "no" and s.why == "way" and s.tries < TRIES and self.e.ac and self.e.ac["ground"] and len(self.all) < 3:
            self.now = Scene(self, "stalled" if s.behind else s.show, s.tries + 1)     # the pilot has turned off: another place, on the way he takes now
            self.all.append(self.now)

    def planes(self):
        return [s.plane for s in self.all if s.plane and not s.dead] + (self.e.placed.planes() if getattr(self.e, "placed", None) else [])           # and those that the pilot has put on the map

    def objects(self):
        return [o for p in self.planes() for o in p.objects()]

    def clear(self):
        for s in self.all:
            if s.plane:
                s.over("gone")
        self.all, self.now = [], None

    def close(self, p, room):
        """Is that point on one of them, or nearly?"""
        return any(geo.dist(p, q.obj.pos) < 70 and q.craft.clearance(geo.to_local(q.obj.pos, q.obj.hdg, p)) < room for q in self.planes())

    def snapshot(self):
        out = []
        for p in self.planes():
            x, y = p.w((p.k["nose"] + p.k["tail"]) / 2, 0.0)
            out.append({"id": p.obj.id, "x": round(x, 1), "y": round(y, 1), "hdg": round(p.obj.hdg), "len": round(p.k["nose"] - p.k["tail"]), "span": round(p.k["span"])})
        return out
