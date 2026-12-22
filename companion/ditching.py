"""The aircraft lies on the water: a raft at every door that is above it, people with life vests in the rafts, on the wings and in the water.

Everything is kept in the aircraft's own coordinates (metres ahead of its reference point, metres to the right) and moves with it. Heights
count from the water. The rafts are our own models (build/slides.py), the people are GSX's, with vests put on (passengers.py). Without
those they come without a vest, and nobody is in the water; without GSX only the rafts come out."""
from __future__ import annotations

import math

import geo
from evacuation import CLEAR, Evacuee, Exit

RAFT = "ME Raft 1"
LONG, HALF, DECK = 7.5, 1.55, 0.15      # of a raft: length, half its width, and how high its floor is
SEATS = [(3.05, 0.95), (3.05, -0.95), (2.35, 0.95), (2.35, -0.95), (1.65, 0.95), (1.65, -0.95), (3.45, 0.32), (3.45, -0.32), (0.98, 0.95), (0.98, -0.95)]       # (out, sideways)
IN_RAFTS, ON_WING, IN_WATER = 44, 11, 8          # seen at once: in all rafts together, on each wing, in the water. The others are under the canopies
OUT, PACK = 5.0, 4.0
HIGH_WING = ("AT7", "DH8", "BAE146")


class Afloat(Evacuee):
    """Leaves like everybody else, then: legs (walking on a wing or in a raft), sit, stand, leap, swim."""

    def __init__(self, sea, x, lane, kind, role):
        super().__init__(sea.ev, x, lane, kind)
        self.sea, self.kind, self.role = sea, kind, role
        self.loc, self.dir, self.legs, self.quick = (0.0, 0.0), 0.0, [], 1.0
        self.high, self.beat, self.wet, self.end = 0.0, self.ev.e.rng.uniform(0, 6.28), 0.0, None

    def put(self, out, h, pitch):
        super().put(out, h, pitch)
        self.obj.h = h                      # a wing may be under water

    def aboard(self, legs, end, facing=None):
        """On foot along legs [(ahead, right, height)], then `end`."""
        e = self.ev.e
        self.phase, self.legs, self.end, self.facing = "legs", list(legs), end, facing
        self.loc, self.high, self.dir, self.speed = e.l(self.obj.pos), self.obj.h, geo.turn(e.hdg, self.obj.hdg), e.rng.uniform(0.95, 1.3)

    def frame(self, span, dt, fps=30):
        a, b = span
        f = self.obj.frame if self.obj.frame is not None and a <= self.obj.frame <= b else a
        self.obj.frame = a + (f + fps * dt - a) % max(1, b - a)

    def tick(self, dt):
        e, o, k = self.ev.e, self.obj, self.kind
        if self.phase in ("in", "door", "jump", "slide", "up"):
            return super().tick(dt)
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
                if self.end == "gone":              # under the canopy
                    o.dead = True
        elif self.phase == "sit":
            self.dir += max(-400 * dt, min(400 * dt, geo.turn(self.dir, self.facing)))
            if k.get("sit"):
                a, b, seat = k["sit"]
                self.t = min(1.0, self.t + dt / 0.55)
                s = self.t * self.t * (3 - 2 * self.t)
                o.frame, h = a + (b - a) * self.t, DECK - seat * s
            else:                                   # no such pose: as they sit on a slide
                o.frame, o.pitch, h = self.stoop, -90.0, DECK + CLEAR
        elif self.phase == "stand":
            if self.facing is not None:
                self.dir += max(-120 * dt, min(120 * dt, geo.turn(self.dir, self.facing)))
            self.frame(self.idle or (self.frames[0], self.frames[0] + 1), dt)
            if h + self.sea.sunk < -0.9:            # the wing is gone from under them
                if not k.get("swim"):
                    o.dead = True
                    return
                self.phase, self.spot = "swim", (self.loc[0] + e.rng.uniform(-1, 1), self.loc[1] + e.rng.uniform(-1, 1))
        elif self.phase == "leap":
            if self.t == 0:
                self.start, self.fall = self.loc, max(0.8, 0.46 * math.sqrt(max(0.0, h + k["float"])))        # seconds
            self.t += dt / self.fall
            s, (f, r) = min(1.0, self.t), self.splash
            self.loc = (self.start[0] + (f - self.start[0]) * s, self.start[1] + (r - self.start[1]) * s)
            self.dir = math.degrees(math.atan2(r - self.start[1], f - self.start[0]))
            h = self.high * (1 - s * s) + (-k["float"] - 0.25) * s * s + 0.5 * s * (1 - s)
            self.frame(k["swim"], dt)
            if s >= 1:
                self.phase = "swim"
        elif self.phase == "swim":
            self.beat, self.wet = self.beat + dt, self.wet + dt
            f, r = self.spot
            d, go = math.hypot(f - self.loc[0], r - self.loc[1]), 0.4 * dt
            if d > 0.1:
                self.loc = (self.loc[0] + (f - self.loc[0]) * min(1.0, go / d), self.loc[1] + (r - self.loc[1]) * min(1.0, go / d))
                self.dir += max(-40 * dt, min(40 * dt, geo.turn(self.dir, math.degrees(math.atan2(r - self.loc[1], f - self.loc[0])))))
            deep = max(0.0, 1.0 - self.wet) * 0.25                 # comes up again after the jump
            self.frame(k["swim"], dt, 22)
            h = -k["float"] - deep + 0.05 * math.sin(self.beat * 1.7) + 0.02 * math.sin(self.beat * 3.1)
        if self.phase in ("legs", "stand") and self.role == "wing":
            h += self.sea.sunk
        o.pos, o.h, o.hdg = e.w(*self.loc), h, (e.hdg + self.dir) % 360


class Ditching:
    def __init__(self, evacuation):
        self.ev, self.e = evacuation, evacuation.e
        self.reset()

    def reset(self):
        self.on = self.packing = self.done = False
        self.rafts, self.wings, self.closed, self.swimmers = [], [], [], []
        self.left = self.count = self.out = 0
        self.sunk = self.height = self.over = 0.0           # how much higher or lower the aircraft lies than at the start
        self.kinds, self.crew = ([], []), False

    # ------------------------------------------------ the aircraft on the water
    def possible(self):
        e = self.e
        return e.gs < 1.5 and not e.ac["engines"]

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

    def taken(self, x, base):
        """Would the raft lie on the wing or an engine?"""
        c = self.e.craft
        shapes = (c.hull[1:2] if self.low_wing() else []) + c.hull[3:]
        return any(geo.poly_dist((x.f + d, x.side * (base + z)), h) < 0.35 for h in shapes for z in range(0, 8) for d in (-HALF, 0, HALF))

    # ------------------------------------------------ out
    def begin(self, want):
        e, c, ev = self.e, self.e.craft, self.ev
        if e.ac.get("height") is not None:
            e.settle(e.ac)
        self.reset()
        slides = c.key not in ("AT7", "DH8", "CRJ")
        side, can = want["side"], []
        for x in ev.doors():
            x.sill = self.level(x.f)
            if slides and x.sill >= 1.6:                    # it lies high: down a slide first
                x.fit(ev.models)
            x.land, x.raft, x.base = DECK, None, x.out + (x.line[-1][0] + 0.2 if x.model else 0.05)
            why = "side" if side in ("left", "right") and x.side != (-1 if side == "left" else 1) else "under water" if x.sill < 0.1 else "wing" if self.taken(x, x.base) else None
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
        self.on, self.count, self.height = True, n if folk else 0, e.ac.get("height") or 0.0
        self.left, self.rafts = self.count, can
        if not folk:
            e.note("Passengers need GSX, which was not found: only the rafts come out", "warn")
        for x in can:
            x.start, x.next, x.seats, x.n = e.clock + e.rng.uniform(0.0, 1.6), 0.0, [], 0
            x.lanes = [{"t": 0.0, "who": None}]
            if x.model:
                x.obj = e.effect(x.model["title"], e.w(x.f, x.side * x.out), e.hdg + 90 * x.side, x.sill)
                x.obj.pitch = x.tip
            x.float = e.effect(RAFT, e.w(x.f, x.side * x.base), e.hdg + 90 * x.side, 0.0)
            x.air = 0.0
        share = max(3, min(len(SEATS), IN_RAFTS // len(can)))
        for x in can:
            x.seats = list(SEATS[:share])
        if self.count > 8 and self.low_wing() and not self.crew:
            self.over_wing(side)
        for x in can:                                   # nobody can walk out on a wing: some fall out of the rafts
            x.wet = 2 if self.count > 8 and not self.wings and e.vests and not self.crew else 0
        e.note("Evacuation on the water" + (". Not used: " + ", ".join(self.closed) if self.closed else ""))
        return True

    def over_wing(self, side):
        """The exits over the wings, and where people stand out there."""
        e, c = self.e, self.e.craft
        w, half = c.width / 2, c.span / 2
        for s in (-1, 1):
            if side in ("left", "right") and s != (-1 if side == "left" else 1):
                continue
            f, h = self.wing(w + 0.6, 0.38)
            if h < -0.7:                                    # too deep under water
                continue
            x = Exit("wing " + ("left" if s < 0 else "right"), f, w, self.level(f), s)
            x.land, x.next, x.n, x.lanes, x.start, x.door = h, 0.0, 0, [{"t": 0.0, "who": None}], e.clock + e.rng.uniform(1, 3), (f, h)
            x.spots, r = [], w + 1.3
            while r < w + (half - w) * 0.62 and len(x.spots) < ON_WING:
                for share in (0.30, 0.55) if (len(x.spots) // 2) % 2 else (0.42, 0.66):
                    q, y = self.wing(r + e.rng.uniform(-0.25, 0.25), share)
                    x.spots.append((q, s * (r + e.rng.uniform(-0.2, 0.2)), y))
                r += 1.0
            x.spots = x.spots[:min(ON_WING, max(2, round(self.count * 0.12)))]
            x.wet = min(IN_WATER // 2, max(1, round(self.count * 0.03))) if e.vests else 0
            self.wings.append(x)

    def clear_spot(self, q, gap=1.3):
        c = self.e.craft
        if c.clearance(q) < 1.0 or any(geo.dist(q, p) < gap for p in self.swimmers):
            return False
        return all(abs(q[0] - x.f) > HALF + 0.7 or not x.out - 1 < q[1] * x.side < x.base + LONG + 0.8 for x in self.rafts)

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
                return [(*self.wing(r, 0.5)[:1], r, self.wing(r, 0.5)[1]), (f, r, h)], splash, spot
        return None

    def swim_off(self, x):
        """The same from a raft: over its edge."""
        e = self.e
        for _ in range(40):
            s, z = e.rng.choice((-1, 1)), e.rng.uniform(1.2, 2.8)
            at = lambda z, k: (x.f - x.side * k, x.side * (x.base + z))
            splash, spot = at(z, s * 2.5), at(z + e.rng.uniform(0, 5), s * e.rng.uniform(2.8, 7))
            if self.clear_spot(splash, 0.8) and self.clear_spot(spot) and all(self.clear_spot(geo.lerp(splash, spot, k / 5), 0.0) for k in range(1, 5)):
                self.swimmers.append(spot)
                return [(*at(z, 0.0), DECK), (*at(z, s * 0.8), DECK)], splash, spot
        return None

    # ------------------------------------------------ people
    def landed(self, p):
        """Out of the aircraft, on a wing or in a raft."""
        e, x = self.e, p.exit
        self.out += 1
        if p.role == "wing":
            f, r, h = p.place
            away = 90.0 * x.side + e.rng.uniform(-60, 60)
            mid = self.wing(abs(r), 0.5)
            p.aboard([(*mid[:1], r, mid[1]), (f, r, h)] if abs(f - mid[0]) > 0.3 else [(f, r, h)], "stand", away)
        elif p.role == "water":
            legs, p.splash, p.spot = p.place
            p.aboard(legs, "leap")
        else:
            z, side = p.place or (5.7, 0.0)
            at = lambda z, k: (x.f - x.side * k, x.side * (x.base + z), DECK)
            facing = math.degrees(math.atan2(-x.side * (abs(side) < 0.5), x.side * math.copysign(1, side) if abs(side) > 0.5 else 0.0))
            p.aboard([at(z, 0.0), at(z, side)] if p.place else [at(z, 0.0)], "sit" if p.place else "gone", facing)

    def next_one(self, x):
        """Somebody for this exit, or None when nobody has to use it any more."""
        e, over = self.e, x in self.wings
        kinds = self.kinds[1] if self.crew or not over and self.left < 2 and self.count > 8 else self.kinds[0]
        kind = kinds[e.rng.randrange(len(kinds))]
        if over:
            swim = x.wet > 0 and x.n % 3 == 1 and kind.get("swim") and self.swim_from(x)
            if swim:
                x.wet, role, place = x.wet - 1, "water", swim
            elif x.spots:
                role, place = "wing", x.spots.pop(self.farthest(x))
            else:
                return None
        else:
            free = sum(len(y.seats) for y in self.rafts)
            swim = x.wet > 0 and x.n % 4 == 1 and kind.get("swim") and self.swim_off(x)
            if swim:
                x.wet -= 1
            role, place = ("water", swim) if swim else ("raft", x.seats.pop(0) if x.seats and (x.n % 3 == 0 or self.left <= free + 2) else None)
        p = Afloat(self, x, 0.5, kind, role)
        p.place = place
        x.n += 1
        return p

    def farthest(self, x):
        """The outer places first: nobody has to walk past the others."""
        return max(range(len(x.spots)), key=lambda i: abs(x.spots[i][1]))

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if not e.afloat or e.gs > 3.0:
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
            live = [o for o in (x.obj, x.float) if o]
            made = all(o.sim_id is not None for o in live) or e.clock - x.start > (4.0 if e.live else 0.0)
            if self.packing:
                x.air = max(0.0, x.air - dt * 100 / PACK)
                if x.air <= 0:
                    for o in live:
                        o.dead = True
                    x.obj = x.float = None
                    continue
            elif e.clock >= x.start and made:
                x.air = min(100.0, x.air + dt * 100 / OUT)
            x.state = x.air
            for o in live:
                o.state, o.hdg = round(x.air, 1), (e.hdg + 90 * x.side) % 360
            x.float.pos = e.w(x.f, x.side * x.base)
            if x.obj:
                x.obj.pos, x.obj.h = e.w(x.f, x.side * x.out), x.sill + self.sunk
        for x in self.rafts + self.wings:
            lane = x.lanes[0]
            p, ready = lane["who"], e.clock >= x.start and (x in self.wings or x.air >= 100)
            if self.packing:
                if p:
                    p.obj.dead, lane["who"] = True, None
            elif p is None and self.left > 0 and (x in self.wings or x.air > 60):
                p = self.next_one(x)
                if p:
                    self.left -= 1
                    lane["who"] = p
                    self.ev.folk.append(p)
                    e.people.append(p)
            elif p and p.ready and ready and e.clock > lane["t"]:
                p.phase, lane["who"] = "door", None
                lane["t"] = e.clock + (e.rng.uniform(2.0, 3.4) if x in self.wings else e.rng.uniform(1.25, 2.0))
        if self.packing:
            for p in self.ev.folk:                  # one after the other
                if e.rng.random() < dt * 0.9:
                    p.obj.dead = True
            if not self.ev.folk and not any(x.float for x in self.rafts):
                self.ev.reset()
        elif not self.done and not self.left and all(p.phase in ("sit", "stand", "swim") for p in self.ev.folk) and all(x.air >= 100 for x in self.rafts):
            self.done = True
            if self.count:
                e.note(f"Everybody is out of the aircraft: {self.count} people")

    def pack(self):
        self.packing, self.left = True, 0

    # ------------------------------------------------ for the others
    def objects(self):
        return [o for x in self.rafts for o in (x.obj, x.float) if o]

    def sounds(self):
        return [(f"v{x.float.id}", "water", "water", x.float.pos, (0.0, 0.0), 1.45) for x in self.rafts if x.float and 0 < x.air < 92 and not self.packing]

    def snapshot(self):
        n = len(self.rafts)
        wet, wing = sum(p.phase in ("leap", "swim") for p in self.ev.folk), sum(p.role == "wing" and p.phase in ("legs", "stand") for p in self.ev.folk)
        text = "Taking the rafts away" if self.packing else "The rafts are filling with air" if any(x.air < 100 for x in self.rafts) else "The rafts are out" if not self.count else \
            f"{self.out} of {self.count} people are out" if not self.done else "Everybody is out, waiting for the rescue"
        more = [f"{wing} on the wings"] * bool(wing) + [f"{wet} in the water"] * bool(wet)
        return {"stage": "packing" if self.packing else "done" if self.done else "on", "text": text + (". " + ", ".join(more).capitalize() if more and not self.packing else ""), "out": self.out, "count": self.count,
                "water": True, "exits": [x.name for x in self.rafts], "closed": self.closed, "at": [], "rafts": n}
