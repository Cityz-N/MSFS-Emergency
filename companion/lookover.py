"""What the crews do at an aircraft of an event (strangers.py) that has slid off or broken down: they walk around it, look at its wheels, engines and doors, and report. Before, they only
stood beside their vehicles (user, 2026-12-27). Its engines are off by then, see Scene.quiet. As soon as it may leave, everybody walks back."""
import heapq

import geo

DOWN, TALK = 4.0, 2.0                       # crouching (airport ops only), and a word on the radio or with the others: states of the people, see build/crew.py
ROOM = 1.3                                  # metres between somebody who walks and the aircraft
BACK = 45.0                                 # seconds after which somebody who finds no way back is simply there


def broken(scene):
    return scene.show in ("skid", "gear", "nose", "tyre", "beside", "overrun")


def places(kind, i, k):
    """Where they look, in its own metres ahead and to the right: [(where, what they look at, state, seconds)]."""
    half, side = k["span"] / 2, -1 if i % 2 else 1
    if kind == "ops":
        return [((k["gear"] + 1.0, 3.4 if k["span"] > 25 else 2.0), (k["gear"], 0.0), DOWN, 11.0), ((k["nose"] + 5.0, 3.0), (0.0, 0.0), TALK, 9.0), ((k["tail"] - 3.5, 2.5), (k["main"], 0.0), 0.0, 9.0)]
    if kind == "ambulance":
        return [((k["nose"] - 5.0, -5.5), (k["nose"] - 5.0, 0.0), 0.0, 16.0), ((k["nose"] + 3.5, -4.0), (0.0, 0.0), TALK, 9.0)]
    if kind in ("crash", "engine", "hazmat", "engineer"):
        return [((k["main"] - 0.30 * half - 4.5, side * 0.45 * half), (k["main"], side * k["track"] / 2), 0.0, 12.0), ((k["main"] - 0.05 * half, side * (half + 3.0)), (0.0, side * 0.3 * half), 0.0, 9.0),
                ((k["nose"] - 0.25 * (k["nose"] - k["main"]), side * 0.55 * half), (0.0, side * 0.3 * half), TALK, 9.0)]
    return []


class Tour:
    """One of them on his round."""

    def __init__(self, e, u, p, scene, rows):
        self.e, self.u, self.p, self.scene, self.rows = e, u, p, scene, rows
        self.home, self.look, self.n, self.back = p.way[-1][:2] if p.way else p.obj.pos, p.face, 0, None

    @property
    def going(self):
        return not self.p.obj.dead and self.p in self.u.crew and not self.u.leaving

    @property
    def may(self):
        s = self.scene
        return self.going and s.plane and not s.dead and s.phase == "there" and not s.free

    def route(self, a, b):
        """On foot around the aircraft and the vehicles, or None."""
        q, e = self.scene.plane, self.e
        k = q.k
        half = k["span"] / 2 + 3.0
        cars = [x for x in e.units if not x.hidden and geo.dist(x.pos, q.obj.pos) < 80]

        def free(x, y):
            n = max(2, int(geo.dist(x, y) / 1.5))
            for j in range(n + 1):
                p = geo.lerp(x, y, j / n)
                if min(geo.dist(p, a), geo.dist(p, b)) > 1.5 and q.craft.clearance(geo.to_local(q.obj.pos, q.obj.hdg, p)) < ROOM:
                    return False
                if geo.dist(p, a) > 2.5 and geo.dist(p, b) > 2.5 and any(abs(f) < c.spec["len"] / 2 + 0.5 and abs(r) < 1.9 for c in cars for f, r in [geo.to_local(c.pos, c.hdg, p)]):
                    return False
            return True
        pts = [a, b] + [q.w(f, r * s) for s in (-1, 1) for f, r in ((k["nose"] + 4.5, 2.0), (k["nose"] - 2.0, 6.0), (k["main"] + 3.0, half), (k["main"] - 0.45 * half - 3.0, half), (k["tail"] + 4.0, 0.42 * half + 2.0), (k["tail"] - 4.0, 1.5))]
        pts += [geo.to_world(c.pos, c.hdg, f * (c.spec["len"] / 2 + 1.6), r * 2.8) for c in cars for f in (-1, 1) for r in (-1, 1)]          # round the vehicles
        best, came, heap = {0: 0.0}, {}, [(0.0, 0)]
        while heap:
            c, i = heapq.heappop(heap)
            if i == 1:
                out = [1]
                while out[-1] in came:
                    out.append(came[out[-1]])
                return [pts[j] for j in out[::-1][1:]]
            if c > best[i]:
                continue
            for j in range(1, len(pts)):
                d = c + geo.dist(pts[i], pts[j])
                if j != i and d < best.get(j, 1e9) and free(pts[i], pts[j]):
                    best[j], came[j] = d, i
                    heapq.heappush(heap, (d, j))
        return None

    def next(self):
        if not self.may:
            return self.return_()
        q = self.scene.plane
        for _ in self.rows:
            at, see, state, long = self.rows[self.n % len(self.rows)]
            self.n += 1
            spot, target = q.w(*at), q.w(*see)
            way = self.route(self.p.obj.pos, spot) if q.craft.clearance(at) > 0.7 else None
            if way:
                p = self.p
                p.stand = 0.0

                def there():
                    p.face, p.stand = geo.heading(spot, target), state
                    self.e.after(long, self.next)
                p.face = None
                return p.go(way, there)
        self.e.after(6.0, self.next)                    # no way to any of them at the moment

    def return_(self):
        """The aircraft is about to be pulled out, or it is over: back to the vehicle."""
        if not self.going or self.back:
            return
        self.back, p = True, self.p
        p.stand = 0.0
        way = self.route(p.obj.pos, self.home) if self.scene.plane and not self.scene.dead else None
        p.face = None
        p.go(way or [self.home], lambda: setattr(p, "face", self.look))


def begin(e, u):
    """The crew of this vehicle has got out beside an aircraft of an event."""
    s = next((s for s in e.strangers.all if s.plane and not s.dead and broken(s) and u.scene and geo.dist(s.plane.obj.pos, u.scene["at"]) < 60), None)
    if not s:
        return False
    s.quiet()
    before = sum(x is not u and x.scene is u.scene and x.kind == u.kind for x in e.units)
    tours = []
    for i, p in enumerate(q for q in u.crew if not q.prop):
        rows = places(u.kind, i + before, s.plane.k)
        if rows:
            t = Tour(e, u, p, s, rows[(before % len(rows)):] + rows[:(before % len(rows))])
            tours.append(t)
            e.after(5.0 + 2.5 * i, t.next)
    s.tours += tours
    if tours:
        u.label = "Checking the aircraft that needs help"
    return bool(tours)
