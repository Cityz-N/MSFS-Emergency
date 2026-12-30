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
        self.lanes = []         # runways that it has to stay off
        self.hot = None         # is this point forbidden: in front of the aircraft, in the blast or at an intake of a running engine?
        self.softer = []        # what is still forbidden when there is no way round all of that
        self.nose = 0.0         # metres from the middle of the vehicle to its front, which swings out in a bend
        self.back = None        # what plan() found out besides the way: poses [(point, heading)] to reverse along first,
        self.heading = None     # and which way the vehicle faces in the end
        self.open = False       # nothing but grass and pavement around: straight across is as good as the road,
        self.stands = []        # except close to these, where there are buildings
        self.soft = (set(), []) # what may be driven through when there is no way round it (user, 2026-12-30): the places of discs, and hulls
        self.shy = None         # how much more a metre costs at this point: a loop round ahead of the aircraft

    def aircraft(self, origin, hdg, ac):
        self.hulls.append((origin, hdg, ac, math.hypot(max(ac.nose, -ac.tail), ac.span / 2) + 10))
        return self

    def disc(self, p, r):
        self.discs.append((p[0], p[1], r))
        return self

    def disc_soft(self, p, r):
        self.soft[0].add((p[0], p[1]))
        return self.disc(p, r)

    def aircraft_soft(self, origin, hdg, ac):
        self.aircraft(origin, hdg, ac)
        self.soft[1].append(self.hulls[-1])
        return self

    def through(self):
        """There is no way round: barriers, works and parked aircraft of ours no longer count. False: there were none."""
        places, hulls = self.soft
        if not places and not hulls:
            return False
        self.discs = [d for d in self.discs if (d[0], d[1]) not in places]
        self.hulls = [h for h in self.hulls if h not in hulls]
        self.soft = (set(), [])
        return True

    def hit(self, p, margin=MARGIN):
        for x, y, r in self.discs:
            if (p[0] - x) ** 2 + (p[1] - y) ** 2 < r * r:
                return True
        for r in self.lanes:
            if r.under(p):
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


def over_grass(a, b, obs):
    """Off the road from a to b, but not past the buildings behind the stands."""
    way = detour(a, b, obs)
    if way and obs.stands and any(min(geo.dist(q, a), geo.dist(q, b)) > 40 and any(abs(q[0] - x) < 75 and abs(q[1] - y) < 75 for x, y in obs.stands) for q in geo.resample(way, 10.0)):
        return None
    return way


def shortcut(pts, near_b, obs, far, grass):
    """The same way, but across the open ground from where that is shorter than staying on the road. near_b: as in reach."""
    body = geo.resample(pts if near_b else pts[::-1], 5.0)
    end, dear = body[-1], lambda a, b: geo.dist(a, b) * (1.0 + (obs.shy(b) if obs.shy else 0.0))
    spent = [0.0]
    for a, b in zip(body, body[1:]):
        spent.append(spent[-1] + dear(a, b))
    best, found, tried = spent[-1] - 25.0, None, 0
    for least, i in sorted((spent[i] + grass * geo.dist(p, end), i) for i, p in enumerate(body) if i % 5 == 0 and geo.dist(p, end) < far):
        if least >= best or tried == 10:
            break
        tried += 1
        way = over_grass(body[i], end, obs)
        cost = way and spent[i] + grass * sum(dear(a, b) for q in [geo.resample(way, 5.0)] for a, b in zip(q, q[1:]))
        if way and cost < best:
            best, found = cost, (i, way)
    if not found:
        return pts
    i, way = found
    # the corners of the road up to there, not the points in between
    kept = [body[0]] + [q for p, q, r in zip(body[:i], body[1:i], body[2:i + 1]) if abs(geo.turn(geo.heading(p, q), geo.heading(q, r))) > 0.5] + (way if i else way[1:])
    return kept if near_b else kept[::-1]


LONG = 14.0                 # metres of a curve longer than straight on, from which reversing first is worth looking at
BACKWARDS = [(c, d) for d in (5, 8, 11, 14, 17) for c in (0.0, 1 / 8, -1 / 8, 1 / 13, -1 / 13)]


def reverse(p, h, curve, metres):
    """Poses of a vehicle that reverses along a bend: [(point, heading)] every quarter of a metre."""
    out = [(p, h % 360)]
    for _ in range(round(metres * 4)):
        h -= math.degrees(curve) * 0.25
        p = geo.step(p, h, -0.25)
        out.append((p, h % 360))
    return out


def room_behind(way, obs):
    """Can a vehicle reverse along these poses: with its front and its rear clear of the aircraft, and of everybody parked there?"""
    k = obs.nose + 0.6
    p0, h0 = way[0]
    begins = [min(geo.dist(geo.step(p0, h0, s), (x, y)) for s in (-k, 0, k)) for x, y, _ in obs.discs]
    for p, h in way[4::4]:
        ends = [geo.step(p, h, s) for s in (-k, 0, k)]
        if any(obs.hit_hull(q, 1.8) for q in ends) or obs.hot and obs.hot(p) and not obs.hot(p0):
            return False
        for (x, y, r), at in zip(obs.discs, begins):
            if min((q[0] - x) ** 2 + (q[1] - y) ** 2 for q in ends) < min(r + 1.3, max(0.0, at - 0.1)) ** 2:
                return False
    return True


def straight_in(goal, h, lead, obs):
    """How many of the last metres can be driven straight, with room for its front where it begins; -1: it cannot stand like that."""
    if obs.nose and obs.hit_hull(geo.step(goal, h, obs.nose), 1.4):
        return -1.0
    while lead > 0:
        gate = geo.step(goal, h, -lead)
        if obs.clear([gate, goal], MARGIN) and not (obs.nose and obs.hit_hull(gate, obs.nose + 1.4)):
            break
        lead -= 1.5
    return max(0.0, lead)


def facings(want, give, came):
    """Directions to stand in, when it need not be exactly `want`: rather the way it comes in."""
    out = [want]
    for d in (0, 25, -25, 50, -50, 80, -80):
        h = (came + d) % 360
        if abs(geo.turn(want, h)) > give:
            h = (want + math.copysign(give, geo.turn(want, h))) % 360
        if all(abs(geo.turn(h, q)) > 8 for q in out):
            out.append(h)
    return out


def short_hop(start, h0, goal, want, give, lead, radius, obs, back):
    """Close by: one curve, or reversing a little and then one curve. (points, poses to reverse along, heading in the end) or None."""
    d, tries = geo.dist(start, goal), []
    froms = [(0.0, None, start, h0)] + [(4 + 1.4 * m, w, *w[-1]) for c, m in BACKWARDS for w in [reverse(start, h0, c, m)]] * bool(back)
    for h in facings(want, give, geo.heading(start, goal)):
        ahead = straight_in(goal, h, lead, obs)
        if ahead < 0:
            continue
        gate = geo.step(goal, h, -ahead)
        for cost, way, p, hp in froms:
            for r in (radius, 5.5):
                ln = geo.dubins_length(p, hp, gate, h, r)
                tries.append((cost + ln + ahead + 0.1 * abs(geo.turn(want, h)) + 2 * (r < radius), ln, way, p, hp, gate, h, r))
    tries.sort(key=lambda t: t[0])
    fine = {}
    for cost, ln, way, p, hp, gate, h, r in tries[:60]:
        if ln > geo.dist(p, gate) * 1.9 + 25:
            continue
        if way is not None and fine.setdefault(id(way), None) is None:
            fine[id(way)] = room_behind(way, obs)
        if way is not None and not fine[id(way)]:
            continue
        c = next(iter(geo.dubins(p, hp, gate, h, r)), None)
        if c and obs.clear(c) and not swings(c, obs):
            return c + [goal], way, h
    return None


def plan(airport, start, start_hdg, goal, goal_hdg, obs: Obstacles, lead=10.0, radius=8.0, avoid=None, strict=True, runway=None, give=0.0, back=False, shut=None):
    """Path points from a vehicle's pose to a final pose. `lead` metres before the goal are driven straight in.

    The last stretch may enter the safety margin around the aircraft (stairs have to), so only `gate`, the point
    where it begins, has to be clear. give: by how many degrees it may stand differently there, so that it need not turn round first;
    obs.heading says how it will stand. back: it may reverse first, along obs.back; the points begin where that ends."""
    first_lead = lead
    obs.back, obs.heading = None, goal_hdg
    gate = geo.step(goal, goal_hdg, -lead)
    if strict:          # line up as early as the aircraft allows
        while lead > 0 and (not obs.clear([gate, goal], MARGIN) or obs.nose and obs.hit_hull(gate, obs.nose + 1.4)):       # there it may have to turn: with room for its front
            lead -= 1.5
            gate = geo.step(goal, goal_hdg, -max(0.0, lead))
    elif obs.hit(gate, 1.0):
        gate = goal
    if give:
        gate = goal                                     # the way there first, then how to stand
    d = geo.dist(start, gate)
    pts = None
    if d < 70:                                          # close by: no point going back to the taxiway
        if strict:
            hop = short_hop(start, start_hdg, goal, goal_hdg, give, first_lead, radius, obs, back)
            if hop:
                pts, obs.back, obs.heading = hop
                return pts
        else:
            c = join(start, start_hdg, gate, goal_hdg, obs, (radius, 5.5))
            if c and len(c) < d * 1.9 + 25 and not swings(c, obs):
                pts = c
    if pts is None:
        blocked = lambda q: obs.hit(q, MARGIN)
        shy = lambda q: obs.hit(q, 12.0)                # not into a pocket between the fuselage and an engine
        on, off = (airport.access(q, 28, shy) or airport.access(q, 28, blocked) for q in (start, gate))
        on, off = ([(x * OFF_ROAD, i) for x, i in z] for z in (on, off))
        close = (*obs.hulls[0][0], 400.0) if obs.hulls else None
        direct = detour(start, gate, obs) if d < 160 else over_grass(start, gate, obs) if obs.open and d < 400 else None
        grass = 1.5 if obs.open else OFF_ROAD * 0.7
        here = not obs.hulls or geo.dist(obs.hulls[0][0], gate) <= geo.dist(obs.hulls[0][0], start)          # which end the aircraft is at
        for _ in range(3):
            nodes = airport.route(on, off, blocked, avoid, runway, close and obs.cuts, close, shut) if on and off else None        # in the air there is no aircraft to drive round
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
                if direct and (ln(direct) * grass < ln(first) * OFF_ROAD + ln(road) + ln(last) * OFF_ROAD or obs.hot and sum(map(obs.hot, geo.resample(pts, 3.0))) > 2):
                    pts = direct
                elif strict:
                    pts = shortcut(pts, here, obs, 400 if obs.open else 160, grass)
                break
            if direct:
                break
            on, off = [x for x in on if first or x[1] != nodes[0]], [x for x in off if last or x[1] != nodes[-1]]         # no way to or from that point of the road: another one
        if pts is None:
            pts = direct or reach(start, gate, obs, here)
        if pts is None and obs.through():
            return plan(airport, start, start_hdg, goal, goal_hdg, obs, first_lead, radius, avoid, strict, runway, give, back, shut)
        if pts is None and obs.hot:     # no way around: then as short as possible through the blast; in front of the aircraft only if nothing else is left
            obs.hot = obs.softer.pop(0) if obs.softer else None
            return plan(airport, start, start_hdg, goal, goal_hdg, obs, first_lead, radius, avoid, strict, runway, give, back, shut)
        if pts is None:
            pts = [start, gate]
        pts = [p for i, p in enumerate(pts) if i == 0 or geo.dist(p, pts[i - 1]) > 0.5]
        pts = shape_ends(pts, start_hdg, gate, goal_hdg, obs, radius, goal, first_lead if strict else None, give, back)
    out = pts + [goal]
    return out


def shape_ends(pts, h0, gate, h1, obs, radius, goal, lead, give, back):
    """Swap the sharp first and last corners for turning curves, and round the rest. The curves that make the whole way shortest: nobody drives
    in a circle where a little further on, or a little earlier, or reversing first, does without. lead: None: exactly to the gate."""
    for r, room in ((11.0, ROOM), (7.0, ROOM), (11.0, MARGIN), (7.0, MARGIN), (4.0, MARGIN), (2.0, MARGIN)):         # rounding cuts corners: tighten it where that would brush the aircraft
        body = geo.resample(geo.fillet(pts, r), 1.0)
        if not any(obs.hit_hull(p, (room if 12 < i < len(body) - 12 else MARGIN) - 0.3) for i, p in enumerate(body)):
            break
    n = len(body)
    way_at = lambda k: geo.heading(body[max(0, k - 1)], body[min(k + 1, n - 1)])
    # leave: meet the route a little further on
    froms, tries, fine = [(0.0, None, body[0], h0)], [], {}
    if back and min((geo.dubins_length(body[0], h0, body[k], way_at(k), radius) - k for k in range(min(14, n - 1), min(n - 1, 60), 6)), default=0) > LONG:
        froms += [(4 + 1.4 * m, w, *w[-1]) for c, m in BACKWARDS for w in [reverse(body[0], h0, c, m)]]
    for k in range(min(14, n - 1), min(n - 1, 60), 6):
        for cost, way, p, h in froms:
            for r in (radius, 6.0):
                tries.append((cost + geo.dubins_length(p, h, body[k], way_at(k), r) - k + 2 * (r < radius), k, way, p, h, r))
    for cost, k, way, p, h, r in sorted(tries, key=lambda t: t[0])[:70]:
        if way is not None:
            if id(way) not in fine:
                fine[id(way)] = room_behind(way, obs)
            if not fine[id(way)]:
                continue
        c = next(iter(geo.dubins(p, h, body[k], way_at(k), r)), None)
        if c and len(c) < geo.dist(p, body[k]) * 1.6 + 5 * r + 3 and obs.clear(c) and not swings(c, obs):
            body, obs.back = c + body[k + 1:], way
            break
    n, second = len(body), None
    if lead is not None:                                # arrive: leave the route a little earlier
        came, tries, room = way_at(max(1, n - 22)) if n > 30 else geo.heading(body[0], goal) if geo.dist(body[0], goal) > 1 else h1, [], {}
        for h in facings(h1, give, geo.heading(body[max(0, n - 26)], goal) if n > 30 else came) if give else [h1]:
            ahead = room[h] = straight_in(goal, h, lead, obs)
            if ahead < 0:
                continue
            to = geo.step(goal, h, -ahead)
            for k in range(min(10, n - 1), min(n - 1, 76), 6):
                i = n - 1 - k
                hi = way_at(i) if i > 0 else h0
                for r in (radius, 6.0, 4.5):
                    tries.append((geo.dubins_length(body[i], hi, to, h, r) + ahead - k + 0.1 * abs(geo.turn(h1, h)) + (0, 2, 6)[(r < radius) + (r < 6)], i, hi, to, h, r))
        for cost, i, hi, to, h, r in sorted(tries, key=lambda t: t[0])[:90]:
            c = next(iter(geo.dubins(body[i], hi, to, h, r)), None)
            if c and len(c) < geo.dist(body[i], to) * 1.6 + 5 * r + 3 and obs.clear(c) and not swings(c, obs):
                obs.heading = h
                return body[:i] + c
        if give >= 180 or give and abs(geo.turn(h1, way_at(n - 1))) <= give:          # no curve fits: as it comes
            obs.heading = way_at(n - 1)
            return body
    for k in range(min(10, n - 1), min(n - 1, 70), 6):  # arrive: leave the route a little earlier
        i = n - 1 - k
        hi = geo.heading(body[i - 1], body[i + 1]) if i > 0 else h0
        c = join(body[i], hi, gate, h1, obs, (radius, 6.0, 4.5))
        if c and not swings(c, obs):
            return body[:i] + c
        second = second or c and body[:i] + c
    if give and not second:                             # never mind the room: it has to face there
        c = next(iter(geo.dubins(body[-1 - min(24, n - 1)], way_at(n - 1 - min(24, n - 1)) if n > 25 else h0, gate, h1, 4.5)), None)
        second = c and body[:n - 1 - min(24, n - 1)] + c
        if second and any(obs.hit_hull(p, 1.5) for p in second):
            second = None
        obs.heading = h1 if second else way_at(n - 1)
    return second or body
