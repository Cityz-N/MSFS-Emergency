"""The simulator's own tug, for an aircraft that cannot move by itself. It takes the nose wheel up and drives as the pilot says with four arrows.

Its model carries the wheel where its origin is, 2.4 m ahead of its middle, and drives with that end first; with an empty fork it also drives the other way
round. The aircraft is moved by its own speed and turn: the tug only shows what does that. What the nose wheel does decides everything: it rolls where the
tug points, and the main wheels follow.

An aircraft shorter than SMALLEST gets the pusher for small aircraft, which one person steers by its handle. Its plate for the wheel is at the model's origin
and the rest of it, 3 m, behind that."""
import logging
import math

import geo
from airport import PARKING, PATH, RUNWAY, TAXI

log = logging.getLogger("tug")
KT = 0.514444
TITLES = ("ASO_Pushback_Blue", "ASO_Pushback_White")
FORK = 2.4              # from its middle to the wheel it carries
STRAIGHT, BEND = 6.0, 7.0           # the last metres to the nose wheel, and the bend before them: it comes from the side, a terminal may be ahead
START, FAST, FAST_BACK = 5, 25, 10                      # knots
FINE, WIDEST = 15, 60                                   # degrees: up to FINE one by one, then five at a time
SIDEWAYS = 1.2          # m/s² in a turn: slower than asked for if it has to be
SMALLEST = 14.0         # metres: whatever is shorter is lower than the tug
#            titles, from its middle to the wheel, the last metres, the bend before them, its length and speed (m/s); knots: at first, forward, back
BIG = dict(titles=TITLES, fork=FORK, straight=STRAIGHT, bend=BEND, len=10.5, vmax=12, start=START, fast=FAST, back=FAST_BACK, what="tug")
PUSHER = dict(titles=("ASO_Aircraft_Caddy",), fork=1.35, straight=3.5, bend=4.0, len=3.3, vmax=6, start=2, fast=8, back=5, what="small aircraft tug")


def faster(kt, most, start=START):
    return start if not kt else min(most, kt + 1)


def slower(kt):
    """Five knots at a time down to ten, then one by one."""
    return max(10, kt - 5) if kt > 10 else max(0, kt - 1)


WAYS = {TAXI: 1.0, PATH: 1.0, PARKING: 2.0, RUNWAY: 4.0}            # what an aircraft is towed along, and how much rather not
FARTHEST = 3000.0               # metres: further than that nobody tows an aircraft back
HOLD = 60.0                     # metres from the edge of a runway to the nose of an aircraft at the holding point
NEAR = 170.0                    # metres that a tug drives to the aircraft: it waits somewhere on the apron


class Tug:
    def __init__(self, engine):
        self.e, self.u = engine, None
        self.sign = 1.0                 # which way round the simulator turns, found out by looking
        self.how = BIG                  # which of the two it is
        self.back_home, self.move = False, (0.0, 0.0, 0.0)          # it has just brought the aircraft back, for the stories; how it moves on the way there
        self.broken = False             # the aircraft's track: it was pushed back, nobody can follow that
        self.reset()

    def reset(self):
        if self.u:
            self.u.obj.dead = True
        self.forget()

    before = None                       # the way before the pilot asked for a turn, and where that turn is: see next_turn

    def forget(self):
        self.u, self.step = None, None              # coming, hook, on, down
        self.kt, self.v, self.want, self.angle = 0, 0.0, 0, 0.0             # asked for: knots (less than 0: backwards), degrees to the right; as it is: m/s and degrees
        self.side, self.place, self.there, self.s, self.off, self.t = 1, None, False, 0.0, None, 0.0
        self.why, self.asked, self.waited, self.lost, self.stuck, self.seen, self.goal, self.last, self.ending = "", -9.0, 0.0, 0.0, 0.0, 0.0, None, None, False
        self.tries, self.far = 0, 0.0               # far: metres it has moved the aircraft
        self.failed = False                         # it has broken down, see tugfire.py
        self.held = False                           # told to wait on its way
        self.cleared, self.lines = set(), None      # runways that it may cross; those on its way, see crossings()
        self.nodes, self.chosen, self.resume = None, None, None         # the taxiways it follows; the stand that was picked; where it was going when the pilot took over
        self.long, self.to, self.free, self.looked = False, None, None, -9.0       # along the taxiways; where to; a free stand, and when that was looked for
        self.homing, self.track = False, None       # it brings the aircraft back to where it stood: [(metres, place, heading)], see home()

    # ------------------------------------------------ for the others
    @property
    def on(self):
        return self.step == "on"

    @property
    def backing(self):
        return self.on and (self.v < -0.05 or self.kt < 0)

    @property
    def starting(self):
        """It is about to move the aircraft: whoever is in the way makes room now."""
        return self.on and self.kt != 0 and abs(self.v) < 1.0

    def has(self, u):
        """It drives by itself there, not along a road."""
        return u is self.u and self.step in ("hook", "on", "down")

    def base(self):
        """(where the main wheels are, metres from there to the nose wheel)"""
        c = self.e.craft
        main = (c.gear["L"][0] + c.gear["R"][0]) / 2
        return main, max(1.0 if c.length < SMALLEST else 3.0, (c.nose if c.nose_gear is None else c.nose_gear) - main)

    def turning(self, v, angle):
        """Degrees per second."""
        return math.degrees(v * math.sin(math.radians(angle)) / self.base()[1])

    def known_way(self):
        """The short way: exactly as it was pushed here."""
        b = self.e.berth
        return bool(b and (not self.chosen or self.chosen == b["name"]) and b["long"] < 1e8 and geo.dist(b["pos"], self.e.pos) > 4.0)

    def gate(self):
        """(name, where, heading): where it stood before, however far away by now; else the nearest free stand that it fits on. None: it stands on one."""
        e, b = self.e, self.e.berth
        if self.chosen:
            s = e.airport and e.airport.stand(self.chosen)
            return (s.name, s.pos, s.heading) if s else None
        real = b and not b["name"].startswith("where")         # not a stand: only where it happened to stop with its engines off
        if b and (real or geo.dist(b["pos"], e.pos) > 4.0):
            return (b["name"], b["pos"], b["hdg"]) if 4.0 < geo.dist(b["pos"], e.pos) < FARTHEST else None
        if not e.airport or not e.ac or not e.ac["ground"] or e.at_stand() or e.wild or e.afloat:
            return None
        if e.clock > self.looked + 3.0:
            import strangers
            self.looked, taken, half = e.clock, list(strangers.real(e)), e.craft.span / 2
            fits = [s for s in e.airport.stands if s.type in (3, 4, 5, 6, 7, 8, 9, 10) and s.radius > half * 0.85 and geo.dist(s.pos, e.pos) < FARTHEST and not any(geo.dist(s.pos, p) < r + half for p, r in taken)]
            s = min(fits, key=lambda s: geo.dist(s.pos, e.pos) + (0 if s.type > 7 else 400), default=None)
            self.free = s and (s.name, s.pos, s.heading)
        return self.free

    def home(self):
        """Where the tug can take the aircraft: the name of that place, or None."""
        g = self.gate()
        return g[0] if g else None

    def nosed_in(self):
        """It stands on a stand, or has not been pushed far enough from one: nothing but the building is ahead of it."""
        e = self.e
        if not e.airport or not e.ac or not e.ac["ground"]:
            return False
        for s in e.airport.stands:
            if s.type in range(2, 11) and geo.dist(s.pos, e.pos) < 60.0 and abs(geo.turn(s.heading, e.hdg)) < 45:
                f, r = geo.to_local(e.pos, e.hdg, s.pos)
                if f > -15.0 and abs(r) < 15.0:
                    return True
        return False

    def go_home(self, to=None):
        if to:
            import strangers
            s = self.e.airport and self.e.airport.stand(to)
            if s and any(geo.dist(s.pos, p) < r + self.e.craft.span / 2 for p, r in strangers.real(self.e) if geo.dist(p, self.e.pos) > 25.0):
                self.e.note(f"{to} is taken. Choose another one", "warn")
                return False
            if s and s.radius < self.e.craft.span * 0.42:
                self.e.note(f"Your aircraft is too wide for {to}. Choose another one", "warn")
                return False
            self.chosen = to
        if not self.home():
            self.e.note("There is no stand near here that the tug could take you to", "warn")
            return False
        if not self.known_way() and self.nosed_in():
            self.e.note("Push back from the stand first: with the arrows, straight back until the way ahead is free. Then it can drive by itself", "warn")
            return False
        if not self.known_way() and not self.plan():
            self.e.note(f"The tug finds no way to {self.home()} from here", "warn")
            return False
        chosen = self.chosen
        if not self.u and not self.order("call"):
            return False
        self.chosen = chosen                        # a new tug starts with nothing in mind
        self.homing, self.track, self.want, self.to = True, None, 0, self.gate()
        self.resume, self.held = None, False
        if self.on:
            self.e.note(f"The tug brings you to {self.home()}" + (". Release the parking brake" if self.e.ac["brake"] else ""))
        return True

    def towing(self, starts, goals, sharp=125, shut=None, taken=None, half=None):
        """The best way for an aircraft from [(cost, node, node before it)] to one of these nodes: never on the roads of the vehicles, never round on the spot, no runway if it can be avoided, and past parked aircraft. [node, ...] or None."""
        import heapq
        import strangers
        e, ap = self.e, self.e.airport
        half, shut = half or e.craft.span / 2, shut or ()
        if taken is None:                                   # round what the pilot has put there if there is another way, else through it: it goes before the wheels get there
            stands = lambda own: [(p, r) for p, r in strangers.real(e, own=own) if geo.dist(p, e.pos) > 25.0]
            return self.towing(starts, goals, sharp, shut, stands(False), half) or (self.towing(starts, goals, sharp, shut, stands(True), half) if e.placed.solid else None)
        blocked = {}

        def closed(n):
            if n not in blocked:
                blocked[n] = any(geo.dist(ap.nodes[n], p) < r + half * 0.8 for p, r in taken)
            return blocked[n]
        paved = ap.paved                                    # which points lie on a runway: they do not move
        best, prev, heap = {}, {}, []
        for c, n, p in starts:
            best[n, p] = c
            heapq.heappush(heap, (c, n, -1 if p is None else p))         # None cannot be compared when two ways are equally long
        while heap:
            c, n, p = heapq.heappop(heap)
            p = None if p == -1 else p
            if c > best.get((n, p), 1e18):
                continue
            if n in goals:
                out, k = [], (n, p)
                while k:
                    out.append(k[0])
                    k = prev.get(k)
                return out[::-1]
            for v, d, kind, _ in ap.adj[n]:
                if kind not in WAYS or v == p or shut and (n, v) in shut or closed(v) and v not in goals:
                    continue
                bend = abs(geo.turn(geo.heading(ap.nodes[p], ap.nodes[n]), geo.heading(ap.nodes[n], ap.nodes[v]))) if p is not None and d > 1.5 and geo.dist(ap.nodes[p], ap.nodes[n]) > 1.5 else 0.0       # points on top of each other have no direction
                if bend > sharp:
                    continue
                q = c + d * WAYS[kind] + bend * 0.5 + (300.0 if (paved[v] if v in paved else paved.setdefault(v, bool(ap.on_runway(ap.nodes[v], 5)))) else 0.0)
                if q < best.get((v, n), 1e18):
                    best[v, n], prev[v, n] = q, (n, p)
                    heapq.heappush(heap, (q, v, n))
        return None

    def plan(self, way=None):
        """A way along the taxiways, nose first: [(metres, where, heading)]. The nose wheel is on it, the main wheels follow as they do behind a tug. way: these nodes and no others."""
        e, (_, goal, face) = self.e, self.gate()
        ap, (main, base) = e.airport, self.base()
        nose = main + base
        front, line = geo.step(goal, face, nose), geo.step(geo.step(goal, face, nose), face, -55.0)
        here, first = geo.step(e.pos, e.hdg, nose), geo.step(e.pos, e.hdg, nose + 16.0)
        taxi = lambda q, r: [(d, n) for d, n in ap.near(q, r) if any(k in WAYS for _, _, k, _ in ap.adj[n])]
        known = bool(way)
        if not way:
            ends = taxi(line, 60.0) or taxi(line, 200.0)
            starts = []
            for d, n in taxi(first, 90.0) or taxi(first, 300.0):
                off = abs(geo.turn(e.hdg, geo.heading(here, ap.nodes[n])))
                starts.append((2.0 * d + off * (1.0 if off < 100 else 3.0), n, None))
            goals = {n for _, n in ends[:4]}
            for shut in (ap.lanes(), None):                 # over a runway only where there is no other way, and so with a tight corner
                for sharp in (125, 170):
                    way = way or self.towing(starts, goals, sharp, shut)
            if not way:
                return None
        self.nodes = way
        pts = [ap.nodes[n] for n in way]
        while len(pts) > 1 and geo.dist(pts[-1], goal) < 60.0:             # the last straight piece is the one of the stand
            pts.pop()
        while len(pts) > 1 and (geo.dist(pts[0], first) < 25.0 or known and geo.to_local(here, e.hdg, pts[0])[0] < 12.0):
            pts.pop(0)
        turn = geo.turn(e.hdg, geo.heading(first, pts[0]))
        if abs(turn) > 115:                         # behind: round in a wide bow
            side = e.hdg + math.copysign(90, turn)
            pts.insert(0, geo.step(geo.step(first, e.hdg, 14.0), side, 34.0))
        import strangers
        path = strangers.smooth([here, first, *pts, line, front], 22.0)
        rows, m, s, was = [(0.0, e.pos, e.hdg)], geo.step(e.pos, e.hdg, main), 0.0, e.pos
        for q in path.pts[1:]:
            h = geo.heading(m, q)
            m = geo.step(q, h, -base)
            p = geo.step(m, h, -main)
            s += geo.dist(p, was)
            rows.append((s, p, h))
            was = p
        whole = rows[-1][0]
        for k, (a, p, h) in enumerate(rows):            # and at the end exactly as it stood
            f = max(0.0, 1.0 - (whole - a) / 25.0)
            if f:
                end = geo.step(goal, face, a - whole)
                rows[k] = (a, geo.lerp(p, end, f), h + geo.turn(h, face) * f)
        return rows

    def follow(self, a, b, far=75.0):
        """The points of a taxiway that begins from a to b, for some metres, always as straight on as possible. The lines of an airport bend away gently at first (user, 2026-12-28: turns were missed)."""
        ap, out, d = self.e.airport, [a, b], geo.dist(self.e.airport.nodes[a], self.e.airport.nodes[b])
        h = geo.heading(ap.nodes[a], ap.nodes[b])
        while d < far:
            on = [(abs(geo.turn(h, geo.heading(ap.nodes[out[-1]], ap.nodes[v]))), v, m) for v, m, kind, _ in ap.adj[out[-1]] if kind in WAYS and v not in out and m > 0.5]
            on = [q for q in on if q[0] < 60.0]
            if not on:
                break
            _, v, m = min(on)
            out.append(v)
            d += m
            h = geo.heading(ap.nodes[out[-2]], ap.nodes[v])
        return out

    def leads(self, a, b, far=75.0):
        """Where that taxiway goes: its heading after some metres."""
        on = self.follow(a, b, far)
        return geo.heading(self.e.airport.nodes[on[-2]], self.e.airport.nodes[on[-1]])

    def join(self, way, nose):
        """From which of these points on can the aircraft still get onto that way in a smooth bend, over pavement? None: it is too late for that."""
        e, ap = self.e, self.e.airport
        lines = [x for x in ap.lines if min(geo.dist(x[0], nose), geo.dist(x[1], nose)) < 220.0]
        for k, n in enumerate(way[:-1]):
            q = ap.nodes[n]
            d = geo.dist(nose, q)
            if d > 110.0:
                return None
            f, r = geo.to_local(nose, e.hdg, q)
            if f < 18.0 or d < 24.0 or abs(math.degrees(math.atan2(r, f))) > 62.0:
                continue
            on = next((ap.nodes[x] for x in way[k + 1:] if geo.dist(ap.nodes[x], q) > 12.0), None)
            if on is None or abs(geo.turn(geo.heading(nose, q), geo.heading(q, on))) > 75.0:
                continue
            if all(min((geo.seg_point(geo.lerp(nose, q, x / 5), a, b)[0] for a, b, *_ in lines), default=99.0) < 17.0 for x in range(1, 5)):
                return k
        return None

    def branches(self, way, n):
        """At the n-th point of the way: [(degrees to the right after a while, next point)]. Empty where only one taxiway goes on."""
        ap = self.e.airport
        h = geo.heading(ap.nodes[way[n - 1]], ap.nodes[way[n]])
        on = [v for v, d, kind, _ in ap.adj[way[n]] if kind in WAYS and v != way[n - 1] and d > 0.5]
        on = [v for v in on if abs(geo.turn(h, geo.heading(ap.nodes[way[n]], ap.nodes[v]))) < 125.0]
        return [(geo.turn(h, self.leads(way[n], v)), v) for v in on] if len(on) > 1 else []

    def next_turn(self, side):
        """The arrows while it drives by itself: the first taxiway to that side, and from there a new way to the gate (user, 2026-12-26). side: -1 left, 1 right, 0 straight on where it would have turned."""
        e, ap, way, word = self.e, self.e.airport, self.nodes or [], "to the right" if side > 0 else "to the left" if side else "straight on"
        if not self.long or not self.track or len(way) < 2:
            if self.track:
                e.note("It takes you back exactly the way you were pushed")
            return False
        nose = geo.step(e.pos, e.hdg, sum(self.base()))
        k = min(range(len(way)), key=lambda q: geo.dist(ap.nodes[way[q]], nose))
        if not side and self.before:                        # a turn that he has asked for himself, and it has not got far into it: back to the way it had before
            old, q = self.before
            if geo.to_local(nose, e.hdg, q)[0] > -45.0 and geo.dist(nose, q) < 900.0:
                i = min(range(len(old)), key=lambda x: geo.dist(ap.nodes[old[x]], nose))
                far = geo.to_local(nose, e.hdg, q)[0] > 12.0
                at = 0 if far else self.join(old[i:], nose)
                if at is not None:
                    was, track = self.nodes, self.track
                    self.track = self.plan(old[max(0, i - 1):] if far else old[i + at:])
                    if self.track:
                        self.s, self.before = 0.0, None
                        e.note("Turn taken back: the tug goes on as before")
                        return True
                    self.nodes, self.track = was, track
            self.before = None
        first = max(1, k)
        while first > 1 and first > k - 14 and geo.dist(nose, ap.nodes[way[first - 1]]) < 45.0:       # the lines part long before the corner is reached: what lies a little behind the nose may still do (user, 2026-12-29)
            first -= 1
        gone, passed, dead = 0.0, False, False              # passed: there was one, but it is too late for it; dead: or it leads nowhere, only to a stand
        for n in range(first, len(way) - 1):
            p, q = ap.nodes[way[n - 1]], ap.nodes[way[n]]
            gone += geo.dist(p, q) if n > k else 0.0
            late = geo.to_local(nose, e.hdg, q)[0] < 12.0 and geo.dist(nose, q) < 60.0
            if n < k and not late:
                continue
            out = self.branches(way, n)
            now = next((a for a, v in out if v == way[n + 1]), None)
            if side:
                out = [(side * a, v) for a, v in out if 28.0 < side * a < 150.0]
            elif now is None or abs(now) < 28.0:            # it goes straight on there anyway
                continue
            else:
                out = [(abs(a), v) for a, v in out if abs(a) < 28.0]
            if not out:
                continue
            where = f", in {round(gone / 10) * 10} m" if gone > 40.0 else ""
            if any(v == way[n + 1] for _, v in out):
                if late and geo.to_local(nose, e.hdg, q)[0] < -12.0:       # it is in that one already: the next one is meant
                    continue
                e.note(("It is too late for the one here. " if passed else "The first one leads nowhere. " if dead else "") + f"The next turn {word} is already on its way{where}")
                return True
            old, far = set(), 0.0                           # it does not come straight back onto the way that the pilot did not want
            for a, b in zip(way[n + 1:], way[n + 2:]):
                old.add(a)
                far += geo.dist(ap.nodes[a], ap.nodes[b])
                if far > 600.0:
                    break
            for _, v in sorted(out):
                on = self.follow(way[n], v)[1:]             # first along the taxiway that he wants, and only from there to the gate
                rest = on[:on.index(way[-1]) + 1] if way[-1] in on else None
                away = old - {*on, way[-1]}
                back = {(x, y) for y in away for x, *_ in ap.adj[y]}
                for shut in (back | ap.lanes(), back, ap.lanes(), None):
                    if not rest:
                        more = self.towing([(0.0, on[-1], on[-2] if len(on) > 1 else way[n])], {way[-1]}, shut=shut)
                        rest = more and [*on[:-1], *more]
                if not rest:
                    dead = dead or gone < 150.0
                    continue
                if late:
                    at = self.join(rest, nose)
                    if at is None:
                        passed = True
                        continue
                    rest = rest[at:]
                was, track = self.nodes, self.track
                self.track = self.plan(rest if late else [*way[max(0, k):n + 1], *rest])
                if not self.track:
                    self.nodes, self.track = was, track
                    return False
                self.s = 0.0
                self.before = (way, q) if side and (now is None or abs(now) < 28.0) else None
                e.note(("It was too late for the one here. " if passed else "The first one leads nowhere. " if dead else "") + (f"The tug takes the next one {word}{where}" if side else f"The tug goes straight on at the next turn{where}"))
                return True
        e.note(("It is too late for the one here, and there" if passed else "The one here leads nowhere, and there" if dead else "There") + f" is no other way {word} before {self.to[0]}", "warn")
        return False

    def crossings(self):
        """Runways on the way: [(metres where the aircraft waits, where its nose is over the runway, where its tail has left it, name)]"""
        e, ap, out = self.e, self.e.airport, []
        c = e.craft
        for r in ap.strips() if ap else []:
            into = None
            for k, (s, p, h) in enumerate(self.track):
                on = any(r.under(geo.step(p, h, f)) for f in (c.nose, 0.0, c.tail))
                if on and into is None:
                    j = k
                    while j > 0 and r.under(geo.step(self.track[j][1], self.track[j][2], c.nose), HOLD):         # back to the holding point
                        j -= 1
                    into = self.track[j][0], s
                elif not on and into:
                    out.append((*into, s, ap.strip_name(r)))
                    into = None
            if into:
                out.append((*into, self.track[-1][0], ap.strip_name(r)))
        return sorted(out)

    def stop_line(self):
        """Metres along the way to where it has to wait for the pilot's word, or None."""
        if self.lines is None or self.lines[0] is not self.track:
            self.lines = self.track, self.crossings()
        ask = None
        for hold, into, out, name in self.lines[1]:
            if self.s >= out:
                self.cleared.discard(name)
            elif self.s < into and into > 0.0 and name not in self.cleared:
                ask = hold, name
                break
        u = self.u
        if ask and ask[0] - self.s < 150.0:                 # a little earlier: then it need not even stop
            if not u.asks or u.asks["runway"] != ask[1]:
                u.asks = {"runway": ask[1], "held": None, "at": self.e.clock, "tug": True}
                self.e.note(f"The tug has to cross runway {ask[1]} with you. Allow it, or it waits at the holding point", "warn")
        else:
            u.asks = None
        return ask and ask[0]

    def road(self):
        """The way that is still ahead, for the map: [(x, y), ...]"""
        if not self.homing or not self.track:
            return None
        left = [p for s, p, _ in self.track if s >= self.s]
        return [(round(p[0]), round(p[1])) for p in [*left[::9], left[-1]]] if left else None

    def choices(self):
        """Stands to be taken to, the nearest first: [[name, metres], ...]"""
        import strangers
        e = self.e
        if not e.airport or not e.ac or not e.ac["ground"] or e.wild:
            return []
        taken, half, here = list(strangers.real(e)), e.craft.span / 2, e.at_stand()
        l = [(geo.dist(s.pos, e.pos), s) for s in e.airport.stands if s.type in range(2, 11) and s.radius > half * 0.85 and s is not here and not any(geo.dist(s.pos, p) < r + half for p, r in taken)]
        return [[s.name, round(d)] for d, s in sorted(l, key=lambda x: x[0]) if d < FARTHEST][:90]

    def follow_track(self, dt):
        """One picture on the way back: every place and every heading of the way out, in the opposite order."""
        e = self.e
        if self.track is None and not self.known_way():
            self.track, self.s, self.long = self.plan(), 0.0, True
            if not self.track:
                self.homing, self.track = False, None
                e.note("The tug finds no way from here", "warn")
                return self.carry()
        if self.track is None:
            self.long = False
            rows, s = [], 0.0
            way = [*e.berth["way"], (e.pos, e.hdg)][::-1]
            for i, (p, h) in enumerate(way):
                s += geo.dist(p, way[i - 1][0]) if i else 0.0
                rows.append((s, p, h))
            self.track, self.s = rows, 0.0
        whole, brake = self.track[-1][0], bool(e.ac["brake"])
        if brake:
            self.v = 0.0
            self.why = ""
        elif e.clock > self.asked + 0.5:
            self.asked, self.why = e.clock, (self.in_way() or "") if abs(self.v) < 0.2 or self.long else ""
        most = 1.7
        if self.long:                               # as slow as the turn is sharp: never more than 6 degrees a second
            near = [q for q in self.track if self.s - 1.5 <= q[0] <= self.s + 7.0]
            sharp = max((abs(geo.turn(q[2], w[2])) / max(0.05, w[0] - q[0]) for q, w in zip(near, near[1:])), default=0.0)
            most = max(0.12, min(4.5 if whole - self.s > 60 else 1.7, 6.0 / max(0.1, sharp)))
        line = self.stop_line()
        if line is not None:
            most = min(most, math.sqrt(0.8 * max(0.0, line - self.s)))
        want = 0.0 if brake or self.why or self.held else min(most, math.sqrt(0.7 * max(0.0, whole - self.s)) + 0.05)
        self.kt = 3 if whole - self.s > 0.05 and not self.held else 0
        self.v += max((-1.6 if self.long else -0.7) * dt, min(0.4 * dt, want - self.v))
        self.s = min(whole, self.s + self.v * dt)
        self.far += self.v * dt
        i = next((k for k, q in enumerate(self.track) if q[0] >= self.s and k), len(self.track) - 1)
        (a, p, h), (b, q, g) = self.track[i - 1], self.track[i]
        k = (self.s - a) / (b - a) if b > a else 1.0
        at, hdg = geo.lerp(p, q, k), h + geo.turn(h, g) * k
        rate = geo.turn(h, g) / max(0.05, b - a) * self.v
        f, r = geo.to_local((0.0, 0.0), e.hdg, ((q[0] - p[0]) / max(0.05, b - a) * self.v, (q[1] - p[1]) / max(0.05, b - a) * self.v))
        ef, er = geo.to_local(e.pos, e.hdg, at)
        free = not brake and not self.why
        self.move = (f + max(-0.4, min(0.4, 0.8 * ef)), r + max(-0.3, min(0.3, 0.8 * er)), rate + max(-3.0, min(3.0, 0.9 * geo.turn(e.hdg, hdg)))) if free else (0.0, 0.0, 0.0)
        self.angle = max(-60.0, min(60.0, math.degrees(math.atan2(math.radians(rate) * self.base()[1], max(0.3, abs(self.v))))))
        self.carry()
        self.u.label = "Waits for the parking brake to be released" if brake else self.why or (f"Stopped on the way to {self.to[0]}" if self.held else f"Holding short of {self.u.asks['runway']}" if self.u.asks and self.v < 0.1 else f"Bringing you to {self.to[0]}")
        if whole - self.s < 0.05 and ef * ef + er * er < 0.02 or self.s >= whole and self.v < 0.02:
            self.t += dt
            if self.t > 1.5:
                self.homing, self.track, self.kt, self.v, self.t, self.back_home = False, None, 0, 0.0, 0.0, True
                self.goal = e.hdg
                e.note(f"Back at {self.to[0]}. Set the parking brake, then the tug lets go")
                e.berth = {"pos": self.to[1], "hdg": self.to[2], "name": self.to[0], "way": [(self.to[1], self.to[2])], "long": 0.0}
                self.ending, self.resume = True, None
        else:
            self.t = 0.0

    def fail(self):
        """It breaks down with the aircraft on its hook: nothing moves any more."""
        if self.u:
            self.failed, self.homing, self.track, self.kt, self.want, self.v = True, False, None, 0, 0, 0.0
            self.u.label = "Broken down"

    def push(self):
        """How the aircraft has to move now: metres per second ahead and to the right, degrees per second to the right. None: that is not ours."""
        a = self.e.ac
        if not self.on or not a or not a["ground"] or a["brake"]:
            return None
        if self.failed:
            return 0.0, 0.0, 0.0
        if self.homing and self.track:
            f, r, rate = self.move
            return f, r, rate * self.sign
        rate = self.turning(self.v, self.angle)
        fix = 0.8 * geo.turn(self.e.hdg, self.goal) if self.goal is not None and abs(self.v) > 0.05 else 0.0
        return self.v * math.cos(math.radians(self.angle)), -self.base()[0] * math.radians(rate), (rate + fix) * self.sign

    def sweep(self, until):
        """Where the aircraft will be over the next seconds."""
        v = self.v if abs(self.v) > 0.6 else math.copysign(2.2, self.kt) if self.kt else 0.0
        p, h, out, a = self.e.pos, self.e.hdg, [], self.angle
        for tm in range(int(until) + 1):
            out.append((float(tm), p, h))
            a += max(-8.0, min(8.0, self.want - a))
            rate = self.turning(v, a)
            p = geo.step(geo.step(p, h + rate / 2, v * math.cos(math.radians(a))), h + 90, -self.base()[0] * math.radians(rate))
            h += rate
        return out

    # ------------------------------------------------ orders
    def refused(self):
        """Why it cannot come, or None."""
        e = self.e
        if not e.ac or not e.airport or not e.ac["ground"] or e.ac.get("water") or e.afloat:
            return "Only on the ground, at an airport"
        if e.wild:
            return "There is no tug out here, away from an airport"
        if "DEPARTURE" in e.service_status and not e.gsx_paused:
            return "GSX is handling departure. Complete its pushback before calling this tug"
        if not e.stopped:
            return "Stop the aircraft first"
        if e.craft.nose_gear is None:
            return "This aircraft has a tail wheel: the tug needs a nose wheel"
        if e.craft.down:
            return f"The aircraft is {e.craft.down[3]}: it cannot be towed like that"
        if any(f.out is None and not f.at for f in e.fires.all.values()):
            return "Something burns or leaks: that comes first"
        v = e.evac
        if v.wait or v.on and (v.left > 0 or v.folk):
            return "People are still around the aircraft: buses fetch them, or end the evacuation in the PAX tab"
        return None

    def order(self, do, hold=False, to=None):
        """call, away, forward, back, left, right, straight, stop. hold: the button is held down, which never turns the direction round."""
        e = self.e
        if self.failed and do not in ("call", "home"):
            e.note("The tug has broken down: it does not move any more", "warn")
            return False
        if do in ("call", "home") and (self.failed or e.tugfire.phase):              # another one: the broken one has been pulled away by then
            e.tugfire.make_way()
            if self.failed:
                self.reset()
        if do == "call":
            why = "The tug is here already" if self.u else self.refused()
            if why:
                e.note(why, "warn")
                return False
            return self.call()
        if do == "away":
            return self.away()
        if do == "home":
            return self.go_home(to)
        if do == "auto":                                    # it drives by itself again, from wherever it is now
            return self.go_home(self.resume)
        if self.homing and self.on:                         # it drives by itself: the arrows only tell it what to do next
            if do == "hand":                                # the pilot drives, and may let it go on later
                self.resume = self.to and self.to[0]
                self.u.asks = None
                self.homing, self.held, self.track, self.kt, self.want, self.goal = False, False, None, 0, 0, e.hdg
                e.note("You drive the tug now")
                return True
            if hold or do == "straight":
                return True
            if do in ("back", "stop"):
                self.held = True
                return True
            if do == "forward" and self.held:
                self.held = False
                return True
            return self.next_turn({"right": 1, "left": -1}.get(do, 0))
        if do == "hand":
            return False
        if not self.on or self.ending:
            return False
        if do in ("forward", "back"):
            s, kt = 1 if do == "forward" else -1, self.kt
            if kt * s < 0:
                self.kt = -s * slower(abs(kt))
            elif kt or not hold and abs(self.v) < 0.3:              # stands still before it goes the other way
                if not kt:
                    self.waited, self.asked, self.stuck = 0.0, -9.0, 0.0
                    if e.ac["brake"]:
                        e.note("Release the parking brake first, then the tug can move the aircraft", "warn")
                        return False
                self.kt = s * faster(abs(kt), self.how["fast" if s > 0 else "back"], self.how["start"])
        elif do in ("left", "right"):
            s, a = 1 if do == "right" else -1, self.want
            if a * s < 0:
                self.want = -s * (max(FINE, abs(a) - 5) if abs(a) > FINE else abs(a) - 1)
            elif not (hold and a == 0 and self.angle * s < -0.5):
                self.want = s * (min(WIDEST, abs(a) + 5) if abs(a) >= FINE else abs(a) + 1)
        elif do == "straight":
            self.want = 0
        elif do == "stop":
            self.kt = 0
        return True

    def call(self):
        from engine import Unit
        e = self.e
        if e.gsx_paused:                        # two tugs cannot pull at the same nose wheel
            e.gsx_wish, e.gsx_paused = "end", False
        self.forget()
        self.how = PUSHER if e.craft.length < SMALLEST else BIG
        at, hdg = e.placed.take_tug(self.how["titles"], e.pos) or e.base(e.pos, min(NEAR, e.config["away"]))         # one that the pilot has parked, else one from the apron
        u = self.u = Unit("tug", 0, at, hdg, e.rng.choice(self.how["titles"]))
        u.spec = {**u.spec, "len": self.how["len"], "vmax": self.how["vmax"]}
        u.vmax = u.spec["vmax"]
        u.obj.ahead, u.event, u.since = self.how["fork"], None, e.clock
        u.scene = {"at": e.w(e.craft.nose_gear, 0), "what": "the nose wheel", "fire": False}
        e.units.append(u)
        self.step, self.last = "coming", e.pos
        s = e.at_stand()
        f, r = e.l(at)
        self.side = 1 if s and s.jetway or r >= 0 else -1           # jetways are on the left
        self.approach()
        e.note("The tug is on its way" + ("" if self.place == "front" else ". " + self.needs()))
        return True

    def needs(self):
        a = self.e.ac
        lack = ["set the parking brake"] * (not a["brake"]) + ["shut the engines down"] * bool(a["engines"])
        return (" and ".join(lack).capitalize() + ": then it comes to the nose wheel") if lack else ""

    def approach(self):
        """To the place where it turns in towards the nose wheel; beside the aircraft's way as long as that could start to roll."""
        e, c, u = self.e, self.e.craft, self.u
        self.place, self.there = "front" if e.front_open() or e.stopped and e.ac["brake"] and not e.ac["engines"] else "side", False
        f = c.nose_gear + self.how["fork"] + self.how["straight"] + self.how["bend"]
        r = self.how["bend"] + 2.0 if self.place == "front" else c.span / 2 + 15

        def there():
            self.there = True
        e.send(u, e.w(f, self.side * r), (e.hdg - 90 * self.side) % 360, "On the way to the nose wheel", there, lead=6)

    def away(self):
        """Not needed any more. If it holds the aircraft: once that stands."""
        e, u = self.e, self.u
        if not u:
            return False
        if self.step == "coming":
            self.forget()
            u.scene = None
            e.leave(u, "Returning to base")
        elif self.step == "hook":
            self.let_go()
        elif self.step == "on" and not self.ending:
            if self.homing:                             # it does not drive by itself any more: or it waits for the brake to be released and for it to be set, for ever (user, 2026-12-29)
                self.homing, self.held, self.track, self.want, self.goal, self.resume, self.why, u.asks = False, False, None, 0, e.hdg, None, "", None
            self.kt, self.ending, self.t = 0, True, 0.0
            if not e.ac["brake"]:
                e.note("Set the parking brake, then the tug lets go", "warn")
        return True

    def let_go(self):
        """The other end first now, straight away from the aircraft, and home."""
        e, u = self.e, self.u
        moved = self.far > 25
        self.forget()
        u.obj.hdg, u.obj.flip, u.obj.speed, u.v = (u.obj.hdg + 180) % 360, True, 0.0, 0.0
        u.scene, u.leaving, u.label = None, "home", "Returning to base"
        u.path = u.follow = u.evade = u.after_evade = None
        u.done = lambda: e.leave(u, "Returning to base")
        u.creep = (12.0, 2.4)
        if moved and e.mission and e.mission["phase"] in ("onscene", "ready", "following") and e.around:
            e.after(6.0, lambda: e.stopped and not self.u and e.around and e.form_up())

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e, u = self.e, self.u
        if not u:
            return
        a, gone = e.ac, self.last is not None and geo.dist(self.last, e.pos) > 40
        self.last = e.pos
        if gone or not a or not a["ground"] or not e.airport or u.obj.dead or a.get("water"):
            return self.reset()
        if u.obj.failed:
            self.tries += 1
            others = [t for t in self.how["titles"] if t != u.obj.title]
            if self.tries > 1 or not others:
                e.note(f"This simulator does not have the {self.how['what']} of MSFS", "warn")
                return self.reset()
            o = type(u.obj)(others[0], u.pos, u.hdg)
            o.ahead, u.obj = self.how["fork"], o
        if dt <= 0:
            return
        getattr(self, "run_" + self.step)(dt)

    def run_coming(self, dt):
        e, u = self.e, self.u
        self.lost = self.lost + dt if e.gs > 0.8 else 0.0
        if self.lost > 4:
            e.note("The aircraft moves by itself: the tug drives back", "warn")
            return self.away()
        free = e.front_open()
        if (free and self.place == "side" or not free and e.still > 3 and self.place == "front") and not u.evade:
            if self.place == "front":
                e.note(self.needs(), "warn")
            return self.approach()
        if self.there and not u.moving:
            if self.place == "side":
                u.label = "Waits beside the aircraft: " + (self.needs()[:1].lower() + self.needs()[1:].split(":")[0] or "a moment")
            elif free:
                pf, pr = e.l(u.pos)
                f, r, h = self.pose(0.0)
                self.step, self.s, self.off, u.v = "hook", 0.0, (pf - f, pr - r, geo.turn(h, u.hdg - e.hdg)), 0.0
                u.label = "Taking up the nose wheel"

    def pose(self, s):
        """(ahead, right, heading) of its middle as the aircraft sees it, s metres into the last bit of its way."""
        BEND, straight = self.how["bend"], self.how["straight"]
        f = self.e.craft.nose_gear + self.how["fork"] + straight
        if s < 2.0:
            return f + BEND, self.side * (BEND + 2.0 - s), -90.0 * self.side
        t = (s - 2.0) / BEND
        if t < math.pi / 2:
            return f + BEND * math.cos(t), self.side * BEND * (1 - math.sin(t)), math.degrees(math.atan2(-self.side * math.cos(t), -math.sin(t)))
        return f - (s - 2.0 - BEND * math.pi / 2), 0.0, 180.0

    def run_hook(self, dt):
        e, u, o = self.e, self.u, self.u.obj
        if e.gs > 0.5:
            e.note("The aircraft moved: the tug drives back", "warn")
            return self.let_go()
        whole = 2.0 + self.how["bend"] * math.pi / 2 + self.how["straight"]
        left = whole - self.s
        if left > 0.01:
            ahead = geo.step(u.pos, u.hdg, u.spec["len"] / 2 + 1.5)
            block = any(p.wait <= 0 and not p.prop and not p.obj.dead and p.obj.on is None and p.obj.h < 2 and geo.dist(p.obj.pos, ahead) < 2.6 for p in e.people if p not in e.guides.values()) and self.waited < 12
            self.waited = self.waited + dt if block else self.waited
            u.v = 0.0 if block else min(1.9, u.v + 0.8 * dt, math.sqrt(2 * 0.45 * left) + 0.15)
            d = min(left, u.v * dt)
            self.s += d
            f, r, h = self.pose(self.s)
            k = max(0.0, 1 - self.s / 6.0)
            k = k * k * (3 - 2 * k)
            o.pos, o.hdg, o.speed = e.w(f + self.off[0] * k, r + self.off[1] * k), (e.hdg + h + self.off[2] * k) % 360, u.v
            self.t = 0.0
            return
        u.v = o.speed = 0.0
        self.t += dt
        u.label = "Lifting the nose wheel"
        if self.t > 4.0:
            self.step, self.t, self.goal, self.far, self.waited = "on", 0.0, e.hdg, 0.0, 0.0
            u.label = "Holds the nose wheel"
            e.note("The tug holds the nose wheel. Release the parking brake, then move the aircraft with the arrows in the Dispatch tab")

    def in_way(self):
        """What has to be done before the aircraft can move, or None; asks for it too."""
        e = self.e
        if e.evac.on:
            if not e.evac.packing:
                e.evac.pack()
            return "The slides come off first"
        if e.jobs or e.queue:
            return "Crews are still at the doors"
        if any(f.out is None and not f.at for f in e.fires.all.values()):
            return "Something burns or leaks: that comes first"
        if e.hoses:
            e.stop_water()
        if e.survey.on:
            e.survey.stop("The tug moves the aircraft")
        stairs = [u for u in e.units if u.kind == "stairs" and not u.hidden and e.craft.clearance(e.l(u.pos)) < 5]
        if stairs:
            e.send_home([u for u in stairs if not u.leaving])
            return "The stairs drive away first"
        way, folk, trucks = self.sweep(9.0), False, False
        teams = e.teams()
        for u in e.units:
            if u is self.u or u.hidden or u.kind == "stairs":
                continue
            if any(not p.prop and not p.obj.dead and p.obj.h < 2 and e.swept(way, p.obj.pos) < 3.0 for p in u.crew) and u not in teams:
                e.recall(u)
            half = u.spec["len"] / 2
            trucks = trucks or min(e.swept(way, geo.step(u.pos, u.hdg, s)) for s in (-half, 0, half)) < 3.0
        folk = any(not p.prop and not p.obj.dead and p.obj.on is None and p.wait <= 0 and p.obj.h < 2 and e.swept(way, p.obj.pos) < 2.5 for p in e.people if p not in e.guides.values())
        return "People are in the way" if folk else "Vehicles make room" if trucks else None

    def run_on(self, dt):
        e, u, brake = self.e, self.u, bool(self.e.ac["brake"])
        if self.failed:
            u.label = "Broken down"
            return self.carry()
        if self.homing:
            return self.follow_track(dt)
        if brake and (self.kt or abs(self.v) > 0.05):
            if abs(self.v) > 0.3:
                e.note("Parking brake set: the tug stops", "warn")
            self.kt, self.v = 0, 0.0
        goal, self.why = self.kt * KT, self.why if self.kt else ""
        if self.kt and abs(self.v) < 0.2:
            if e.clock > self.asked + 0.5:
                self.asked, self.why = e.clock, self.in_way() or ""
            if self.why:
                goal, self.waited = 0.0, self.waited + dt
                if self.waited > 60:
                    e.note("The tug cannot move the aircraft: " + self.why[:1].lower() + self.why[1:], "warn")
                    self.kt = 0
        s = abs(math.sin(math.radians(max(abs(self.angle), abs(self.want)))))
        most = math.sqrt(SIDEWAYS * self.base()[1] / s) if s > 0.01 else 99.0
        goal = max(-most, min(most, goal))
        pace = (0.45 if abs(goal) > abs(self.v) and goal * self.v >= 0 else 0.8) * dt
        self.v += max(-pace, min(pace, goal - self.v))
        self.far += abs(self.v) * dt
        swing = min(10.0, 1.0 + 4.0 * abs(self.v)) * dt if abs(self.v) > 0.05 else 0.0
        self.angle += max(-swing, min(swing, self.want - self.angle))
        rate = self.turning(self.v, self.angle)
        self.goal = e.hdg + max(-2.0, min(2.0, geo.turn(e.hdg, self.goal + rate * dt)))
        self.watch(rate, dt)
        self.carry()
        way = "Pushing back" if self.v < -0.05 else "Pulling forward" if self.v > 0.05 else None
        u.label = way or ("Waits for the parking brake to be released" if brake and not self.ending else "Holds the nose wheel")
        if self.ending and abs(self.v) < 0.05:
            self.t += dt
            if brake and self.t > 1.0 or self.t > 25.0:
                self.step, self.t, u.label = "down", 0.0, "Putting the nose wheel down"

    def carry(self):
        """The tug itself: under the nose wheel, turned as that rolls."""
        e, o = self.e, self.u.obj
        h = (e.hdg + 180 + self.angle) % 360
        o.pos, o.hdg, o.speed = geo.step(e.w(e.craft.nose_gear, 0), h, -self.how["fork"]), h, -self.v

    def watch(self, rate, dt):
        """Does the aircraft do it? And the right way round?"""
        e = self.e
        if abs(rate) > 0.6 and abs(e.yaw) > 0.25:
            self.seen = max(-9.0, min(1.0, self.seen + math.copysign(dt, rate * e.yaw)))
            if self.seen < -1.5:
                self.sign, self.seen, self.goal = -self.sign, 0.0, e.hdg
                log.info("turns the other way round: %.0f", self.sign)
        self.stuck = self.stuck + dt if abs(self.v) > 1.0 and e.gs < 0.25 else 0.0
        if self.stuck > 4.0:
            self.stuck, self.kt, self.v = 0.0, 0, 0.0
            e.note("The aircraft does not move. Are there chocks, or is a brake still on?", "warn")

    def run_down(self, dt):
        self.t += dt
        self.carry()
        if self.t > 3.0:
            self.let_go()

    # ------------------------------------------------ the panel
    def trace(self):
        """Where the arrows would take it from here: the way of its tail when it goes back or stands, of its nose when it goes forward (user, 2026-12-30). None: it is not steered by hand."""
        e, c = self.e, self.e.craft
        if self.step != "on" or self.homing or self.ending or self.failed:
            return None
        main, base = self.base()
        way = 1.0 if (self.kt or self.v) > 0 else -1.0
        end = (c.nose if way > 0 else c.tail) - main
        p, h, a = e.w(main, 0.0), e.hdg, math.radians(max(-80.0, min(80.0, self.want)))
        out = []
        for i in range(26):
            q = geo.step(p, h, end)
            out.append([round(q[0], 1), round(q[1], 1)])
            p = geo.step(p, h, way * 3.0 * math.cos(a))
            h += math.degrees(way * 3.0 * math.sin(a) / base)
            if abs(geo.turn(e.hdg, h)) > 170:
                break
        return out

    def snapshot(self):
        if not self.u:
            return {"step": None, "no": self.refused(), "home": self.home() if self.known_way() or not self.nosed_in() else None, "nosed": self.nosed_in()}
        return {"step": self.step, "kt": self.kt, "want": self.want, "v": round(self.v / KT), "angle": round(self.angle), "why": self.why, "label": self.u.label, "ending": self.ending,
                "brake": bool(self.e.ac and self.e.ac["brake"]), "no": None, "home": self.home(), "homing": self.homing, "nosed": not self.homing and self.nosed_in(), "auto": self.homing, "held": self.held, "resume": self.resume, "road": self.road(), "trace": self.trace(), "left": round(self.track[-1][0] - self.s) if self.homing and self.track else None}
