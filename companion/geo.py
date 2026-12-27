"""Plane geometry. World points are metres (x east, y north) around the airport; headings are degrees true."""
from __future__ import annotations

import math

R = 6371008.8


class Frame:
    """Flat local map around an airport. Good to centimetres over a few km."""

    def __init__(self, lat, lon):
        self.lat, self.lon = lat, lon
        self.kx = math.radians(1) * R * math.cos(math.radians(lat)) * 1.0017  # WGS84 is a touch wider than the sphere at these sizes
        self.ky = math.radians(1) * R * 0.9983
        s = math.sin(math.radians(lat)) ** 2
        a, e2 = 6378137.0, 0.00669437999014
        self.kx = math.radians(1) * a * math.cos(math.radians(lat)) / math.sqrt(1 - e2 * s)
        self.ky = math.radians(1) * a * (1 - e2) / (1 - e2 * s) ** 1.5

    def xy(self, lat, lon):
        return ((lon - self.lon) * self.kx, (lat - self.lat) * self.ky)

    def ll(self, x, y):
        return (self.lat + y / self.ky, self.lon + x / self.kx)


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def heading(a, b):
    return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360


def step(p, hdg, d):
    r = math.radians(hdg)
    return (p[0] + math.sin(r) * d, p[1] + math.cos(r) * d)


def turn(a, b):
    """Signed turn from heading a to heading b, -180..180 (right positive)."""
    return (b - a + 180) % 360 - 180


def to_world(origin, hdg, fwd, right):
    r = math.radians(hdg)
    return (origin[0] + math.sin(r) * fwd + math.cos(r) * right, origin[1] + math.cos(r) * fwd - math.sin(r) * right)


def to_local(origin, hdg, p):
    r = math.radians(hdg)
    dx, dy = p[0] - origin[0], p[1] - origin[1]
    return (dx * math.sin(r) + dy * math.cos(r), dx * math.cos(r) - dy * math.sin(r))


def lerp(a, b, t):
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def seg_point(p, a, b):
    """(distance, t, closest point) from p to segment ab."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    l2 = dx * dx + dy * dy
    t = 0.0 if l2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
    q = (a[0] + dx * t, a[1] + dy * t)
    return dist(p, q), t, q


def inside(p, poly):
    r, n = False, len(poly)
    j = n - 1
    for i in range(n):
        (xi, yi), (xj, yj) = poly[i], poly[j]
        if (yi > p[1]) != (yj > p[1]) and p[0] < (xj - xi) * (p[1] - yi) / (yj - yi) + xi:
            r = not r
        j = i
    return r


def poly_dist(p, poly):
    """Distance from p to a polygon; 0 inside. In one go and without any calls: with vehicles around an aircraft that moves this is asked for a hundred thousand times a second."""
    px, py = p
    x0, y0 = poly[-1]
    best, odd = 1e18, False
    for x1, y1 in poly:
        dx, dy, ex, ey = x1 - x0, y1 - y0, px - x0, py - y0
        if (y1 > py) != (y0 > py) and px < dx * ey / dy + x0:
            odd = not odd
        l2 = dx * dx + dy * dy
        t = (ex * dx + ey * dy) / l2 if l2 else 0.0
        if t > 0.0:
            t = 1.0 if t > 1.0 else t
            ex -= dx * t
            ey -= dy * t
        d = ex * ex + ey * ey
        if d < best:
            best = d
        x0, y0 = x1, y1
    return 0.0 if odd else math.sqrt(best)


def seg_cross(a, b, c, d):
    o = lambda p, q, r: (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
    return (o(a, b, c) > 0) != (o(a, b, d) > 0) and (o(c, d, a) > 0) != (o(c, d, b) > 0)


# ---------------------------------------------------------------- paths
def resample(pts, gap=1.0):
    out = [pts[0]]
    for a, b in zip(pts, pts[1:]):
        d = dist(a, b)
        n = max(1, int(math.ceil(d / gap)))
        out += [lerp(a, b, i / n) for i in range(1, n + 1)] if d > 1e-6 else []
    return out


def fillet(pts, radius):
    """Round the corners of a polyline with arcs as wide as the neighbouring legs allow."""
    clean = [pts[0]]
    for p in pts[1:]:
        if dist(p, clean[-1]) > 0.3:
            clean.append(p)
    if len(clean) < 3:
        return clean
    out = [clean[0]]
    for i in range(1, len(clean) - 1):
        a, b, c = clean[i - 1], clean[i], clean[i + 1]
        h0, h1 = heading(a, b), heading(b, c)
        th = abs(turn(h0, h1))
        if th < 2:
            out.append(b)
            continue
        half = math.radians(min(th, 170)) / 2
        cut = min(radius * math.tan(half), dist(a, b) * 0.49, dist(b, c) * 0.49)
        s, e = step(b, h0, -cut), step(b, h1, cut)
        n = max(3, int(th / 8))
        for k in range(n + 1):      # quadratic curve through the corner; close to an arc and always tangent
            t = k / n
            out.append(lerp(lerp(s, b, t), lerp(b, e, t), t))
    out.append(clean[-1])
    return out


def dubins_words(p0, h0, p1, h1, r):
    """The forward-only curves between two poses as (turn, how much of it), in units of the radius."""
    th = math.radians(90 - h0), math.radians(90 - h1)
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    d, phi = math.hypot(dx, dy) / r, math.atan2(dy, dx)
    a, b = (th[0] - phi) % (2 * math.pi), (th[1] - phi) % (2 * math.pi)
    sa, sb, ca, cb, cab = math.sin(a), math.sin(b), math.cos(a), math.cos(b), math.cos(a - b)
    m = lambda x: x % (2 * math.pi)
    words = []
    q = 2 + d * d - 2 * cab + 2 * d * (sa - sb)
    if q >= 0:
        t = math.atan2(cb - ca, d + sa - sb)
        words.append(("LSL", m(-a + t), math.sqrt(q), m(b - t)))
    q = 2 + d * d - 2 * cab + 2 * d * (sb - sa)
    if q >= 0:
        t = math.atan2(ca - cb, d - sa + sb)
        words.append(("RSR", m(a - t), math.sqrt(q), m(-b + t)))
    q = -2 + d * d + 2 * cab + 2 * d * (sa + sb)
    if q >= 0:
        p = math.sqrt(q)
        t = math.atan2(-ca - cb, d + sa + sb) - math.atan2(-2.0, p)
        words.append(("LSR", m(-a + t), p, m(-m(b) + t)))
    q = -2 + d * d + 2 * cab - 2 * d * (sa + sb)
    if q >= 0:
        p = math.sqrt(q)
        t = math.atan2(ca + cb, d - sa - sb) - math.atan2(2.0, p)
        words.append(("RSL", m(a - t), p, m(b - t)))
    return words


def dubins_length(p0, h0, p1, h1, r):
    """Metres of the shortest one. Much faster than the curve itself."""
    return min((t + p + q for _, t, p, q in dubins_words(p0, h0, p1, h1, r)), default=1e9) * r


def dubins(p0, h0, p1, h1, r):
    """Shortest forward-only curves between two poses, best first. Each is a list of points."""
    out = []
    for w, t, p, q in sorted(dubins_words(p0, h0, p1, h1, r), key=lambda z: z[1] + z[2] + z[3]):
        x, y, ang = p0[0], p0[1], math.radians(90 - h0)
        pts = [(x, y)]
        for kind, ln in zip(w, (t, p, q)):
            n = max(1, int(ln * r / 1.0))
            for _ in range(n):
                s = ln / n
                if kind == "S":
                    x += math.cos(ang) * s * r; y += math.sin(ang) * s * r
                else:
                    sg = 1 if kind == "L" else -1
                    x += r * sg * (math.sin(ang + sg * s) - math.sin(ang))
                    y += r * sg * (math.cos(ang) - math.cos(ang + sg * s))
                    ang += sg * s
                pts.append((x, y))
        if dist(pts[-1], p1) < 0.5:
            out.append(pts)
    return out


class Path:
    """Arc-length parametrised polyline that can grow at its end."""

    def __init__(self, pts, gap=1.0):
        self.pts, self.s = [], []
        self.extend(resample(pts, gap) if len(pts) > 1 else list(pts))

    def extend(self, pts):
        for p in pts:
            if not self.pts:
                self.pts.append(p); self.s.append(0.0)
            else:
                d = dist(self.pts[-1], p)
                if d > 0.05:
                    self.pts.append(p); self.s.append(self.s[-1] + d)

    @property
    def length(self):
        return self.s[-1] if self.s else 0.0

    def index(self, s):
        lo, hi = 0, len(self.s) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if self.s[mid] < s:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def at(self, s):
        if len(self.pts) == 1:
            return self.pts[0]
        if s <= 0:   # beyond either end: carry on straight, so front and rear axles keep a direction
            return step(self.pts[0], heading(self.pts[0], self.pts[1]), s)
        if s >= self.length:
            return step(self.pts[-1], heading(self.pts[-2], self.pts[-1]), s - self.length)
        i = self.index(s)
        a, b = self.s[i - 1], self.s[i]
        return lerp(self.pts[i - 1], self.pts[i], (s - a) / (b - a))

    def pose(self, s, base=3.5):
        """Position and heading of a vehicle whose axles ride the path."""
        f, r = self.at(s + base / 2), self.at(s - base / 2)
        return self.at(s), heading(r, f)

    def bend(self, s, span=8.0):
        """Turn in degrees over the next `span` metres."""
        return abs(turn(heading(self.at(s - 0.5), self.at(s + 0.5)), heading(self.at(s + span - 0.5), self.at(s + span + 0.5))))
