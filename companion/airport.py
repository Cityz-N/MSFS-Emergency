"""The airport's own taxi network: where vehicles may drive, the runways, holding points and stands.

Data comes from the simulator (SimConnect facility data). Little Navmap's database, if installed, is the fallback.
Both are turned into the same Airport object.
"""
from __future__ import annotations

import heapq
import math
import os
import sqlite3
from pathlib import Path as FsPath

import geo

# facility path types
TAXI, RUNWAY, PARKING, PATH, CLOSED, VEHICLE, ROAD, LINE = range(1, 9)
COST = {TAXI: 1.15, PATH: 1.15, PARKING: 1.3, VEHICLE: 0.85, ROAD: 0.85, RUNWAY: 6.0, 0: 1.2}
AWAY = 450             # metres that vehicles come from, unless the pilot wants another distance: then it is metres of driving
USUAL = (300, 600)     # as usual they start that far from the aircraft in a straight line (user, 2026-12-29; 500 to 750 before)
PARKING_NAMES = ["", "Parking", "N Parking", "NE Parking", "E Parking", "SE Parking", "S Parking", "SW Parking", "W Parking",
                 "NW Parking", "Gate", "Dock"] + ["Gate " + chr(65 + i) for i in range(26)]
GATE_TYPES = {8, 9, 10}
VEHICLE_STAND, FUEL_STAND = 13, 12
DESIG = ["", "L", "R", "C", "W", "A", "B"]
AIRCRAFT = (TAXI, PATH, RUNWAY, PARKING, 0)          # what aircraft taxi on. The simulator also has every service road in its lists, Little Navmap has none: nothing that taxis may follow those (user, 2026-12-29: no roadworks anywhere)
SEG = 14.0          # edges are cut to pieces this long, so anything blocking part of one leaves the rest usable


class Stand:
    __slots__ = ("id", "name", "type", "pos", "heading", "radius", "jetway", "key")

    def __init__(self, id_, name, type_, pos, hdg, radius):
        self.id, self.name, self.type, self.pos, self.heading, self.radius, self.jetway = id_, name, type_, pos, hdg, radius, False
        self.key = None             # (name, number, suffix) as the simulator numbers them


class RunwayEnd:
    __slots__ = ("name", "threshold", "heading", "length", "width")

    def __init__(self, name, threshold, hdg, length, width):
        self.name, self.threshold, self.heading, self.length, self.width = name, threshold, hdg, length, width

    def local(self, p):
        """(along from threshold, right of centreline)"""
        return geo.to_local(self.threshold, self.heading, p)

    def under(self, p, margin=0.0):
        """Is p on this runway?"""
        a, x = self.local(p)
        return -60 <= a <= self.length + 60 and abs(x) <= self.width / 2 + margin


class Airport:
    def __init__(self, icao, lat, lon, alt_ft=0.0, name=""):
        self.icao, self.name, self.alt_ft = icao, name, alt_ft
        self.frame = geo.Frame(lat, lon)
        self.nodes, self.adj = [], []           # positions; per node [(node, metres, type, width)]
        self.holds = []                         # node indexes of holding points
        self.stands, self.runways = [], []
        self.lines = []                         # original edges, for the map: (a, b, type, width, name)
        self._key, self._grid, self._lanes = {}, {}, None
        self.paved = {}                         # node -> is it on a runway, as far as it was asked, see Tug.towing
        self.source = self.sorted = ""
        self.wild = False           # open country, see field()

    # ------------------------------------------------ building
    def node(self, p):
        k = (round(p[0] / 0.5), round(p[1] / 0.5))
        if k not in self._key:
            self._key[k] = len(self.nodes)
            self.nodes.append(p)
            self.adj.append([])
        return self._key[k]

    def edge(self, a, b, kind, width=20.0, name=""):
        if kind in (CLOSED, LINE) or geo.dist(a, b) < 0.5:
            return
        self.lines.append((a, b, kind, width, name))
        n = max(1, int(math.ceil(geo.dist(a, b) / SEG)))
        prev = self.node(a)
        for i in range(1, n + 1):
            cur = self.node(geo.lerp(a, b, i / n))
            if cur != prev:
                d = geo.dist(self.nodes[prev], self.nodes[cur])
                self.adj[prev].append((cur, d, kind, width))
                self.adj[cur].append((prev, d, kind, width))
            prev = cur

    def finish(self):
        # Pieces of network nobody can reach from the main part are useless as a start or goal
        label, best = [-1] * len(self.nodes), (0, -1)
        for s in range(len(self.nodes)):
            if label[s] >= 0:
                continue
            stack, n = [s], 0
            label[s] = s
            while stack:
                u = stack.pop()
                n += 1
                for v, *_ in self.adj[u]:
                    if label[v] < 0:
                        label[v] = s
                        stack.append(v)
            best = max(best, (n, s))
        self.label, self.main = label, best[1]
        for i, p in enumerate(self.nodes):
            self._grid.setdefault((int(p[0] // 50), int(p[1] // 50)), []).append(i)
        for r in self.runways:
            r.length = max(r.length, 1.0)

    # ------------------------------------------------ queries
    def near(self, p, radius, main=True):
        """[(distance, node)] within radius, nearest first."""
        c = int(radius // 50) + 1
        gx, gy = int(p[0] // 50), int(p[1] // 50)
        out = []
        for x in range(gx - c, gx + c + 1):
            for y in range(gy - c, gy + c + 1):
                for i in self._grid.get((x, y), ()):
                    d = geo.dist(p, self.nodes[i])
                    if d <= radius and (not main or self.label[i] == self.main):
                        out.append((d, i))
        out.sort()
        return out

    def taxiing(self, i):
        """Does a taxiway lead there, not only a service road?"""
        return any(k in (TAXI, PATH, RUNWAY) for _, _, k, _ in self.adj[i])

    def access(self, p, spread=28.0, blocked=None, reach=400.0):
        """Places to get on or off the network near p: only about as far as the nearest one."""
        for rad in (60.0, 150.0, reach, 1500.0):
            c = [(d, i) for d, i in self.near(p, rad) if not (blocked and blocked(self.nodes[i]))]
            if c:
                return [(d, i) for d, i in c if d <= c[0][0] + spread][:40]
        return []

    def route(self, starts, goals, blocked=None, avoid=None, runway=None, cuts=None, close=None, shut=None, only=None):
        """Cheapest way from [(cost, node)] to [(cost, node)]: A*. Returns node list or None.
        only: just these kinds, for example AIRCRAFT.
        cuts(a, b): may this piece of road not be driven? Asked only within close = (x, y, metres)."""
        goal = {}
        for c, i in goals:
            goal[i] = min(c, goal.get(i, 1e18))
        if not goal:
            return None
        nodes, adj, hypot = self.nodes, self.adj, math.hypot
        # what is left can never cost less than the straight line to the goals on the cheapest kind of road
        gx, gy = nodes[next(iter(goal))]
        low, least = min(min(COST.values()), runway or 9.0), min(goal.values())
        spread = max(hypot(nodes[i][0] - gx, nodes[i][1] - gy) for i in goal)
        ahead, extra = {}, {}           # per node, worked out once: the cost still to come; what driving there costs more (None: blocked)

        def left(i):
            h = ahead.get(i)
            if h is None:
                x, y = nodes[i]
                h = ahead[i] = least + low * max(0.0, hypot(x - gx, y - gy) - spread)
            return h

        known = {}

        def cut(u, v):
            k = (u, v) if u < v else (v, u)
            if k not in known:
                known[k] = cuts(nodes[u], nodes[v])
            return known[k]

        best, prev, heap = {}, {}, []
        for c, i in starts:
            if c < best.get(i, 1e18):
                best[i] = c
                heapq.heappush(heap, (c + left(i), c, i))
        final = (1e18, None)
        while heap:
            f, c, u = heapq.heappop(heap)
            if f >= final[0]:
                break
            if c > best[u]:
                continue
            if u in goal and c + goal[u] < final[0]:
                final = (c + goal[u], u)
            for v, d, kind, _ in adj[u]:
                if only and kind not in only or shut and (u, v) in shut:            # over a runway
                    continue
                if v not in extra:
                    p = nodes[v]
                    extra[v] = None if blocked and blocked(p) else avoid(p) if avoid else 0.0
                more = extra[v]
                if more is None or cuts and d > 6 and abs(nodes[v][0] - close[0]) < close[2] and abs(nodes[v][1] - close[1]) < close[2] and cut(u, v):
                    continue
                nc = c + d * ((runway if runway and kind == RUNWAY else COST.get(kind, 1.2)) + more)
                if nc < best.get(v, 1e18):
                    best[v] = nc
                    prev[v] = u
                    heapq.heappush(heap, (nc + left(v), nc, v))
        if final[1] is None:
            return None
        path = [final[1]]
        while path[-1] in prev:
            path.append(prev[path[-1]])
        return path[::-1]

    def distances(self, p, limit=3000.0, shut=None):
        """Driving distance from p to every node within limit."""
        best = {i: d for d, i in self.access(p)}
        heap = [(d, i) for i, d in best.items()]
        heapq.heapify(heap)
        while heap:
            c, u = heapq.heappop(heap)
            if c > best[u] or c > limit:
                continue
            for v, d, kind, _ in self.adj[u]:
                if kind != RUNWAY and not (shut and (u, v) in shut) and c + d < best.get(v, 1e18):
                    best[v] = c + d
                    heapq.heappush(heap, (c + d, v))
        return best

    def _depot(self, p, avoid, far, usual, shut):
        reach = self.distances(p, 3000.0 if usual else max(3000.0, far * 1.6), shut)
        best = None
        for s in self.stands:
            if s.type not in (VEHICLE_STAND, FUEL_STAND):
                continue
            acc = [(reach[i] + d, i) for d, i in self.near(s.pos, 80) if i in reach]
            if acc:
                drive = min(acc)[0]
                d = geo.dist(s.pos, p) if usual else drive
                if (USUAL[0] <= d <= USUAL[1] if usual else abs(d - far) < max(150.0, far * 0.35)) and not self.on_runway(s.pos, 30):
                    score = abs(d - far) + (0.5 * max(0.0, drive - 1.5 * d) if usual else 0) + (600 if s.type == FUEL_STAND else 0) + (avoid(s.pos) if avoid else 0)
                    if best is None or score < best[0]:
                        best = (score, s.pos, s.heading)
        if best and best[0] < 1500:
            return best[1], best[2]
        tiers = (USUAL, (250, 800), (200, 1800), (80, 3000)) if usual else ((far * 0.75, far * 1.25), (far * 0.5, far * 1.6), (80, max(3000.0, far * 1.6)))
        for lo, hi in tiers[:2] if shut else tiers:
            c = []
            for i, d in reach.items():
                away = geo.dist(self.nodes[i], p)
                round_ = 0.0
                if usual:                               # no long way round
                    d, round_ = away, 0.5 * max(0.0, d - 1.5 * away)
                if lo <= d <= hi and not self.on_runway(self.nodes[i], 70) and away > lo * 0.5:
                    ends = len(self.adj[i]) == 1            # dead ends (stands) look like a garage
                    c.append((abs(d - far) + round_ + (0 if ends else 250) + (avoid(self.nodes[i]) if avoid else 0), i))
            if c:
                i = min(c)[1]
                v = self.adj[i][0][0]
                return self.nodes[i], geo.heading(self.nodes[i], self.nodes[v])
        return None

    def strips(self):
        """Every runway once, not once from each end."""
        out = []
        for r in self.runways:
            mid = geo.step(r.threshold, r.heading, r.length / 2)
            if not any(geo.dist(mid, m) < 40 and abs(math.sin(math.radians(geo.turn(r.heading, q.heading)))) < 0.1 for m, q in out):
                out.append((mid, r))
        return [r for _, r in out]

    def strip_name(self, r):
        """09L/27R"""
        mid = geo.step(r.threshold, r.heading, r.length / 2)
        return "/".join(sorted({q.name for q in self.runways if geo.dist(mid, geo.step(q.threshold, q.heading, q.length / 2)) < 40 and abs(math.sin(math.radians(geo.turn(r.heading, q.heading)))) < 0.1}))

    def lanes(self):
        """Every piece of road and taxiway that touches a runway: {(node, node), ...}, both ways round."""
        if self._lanes is None or self._lanes[0] != len(self.runways):
            out = set()
            for r in self.strips():
                at, w = [r.local(p) for p in self.nodes], r.width / 2
                for u, (a, x) in enumerate(at):
                    if not (-400 < a < r.length + 400 and abs(x) < 400):
                        continue
                    for v, d, *_ in self.adj[u]:
                        b, y = at[v]
                        if v < u or (u, v) in out or min(x, y) > w or max(x, y) < -w or max(a, b) < -60 or min(a, b) > r.length + 60:
                            continue
                        n = int(d // 4) + 1
                        if any(abs(x + (y - x) * k / n) <= w and -60 <= a + (b - a) * k / n <= r.length + 60 for k in range(n + 1)):
                            out |= {(u, v), (v, u)}
            self._lanes = (len(self.runways), out)
        return self._lanes[1]

    def crossed(self, pts):
        """(runway, metres along the way) where a way first touches a runway, or None."""
        s, was, l = 0.0, None, self.strips()
        for q in geo.resample(pts, 3.0) if len(pts) > 1 else pts:
            s += geo.dist(q, was) if was else 0.0
            was = q
            for r in l:
                if r.under(q):
                    return r, s
        return None

    def on_runway(self, p, margin=0.0):
        return next((r for r in self.runways if r.under(p, margin)), None)

    def runway(self, name):
        n = (name or "").upper().lstrip("0")
        return next((r for r in self.runways if r.name.upper().lstrip("0") == n), None)

    def landing_runway(self, p, hdg):
        """The runway an aircraft at p, flying hdg, is lined up with."""
        best = None
        for r in self.runways:
            off = abs(geo.turn(hdg, r.heading))
            if off > 40:
                continue
            a, x = r.local(p)
            if a > r.length:
                continue
            score = abs(x) + off * 30
            if best is None or score < best[0]:
                best = (score, r)
        return best[1] if best else None

    def runway_holds(self, rwy: RunwayEnd):
        """Holding points beside the runway: [(along, side, node, heading away from the runway)], threshold first."""
        out = []
        for i in self.holds:
            a, x = rwy.local(self.nodes[i])
            if not (-50 <= a <= rwy.length + 50 and rwy.width / 2 + 10 < abs(x) < 280) or self.label[i] != self.main:
                continue
            away = None
            for v, *_ in self.adj[i]:
                ax = rwy.local(self.nodes[v])[1]
                if abs(ax) > abs(x) + 1 and (away is None or abs(ax) > away[0]):
                    away = (abs(ax), geo.heading(self.nodes[i], self.nodes[v]))
            if away is None:
                away = (0, (rwy.heading + (90 if x > 0 else -90)) % 360)
            out.append((a, 1 if x > 0 else -1, i, away[1]))
        return sorted(out)

    def stand(self, name):
        n = (name or "").strip().upper()
        return next((s for s in self.stands if s.name.upper() == n), None) or next(
            (s for s in self.stands if s.name.upper().split()[-1:] == [n]), None)

    def stand_at(self, p):
        c = [(geo.dist(p, s.pos), s) for s in self.stands if s.type not in (VEHICLE_STAND, FUEL_STAND)]
        c = [x for x in c if x[0] < max(25.0, x[1].radius * 0.9)]
        return min(c, key=lambda x: x[0])[1] if c else None

    def depot(self, p, avoid=None, far=AWAY):
        """Where vehicles come from: a real vehicle stand if there is one, else a taxiway point some way off.
        far: how many metres they should drive. As usual a vehicle stand may be much nearer or further than that; not if the pilot chose the distance.
        Returns (position, heading)."""
        usual = far == AWAY
        for shut in (self.lanes(), None) if self.runways and not self.on_runway(p, 8) else (None,):      # from this side of the runways, if there is a place at all
            found = self._depot(p, avoid, far, usual, shut)
            if found:
                return found
        return geo.step(p, 180, 300), 0.0


# ---------------------------------------------------------------- away from airports
def field(lat, lon, frame=None, size=500, gap=20):
    """Open country around an aircraft on the ground: nothing but a net of ways across it, so that vehicles come from somewhere and find a way."""
    ap = Airport("", lat, lon, 0.0, "Open country")
    ap.frame, ap.source, ap.wild = frame or ap.frame, f"open country at {lat:.2f} {lon:.2f}", True
    x0, y0 = ap.centre = ap.frame.xy(lat, lon)
    n = 2 * size // gap + 1
    ap.nodes = [(x0 - size + gap * i, y0 - size + gap * j) for i in range(n) for j in range(n)]
    ap.adj = [[(k * n + m, gap * math.hypot(k - i, m - j), ROAD, 20.0) for k in range(max(0, i - 1), min(n, i + 2)) for m in range(max(0, j - 1), min(n, j + 2)) if (k, m) != (i, j)] for i in range(n) for j in range(n)]
    ap.finish()
    return ap


# ---------------------------------------------------------------- Little Navmap
def lnm_path(year=None):
    """Little Navmap's library for this simulator, if it was ever loaded: an empty one is there from the beginning. year None: any of the two."""
    at = FsPath(os.path.expandvars(r"%APPDATA%\ABarthel\little_navmap_db"))
    names = {2020: ("little_navmap_msfs.sqlite",), 2024: ("little_navmap_msfs24.sqlite",)}.get(year, ("little_navmap_msfs.sqlite", "little_navmap_msfs24.sqlite"))
    return next((at / n for n in names if (at / n).exists() and (at / n).stat().st_size > 5_000_000), None)


LNM_TYPES = {"FUEL": 12, "GE": 8, "GS": 8, "GM": 9, "GH": 10, "DGA": 11, "RC": 5, "RMC": 6, "RMCB": 7}


def lnm_name(code, number, suffix):
    word = {"P": "Parking", "G": "Gate", "D": "Dock", "NONE": "Stand"}.get(code or "NONE")
    if word is None:
        word = "Gate " + code[1] if code[0] == "G" and len(code) == 2 else code
    return f"{word} {number}{suffix or ''}".strip()


def from_lnm(db, icao):
    con = sqlite3.connect("file:" + str(db).replace("\\", "/") + "?mode=ro", uri=True)
    try:
        a = con.execute("select airport_id,laty,lonx,altitude,name from airport where ident=? or icao=?", (icao, icao)).fetchone()
        if not a:
            return None
        ap = Airport(icao, a[1], a[2], a[3], a[4])
        ap.source = "Little Navmap"
        xy = ap.frame.xy
        kinds = {"P": PARKING, "PT": PATH, "T": TAXI, "R": RUNWAY, "V": VEHICLE, "C": CLOSED}
        holds = set()
        for t, w, nm, st, sx, sy, et, ex, ey in con.execute(
                "select type,width,name,start_type,start_lonx,start_laty,end_type,end_lonx,end_laty from taxi_path where airport_id=?", (a[0],)):
            p, q = xy(sy, sx), xy(ey, ex)
            ap.edge(p, q, kinds.get(t, TAXI), w * 0.3048, nm or "")
            for tt, z in ((st, p), (et, q)):
                if tt and "HS" in tt:
                    holds.add(z)
        ap.holds = sorted({ap.node(z) for z in holds})
        for i, (t, nm, num, suf, rad, hdg, lon, lat) in enumerate(con.execute(
                "select type,name,number,suffix,radius,heading,lonx,laty from parking where airport_id=?", (a[0],))):
            ap.stands.append(Stand(i, lnm_name(nm, num, suf), LNM_TYPES.get(t, 2), xy(lat, lon), hdg or 0, (rad or 50) * 0.3048))
        for n1, h1, n2, h2, ln, wd, o1, o2, x1, y1, x2, y2 in con.execute(
                "select p.name,p.heading,s.name,s.heading,r.length,r.width,p.offset_threshold,s.offset_threshold,"
                "r.primary_lonx,r.primary_laty,r.secondary_lonx,r.secondary_laty from runway r "
                "join runway_end p on p.runway_end_id=r.primary_end_id join runway_end s on s.runway_end_id=r.secondary_end_id "
                "where r.airport_id=?", (a[0],)):
            p, q = xy(y1, x1), xy(y2, x2)
            length = geo.dist(p, q)
            ap.runways.append(RunwayEnd(n1, p, geo.heading(p, q), length, wd * 0.3048))
            ap.runways.append(RunwayEnd(n2, q, geo.heading(q, p), length, wd * 0.3048))
        ap.finish()
        return ap if ap.nodes else None
    finally:
        con.close()


def lnm_nearest(db, lat, lon, radius_km=12.0):
    """[(km, ident)] of airports with taxiways around a position."""
    con = sqlite3.connect("file:" + str(db).replace("\\", "/") + "?mode=ro", uri=True)
    try:
        dy, dx = radius_km / 111.0, radius_km / (111.0 * max(0.05, math.cos(math.radians(lat))))
        out = []
        f = geo.Frame(lat, lon)
        for i, y, x in con.execute("select ident,laty,lonx from airport where num_taxi_path>0 and laty between ? and ? and lonx between ? and ?",
                                   (lat - dy, lat + dy, lon - dx, lon + dx)):
            out.append((math.hypot(*f.xy(y, x)) / 1000, i))
        return sorted(out)
    finally:
        con.close()


# ---------------------------------------------------------------- simulator facility data
NARROW, USUAL_WIDE, SAME = 9.0, 14.0, 6.0             # metres: no airliner taxis on less, where the others are at least so wide; as close as that it is the same taxiway


def sort_out(lines, known=None):
    """[(from, to, kind, width, name)] of an airport of the simulator, with the service roads named as such that it calls taxiways (user, 2026-12-29: they broke the ways of the tug).
    known: the same airport out of Little Navmap, which has no roads: [(from, to)] in the same metres. It only counts where it is the same scenery. Returns also what was done, for the log."""
    taxi = [q for q in lines if q[2] in (TAXI, PATH)]
    if not taxi:
        return lines, "no taxiways"
    roads, how = set(), []
    if any(q[2] in (VEHICLE, ROAD) for q in lines):         # it names its roads itself, and rightly so (LFPG in MSFS 2024: 838 of them): nobody knows better
        known, how = None, ["the simulator names its service roads"]
    if known:
        cells = {}
        for a, b in known:
            for p in geo.resample([a, b], 20.0):
                cells.setdefault((int(p[0] // 40), int(p[1] // 40)), []).append((a, b))

        def there(p, cells=cells):
            x, y = int(p[0] // 40), int(p[1] // 40)
            return any(geo.seg_point(p, a, b)[0] < SAME for i in (-1, 0, 1) for j in (-1, 0, 1) for a, b in cells.get((x + i, y + j), ()))
        mine = {}
        for q in taxi:
            for p in geo.resample([q[0], q[1]], 20.0):
                mine.setdefault((int(p[0] // 40), int(p[1] // 40)), []).append((q[0], q[1]))
        test = known[::max(1, len(known) // 300)]
        same = sum(there(geo.lerp(a, b, 0.5), mine) for a, b in test) / len(test)
        if same > 0.97:
            roads |= {id(q) for q in taxi if not all(there(geo.lerp(q[0], q[1], k)) for k in (0.25, 0.5, 0.75))}
            how.append(f"Little Navmap knows the same taxiways ({same:.0%}): {len(roads)} others are roads")
        else:
            how.append(f"Little Navmap has another version of this airport ({same:.0%} the same)")
    wide = sorted(q[3] for q in taxi)
    if wide[len(wide) // 2] >= USUAL_WIDE:
        slim = {id(q) for q in taxi if q[3] < NARROW}
        how.append(f"{len(slim - roads)} are too narrow")
        roads |= slim
    return [(a, b, ROAD, w, n) if id(q) in roads else q for q in lines for a, b, _, w, n in [q]], ", ".join(how)


def from_facility(icao, head, points, parkings, paths, names, runways, lnm=None):
    """head (lat, lon, alt m); lists of dicts with the field names used in the facility definition."""
    ap = Airport(icao, head["LATITUDE"], head["LONGITUDE"], head.get("ALTITUDE", 0) * 3.28084)
    ap.source = "simulator"
    pts = [(p["BIAS_X"], p["BIAS_Z"]) for p in points]
    prk = [(p["BIAS_X"], p["BIAS_Z"]) for p in parkings]
    lines = []
    for e in paths:
        s, t, kind = e["START"], e["END"], e["TYPE"]
        target = prk if kind == PARKING else pts
        if not (0 <= s < len(pts) and 0 <= t < len(target)):
            continue
        nm = names[e["NAME_INDEX"]] if 0 <= e["NAME_INDEX"] < len(names) else ""
        lines.append((pts[s], target[t], kind, max(4.0, e["WIDTH"]), nm))
    known = [tuple(ap.frame.xy(*lnm.frame.ll(*p)) for p in q[:2]) for q in lnm.lines if q[2] in (TAXI, PATH)] if lnm else None
    lines, ap.sorted = sort_out(lines, known)
    for q in lines:
        ap.edge(*q)
    ap.holds = sorted({ap._key[k] for p, q in zip(points, pts) if p["TYPE"] in (2, 4, 5, 6)
                       for k in [(round(q[0] / 0.5), round(q[1] / 0.5))] if k in ap._key})
    furnish(ap, parkings, runways)
    ap.finish()
    return ap if ap.nodes else None


def layout(icao, head, parkings, runways):
    """Only the runways and stands, without the ways between them: enough to choose where the services wait at an airport that is still far away."""
    ap = Airport(icao, head["LATITUDE"], head["LONGITUDE"], head.get("ALTITUDE", 0) * 3.28084)
    ap.source = "simulator"
    furnish(ap, parkings, runways)
    return ap if ap.runways else None


def furnish(ap, parkings, runways):
    for i, p in enumerate(parkings):
        nm = PARKING_NAMES[p["NAME"]] if 0 <= p["NAME"] < len(PARKING_NAMES) else "Stand"
        suf = chr(53 + p["SUFFIX"]) if 12 <= p["SUFFIX"] <= 37 else ""
        ap.stands.append(Stand(i, f"{nm or 'Stand'} {p['NUMBER']}{suf}", p["TYPE"], (p["BIAS_X"], p["BIAS_Z"]), p["HEADING"] % 360, p["RADIUS"]))
        ap.stands[-1].key = (p["NAME"], p["NUMBER"], p["SUFFIX"])
    for r in runways:
        c = ap.frame.xy(r["LATITUDE"], r["LONGITUDE"])
        h, ln = r["HEADING"], r["LENGTH"]
        for num, des, hh in ((r["PRIMARY_NUMBER"], r["PRIMARY_DESIGNATOR"], h), (r["SECONDARY_NUMBER"], r["SECONDARY_DESIGNATOR"], h + 180)):
            nm = f"{num:02d}" if 1 <= num <= 36 else str(num)
            nm += DESIG[des] if 0 <= des < len(DESIG) else ""
            ap.runways.append(RunwayEnd(nm, geo.step(c, hh, -ln / 2), hh % 360, ln, r["WIDTH"]))
