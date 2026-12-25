"""A made-up airport for the pretend aircraft, where no Little Navmap database is at hand: one runway, a taxiway beside it and an apron."""
import math

import airport
import geo

LAT, LON = 49.0, 2.5
NEAR = {"XAAA": {"lat": 49.6, "lon": 2.2, "name": "Northfield", "rwy": 2800}, "XBBB": {"lat": 48.4, "lon": 3.4, "name": "Old Mill", "rwy": 2100},
        "XCCC": {"lat": 49.1, "lon": 4.0, "name": "Riverside", "rwy": 3200}, "XDDD": {"lat": 49.1, "lon": 2.8, "name": "Short Strip", "rwy": 700}}


def field():
    points, index, paths, stands = [], {}, [], []

    def point(x, y, kind=1):
        if (x, y) not in index:
            index[(x, y)] = len(points)
            points.append({"TYPE": kind, "BIAS_X": float(x), "BIAS_Z": float(y)})
        return index[(x, y)]

    def line(*places, kind=1):
        for a, b in zip(places, places[1:]):
            paths.append({"TYPE": kind, "WIDTH": 23.0, "START": point(*a), "END": point(*b), "NAME_INDEX": 0})
    for y in (-1450, 0, 1450):
        point(100, y, 2)
        line((0, y), (100, y), (200, y))
    line(*[(0, y) for y in range(-1450, 1451, 50)], kind=2)
    line(*[(200, y) for y in range(-1450, 1451, 50)])
    line(*[(400, y) for y in range(-300, 301, 20)])
    for y in (-300, 300):
        line((200, y), (300, y), (400, y))
    for i, y in enumerate(range(-200, 201, 80)):
        stands.append({"TYPE": 9, "NAME": 13, "SUFFIX": 0, "NUMBER": 11 + i, "HEADING": 90.0, "RADIUS": 30.0, "BIAS_X": 470.0, "BIAS_Z": float(y)})
        paths.append({"TYPE": 3, "WIDTH": 20.0, "START": point(400, y), "END": i, "NAME_INDEX": 0})
    ap = airport.from_facility("TEST", {"LATITUDE": LAT, "LONGITUDE": LON, "ALTITUDE": 0.0}, points, stands, paths, ["A"],
                               [{"LATITUDE": LAT, "LONGITUDE": LON, "HEADING": 0.0, "LENGTH": 3000.0, "WIDTH": 45.0, "PRIMARY_NUMBER": 36, "PRIMARY_DESIGNATOR": 0, "SECONDARY_NUMBER": 18, "SECONDARY_DESIGNATOR": 0}])
    ap.name, ap.source = "Testfield", "the program itself"
    return ap


class Traffic:
    """Pretend aircraft around the pretend one: two parked, one that taxis up and down, one that comes in from three miles out, lands and goes to a stand."""

    def __init__(self, engine, here):
        self.e, self.list = engine, []
        ap = engine.airport
        free = sorted((s for s in ap.stands if s.type in (8, 9, 10) and geo.dist(s.pos, here) > 60), key=lambda s: geo.dist(s.pos, here)) or [s for s in ap.stands if geo.dist(s.pos, here) > 30]
        for (name, model, span), s in zip((("AAL1612", "B738", 35.8), ("DAL208", "A330", 60.3)), free):
            self.add(name, model, span, s.pos, s.heading)
        far = next((s for s in reversed(free) if ap.route([(d, i) for d, i in ap.access(free[0].pos)], ap.access(s.pos))), None) if free else None
        if far and far is not free[0]:
            r = ap.route([(d, i) for d, i in ap.access(free[0].pos)], ap.access(far.pos))
            q = self.add("JBU2917", "A320", 35.8, ap.nodes[r[0]], 0.0)
            q["path"], q["want"] = geo.Path(geo.fillet([ap.nodes[i] for i in r], 25)) if len(r) > 2 else None, 8.0
        if ap.runways:
            self.arrive("BAW117", "B777", 64.8, ap.runways[0], free[2] if len(free) > 2 else None)

    def add(self, name, model, span, p, hdg):
        q = {"no": 1 + max((x["no"] for x in self.list), default=5000), "name": name, "model": model, "title": f"Pretend {model}", "span": span, "p": p, "hdg": hdg, "v": 0.0, "agl": 0.0, "path": None, "s": 0.0, "want": 0.0, "run": False, "t": 99.0, "land": None}
        self.list.append(q)
        return q

    def arrive(self, name, model, span, r, stand=None, nm=3.0):
        q = self.add(name, model, span, geo.step(r.threshold, r.heading, -1852 * nm), r.heading)
        q.update(v=72.0, agl=1852 * nm * math.tan(math.radians(3)) / 0.3048, run=True, land=r, stand=stand, wait=True)
        return q

    def tick(self, dt):
        o, ap = self.e.others, self.e.airport
        for q in self.list:
            r = q["land"]
            if r and q.get("wait") and q["no"] not in o.guests:           # hangs there until it is picked: easier to try things
                pass
            elif r:
                q["p"] = geo.step(q["p"], r.heading, q["v"] * dt)
                a = r.local(q["p"])[0]
                q["agl"] = max(0.0, (300 - a) * math.tan(math.radians(3)) / 0.3048) if a < 300 else 0.0
                if a >= 300:
                    q["v"] = max(8.0, q["v"] - 1.9 * dt)
                    if q["v"] <= 8.0:
                        q["land"], stand = None, q.get("stand")
                        way = ap.route([(d, i) for d, i in ap.access(q["p"])], ap.access(stand.pos)) if stand else None
                        if way:
                            q["path"], q["want"], q["s"] = geo.Path(geo.fillet([q["p"], geo.step(q["p"], q["hdg"], 40), *(ap.nodes[i] for i in way), stand.pos], 25)), 9.0, 0.0
            elif q["path"]:
                left = q["path"].length - q["s"]
                q["v"] += max(-1.5 * dt, min(1.0 * dt, min(q["want"], max(0.3, left * 0.15)) - q["v"]))
                q["s"] += q["v"] * dt
                q["p"], q["hdg"] = q["path"].pose(q["s"], 14)
                q["run"] = True
                if left < 1.5:
                    q["path"], q["v"], q["run"] = None, 0.0, False
            lat, lon = ap.frame.ll(*q["p"])
            row = {"lat": lat, "lon": lon, "hdg": q["hdg"] % 360, "gs": q["v"] / 0.514444, "ground": q["agl"] <= 0, "agl": q["agl"], "vs": -700.0 if q["agl"] > 0 and not (q.get("wait") and q["no"] not in o.guests) else 0.0,
                   "running": (q["run"], q["run"], False, False), "alt": None, "height": None, "pitch": 0.0, "bank": 0.0}
            q["t"] += dt
            if q["t"] > 1.0:
                q["t"] = 0.0
                o.seen(q["no"], {**row, "title": q["title"], "model": q["model"], "name": q["name"], "span": q["span"]})
            o.moved(q["no"], row)
