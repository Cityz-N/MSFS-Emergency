"""Out of a closed area: the best airports outside it, and the fix on an upper airway to which the controller sends the pilot (user, 2026-12-29).

Both come out of Little Navmap's library for the simulator that is running, which is only read. Without it the airports are those that the simulator has told us about, and instead of a fix there is a heading."""
from __future__ import annotations

import logging
import math
import re
import sqlite3

import firs
import places

log = logging.getLogger("detour")
MARGIN, RING = 8.0, 110.0                       # nautical miles outside the edge: a fix at least, and at most
AVOID = "OR", "OI", "OA", "OP"                    # Iraq, Iran, Afghanistan, Pakistan: nobody is sent there (user, 2026-12-29)
AROUND = 650.0                                  # so far outside the edge airports are looked for
CLOSE = 12.0                                    # a fix is not nearer than that: there would be no time to turn
FIX = re.compile(r"[A-Z]{5}")
ICAO = re.compile(r"[A-Z]{4}")


class Area:
    """A closed area: round its middle, and what else is shut around it."""

    def __init__(self, lat, lon, radius, shut=None):
        self.at, self.radius, self.shut = (lat, lon), radius, shut or (lambda p: False)

    def closed(self, p):
        return firs.nm(self.at, p) < self.radius or self.shut(p)

    def inside(self, a, b):
        """How many nautical miles of the straight way from a to b lie in it."""
        long = firs.nm(a, b)
        n = max(1, int(long / 12.0))
        return long / n * sum(firs.nm(self.at, firs.between(a, b, (i + 0.5) / n)) < self.radius for i in range(n))


def nearest(rows, limit=3):
    """Simply the nearest ones, wherever they are: for an aircraft that is down already."""
    return [x for _, _, x in sorted(rows, key=lambda q: q[0])[:limit]]


def spread(rows, limit=4):
    """rows: [(cost, bearing, airport)]. The best one to the north, east, south and west, the cheapest first (user, 2026-12-29: "one in roughly every cardinal direction"). None in the countries of AVOID,
    unless there is nothing else at all."""
    rows = sorted(rows, key=lambda q: q[0])
    good = [q for q in rows if q[2]["icao"][:2] not in AVOID] or rows
    out, taken = [], set()
    for _, bearing, x in good:
        side = int((bearing + 45.0) % 360.0 // 90.0)
        if side not in taken:
            taken.add(side)
            out.append(x)
    return out[:limit]


def with_own(own, rows, limit=4):
    """The pilot's own alternate, or the airport he came from, instead of what lies in the same direction."""
    for x in own:
        rows = [q for q in rows if q["icao"] != x["icao"] and int((q["brg"] + 45) % 360 // 90) != int((x["brg"] + 45) % 360 // 90)]
    return [*own, *rows][:limit]


def box(p, miles):
    """(south, north, west, east) around a place."""
    dy = miles / 60.0
    dx = dy / max(0.2, math.cos(math.radians(p[0])))
    return p[0] - dy, p[0] + dy, p[1] - dx, p[1] + dx


def ask(db, words, values):
    if not db:
        return []
    try:
        con = sqlite3.connect("file:" + str(db).replace("\\", "/") + "?mode=ro", uri=True)
        try:
            return con.execute(words, values).fetchall()
        finally:
            con.close()
    except sqlite3.Error as ex:
        log.info("the library does not answer: %r", ex)
        return []


def airports(db, area, here, span, exclude=(), finder=None, limit=4):
    """The best open airports outside, one in each direction: near the pilot, and without a long way through the area. The same fields as events.alternates."""
    need = 2500 if span > 50 else 1900 if span > 25 else 1000
    rows = [(icao or ident, name, lat, lon, round(ln * 0.3048 / 50) * 50, gates or 0) for ident, icao, name, ln, lat, lon, gates in ask(
        db, "select ident,icao,name,longest_runway_length,laty,lonx,num_parking_gate from airport where is_closed=0 and is_military=0 and num_runway_hard>0 and num_taxi_path>0 and longest_runway_length>? "
            "and laty between ? and ? and lonx between ? and ?", (need / 0.3048, *box(area.at, area.radius + AROUND)))]
    if not rows and finder:                     # what the simulator has told us: asked for all around the edge
        got = {}
        for h in range(0, 360, 30):
            p = places.ahead(area.at, h, area.radius + 60.0)
            for x in finder(p, span, set(exclude), here) or ():
                got[x["icao"]] = (x["icao"], x["name"], *places.ahead(here, x["brg"], x["nm"]), x["rwy"], 1)
        rows = list(got.values())
    out = []
    for icao, name, lat, lon, runway, gates in rows:
        p = lat, lon
        if icao in exclude or not ICAO.fullmatch(icao) or area.closed(p) or firs.nm(area.at, p) < area.radius + 10.0:
            continue
        far = firs.nm(here, p)
        out.append((far + 0.7 * area.inside(here, p) + (260.0 if gates < 4 else 130.0 if gates < 12 else 50.0 if gates < 30 else 0.0), round(places.bearing(here, p)) % 360, {"icao": icao, "name": name, "nm": round(far), "brg": round(places.bearing(here, p)) % 360, "rwy": runway, "at": p}))
    return spread([q for q in out if q[2]["icao"][:2] not in AVOID], limit)


def fix(db, area, here, to, more=()):
    """more: [(ident, latitude, longitude, region)] out of the simulator itself, see airways.py.
    {"ident", "nm", "brg", "at"}: the point on an upper airway just outside that costs the least on the way to that place. None: nobody knows one."""
    edge = area.radius - firs.nm(area.at, here)
    best, whole = None, firs.nm(here, to)
    for ident, lat, lon, region in [*more, *ask(db, "select ident,laty,lonx,region from waypoint where num_jet_airway>0 and laty between ? and ? and lonx between ? and ?", box(here, max(0.0, edge) + 2.2 * RING))]:
        if str(region or "")[:2] in AVOID or not ident or not FIX.fullmatch(ident):
            continue
        p = lat, lon
        off = firs.nm(area.at, p) - area.radius
        if not MARGIN < off < RING:
            continue
        there = firs.nm(here, p)
        if there < CLOSE:
            continue
        cost = 1.3 * there + 0.25 * (there + firs.nm(p, to) - whole) + 0.5 * area.inside(here, p)
        if best is None or cost < best[0] + 60.0:
            cost += 0.15 * area.inside(p, to)           # better if it does not lead back in from there, but getting out counts more
            if best is None or cost < best[0]:
                best = cost, {"ident": ident, "nm": round(there), "brg": round(places.bearing(here, p)) % 360, "at": p}
    return best and best[1]


def way_out(area, here, to):
    """Without any fix: the heading of the shortest way out that still leads roughly there."""
    def cost(h):
        out = next((d for d in range(5, 800, 5) if firs.nm(area.at, places.ahead(here, h, d)) > area.radius + MARGIN), 800)
        return out + 0.4 * firs.nm(places.ahead(here, h, out), to)
    return min(range(10, 361, 10), key=cost)


def turn(hdg, to):
    """"Turn left", "Turn right" or "Continue straight ahead"."""
    d = (to - hdg + 180.0) % 360.0 - 180.0
    return "Turn left" if d < -12.0 else "Turn right" if d > 12.0 else "Go straight ahead"
