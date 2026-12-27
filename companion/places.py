"""Stories that belong to a place on the map: a volcano whose ash has to be avoided, and regions where GPS often does not work. Everything here is measured in nautical miles and
degrees, on the round earth. The list of places is data/places.json, made by build/make_places.py; the names of the regions are those that pilots know them by.

A circle around an airport ("200 nautical miles around BIKF") is what a pilot can draw into the flight computer. So the circle of a volcano has the airport next to it as its middle."""
from __future__ import annotations

import json
import math
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "places.json"
RADII = (200, 150, 100)             # of a circle that is to be avoided, the largest that still makes sense
SOON, LATE = 60.0, 750.0            # so far ahead it may begin: time enough to turn, and near enough to matter
TRACK = 650.0                       # without a flight plan: straight ahead, that far


def load(path=DATA):
    d = json.loads(path.read_text(encoding="utf-8"))
    return {"volcano": [dict(zip(("name", "icao", "lat", "lon"), x)) for x in d["volcanoes"]], "gps": [dict(zip(("name", "lat", "lon", "nm"), x)) for x in d["gps"]]}


def nm(a, b):
    (p, x), (q, y) = ((math.radians(v) for v in z) for z in (a, b))
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin((y - x) / 2) ** 2
    return 2 * 3440.065 * math.asin(min(1.0, math.sqrt(h)))


def bearing(a, b):
    (p, x), (q, y) = ((math.radians(v) for v in z) for z in (a, b))
    return math.degrees(math.atan2(math.sin(y - x) * math.cos(q), math.cos(p) * math.sin(q) - math.sin(p) * math.cos(q) * math.cos(y - x))) % 360


def ahead(a, brg, dist):
    p, x, t, d = math.radians(a[0]), math.radians(a[1]), math.radians(brg), dist / 3440.065
    q = math.asin(math.sin(p) * math.cos(d) + math.cos(p) * math.sin(d) * math.cos(t))
    y = x + math.atan2(math.sin(t) * math.sin(d) * math.cos(p), math.cos(d) - math.sin(p) * math.sin(q))
    return math.degrees(q), (math.degrees(y) + 540) % 360 - 180


def way(here, hdg, plan):
    """The places that this flight still comes to, from here on. With a flight plan: its waypoints; with only a destination: straight there; else straight ahead."""
    route, dest = [tuple(p) for p in plan.get("route_pos") or []], plan.get("dest_pos")
    if dest and nm(here, dest) > 15 and (not route or nm(route[-1], dest) > 5):
        route.append(tuple(dest))
    if route:
        line = [tuple(plan["origin_pos"]), *route] if plan.get("origin_pos") else route
        best = nm(here, line[0]), 0                                     # how far from it, and between which two places
        for k, (a, b) in enumerate(zip(line, line[1:])):
            d, brg = nm(a, b), bearing(a, b)
            n = max(1, int(d / 30))
            best = min(best, min((nm(here, ahead(a, brg, d * i / n)), k + 1) for i in range(n + 1)))
        if best[0] < 150 or len(line) == 1:                             # further away: another flight than planned
            return [here, *line[best[1]:]]
    return [here, ahead(here, hdg, TRACK)]


def enters(points, middle, radius, step=8.0):
    """How many miles along this way the circle begins. None: it does not go through it."""
    gone = 0.0
    for a, b in zip(points, points[1:]):
        d = nm(a, b)
        n, brg = max(1, int(d / step)), bearing(a, b)
        if d + radius >= nm(a, middle):                                 # else it is too far away from this part
            for i in range(n):
                if nm(ahead(a, brg, d * i / n), middle) < radius:
                    return gone + d * i / n
        gone += d
        if gone > 6000:
            break
    return 0.0 if nm(points[-1], middle) < radius else None


class Places:
    def __init__(self, path=DATA):
        self.all = load(path)
        self.seen, self.found = {}, {}

    def fits(self, kind, ac, plan):
        """A place of this kind that matters for this flight now, as {"kind", "name", "icao", "lat", "lon", "nm"}, or None. Looked for at most every half minute."""
        if not ac or ac.get("ground", True) or ac.get("lat") is None:
            return None
        here = (ac["lat"], ac["lon"])
        was = self.seen.get(kind)
        if was and nm(was, here) < 4.0:
            return self.found[kind]
        self.seen[kind], self.found[kind] = here, (self.volcano if kind == "volcano" else self.trouble)(here, ac.get("hdg", 0.0), plan or {})
        return self.found[kind]

    def volcano(self, here, hdg, plan):
        points, ends, best = way(here, hdg, plan), [p for p in (plan.get("dest_pos"), plan.get("origin_pos")) if p], None
        for v in self.all["volcano"]:
            at = v["lat"], v["lon"]
            if nm(here, at) > LATE + 250:
                continue
            for r in RADII:
                if nm(here, at) < r + SOON or any(nm(e, at) < r + 25 for e in ends[:1]):          # in it already, or it is where we are going
                    continue
                far = enters(points, at, r)
                if far is not None and SOON < far < LATE and (best is None or far < best[0]):
                    best = far, {"kind": "volcano", **v, "nm": r}
                    break
        return best and best[1]

    def trouble(self, here, hdg, plan):
        """In such a region, not just at its edge."""
        for v in self.all["gps"]:
            if nm(here, (v["lat"], v["lon"])) < v["nm"] * 0.92:
                return {"kind": "gps", "icao": "", **v}
        return None

    def any(self, kind, rng):
        """One of them, wherever the aircraft is: only for tests, and for the words of the voices."""
        v = rng.choice(self.all[kind])
        return {"kind": kind, "icao": "", **v, "nm": v.get("nm") or rng.choice(RADII)}


def state(zone, ac):
    """Where the aircraft is, seen from the circle: "inside", "before" or "past". Remembers in the zone how near it has been."""
    d = nm((ac["lat"], ac["lon"]), (zone["lat"], zone["lon"]))
    zone["least"] = min(zone.get("least", 1e9), d)
    if d < zone["nm"] * 0.96:
        return "inside"
    return "past" if d > zone["least"] + 25.0 and zone["least"] < zone["nm"] + 400 else "before"


def shown(zone, ac):
    """For the panel."""
    if not zone or not ac or ac.get("lat") is None:
        return None
    here, at = (ac["lat"], ac["lon"]), (zone["lat"], zone["lon"])
    d = nm(here, at)
    return {"kind": zone["kind"], "name": zone["name"], "icao": zone["icao"], "nm": zone["nm"], "dist": round(d), "brg": round(bearing(here, at)) % 360, "inside": d < zone["nm"]}
