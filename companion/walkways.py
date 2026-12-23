"""Safe ways on foot around the aircraft: straight away from it first, then along at a distance.

A map of the ground in squares, each with a price per metre: dear close to the aircraft and in front of its nose, next to flames, in their smoke and
between working vehicles. From one goal outwards every square learns the cheapest way there, so that everybody who goes to the same place shares one map."""
from __future__ import annotations

import heapq
import math

import geo

STEP = 2.5                      # metres, one square
SHUT = 60.0                     # price of ground nobody should walk on: only when there is no other way at all
NEAR, FAR = 3.0, 15.0           # metres from the aircraft: never closer than the first, better further away than the second
DIRS = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142)]


class Ground:
    """What does not change while the aircraft stands: prices by the distance from it."""

    def __init__(self, craft):
        self.c = c = craft
        self.f0, self.r0 = c.tail - 75.0, -(c.span / 2 + 85.0)
        self.nf, self.nr = int((c.nose + 50.0 - self.f0) / STEP) + 1, int(-2 * self.r0 / STEP) + 1
        self.gap = self._gaps(c.hull)
        w = c.width / 2
        self.price = []
        for i, d in enumerate(self.gap):
            f, r = self.at(i)
            p = SHUT if d < NEAR else 1.0 + 4.0 * max(0.0, FAR - d) / FAR
            if c.nose - 1 < f < c.nose + 32 and abs(r) < w + 16:                # not across in front of the nose
                p += 5.0
            elif c.tail - 14 < f < c.tail + 2 and abs(r) < w + 10:              # nor close behind the tail
                p += 2.0
            self.price.append(p)

    def cell(self, f, r):
        return max(0, min(self.nf - 1, int((f - self.f0) / STEP))) * self.nr + max(0, min(self.nr - 1, int((r - self.r0) / STEP)))

    def at(self, i):
        return self.f0 + (i // self.nr + 0.5) * STEP, self.r0 + (i % self.nr + 0.5) * STEP

    def around(self, q, far):
        """Every square within `far` metres of q: (number, distance)."""
        a, b = int((q[0] - far - self.f0) / STEP), int((q[0] + far - self.f0) / STEP)
        c, d = int((q[1] - far - self.r0) / STEP), int((q[1] + far - self.r0) / STEP)
        for y in range(max(0, a), min(self.nf - 1, b) + 1):
            for x in range(max(0, c), min(self.nr - 1, d) + 1):
                i = y * self.nr + x
                m = geo.dist(self.at(i), q)
                if m <= far:
                    yield i, m

    def _gaps(self, shapes):
        """Metres from every square to the aircraft: its outline first, then handed on from square to square."""
        nr, nf = self.nr, self.nf
        d = [999.0] * (nf * nr)
        for h in shapes:
            fs, rs = [p[0] for p in h], [p[1] for p in h]
            for y in range(max(0, int((min(fs) - self.f0) / STEP)), min(nf - 1, int((max(fs) - self.f0) / STEP)) + 1):
                for x in range(max(0, int((min(rs) - self.r0) / STEP)), min(nr - 1, int((max(rs) - self.r0) / STEP)) + 1):
                    i = y * nr + x
                    if d[i] > 0:
                        d[i] = min(d[i], geo.poly_dist(self.at(i), h))
        g = STEP * 1.4142
        for y in range(nf):
            for x in range(nr):
                i = y * nr + x
                m = d[i]
                if x:
                    m = min(m, d[i - 1] + STEP)
                if y:
                    m = min(m, d[i - nr] + STEP, d[i - nr - 1] + g if x else m, d[i - nr + 1] + g if x < nr - 1 else m)
                d[i] = m
        for y in range(nf - 1, -1, -1):
            for x in range(nr - 1, -1, -1):
                i = y * nr + x
                m = d[i]
                if x < nr - 1:
                    m = min(m, d[i + 1] + STEP)
                if y < nf - 1:
                    m = min(m, d[i + nr] + STEP, d[i + nr + 1] + g if x < nr - 1 else m, d[i + nr - 1] + g if x else m)
                d[i] = m
        return d


class Field:
    """The cheapest way from anywhere to one goal. It grows only as far as somebody asks."""

    def __init__(self, ground, goal, discs=(), lines=(), smoke=()):
        """All in the aircraft's own coordinates. discs: (point, radius nobody enters, radius better avoided[, how dear that is]). lines: water jets (from, to).
        smoke: (point, direction it drifts to as (forward, right), length)."""
        g = self.g = ground
        self.goal, more = goal, {}

        def add(i, p):
            more[i] = max(more.get(i, 0.0), p)
        for q, shut, near, *dear in discs:
            for i, m in g.around(q, near):
                add(i, SHUT if m < shut else dear[0] if dear else 3.0)
        for a, b in lines:
            n = max(1, int(geo.dist(a, b) / 2))
            for k in range(n + 1):
                for i, _ in g.around(geo.lerp(a, b, k / n), 2.6):
                    add(i, 12.0)
        for q, (df, dr), far in smoke:
            for i, m in g.around((q[0] + df * far / 2, q[1] + dr * far / 2), far / 2 + 4):
                f, r = g.at(i)
                along = (f - q[0]) * df + (r - q[1]) * dr
                if 0 < along < far and abs((f - q[0]) * dr - (r - q[1]) * df) < 5 + along * 0.35:
                    add(i, 2.5)
        self.price = g.price
        if more:
            self.price = list(g.price)
            for i, p in more.items():
                self.price[i] += p
        start = g.cell(*goal)
        self.cost, self.next, self.heap = {start: 0.0}, {start: start}, [(0.0, start)]
        self.sure = set()

    def reach(self, i):
        """Let it grow until this square knows its way."""
        g, price, cost, heap, sure = self.g, self.price, self.cost, self.heap, self.sure
        nr, nf = g.nr, g.nf
        while heap and i not in sure:
            c, a = heapq.heappop(heap)
            if a in sure:
                continue
            sure.add(a)
            y, x = divmod(a, nr)
            pa = price[a]
            for dy, dx, m in DIRS:
                v, u = y + dy, x + dx
                if 0 <= v < nf and 0 <= u < nr:
                    b = v * nr + u
                    if b not in sure:
                        k = c + (pa + price[b]) * 0.5 * m * STEP
                        if k < cost.get(b, 1e18):
                            cost[b], self.next[b] = k, a
                            heapq.heappush(heap, (k, b))
        return cost.get(i, 1e18)

    def toll(self, a, b):
        """The price of the straight line from a to b."""
        d = geo.dist(a, b)
        n = max(1, int(d / 1.25))
        price, cell = self.price, self.g.cell
        return sum(price[cell(a[0] + (b[0] - a[0]) * (k + 0.5) / n, a[1] + (b[1] - a[1]) * (k + 0.5) / n)] for k in range(n)) * d / n

    def way(self, a):
        """Corners of the way from a to the goal, a itself left out: as few as possible, but never a short cut over dearer ground."""
        g = self.g
        i = g.cell(*a)
        self.reach(i)
        cells = [i]
        while self.next.get(cells[-1], cells[-1]) != cells[-1]:
            cells.append(self.next[cells[-1]])
        pts = [a, *(g.at(k) for k in cells[1:-1]), self.goal]
        paid = [0.0]
        for p, q in zip(pts, pts[1:]):
            paid.append(paid[-1] + self.toll(p, q))
        out, k = [], 0
        while k < len(pts) - 1:
            n, hop = k + 1, 2
            while k + hop < len(pts) + hop // 2:                                # far ahead first in growing steps, then back
                m = min(k + hop, len(pts) - 1)
                if self.toll(pts[k], pts[m]) <= (paid[m] - paid[k]) * 1.02 + 0.2:
                    n = m
                if m == len(pts) - 1:
                    break
                hop = max(hop + 1, hop * 3 // 2)
            k = n
            out.append(pts[k])
        return out
