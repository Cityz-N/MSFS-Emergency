"""Finds drivable paths: taxiways first, then a short careful run around the aircraft to the final spot."""
from __future__ import annotations

import heapq
import math

import geo

OFF_ROAD = 3.2              # a metre off the taxi network costs this much more than one on it
MARGIN = 4.0                # metres kept between a vehicle's centre line and the aircraft


class Obstacles:
    """Everything a vehicle must not drive through, in world metres."""

    def __init__(self):
        self.hulls = []         # (origin, heading, Aircraft, reach)
        self.discs = []         # (x, y, radius)
        self.hot = None         # is this point forbidden: in front of the aircraft, in the blast or at an intake of a running engine?
        self.softer = []        # what is still forbidden when there is no way round all of that
        self.nose = 0.0         # metres from the middle of the vehicle to its front, which swings out in a bend

    def aircraft(self, origin, hdg, ac):
        self.hulls.append((origin, hdg, ac, math.hypot(max(ac.nose, -ac.tail), ac.span / 2) + 10))
        return self

    def disc(self, p, r):
        self.discs.append((p[0], p[1], r))
        return self

    def hit(self, p, margin=MARGIN):
        for x, y, r in self.discs:
            if (p[0] - x) ** 2 + (p[1] - y) ** 2 < r * r:
                return True
        return self.hit_hull(p, margin) or bool(self.hot and self.hot(p))

    def hit_hull(self, p, margin=MARGIN):
        for o, h, ac, reach in self.hulls:
            if (p[0] - o[0]) ** 2 + (p[1] - o[1]) ** 2 < (reach + margin) ** 2 and ac.within(geo.to_local(o, h, p), margin):
                return True
        return False

    def cuts(self, a, b):
        """Does a road between two of its points lead through the aircraft, or over forbidden ground?"""
        for o, h, ac, reach in self.hulls:
            if geo.seg_point(o, a, b)[0] < reach + (130 if self.hot else 0):
                return any(self.hit_hull(p, 2.5) or bool(self.hot and self.hot(p)) for p in geo.resample([a, b], 4.0))
        return False

    def clear(self, pts, margin=MARGIN):
        return free(geo.resample(pts, 1.5), lambda p: self.hit(p, margin))


def swings(pts, obs: Obstacles):
    """Does the front of the vehicle come too close to the aircraft on this curve?"""
    return bool(obs.nose) and any(obs.hit_hull(geo.step(b, geo.heading(a, b), obs.nose), 1.4) for a, b in zip(pts, pts[1:]) if geo.dist(a, b) > 0.05)


def free(pts, hit):
    """None of these points is hit. Every eighth first: what is blocked is mostly found at once."""
    return not (any(hit(p) for p in pts[::8]) or any(hit(p) for i, p in enumerate(pts) if i % 8))


ROOM = 6.5                  # the same on the way, away from both ends: a truck is ten metres long and swings out in a bend


def detour(a, b, obs: Obstacles, cell=2.0):
    """A* on a small grid between two nearby points, then pulled tight. Well clear of the aircraft where there is room for that."""
    return _detour(a, b, obs, cell, ROOM) or _detour(a, b, obs, cell, MARGIN)


def _detour(a, b, obs, cell, room):
    keep = lambda p: room if min(geo.dist(p, a), geo.dist(p, b)) > 12 else MARGIN
    clear = lambda pts: free(geo.resample(pts, 1.5), lambda p: obs.hit(p, keep(p)))
    if clear([a, b]):
        return [a, b]
    pad, cell = (80, 3.0 if geo.dist(a, b) < 170 else 5.0) if obs.hot else (45, cell)        # around the blast of a big aircraft is a long way
    x0, y0 = min(a[0], b[0]) - pad, min(a[1], b[1]) - pad
    nx, ny = int((abs(a[0] - b[0]) + 2 * pad) / cell) + 2, int((abs(a[1] - b[1]) + 2 * pad) / cell) + 2
    if nx * ny > 60000:
        return None
    pos = lambda c: (x0 + c[0] * cell, y0 + c[1] * cell)
    cel = lambda p: (int(round((p[0] - x0) / cell)), int(round((p[1] - y0) / cell)))
    s, g = cel(a), cel(b)
    cache = {s: False, g: False}

    def bad(c):
        if c not in cache:
            p = pos(c)
            cache[c] = obs.hit(p, keep(p) + 0.4)
        return cache[c]

    best, prev, heap = {s: 0.0}, {}, [(geo.dist(a, b), 0.0, s)]
    while heap:
        _, c, u = heapq.heappop(heap)
        if u == g:
            break
        if c > best[u]:
            continue
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            v = (u[0] + dx, u[1] + dy)
            if not (0 <= v[0] < nx and 0 <= v[1] < ny) or bad(v):
                continue
            nc = c + (cell if dx == 0 or dy == 0 else cell * 1.4142)
            if nc < best.get(v, 1e18):
                best[v] = nc
                prev[v] = u
                heapq.heappush(heap, (nc + math.hypot(v[0] - g[0], v[1] - g[1]) * cell, nc, v))
    if g not in best:
        return None
    cells = [g]
    while cells[-1] in prev:
        cells.append(prev[cells[-1]])
    pts = [a] + [pos(c) for c in cells[::-1][1:-1]] + [b]
    out, i = [pts[0]], 0
    while i < len(pts) - 1:
        j = len(pts) - 1
        while j > i + 1 and not clear([pts[i], pts[j]]):
            j -= 1
        out.append(pts[j])
        i = j
    return out


def join(p, h, q, hq, obs, radii):
    """Curve from one pose to another, or None."""
    for r in radii:
        for c in geo.dubins(p, h, q, hq, r):
            if sum(geo.dist(u, v) for u, v in zip(c, c[1:])) < geo.dist(p, q) * 1.6 + 5 * r and obs.clear(c):
                return c
    return None


def reach(a, b, obs: Obstacles, near_b=True):
    """Off the road from a to b, around the aircraft. When they are far apart (no taxiway near the aircraft, as at the end
    of some runways): straight over the open ground to a point well short of the aircraft, the way round only for the rest.
    near_b: the aircraft is at the b end (arriving), else at the a end (leaving). None when there is no way."""
    way = detour(a, b, obs)
    if way is not None:
        return way
    short = 160.0 if obs.hot else 140.0
    if geo.dist(a, b) <= short + 10:
        return None
    plane, other = (b, a) if near_b else (a, b)
    for turn in (0, 30, -30, 60, -60, 90, -90, 125, -125):          # in a bow around whatever is forbidden, if need be
        p = geo.step(plane, geo.heading(plane, other) + turn, short)
        if obs.hot and not obs.clear([other, p]):
            continue
        way = detour(p, b, obs) if near_b else detour(a, p, obs)
        if way:
            return [a] + way if near_b else way + [b]
        if not obs.hot:
            break
    return None


def plan(airport, start, start_hdg, goal, goal_hdg, obs: Obstacles, lead=10.0, radius=8.0, avoid=None, strict=True, runway=None):
    """Path points from a vehicle's pose to a final pose. `lead` metres before the goal are driven straight in.

    The last stretch may enter the safety margin around the aircraft (stairs have to), so only `gate`, the point
    where it begins, has to be clear."""
    gate = geo.step(goal, goal_hdg, -lead)
    if strict:          # line up as early as the aircraft allows
        while lead > 0 and (not obs.clear([gate, goal], MARGIN) or obs.nose and obs.hit_hull(gate, obs.nose + 1.4)):       # there it may have to turn: with room for its front
            lead -= 1.5
            gate = geo.step(goal, goal_hdg, -max(0.0, lead))
    elif obs.hit(gate, 1.0):
        gate = goal
    d = geo.dist(start, gate)
    pts = None
    if d < 70:                                          # close by: no point going back to the taxiway
        c = join(start, start_hdg, gate, goal_hdg, obs, (radius, 5.5))
        if c and len(c) < d * 1.9 + 25 and not swings(c, obs):
            pts = c
    if pts is None:
        blocked = lambda q: obs.hit(q, MARGIN)
        shy = lambda q: obs.hit(q, 12.0)                # not into a pocket between the fuselage and an engine
        on, off = (airport.access(q, 28, shy) or airport.access(q, 28, blocked) for q in (start, gate))
        on, off = ([(x * OFF_ROAD, i) for x, i in z] for z in (on, off))
        close = (*obs.hulls[0][0], 400.0) if obs.hulls else None
        direct = detour(start, gate, obs) if d < 160 else None
        for _ in range(3):
            nodes = airport.route(on, off, blocked, avoid, runway, obs.cuts, close) if on and off else None
            if not nodes:
                break
            road = [airport.nodes[i] for i in nodes]
            first, last = reach(start, road[0], obs, False), reach(road[-1], gate, obs)
            if first and last:
                pts = first + road[1:] + last[1:]
                ln = lambda z: sum(geo.dist(a, b) for a, b in zip(z, z[1:]))
                if not direct and d < 340 and ln(pts) > 3 * d + 300:          # past the aircraft over the open ground instead of a trip round the airport
                    direct = detour(start, gate, obs)
                # a road can cross the blast between two of its points
                if direct and (ln(direct) * OFF_ROAD * 0.7 < ln(first) * OFF_ROAD + ln(road) + ln(last) * OFF_ROAD or obs.hot and sum(map(obs.hot, geo.resample(pts, 3.0))) > 2):
                    pts = direct
                break
            if direct:
                break
            on, off = [x for x in on if first or x[1] != nodes[0]], [x for x in off if last or x[1] != nodes[-1]]         # no way to or from that point of the road: another one
        if pts is None:
            here = not obs.hulls or geo.dist(obs.hulls[0][0], gate) <= geo.dist(obs.hulls[0][0], start)          # which end the aircraft is at
            pts = direct or reach(start, gate, obs, here)
        if pts is None and obs.hot:     # no way around: then as short as possible through the blast; in front of the aircraft only if nothing else is left
            obs.hot = obs.softer.pop(0) if obs.softer else None
            return plan(airport, start, start_hdg, goal, goal_hdg, obs, lead, radius, avoid, strict, runway)
        if pts is None:
            pts = [start, gate]
        pts = [p for i, p in enumerate(pts) if i == 0 or geo.dist(p, pts[i - 1]) > 0.5]
        pts = shape_ends(pts, start_hdg, gate, goal_hdg, obs, radius)
    out = pts + [goal]
    return out


def shape_ends(pts, h0, gate, h1, obs, radius):
    """Swap the sharp first and last corners for turning curves, and round the rest."""
    for r, room in ((11.0, ROOM), (7.0, ROOM), (11.0, MARGIN), (7.0, MARGIN), (4.0, MARGIN), (2.0, MARGIN)):         # rounding cuts corners: tighten it where that would brush the aircraft
        body = geo.resample(geo.fillet(pts, r), 1.0)
        if not any(obs.hit_hull(p, (room if 12 < i < len(body) - 12 else MARGIN) - 0.3) for i, p in enumerate(body)):
            break
    n = len(body)
    for k in range(min(14, n - 1), min(n - 1, 60), 6):  # leave: meet the route a little further on
        hk = geo.heading(body[k - 1], body[min(k + 1, n - 1)])
        c = join(body[0], h0, body[k], hk, obs, (radius, 6.0))
        if c:
            body = c + body[k + 1:]
            break
    n, second = len(body), None
    for k in range(min(10, n - 1), min(n - 1, 70), 6):  # arrive: leave the route a little earlier
        i = n - 1 - k
        hi = geo.heading(body[i - 1], body[i + 1]) if i > 0 else h0
        c = join(body[i], hi, gate, h1, obs, (radius, 6.0, 4.5))
        if c and not swings(c, obs):
            return body[:i] + c
        second = second or c and body[:i] + c
    return second or body
