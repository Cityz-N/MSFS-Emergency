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
        self.hot = None         # is this point in the blast or at an intake of a running engine?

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
            if (p[0] - o[0]) ** 2 + (p[1] - o[1]) ** 2 < (reach + margin) ** 2 and ac.clearance(geo.to_local(o, h, p)) < margin:
                return True
        return False

    def clear(self, pts, margin=MARGIN):
        return not any(self.hit(p, margin) for p in geo.resample(pts, 1.5))


def detour(a, b, obs: Obstacles, cell=2.0):
    """A* on a small grid between two nearby points, then pulled tight."""
    if obs.clear([a, b]):
        return [a, b]
    pad, cell = (80, 3.0) if obs.hot else (45, cell)        # around the blast of a big aircraft is a long way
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
            cache[c] = obs.hit(pos(c), MARGIN + 0.4)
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
        while j > i + 1 and not obs.clear([pts[i], pts[j]]):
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
    if near_b:
        p = geo.step(b, geo.heading(b, a), short)
        tail = detour(p, b, obs)
        return [a] + tail if tail else None
    p = geo.step(a, geo.heading(a, b), short)
    head = detour(a, p, obs)
    return head + [b] if head else None


def plan(airport, start, start_hdg, goal, goal_hdg, obs: Obstacles, lead=10.0, radius=8.0, avoid=None, strict=True, runway=None):
    """Path points from a vehicle's pose to a final pose. `lead` metres before the goal are driven straight in.

    The last stretch may enter the safety margin around the aircraft (stairs have to), so only `gate`, the point
    where it begins, has to be clear."""
    gate = geo.step(goal, goal_hdg, -lead)
    if strict:          # line up as early as the aircraft allows
        while lead > 0 and not obs.clear([gate, goal], MARGIN):
            lead -= 1.5
            gate = geo.step(goal, goal_hdg, -max(0.0, lead))
    elif obs.hit(gate, 1.0):
        gate = goal
    d = geo.dist(start, gate)
    pts = None
    if d < 70:                                          # close by: no point going back to the taxiway
        c = join(start, start_hdg, gate, goal_hdg, obs, (radius, 5.5))
        if c and len(c) < d * 1.9 + 25:
            pts = c
    if pts is None:
        blocked = lambda q: obs.hit(q, MARGIN)
        on, off = airport.access(start, 28, blocked), airport.access(gate, 28, blocked)
        on = [(x * OFF_ROAD, i) for x, i in on]
        off = [(x * OFF_ROAD, i) for x, i in off]
        nodes = airport.route(on, off, blocked, avoid, runway) if on and off else None
        direct = detour(start, gate, obs) if d < 160 else None
        if obs.hot and not direct and (not nodes or reach(airport.nodes[nodes[-1]], gate, obs) is None):
            obs.hot = None              # no way around the blast: then as short as possible through it
            return plan(airport, start, start_hdg, goal, goal_hdg, obs, lead, radius, avoid, strict, runway)
        if nodes:
            road = [airport.nodes[i] for i in nodes]
            first = reach(start, road[0], obs, False) or [start, road[0]]
            last = reach(road[-1], gate, obs)
            if last is None:
                last = [road[-1], gate]
            pts = first + road[1:] + last[1:]
            ln = lambda z: sum(geo.dist(a, b) for a, b in zip(z, z[1:]))
            # a road can cross the blast between two of its points
            if direct and (ln(direct) * OFF_ROAD * 0.7 < ln(first) * OFF_ROAD + ln(road) + ln(last) * OFF_ROAD or obs.hot and sum(map(obs.hot, geo.resample(pts, 3.0))) > 2):
                pts = direct
        else:
            pts = direct or reach(start, gate, obs) or [start, gate]
        pts = [p for i, p in enumerate(pts) if i == 0 or geo.dist(p, pts[i - 1]) > 0.5]
        pts = shape_ends(pts, start_hdg, gate, goal_hdg, obs, radius)
    out = pts + [goal]
    return out


def shape_ends(pts, h0, gate, h1, obs, radius):
    """Swap the sharp first and last corners for turning curves, and round the rest."""
    for r in (11.0, 7.0, 4.0, 2.0):         # rounding cuts corners: tighten it where that would brush the aircraft
        body = geo.resample(geo.fillet(pts, r), 1.0)
        if not any(obs.hit_hull(p, MARGIN - 0.3) for p in body):
            break
    n = len(body)
    for k in range(min(14, n - 1), min(n - 1, 60), 6):  # leave: meet the route a little further on
        hk = geo.heading(body[k - 1], body[min(k + 1, n - 1)])
        c = join(body[0], h0, body[k], hk, obs, (radius, 6.0))
        if c:
            body = c + body[k + 1:]
            break
    n = len(body)
    for k in range(min(10, n - 1), min(n - 1, 70), 6):  # arrive: leave the route a little earlier
        i = n - 1 - k
        hi = geo.heading(body[i - 1], body[i + 1]) if i > 0 else h0
        c = join(body[i], hi, gate, h1, obs, (radius, 6.0, 4.5))
        if c:
            return body[:i] + c
    return body
