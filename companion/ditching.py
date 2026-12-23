"""The aircraft lies on the water: slides come out at every door that is above it, and once everybody is out they come off and float as rafts.

Everything is kept in the aircraft's own coordinates (metres ahead of its reference point, metres to the right) and moves with it. Heights
count from the water, and nothing but a hull is ever put below it: the simulator lifts things onto the surface, so whoever is in the water has the
depth in the movement itself (passengers.py). Those who sit on a raft or float beside it are groups of three in the models of build/slides.py,
one object for each raft: only those who move are somebody of their own. They are GSX's people with vests put on; without GSX the groups alone are seen.

High doors: down the slide into the water at its foot, and onto the slide once it floats. Low doors: the slide fills flat on the water, people step
onto it and sit down. Then the raft is pushed away from the aircraft; the boats (rescue.py) take everybody from there."""
from __future__ import annotations

import math

import geo
from evacuation import CLEAR, Evacuee, Exit

PARTS = 9                       # rigid parts of a slide
HIGH = 1.6                      # metres above the water: from here on people slide down
ON_WING, IN_WATER = 8, 6        # seen at once: on each wing, and swimming on their own from there
OUT, PACK = 5.0, 4.0            # seconds until a slide is full of air, and until it is packed up again
FALL, PUSH, AWAY = 3.0, 8.0, 1.6        # seconds until a slide lies flat, and until it has drifted away from the door; how many metres that is
UNDER = 1.5                     # seconds until somebody who went into the water comes up again
SLOW, FAST = 6.0, 12.0          # knots: slower than this it has come down and drifts, faster it does not lie on the water any more
DIP, UP = 8, 1.8                # frames of going under in the movement "plunge"; seconds it takes to pull somebody into a boat
HIGH_WING = ("AT7", "DH8", "BAE146")


class Afloat(Evacuee):
    """Leaves like everybody else, then: legs (walking on a wing or a raft), sit, stand, leap, plunge, swim, haul (into a boat)."""

    def __init__(self, sea, x, lane, kind, role):
        super().__init__(sea.ev, x, lane, kind)
        self.sea, self.kind, self.role = sea, kind, role
        self.loc, self.dir, self.legs, self.quick = (0.0, 0.0), 0.0, [], 1.0
        self.via, self.seat_no = [], None       # further points to swim to; which seat on the raft
        self.boat, self.pace = None, 0.4        # the boat that takes them aboard, and how fast they swim: see rescue.py
        self.high, self.wet, self.end = 0.0, 0.0, None

    def aboard(self, legs, end, facing=None):
        """On foot along legs [(ahead, right, height)], then `end`."""
        e = self.ev.e
        self.phase, self.legs, self.end, self.facing = "legs", list(legs), end, facing
        self.loc, self.high, self.dir, self.speed = e.l(self.obj.pos), self.obj.h, geo.turn(e.hdg, self.obj.hdg), e.rng.uniform(0.95, 1.3)

    def pull_in(self, legs):
        """Out of the water over the edge of a boat, then along legs."""
        self.phase, self.t, self.legs, self.end, self.facing = "haul", 0.0, list(legs), "saved", None
        self.start, self.speed = self.loc, 1.1

    def drift(self, at, pace=0.4):
        """In the water at once: somebody who was one of a group until now."""
        self.phase, self.loc, self.spot, self.wet, self.pace = "swim", at, at, 3.0, pace
        self.dir = self.ev.e.rng.uniform(0, 360)
        self.obj.frame = float(self.ev.e.rng.randint(*self.kind["swim"]))

    def frame(self, span, dt, fps=30):
        a, b = span
        f = self.obj.frame if self.obj.frame is not None and a <= self.obj.frame <= b else a
        self.obj.frame = a + (f + fps * dt - a) % max(1, b - a)

    def tick(self, dt):
        e, o, k, x = self.ev.e, self.obj, self.kind, self.exit
        if self.phase in ("in", "door", "jump", "slide", "up"):
            super().tick(dt)
            if self.phase == "up" and x.model:              # at the foot of the slide: into the water
                self.sea.splash(self)
            return
        o.pitch, h = 0.0, self.high
        if self.phase == "legs":
            f, r, to = self.legs[0]
            d, go = math.hypot(f - self.loc[0], r - self.loc[1]), self.speed * dt
            if d > 0.03:
                want = math.degrees(math.atan2(r - self.loc[1], f - self.loc[0]))
                self.dir += max(-260 * dt, min(260 * dt, geo.turn(self.dir, want)))
            if d <= go:
                self.loc, self.high = (f, r), to
                self.legs.pop(0)
            else:
                self.loc, self.high = (self.loc[0] + (f - self.loc[0]) * go / d, self.loc[1] + (r - self.loc[1]) * go / d), self.high + (to - self.high) * go / d
            self.frame(self.frames, dt)
            h = self.high
            if not self.legs:
                self.phase, self.t = self.end, 0.0
                if self.end == "gone":              # among those who sit there already
                    o.dead = True
                    x.hidden += 1
                elif self.end == "saved":
                    o.dead = True
                    if self.boat:
                        self.boat.take()
        elif self.phase == "sit":
            self.dir += max(-400 * dt, min(400 * dt, geo.turn(self.dir, self.facing)))
            floor = x.high(self.loc[1] * x.side - x.now)
            if k.get("sit"):
                a, b, _ = k["sit"]                  # the movement goes down by itself
                self.t = min(1.0, self.t + dt / 0.55)
                o.frame, h = a + (b - a) * self.t, floor
            else:                                   # no such pose: as they sit on a slide
                self.t = 1.0
                o.frame, o.pitch, h = self.stoop, -90.0, floor + CLEAR
        elif self.phase == "stand":
            if self.facing is not None:
                self.dir += max(-120 * dt, min(120 * dt, geo.turn(self.dir, self.facing)))
            self.frame(self.idle or (self.frames[0], self.frames[0] + 1), dt)
            if h + self.sea.sunk < -0.35:           # the wing is gone from under them
                if not k.get("swim"):
                    o.dead = True
                    return
                self.phase, self.t, self.spot = "plunge", 0.0, (self.loc[0] + e.rng.uniform(-1, 1), self.loc[1] + e.rng.uniform(-1, 1))
        elif self.phase == "leap":
            if self.t == 0:
                self.start, self.fall = self.loc, max(0.5, 0.46 * math.sqrt(max(0.0, h) + 0.3))        # seconds
            self.t += dt / self.fall
            s, (f, r) = min(1.0, self.t), self.splash
            self.loc = (self.start[0] + (f - self.start[0]) * s, self.start[1] + (r - self.start[1]) * s)
            self.dir = math.degrees(math.atan2(r - self.start[1], f - self.start[0]))
            h = self.high * (1 - s * s) + 0.5 * s * (1 - s)
            self.frame(self.idle or (self.frames[0], self.frames[0] + 1), dt)
            if s >= 1:
                if self.role == "dip":
                    return self.sea.splash(self)
                self.phase, self.t = "plunge", 0.0
        elif self.phase == "plunge":                # under, and up again
            a, b = k["plunge"]
            self.t += dt * 30 / (b - a)
            o.frame, h = a + (b - a) * min(1.0, self.t), 0.0
            if self.t >= 1:
                self.phase, o.frame = "swim", float(k["swim"][0])
        elif self.phase == "haul":
            self.t = min(1.0, self.t + dt / UP)
            (f, r, to), deep, a = self.legs[0], k["float"] + 0.25, k["plunge"][0]
            feet = -k["float"] + (to + k["float"]) * self.t             # how high they are; the movement has the part below the water
            n = min(DIP, max(0, math.ceil(-feet * DIP / deep)))
            o.frame, h = float(a + n), feet + deep * n / DIP
            self.loc = geo.lerp(self.start, (f, r), self.t)
            self.dir += max(-100 * dt, min(100 * dt, geo.turn(self.dir, math.degrees(math.atan2(r - self.start[1], f - self.start[0])))))
            if self.t >= 1:
                self.phase, self.high = "legs", to
                self.legs.pop(0)
                if not self.legs:
                    self.legs = [(f, r, to)]
        elif self.phase == "swim":
            self.wet += dt
            f, r = self.spot
            d, go = math.hypot(f - self.loc[0], r - self.loc[1]), self.pace * dt
            if d > 0.1:
                self.loc = (self.loc[0] + (f - self.loc[0]) * min(1.0, go / d), self.loc[1] + (r - self.loc[1]) * min(1.0, go / d))
                self.dir += max(-100 * self.pace * dt, min(100 * self.pace * dt, geo.turn(self.dir, math.degrees(math.atan2(r - self.loc[1], f - self.loc[0])))))
            self.frame(k["swim"], dt, 22)
            h = 0.0
        if self.phase in ("legs", "stand") and self.role == "wing":
            h = max(0.0, h + self.sea.sunk)
        o.pos, o.h, o.hdg = e.w(*self.loc), h, (e.hdg + self.dir) % 360


class Raft(Exit):
    """A door and its slide. .now: metres from the middle of the aircraft to the raft's inner end; .base: the same once it has drifted off."""

    def __init__(self, x, sill, slide, models, flat):
        super().__init__(x.name, x.f, x.out, sill, x.side)
        self.slide = slide
        self.shape = min(models, key=lambda m: abs(math.log(m["sill"] / max(sill, models[0]["sill"])))) if slide else models[0]
        if slide:
            self.fit([self.shape], True)
        self.flat, self.part, self.size, self.half = math.radians(flat), self.shape["part"], self.shape["part"] * PARTS, self.shape["half"]
        self.lie = self.size * math.sin(self.flat) + 0.10           # its surface at the inner end, above the water: 10 cm at the outer end
        self.land = 0.0 if slide else self.lie
        self.now, self.base = self.out + 0.05 * (not slide), self.out + AWAY
        self.seats, self.air, self.loose, self.free = self.shape["seats"], 0.0, 0.0, False
        self.sat = self.hidden = self.took = self.wet = self.given = 0  # sitting where it is seen, further ones, taken off by boats, in the water beside it; seats given away
        self.sink, self.water, self.groups, self.keep, self.climbs, self.off = [], None, [], 0, 0.0, None
        self.n = self.dips = 0                  # how many have come to it, and how many of them went into the water

    def high(self, z):
        """The surface above the water, z metres from the inner end."""
        return max(0.05, self.lie - z * math.sin(self.flat))

    def on(self, z, s, h=None):
        """A place on the floating raft: (ahead, right, height); s: metres to the side."""
        return self.f + self.side * s, self.side * (self.now + z), self.high(z) if h is None else h

    @property
    def people(self):
        """Everybody who belongs to it and is nobody of their own."""
        return self.sat + self.hidden - self.took + self.wet + len(self.sink)

    def take_in(self, n=1):
        for _ in range(n):
            if self.sat < len(self.seats):
                self.sat += 1
            else:
                self.hidden += 1

    def rows(self):
        """(groups that have sat down, groups that are gone again): what is seen."""
        most = len(self.seats) // 3
        full = min(most, -(-self.sat // 3))
        return full, full - min(full, -(-(self.sat + self.hidden - self.took) // 3))


class Ditching:
    def __init__(self, evacuation):
        self.ev, self.e = evacuation, evacuation.e
        self.reset()

    def reset(self):
        self.on = self.packing = self.done = False
        self.rafts, self.wings, self.closed, self.swimmers = [], [], [], []
        self.left = self.count = self.out = 0
        self.sunk = self.height = self.over = self.beat = 0.0           # sunk: how much higher or lower the aircraft lies than at the start
        self.kinds, self.crew = ([], []), False

    # ------------------------------------------------ the aircraft on the water
    def possible(self):
        """It drifts for ever, with the wind and the waves: that is as still as it gets."""
        e = self.e
        return e.gs < SLOW and not e.ac["engines"]

    def level(self, f):
        """The cabin floor above the water, also when it is below."""
        a, b = self.e.craft.line
        return a + b * f

    def low_wing(self):
        return self.e.craft.key not in HIGH_WING and self.e.craft.length >= 24

    def wing(self, r, share):
        """A place on the wing: (ahead, height above the water); r metres from the centre line, share of the chord behind its front edge."""
        c = self.e.craft
        le, sweep, chord, tip = c.wing_le, c.wing_shape[1], c.wing_shape[2], c.wing_shape[3]
        w = c.width / 2
        k = max(0.0, abs(r) - w) / max(1.0, c.span / 2 - w)
        f = le - sweep * k - (chord + (tip - chord) * k) * share
        return f, self.level(le - chord / 2) - (0.55 if c.width < 4.3 else 0.95) + 0.055 * max(0.0, abs(r) - w)

    def taken(self, x):
        """Would the raft lie on the wing or an engine?"""
        c = self.e.craft
        shapes = (c.hull[1:2] if self.low_wing() else []) + c.hull[3:]
        return any(geo.poly_dist((x.f + d, x.side * (x.out + 0.4 + z)), h) < 0.35 for h in shapes for z in range(0, math.ceil(x.size + AWAY) + 1) for d in (-x.half, 0, x.half))

    # ------------------------------------------------ out
    def begin(self, want):
        e, c, ev = self.e, self.e.craft, self.ev
        if e.ac.get("height") is not None:
            e.settle(e.ac)
        self.reset()
        slides = c.key not in ("AT7", "DH8", "CRJ")
        models = [m for m in ev.models if m["lanes"] == 2 and (m["sill"] > 4.7 or c.length < 45)] if c.length >= 20 else [m for m in ev.models if m["sill"] > 3 and m["lanes"] == 1]
        side, can = want["side"], []
        for door in ev.doors():
            sill = self.level(door.f)
            x = Raft(door, sill, slides and sill >= HIGH, models, ev.flat)
            why = "side" if side in ("left", "right") and x.side != (-1 if side == "left" else 1) else "under water" if x.sill < 0.1 else "wing" if self.taken(x) else None
            if why is None:
                can.append(x)
            elif why != "side":
                self.closed.append(f"{x.name}: {why}")
        if want["crew"]:
            front = max([x.f for x in can], default=0)
            can = [x for x in can if x.f > front - 3][:1]
        if c.length < 15:
            can = can[:1]
        if not can:
            e.note("No door is above the water: " + ", ".join(self.closed or ["none on that side"]), "warn")
            return False
        folk = e.vests or [g for g in e.gsx if not any(t in g["title"].upper() for t in ("PILOT", "LOADMASTER"))] or e.gsx
        self.kinds = (folk, [g for g in e.gsx if "PILOT" in g["title"].upper()] or folk)
        self.crew, n = want["crew"], e.rng.randint(2, 4) if want["crew"] else max(1, min(900, int(want["count"] or ev.seats())))
        self.on, self.height, self.rafts = True, e.ac.get("height") or 0.0, can
        self.left = self.count = n
        if not folk:
            e.note("Passengers need GSX, which was not found: only those on the rafts and in the water are seen", "warn")
        for x in can:
            x.start = e.clock + e.rng.uniform(0.0, 1.6)
            x.lanes = [{"t": 0.0, "who": None} for _ in range(x.shape["lanes"] if x.slide else 1)]
            x.obj = e.effect(x.shape["title"], e.w(x.f, x.side * x.now), e.hdg + 90 * x.side, x.sill if x.slide else x.lie, 0.0 if x.slide else 300.0)
            x.obj.pitch = x.tip
        for x in can:
            x.groups = self.room(x)
            share = n / len(can)
            x.keep = 3 * min(len(x.groups), 0 if share < 9 or self.crew else 1 if share < 25 else 2)
            self.swimmers += [q for g in x.groups[:x.keep // 3] for q in g]
        if folk and self.count > 8 and self.low_wing() and not self.crew:
            self.over_wing(side)
        e.note("Evacuation on the water" + (". Not used: " + ", ".join(self.closed) if self.closed else ""))
        return True

    def room(self, x):
        """Beside the raft, where people float: the places of each group of three, as many groups as there is room for. x.inner: how far the model stands from the outer end."""
        best, x.inner = [], 3.5
        swim = self.ev.swim
        for back in (3.5, 2.7, 4.3, 5.1, 1.9):
            out = []
            for k in range(0, len(swim), 3):
                spots = [(x.f + x.side * s, x.side * (x.base + x.size - back + z)) for z, s in swim[k:k + 3]]
                if not all(self.clear_spot(q, 0.6) for q in spots):
                    break
                out.append(spots)
            if len(out) > len(best):
                best, x.inner = out, back
        return best

    def over_wing(self, side):
        """The exits over the wings, and where people stand out there."""
        e, c = self.e, self.e.craft
        w, half = c.width / 2, c.span / 2
        for s in (-1, 1):
            if side in ("left", "right") and s != (-1 if side == "left" else 1):
                continue
            f, h = self.wing(w + 0.6, 0.38)
            if h < -0.25:                                   # under water
                continue
            x = Exit("wing " + ("left" if s < 0 else "right"), f, w, self.level(f), s)
            x.land, x.n, x.lanes, x.start, x.door = max(0.0, h), 0, [{"t": 0.0, "who": None}], e.clock + e.rng.uniform(1, 3), (f, h)
            x.spots, r = [], w + 1.3
            while r < w + (half - w) * 0.62 and len(x.spots) < ON_WING:
                for share in (0.30, 0.55) if (len(x.spots) // 2) % 2 else (0.42, 0.66):
                    q, y = self.wing(r + e.rng.uniform(-0.25, 0.25), share)
                    if y > -0.25:
                        x.spots.append((q, s * (r + e.rng.uniform(-0.2, 0.2)), max(0.0, y)))
                r += 1.0
            x.spots = x.spots[:min(ON_WING, max(2, round(self.count * 0.12)))]
            x.wet = min(IN_WATER // 2, max(1, round(self.count * 0.03))) if e.vests and h < 3.5 else 0
            self.wings.append(x)

    def clear_spot(self, q, gap=1.3):
        c = self.e.craft
        if c.clearance(q) < 1.0 or any(geo.dist(q, p) < gap for p in self.swimmers):
            return False
        return all(abs(q[0] - x.f) > x.half + 0.7 or not x.out - 1 < q[1] * x.side < x.base + x.size + 0.8 for x in self.rafts)

    def swim_from(self, x):
        """How somebody gets from the wing exit into the water: (ways on the wing, where they splash in, where they stay). None: no room."""
        e, w = self.e, self.e.craft.width / 2
        for _ in range(60):
            r = x.side * (w + e.rng.uniform(1.2, 3.2))
            edge, front = (0.05, 1) if e.rng.random() < 0.5 else (0.93, -1)
            f, h = self.wing(r, edge)
            splash = (f + front * 1.9, r)
            spot = (splash[0] + front * e.rng.uniform(0.3, 5.5), r + x.side * e.rng.uniform(-0.8, 5.0))
            if self.clear_spot(splash, 0.8) and self.clear_spot(spot) and all(self.clear_spot(geo.lerp(splash, spot, k / 5), 0.0) for k in range(1, 5)):
                self.swimmers.append(spot)
                return [(*self.wing(r, 0.5)[:1], r, max(0.0, self.wing(r, 0.5)[1])), (f, r, max(0.0, h))], splash, spot
        return None

    # ------------------------------------------------ people
    def splash(self, p):
        """Into the water beside the raft; soon one of the group there."""
        self.out += p.role == "slide"
        p.obj.dead = True
        p.exit.hit = 1.0
        p.exit.sink.append(self.e.clock + UNDER)

    def landed(self, p):
        """Out of the aircraft, on a wing or on a raft."""
        e, x = self.e, p.exit
        self.out += 1
        if p.role == "wing":
            f, r, h = p.place
            away = 90.0 * x.side + e.rng.uniform(-60, 60)
            mid = self.wing(abs(r), 0.5)
            p.aboard([(mid[0], r, max(0.0, mid[1])), (f, r, h)] if abs(f - mid[0]) > 0.3 else [(f, r, h)], "stand", away)
        elif p.role == "water":
            legs, p.splash, p.spot = p.place
            p.aboard(legs, "leap")
        elif p.role == "dip":
            s = p.place
            p.splash = x.on(1.3, s * (x.half + 1.2))[:2]
            p.aboard([x.on(1.2, 0.0), x.on(1.3, s * (x.half - 0.2))], "leap")
        elif p.seat_no is None:                 # no seat left that is seen: into the middle of the others
            p.aboard([x.on(0.9, 0.0)], "gone")
        else:
            z, s = x.seats[p.seat_no]
            p.aboard([x.on(max(0.9, z), 0.0), x.on(z, s)], "sit", 90.0 * x.side)

    def next_one(self, x, i=0):
        """Somebody for this exit, or None when nobody has to use it any more."""
        e, over = self.e, x in self.wings
        kinds = self.kinds[1] if self.crew or not over and self.left < 2 and self.count > 8 else self.kinds[0]
        kind = kinds[e.rng.randrange(len(kinds))]
        seat = place = None
        if over:
            swim = x.wet > 0 and x.n % 3 == 1 and kind.get("swim") and self.swim_from(x)
            if swim:
                x.wet, role, place = x.wet - 1, "water", swim
            elif x.spots:
                role, place = "wing", x.spots.pop(self.farthest(x))
            else:
                return None
        elif x.slide:
            role = "slide"
        elif x.keep and x.dips < x.keep and x.n % 4 == 1:
            x.dips, role, place = x.dips + 1, "dip", 1 if x.dips % 2 else -1
        else:
            role = "raft"
            if x.given < len(x.seats):
                seat, x.given = x.given, x.given + 1
        p = Afloat(self, x, i, kind, role)
        p.place, p.seat_no = place, seat
        x.n += 1
        return p

    def farthest(self, x):
        """The outer places first: nobody has to walk past the others."""
        return max(range(len(x.spots)), key=lambda i: abs(x.spots[i][1]))

    # ------------------------------------------------ the rafts
    def float_off(self, x, dt):
        """Off the door once everybody is out, down onto the water and a little away."""
        e = self.e
        if x.loose <= 0:
            if self.left or x.air < 100 or any(lane["who"] for lane in x.lanes) or any(p.exit is x and p.phase not in ("sit", "swim") for p in self.ev.folk):
                x.off = None
                return
            x.off = e.clock + e.rng.uniform(1.0, 5.0) if x.off is None else x.off
            if e.clock < x.off:
                return
        x.loose += dt
        k = min(1.0, x.loose / PUSH)
        was, x.now = x.now, max(x.now, x.out + (x.base - x.out) * k * k * (3 - 2 * k))
        for p in self.ev.folk:
            if p.exit is x and p.role == "raft" and p.phase == "sit":
                p.loc = p.loc[0], p.loc[1] + x.side * (x.now - was)
        if k >= 1:
            x.free, x.now = True, x.base

    def lay(self, x):
        """Where the slide is, and how it looks."""
        e, o = self.e, x.obj
        k = 1.0 if not x.slide else min(1.0, x.loose / FALL) ** 2
        o.pitch = x.tip * (1 - k)
        if k >= 1:
            bob = math.sin(self.beat * 1.1 + x.f)
            o.h, o.pitch = x.lie + 0.03 * bob, 0.5 * math.sin(self.beat * 0.9 + x.f)
            full, gone = x.rows()
            o.state = round(300 - x.air, 1) if x.air < 100 else round(200 + (full + 12 * gone) / 200, 3)
        elif k > 0:
            low = lambda k: x.part * sum(math.sin(math.radians(a * (1 - k) + x.tip * (1 - k)) + x.flat * k) for a in x.shape["slopes"])         # how far the outer end is below the inner one
            o.h, o.state = low(k) + (x.sill + self.sunk - low(0)) * (1 - k) + (x.lie - low(1)) * k, round(100 + 100 * k, 1)
        else:
            x.hit = max(0.0, x.hit)
            o.h, o.state = x.sill + self.sunk, round(x.air - (3.0 * x.hit if x.air >= 100 else 0.0), 1)
        o.pos, o.hdg = e.w(x.f, x.side * x.now), (e.hdg + 90 * x.side) % 360

    def float_folk(self, x):
        """Those in the water beside it."""
        e = self.e
        while x.sink and x.sink[0] <= e.clock:
            x.sink.pop(0)
            x.wet += 1
        if x.free and x.wet > x.keep and e.clock > x.climbs and x.sat + x.hidden + x.wet > 3:           # onto the raft, now that it is within reach
            n = min(3, x.wet - x.keep)
            x.wet, x.climbs = x.wet - n, e.clock + 2.2
            x.take_in(n)
        last = not self.left and not x.sink and x.loose > 0
        n = 0 if self.packing else min(len(x.groups), -(-x.wet // 3) if last else x.wet // 3)
        if n and not x.water:
            x.water = e.effect("MX Swimmers", e.pos, 0.0)
        if x.water:
            x.water.state = float(n)
            x.water.pos, x.water.hdg = e.w(x.f, x.side * (x.now + x.size - x.inner)), (e.hdg + 90 * x.side) % 360
            if not n:
                x.water.dead, x.water = True, None

    def sit_down(self, x):
        """Three beside each other have sat down: from now on they are one of the raft's groups."""
        while x.sat < len(x.seats):
            three = [p for p in self.ev.folk if p.exit is x and p.phase == "sit" and p.t >= 1 and not p.boat and p.seat_no in (x.sat, x.sat + 1, x.sat + 2)]
            if len(three) < 3:
                return
            x.sat += 3
            for p in three:
                p.obj.dead, p.phase = True, "gone"

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        self.beat += dt
        if not e.afloat or e.gs > FAST:
            self.over += dt
            if self.over > 1.0:
                e.note("The aircraft moved: the rafts are gone", "warn")
                self.ev.clear()
                return
        else:
            self.over = 0.0
        if e.ac.get("height") is not None:
            now = e.ac["height"] - self.height
            if abs(now - self.sunk) > 0.02:
                self.sunk = now
        self.ev.folk = [p for p in self.ev.folk if not p.obj.dead]
        for x in self.rafts:
            if not x.obj:
                continue
            made = x.obj.sim_id is not None or e.clock - x.start > (4.0 if e.live else 0.0)
            x.hit = max(0.0, x.hit - dt * 1.6)
            if self.packing:
                x.air = max(0.0, x.air - dt * 100 / PACK)
                self.float_folk(x)
                if x.air <= 0:
                    x.obj.dead, x.obj = True, None
                    continue
            else:
                if e.clock >= x.start and made:
                    x.air = min(100.0, x.air + dt * 100 / OUT)
                self.sit_down(x)
                self.float_off(x, dt)
                self.float_folk(x)
            self.lay(x)
        for x in self.rafts + self.wings:
            for i, lane in enumerate(x.lanes):
                self.leave_by(x, i, lane)
        if self.packing:
            for p in self.ev.folk:                  # one after the other
                if e.rng.random() < dt * 0.9:
                    p.obj.dead = True
            if not self.ev.folk and not any(x.obj for x in self.rafts):
                self.ev.reset()
        elif not self.done and not self.left and all(p.boat or p.phase in ("sit", "stand", "swim") for p in self.ev.folk) and all(x.free and not x.sink for x in self.rafts):
            self.done = True
            e.note(f"Everybody is out of the aircraft: {self.count} people")

    def leave_by(self, x, i, lane):
        e, wing = self.e, x in self.wings
        p, ready = lane["who"], e.clock >= x.start and (wing or x.air >= 100)
        pace = (2.0, 3.4) if wing else (1.25, 2.0)
        if self.packing:
            if p:
                p.obj.dead, lane["who"] = True, None
        elif not self.kinds[0]:                     # nobody to be seen on the way out
            if self.left > 0 and ready and e.clock > lane["t"] and not wing:
                lane["t"] = e.clock + e.rng.uniform(*pace)
                self.left, self.out, x.n = self.left - 1, self.out + 1, x.n + 1
                if x.slide or x.dips < x.keep and x.n % 4 == 1:
                    x.dips += not x.slide
                    x.sink.append(e.clock + UNDER)
                else:
                    x.take_in()
        elif p is None and self.left > 0 and (wing or x.air > 60):
            p = self.next_one(x, i)
            if p:
                self.left -= 1
                lane["who"] = p
                self.ev.folk.append(p)
                e.people.append(p)
        elif p and p.ready and ready and e.clock > lane["t"]:
            p.phase, lane["who"] = "door", None
            lane["t"] = e.clock + e.rng.uniform(*pace)

    def pack(self):
        self.packing, self.left = True, 0

    # ------------------------------------------------ for the others
    def objects(self):
        return [o for x in self.rafts for o in (x.obj, x.water) if o]

    def sounds(self):
        return [(f"v{x.obj.id}", "water", "water", x.obj.pos, (0.0, 0.0), 1.45) for x in self.rafts if x.obj and 0 < x.air < 92 and not self.packing]

    def snapshot(self):
        folk = self.ev.folk
        wet = sum(p.phase in ("leap", "plunge", "swim", "haul") for p in folk) + sum(x.wet + len(x.sink) for x in self.rafts)
        wing, raft = sum(p.role == "wing" and p.phase in ("legs", "stand") for p in folk), sum(x.sat + x.hidden - x.took for x in self.rafts) + sum(p.role == "raft" and p.phase == "sit" for p in folk)
        text = "Taking the rafts away" if self.packing else "The slides are filling with air" if any(x.air < 100 for x in self.rafts) else \
            f"{self.out} of {self.count} people are out" if self.left or self.out < self.count else "Everybody is out, the slides float as rafts" if not self.done else "Everybody is out, waiting for the rescue"
        more = [f"{raft} on the rafts"] * bool(raft) + [f"{wing} on the wings"] * bool(wing) + [f"{wet} in the water"] * bool(wet)
        return {"stage": "packing" if self.packing else "done" if self.done else "on", "text": text + (". " + ", ".join(more).capitalize() if more and not self.packing else ""), "out": self.out, "count": self.count,
                "water": True, "exits": [x.name for x in self.rafts], "closed": self.closed, "at": [], "rafts": len(self.rafts)}
