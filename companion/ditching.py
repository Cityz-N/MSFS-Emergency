"""The aircraft lies on the water: slides come out at every door that is above it, and once everybody is out they come off and float as rafts.

Everything is kept in the aircraft's own coordinates (metres ahead of its reference point, metres to the right) and moves with it. Heights
count from the water, and nothing but a hull is ever put below it: the simulator lifts things onto the surface, so whoever is in the water has the
depth in the movement itself (build/actors.py). Nobody walks on the water, and on a raft people move on hands and knees. As soon as three beside each
other have sat down, they become part of the raft's own model (build/slides.py), and they are people again when a boat takes them off.

High doors: down the slide into the water at its foot, and onto the slide once it floats. Low doors: the slide fills flat on the water, people step
onto it and sit down. Then the raft is pushed away from the aircraft; the boats (rescue.py) take everybody from there."""
from __future__ import annotations

import math
from itertools import chain

import maritime_motion as motion7
import cast
import geo
from evacuation import HANDS, Evacuee, Exit

PARTS = 9                       # rigid parts of a slide
HIGH = 1.6                      # metres above the water: from here on people slide down
ON_WING, DIVERS = 12, 3         # on each wing: how many stand there, and how many jump into the water
ALONG, APART = 0.80, 1.25       # how far out along the wing they go, as a share of it, and at least how many metres there are between two rows
SEEN, MOST, SPARE = 36, 90, 6   # people who are seen in the water beside all the rafts, people who move on their own, figures kept for the next ones
OUT, PACK = 5.0, 4.0            # seconds until a slide is full of air, and until it is packed up again
FALL, PUSH, AWAY = 3.0, 8.0, 1.6        # seconds until a slide lies flat, and until it has drifted away from the door; how many metres that is
HAUL, TOUCH = 0.5, 0.08         # metres a second at which a boat's crew pull a raft to its side, and what is left between them then
UNDER = 12                      # frames into the movement "plunge": the head is under water
SLOW, FAST = 6.0, 12.0          # knots: slower than this it has come down and drifts, faster it does not lie on the water any more
CRAWL, STROKE = 0.9, 1.0        # metres a second on hands and knees, and swimming with a goal
HIGH_WING = ("AT7", "DH8", "BAE146")
CREW = ((0.55, 0.50, 12, 4), (0.55, -0.50, -15, 0), (1.0, 0.0, 0, 1), (0.1, 0.0, 30, 2))         # where the crew sits, last of all: at the end that was at the door
ON_RAFT, WET = ("crawl", "seat", "sit", "hold", "mount"), ("leap", "plunge", "swim", "climb")


def limit(x, most):
    return max(-most, min(most, x))


class Afloat(Evacuee):
    """Leaves like everybody else, then does one thing after the other: every step is a generator that goes on a little in each frame.

    phase says what can be seen: legs, stand (on a wing), leap, plunge, swim (also: stays afloat in one place), mount (from the water onto a raft), crawl, seat
    (sitting down or getting up), sit, climb (into a boat), deck, gone."""

    def __init__(self, sea, x, lane, kind, role, obj=None):
        super().__init__(sea.ev, x, lane, kind, obj)
        self.sea, self.staff, self.role = sea, kind["role"], role          # staff: "cabin", "pilot" or None; role: slide, raft, dip, wing, water: which way out
        self.loc, self.dir, self.high, self.dt, self.does = (0.0, 0.0), 0.0, 0.0, 0.0, iter(())
        self.place = self.no = self.chair = self.spot = self.boat = self.ladder = None         # no: number of the seat; chair: (out, sideways, turned to the left, way of sitting); spot: where they float
        self.count, self.busy = 1, False        # how many people they stand for; on the way from the water onto the raft
        self.wet, self.speed = 0.0, sea.e.rng.uniform(0.95, 1.3)         # seconds in the water; metres a second on foot

    def start(self, *steps):
        """From where they are now."""
        e = self.ev.e
        self.loc, self.high, self.dir = e.l(self.obj.pos), self.obj.h, geo.turn(e.hdg, self.obj.hdg)
        self.act(*steps)

    def act(self, *steps):
        self.does = chain(*steps)

    def tick(self, dt):
        e, o, x = self.ev.e, self.obj, self.exit
        if self.phase in ("in", "door", "jump", "slide", "up"):
            super().tick(dt)
            if self.phase != "up" or not x.model:
                return
            self.sea.splash(self)                           # at the foot of the slide: into the water
        self.dt = dt
        next(self.does, None)
        on_wing = self.role in ("wing", "water") and self.phase in ("legs", "stand")
        o.pitch, o.pos, o.h, o.hdg = 0.0, e.w(*self.loc), max(0.0, self.high + self.sea.sunk * on_wing), (e.hdg + self.dir) % 360

        if self.phase=="sit":
            motion7.raft(self)

    # ------------------------------------------------ steps
    def loop(self, name, fps=30):
        a, b = self.kind[name]
        f = self.obj.frame if self.obj.frame is not None and a <= self.obj.frame <= b else a
        self.obj.frame = a + (f + fps * self.dt - a) % max(1, b - a)

    def play(self, name, fps=30, phase=None, back=False, first=0):
        """A movement once, from its beginning or backwards."""
        (a, b), n = self.kind[name], first
        self.phase = phase or name
        while n < b - a:
            self.obj.frame = float(b - n if back else a + n)
            yield
            n += fps * self.dt
        self.obj.frame = float(a if back else b)

    def carried(self, ahead, high):
        """That movement has brought the body there by itself: from now on the place does it."""
        a = math.radians(self.dir)
        self.loc, self.high = (self.loc[0] + ahead * math.cos(a), self.loc[1] + ahead * math.sin(a)), high

    def move(self, to, how="crawl", phase=None):
        """To (ahead, right, height), on foot or on hands and knees."""
        self.phase, speed = phase or ("legs" if how == "walk" else "crawl"), self.speed if how == "walk" else CRAWL
        f, r, h = to
        while True:
            d, off = math.hypot(f - self.loc[0], r - self.loc[1]), 0.0
            if d > 0.05:
                off = geo.turn(self.dir, math.degrees(math.atan2(r - self.loc[1], f - self.loc[0])))
                self.dir += limit(off, 260 * self.dt)
            step = speed * self.dt * (1.0 if abs(off) < 50 else 0.15)
            self.loop(how, 30 if how == "walk" else 46)
            if d <= step:
                self.loc, self.high = (f, r), h
                return
            self.loc, self.high = geo.lerp(self.loc, (f, r), step / d), self.high + (h - self.high) * step / d
            yield

    def turn_to(self, d, how="crawl"):
        while abs(geo.turn(self.dir, d)) > 200 * self.dt:
            self.dir += limit(geo.turn(self.dir, d), 200 * self.dt)
            self.loop(how, 40)
            yield
        self.dir = d

    def in_turn(self, gate, key, seconds, facing, how=None):
        """Waits until nobody else is there, facing that way."""
        clock = self.ev.e
        while clock.clock < gate.get(key, 0.0) or abs(geo.turn(self.dir, facing)) > 6:
            off = geo.turn(self.dir, facing)
            self.dir += limit(off, 150 * self.dt)
            if how or abs(off) > 6:
                self.loop(how or "crawl", 28)
            yield
        gate[key], self.dir = clock.clock + seconds, facing

    # on a raft
    def sit_at(self, seat):
        """On hands and knees to a place there, and down. None: there is none left that is seen, so into the middle of the others."""
        x = self.exit
        if seat is None:
            yield from self.move(x.on(min(3.0, x.size * 0.35), 0.0))
            x.hidden += self.count
            self.obj.dead, self.phase = True, "gone"
            return
        self.chair, (z, s, left, sit) = seat, seat[:4]
        yield from self.move(x.on(z, s))
        yield from self.turn_to(90 * x.side - left)
        self.busy = False
        self.high += seat[5] if len(seat) > 5 else 0.0
        yield from self.play(f"sit{sit}", phase="seat")
        self.phase = "sit"

    def step_onto(self, seat):
        """Out of a low door onto the raft: down on hands and knees."""
        yield from self.play("kneel", phase="seat")
        yield from self.sit_at(seat)

    def onto_raft(self, lane, seat, rising=False):
        """From the water. rising: they are under it until now."""
        x, side = self.exit, self.exit.side
        s, ahead = x.sides[lane], self.sea.mount
        if rising:
            while not self.ready:
                yield
            yield from self.play("plunge", first=UNDER)
        self.phase = "swim"
        if self.loc[1] * side - x.now < x.size + 0.7:                   # beside it: round its corner
            yield from self.swim_to(x.on(x.size + 1.7, math.copysign(x.half + 0.9, (self.loc[0] - x.f) * side))[:2])
        yield from self.swim_to(x.on(x.size + ahead - 0.35, s)[:2])
        yield from self.in_turn(x.gate, lane, 1.1, -90.0 * side, "flail2")
        self.spot = None
        yield from self.play("mount", 42)
        self.carried(ahead, x.high(x.size - 0.35))
        yield from self.sit_at(seat)

    def leave_raft(self):
        """Up, to its outer end, and into the boat at whose side it lies. If it cannot be pulled there: through the water."""
        x, b, seat = self.exit, self.boat, self.chair
        yield from self.play(f"sit{seat[3]}", 38, "seat", back=True)
        self.high = x.high(seat[0])
        lane = min(range(len(x.sides)), key=lambda k: x.gate.get(k, 0.0))
        s, z = x.sides[lane], b.beside(x)
        yield from self.move(x.on(x.size - 0.45, s))
        if z is not None:
            yield from self.move(x.on(z, s, 0.10))
        yield from self.in_turn(x.gate, lane, 1.5 if z is not None else 0.8, 90.0 * x.side)
        if self.boat is not b:                                          # it is gone
            yield from self.sit_at(seat)
            return
        if z is not None:
            self.high = 0.0
            yield from self.assisted(b,"board",x.gate,lane)
            yield from self.on_deck(b)
            return
        yield from self.move(x.on(x.size - 0.35, s))                    # round, and backwards into the water: the way they would come up
        yield from self.turn_to(-90.0 * x.side)
        self.loc, self.high = x.on(x.size - 0.35 + self.sea.mount, s)[:2], 0.0
        yield from self.play("mount", 34, "plunge", back=True)
        self.spot = self.loc
        yield from self.to_boat(self.ev.e.rescue.swim(b, self.loc))

    # in the water
    def toward(self, to, pace, near=0.12):
        """A little further. False: there already."""
        self.wet += self.dt
        d = geo.dist(self.loc, to)
        if d <= max(near, pace * self.dt):
            return False
        self.stroke=None
        pace*=1.-.13*min(1.,self.wet/95.)
        self.loc = geo.lerp(self.loc, to, pace * self.dt / d)
        self.dir += limit(geo.turn(self.dir, math.degrees(math.atan2(to[1] - self.loc[1], to[0] - self.loc[0]))), 140 * self.dt)
        self.loop("swim", 18 + 14 * pace)
        return True

    def swim_to(self, to):
        self.phase = "swim"
        while self.toward(to, STROKE):
            yield

    def leap(self, to):
        """In an arc from where they stand, feet first."""
        start, top, t = self.loc, max(0.0, self.high + self.sea.sunk * (self.role in ("wing", "water"))), 0.0
        self.phase, fall = "leap", max(0.5, 0.46 * math.sqrt(top + 0.3))          # seconds
        self.dir = math.degrees(math.atan2(to[1] - start[1], to[0] - start[0]))
        while t < 1:
            t = min(1.0, t + self.dt / fall)
            self.loc, self.high = geo.lerp(start, to, t), top * (1 - t * t) + 0.5 * t * (1 - t)
            self.loop("idle")
            yield
        self.high = 0.0

    def dive(self, first=0):
        """Under water and up again. False: too many are there already, this one is not seen any more."""
        self.phase, self.high = "plunge", 0.0
        for _ in self.play("plunge", first=first):
            if self.obj.frame >= self.kind["plunge"][0] + UNDER and not self.spot and not self.sea.float_at(self):
                return False
            yield
        return True

    def water(self):
        """Stays afloat there, with the arms about."""
        self.phase, clock, n = "swim", self.ev.e, self.obj.id
        while True:
            if not self.toward(self.spot, 0.5, 0.3):
                self.dir += 14 * math.sin(clock.clock * 0.4 + n) * self.dt
                motion7.float_action(self)
            yield

    def splash(self, first=0):
        if (yield from self.dive(first)):
            yield from self.water()

    def to_boat(self, way):
        """way: (points, which way they face at its side, which place there that is), see Rescue.swim. Then they are pulled aboard."""
        b = self.boat
        if way and b:
            pts, facing, self.ladder = way
            self.phase, self.spot = "swim", None
            for q in pts:
                while self.boat is b and self.toward(q, STROKE):
                    yield
            if self.boat is b:
                yield from self.in_turn(b.gate, self.ladder, 2.0, facing, "flail2")
            if self.boat is b:
                yield from self.assisted(b,"climb",b.gate,self.ladder)
                yield from self.on_deck(b)
                return
        self.boat = self.ladder = None                                  # it left without them: they wait for the next one
        self.spot = self.loc
        yield from self.water()

    def assisted(self,b,clip,gate,lane):
        """Reserve the rail until the climber is safely over it."""
        self.boarding,self.requested,self.phase=clip,self.ev.e.clock,"climb"
        self.obj.frame=float(self.kind[clip][0])
        while b.men and self.ev.e.clock-self.requested<4.:
            gate[lane]=self.ev.e.clock+2.
            helper=next((m for m in b.men if m.partner is self),None)
            if helper and helper.ready and helper.does.startswith(("haul","assist")):
                f,r=geo.to_local(b.at,b.dir,(self.loc[1],self.loc[0]))
                target,heading,_,_=motion7.climb_station(helper,self,f,r)
                if geo.dist(helper.at,target)>.15 or abs(geo.turn(helper.dir,heading))>15:
                    yield
                    continue
                break
            yield
        gate[lane]=self.ev.e.clock+(self.kind[clip][1]-self.kind[clip][0])/38
        yield from self.play(clip,38,"climb")

    def on_deck(self, b):
        """Over the side: a little further, and down among the others."""
        up = self.ev.e.cast.climb
        self.carried(up["ahead"], up["deck"])
        a = math.radians(b.dir)
        yield from self.move((self.loc[0] + 0.7 * math.cos(a), self.loc[1] + 0.7 * math.sin(a), up["deck"]), phase="deck")
        b.take(self.count)
        self.obj.dead, self.phase = True, "gone"

    # on a wing
    def onto_wing(self, legs, facing):
        for q in legs:
            yield from self.move(q, "walk")
        self.phase, e = "stand", self.ev.e
        while self.high + self.sea.sunk > -0.35:
            self.dir += limit(geo.turn(self.dir, facing), 120 * self.dt)
            self.loop("wave" if e.rescue.on and int(e.clock / 5 + self.shift * 40) % 3 == 0 else "idle")
            yield
        self.spot = self.loc[0] + e.rng.uniform(-1, 1), self.loc[1] + e.rng.uniform(-1, 1)            # the wing is gone from under them
        yield from self.splash()

    def off_wing(self, legs, into, way=None):
        for q in legs:
            yield from self.move(q, "walk")
        yield from self.leap(into)
        self.spot = self.spot or self.loc
        yield from self.dive()
        yield from self.to_boat(way) if way else self.water()


class Raft(Exit):
    """A door and its slide. .now: metres from the middle of the aircraft to the raft's inner end; .rest: the same once it has drifted off."""

    def __init__(self, x, sill, slide, models, flat):
        super().__init__(x.name, x.f, x.out, sill, x.side)
        self.slide = slide
        self.shape = min(models, key=lambda m: abs(math.log(m["sill"] / max(sill, models[0]["sill"])))) if slide else models[0]
        if slide:
            self.fit([self.shape], True)
        self.flat, self.part, self.size, self.half = math.radians(flat), self.shape["part"], self.shape["part"] * PARTS, self.shape["half"]
        self.lie = self.size * math.sin(self.flat) + 0.10           # its surface at the inner end, above the water: 10 cm at the outer end
        self.land = 0.0 if slide else self.lie
        self.now, self.rest = self.out + 0.05 * (not slide), self.out + AWAY
        self.seats, self.air, self.loose, self.free, self.off = self.shape["seats"], 0.0, 0.0, False, None
        self.sides = (0.5, -0.5) if self.half > 0.8 else (0.0,)     # metres to the side where people get onto it and off it, at its outer end
        self.gate, self.crew = {}, [(z, s, left, sit) for z, s, left, sit in CREW]
        self.first = self.last = 0              # the groups of three that are part of its model: from this one up to before that one
        self.sat = self.hidden = self.under = 0         # people in those groups, on it but not seen, and in the water beside it but not seen
        self.order, self.given = list(range(len(self.seats))), 0            # who sits down where, one after the other
        self.spots, self.cap, self.keep, self.climbs = [], 0, 0, 0.0        # places in the water beside it, how many are seen there, how many stay there
        self.load = None                        # (people who want to get onto it, seats for them)
        self.boat, self.aim, self.asked = None, 0.0, 0.0        # the boat that pulls it to its side, where its inner end is then, since when
        self.opening = []                       # those who are about to be people of their own again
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
        return self.sat + self.hidden + self.under


class Ditching:
    def __init__(self, evacuation):
        self.ev, self.e = evacuation, evacuation.e
        self.spare = []
        self.reset()

    def reset(self):
        self.on = self.packing = self.done = False
        self.rafts, self.wings, self.closed = [], [], []
        self.left = self.count = self.out = 0
        self.sunk = self.height = self.over = self.beat = 0.0           # sunk: how much higher or lower the aircraft lies than at the start
        self.staff, self.crew = (0, 0), False
        self.spare = []                         # figures nobody is any more: (who, object, place); they stay under water until somebody else needs them

    @property
    def swimmers(self):
        """Where people float, or will."""
        return [p.spot for p in self.ev.folk if p.spot and not p.boat]

    @property
    def mount(self):
        return self.e.cast.mount["ahead"]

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
        """A place on the wing: (ahead, height above the water); r metres from the centre line, share of the chord behind its front edge.
        The wing starts lower below the floor of a wide aircraft, falls towards its rear edge and rises towards the tip (measured on pictures of a 747-8)."""
        c = self.e.craft
        le, sweep, chord, tip = c.wing_le, c.wing_shape[1], c.wing_shape[2], c.wing_shape[3]
        w = c.width / 2
        k = max(0.0, abs(r) - w) / max(1.0, c.span / 2 - w)
        long = chord + (tip - chord) * k
        f = le - sweep * k - long * share
        below = 0.55 if c.width < 4.3 else 0.90 + (c.width - 5.3) * 0.35
        return f, self.level(f) - below - 0.07 * long * max(0.0, share - 0.3) + 0.06 * max(0.0, abs(r) - w)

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
        models = [m for m in ev.models if m["seats"] and m["lanes"] == 2 and (m["sill"] > 4.7 or c.length < 45)] if c.length >= 20 else [m for m in ev.models if m["seats"] and m["sill"] > 3 and m["lanes"] == 1]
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
        k = e.cast
        self.kinds = {None: k.vest_folk, "cabin": k.vest_cabin, "pilot": k.vest_pilots}
        self.looks = {q["title"]: q for q in k.vest_folk}
        self.crew, n = want["crew"], e.rng.randint(2, 4) if want["crew"] else max(1, min(900, int(want["count"] or ev.seats())))
        self.staff = cast.staff(n, self.crew)
        self.on, self.height, self.rafts = True, e.ac.get("height") or 0.0, can
        self.left = self.count = n
        for x in can:
            x.start = e.clock + e.rng.uniform(0.0, 1.6)
            x.lanes = [{"t": 0.0, "who": None} for _ in range(x.shape["lanes"] if x.slide else 1)]
            x.obj = e.effect(x.shape["title"], e.w(x.f, x.side * x.now), e.hdg + 90 * x.side, x.sill if x.slide else x.lie, 0.0 if x.slide else 300.0)
            x.obj.pitch = x.tip
        for x in can:
            x.spots = self.room(x)
            x.cap = min(len(x.spots), max(3, e.most(SEEN) // len(can)))
            share = (n - sum(self.staff)) / len(can)
            x.keep = min(x.cap, 0 if share < 9 or self.crew else 3 if share < 25 else 6)
        if self.count > 8 and self.low_wing() and not self.crew:
            self.over_wing(side)
        if n >= HANDS and not self.crew:        # somebody of the crew in each doorway
            ev.man(sorted(can, key=lambda x: -x.f), self.staff, self.kinds)
        e.note("Evacuation on the water" + (". Not used: " + ", ".join(self.closed) if self.closed else ""))
        return True

    def room(self, x):
        """Beside the raft, where people float: as many places as there is room for, the nearest to its outer end first."""
        best = []
        for back in (3.5, 2.7, 4.3, 5.1, 1.9):
            out = [q for z, s in self.ev.swim for q in [(x.f + x.side * s, x.side * (x.rest + x.size - back + z))] if self.clear_spot(q, 0.6)]
            if len(out) > len(best):
                best = out
        end = x.f, x.side * (x.rest + x.size)
        return sorted(best, key=lambda q: geo.dist(q, end))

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
            x.spots = []
            much = min(ON_WING, max(2, round(self.count * 0.12)))           # spread over the whole wing, not in a bunch at the exit
            first, last = w + 1.5, w + (half - w) * ALONG
            rows = max(1, min(-(-much // 2), 1 + int((last - first) / APART)))
            for k in range(rows):
                r = first + (last - first) * (k + 0.5 * (rows == 1)) / max(1, rows - 1)
                for share in (0.28, 0.58) if k % 2 else (0.40, 0.70):
                    out = r + e.rng.uniform(-0.35, 0.35)
                    q, y = self.wing(out, share)
                    if y > -0.25 and len(x.spots) < much:
                        x.spots.append((q, s * out, y))
            x.dives = min(DIVERS, max(1, round(self.count * 0.03))) if h < 3.5 else 0
            self.wings.append(x)

    def clear_spot(self, q, gap=1.3):
        c = self.e.craft
        if c.clearance(q) < 1.0 or any(geo.dist(q, p) < gap for p in self.swimmers):
            return False
        return all(abs(q[0] - x.f) > x.half + 0.7 or not x.out - 1 < q[1] * x.side < x.rest + x.size + 0.8 for x in self.rafts)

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
                mid = self.wing(r, 0.5)
                return [(mid[0], r, mid[1]), (f, r, h)], splash, spot
        return None

    # ------------------------------------------------ people
    def splash(self, p):
        """Down the slide and into the water at its foot."""
        x = p.exit
        self.out += 1
        x.hit = 1.0
        p.start(p.splash(UNDER - 3))
        p.phase, p.loc = "plunge", (p.loc[0], p.loc[1] + 0.6 * x.side)
        p.obj.alt = None

    def float_at(self, p):
        """A place for somebody who has just gone into the water beside a raft. False: as many as can be seen are there already, so this one makes room."""
        x = p.exit
        near = [q.spot for q in self.ev.folk if q.exit is x and q.spot]
        free = [q for q in x.spots if q not in near]
        if free and (p.staff or len(near) < x.cap):
            p.spot = free[self.e.rng.randrange(min(4, len(free)))]
        elif p.staff:
            p.spot = p.loc[0] + self.e.rng.uniform(-1.5, 1.5), p.loc[1] + x.side * self.e.rng.uniform(1.0, 2.5)
        else:
            x.under += p.count
            p.phase = "gone"
            return False
        return True

    def landed(self, p):
        """Out of the aircraft, on a wing or on a raft."""
        e, x = self.e, p.exit
        self.out += 1
        if p.role == "wing":
            f, r, h = p.place
            mid = self.wing(abs(r), 0.5)
            p.start(p.onto_wing([(mid[0], r, mid[1]), (f, r, h)] if abs(f - mid[0]) > 0.3 else [(f, r, h)], 90.0 * x.side + e.rng.uniform(-60, 60)))
        elif p.role == "water":
            p.start(p.off_wing(*p.place))
        elif p.role == "dip":
            s = p.place
            p.start(p.move(x.on(1.2, 0.0), "walk"), p.move(x.on(1.3, s * (x.half - 0.2)), "walk"), p.leap(x.on(1.3, s * (x.half + 1.2))[:2]), p.splash())
        else:
            p.start(p.step_onto(p.chair))

    def borrow(self, title=None):
        """A figure that nobody is any more. Making a new one costs far more than moving one."""
        i = next((i for i, q in enumerate(self.spare) if title in (None, q[0]["title"]) and not q[1].failed), None)
        return (None, None) if i is None else self.spare.pop(i)[:2]

    def somebody(self, x, kind, role, lane=0, obj=None):
        p = Afloat(self, x, lane, kind, role, obj)
        self.ev.folk.append(p)
        self.e.people.append(p)
        return p

    def next_one(self, x, i=0):
        """Somebody for this exit, or None when nobody has to use it any more, or not yet."""
        e, over = self.e, x in self.wings
        cabin, pilots = self.staff                  # the crew leaves last, by the slides, the pilots after everybody else
        staff = "pilot" if self.left <= pilots else "cabin" if self.left <= pilots + cabin else None
        if staff and over or not staff and len(self.ev.folk) >= self.e.most(MOST):
            return None
        no = seat = place = spot = None
        if over:
            swim = x.dives > 0 and x.n % 3 == 1 and self.swim_from(x)
            if swim:
                x.dives, role, place, spot = x.dives - 1, "water", swim[:2], swim[2]
            elif x.spots:
                role, place = "wing", x.spots.pop(max(range(len(x.spots)), key=lambda i: abs(x.spots[i][1])))           # the outer places first: nobody has to walk past the others
            else:
                return None
        elif x.slide:
            role = "slide"
        elif staff:
            role, seat = "raft", x.crew.pop(0) if x.crew else None
        elif x.dips < x.keep and x.n % 4 == 1:
            x.dips, role, place = x.dips + 1, "dip", 1 if x.dips % 2 else -1
        else:
            role = "raft"
            if x.given < len(x.order):
                no, x.given = x.order[x.given], x.given + 1
                seat = x.seats[no]
        if staff:
            kind, obj = self.kinds[staff][self.left % len(self.kinds[staff])], None
        else:
            kind, obj = self.borrow(seat and seat[4])
            kind = kind or (self.looks[seat[4]] if seat else self.kinds[None][e.rng.randrange(len(self.kinds[None]))])
        p = self.somebody(x, kind, role, i, obj)
        p.place, p.no, p.chair, p.spot = place, no, seat, spot
        x.n += 1
        return p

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
        was, x.now = x.now, max(x.now, x.out + (x.rest - x.out) * k * k * (3 - 2 * k))
        for p in self.ev.folk:
            if p.exit is x and p.phase == "sit":
                p.loc = p.loc[0], p.loc[1] + x.side * (x.now - was)
        if k >= 1:
            x.free, x.now = True, x.rest

    def still(self, x):
        """Nobody on it is on the way anywhere."""
        return not any(p.exit is x and (p.phase in ("crawl", "seat", "hold", "mount", "climb") or p.busy) and not p.obj.dead for p in self.ev.folk)

    def snug(self, x, b):
        """Boat b wants raft x at its side. True: it is there, or it never will be; False: not yet."""
        c, aim = self.e.craft, abs(b.at[0]) - self.e.rescue.wide - TOUCH - x.size
        if x.boat is b and abs(x.now - x.aim) < 0.02 or aim <= x.now + 0.02:
            return True
        if abs(b.at[1] - math.cos(math.radians(b.goal["dir"])) * self.e.rescue.reach - x.f) > 0.9 or abs(math.sin(math.radians(b.goal["dir"]))) > 0.05 or aim - x.rest > 9:
            return True
        way = [(x.f + d, x.side * (aim + z)) for d in (-x.half, 0, x.half) for z in (0, x.size / 2, x.size)]
        if any(geo.poly_dist(q, h) < 0.3 for q in way for h in (c.hull[1:2] if self.low_wing() else []) + c.hull[3:]) or any(o is not x and abs(o.f - x.f) < o.half + x.half + 0.3 and o.side == x.side for o in self.rafts):
            return True
        if x.boat is not b:
            x.boat, x.aim, x.asked = b, aim, self.e.clock
            for p in self.ev.folk:              # whoever floats there makes room
                if p.phase == "swim" and p.spot and not p.boat and abs(p.loc[0] - x.f) < x.half + 0.8 and x.now < p.loc[1] * x.side < abs(b.at[0]):
                    p.spot = x.f + math.copysign(x.half + 1.2, p.loc[0] - x.f), p.loc[1]
        return False

    def haul(self, x, dt):
        """Towards the boat that wants it, and back to where it floated once that has to go."""
        b = x.boat
        if not b:
            return
        wanted = b in self.e.rescue.boats and b.phase == "there" and not b.away and not b.later and not b.plan and b.goal["raft"] is x and self.e.rescue.there(x) > 0
        to = x.aim if wanted else x.rest
        if abs(x.now - to) < 0.005:
            x.boat = b if wanted else None
            return
        between = lambda p: p.phase in WET and abs(p.loc[0] - x.f) < x.half + 0.4 and x.now + x.size - 0.5 < p.loc[1] * x.side < x.aim + x.size + 0.6
        if not self.still(x) or wanted and (abs(geo.turn(b.dir, b.goal["dir"])) > 1.0 or self.e.clock < x.asked + 25 and any(between(p) for p in self.ev.folk)):
            return
        was = x.now
        x.now += limit(to - x.now, (HAUL if wanted else 0.9) * dt * min(1.0, 0.15 + abs(to - x.now)))
        for p in self.ev.folk:
            if p.exit is x and p.phase == "sit":
                p.loc = p.loc[0], p.loc[1] + x.side * (x.now - was)

    def lay(self, x):
        """Where the slide is, and how it looks."""
        e, o = self.e, x.obj
        k = 1.0 if not x.slide else min(1.0, x.loose / FALL) ** 2
        o.pitch = x.tip * (1 - k)
        if k >= 1:
            bob = math.sin(self.beat * 1.1 + x.f)
            o.h, o.pitch = x.lie + 0.03 * bob, 0.5 * math.sin(self.beat * 0.9 + x.f)
            o.state = round(300 - x.air, 1) if x.air < 100 else round(200 + (x.last + 12 * x.first) / 200, 3)
        elif k > 0:
            low = lambda k: x.part * sum(math.sin(math.radians(a * (1 - k) + x.tip * (1 - k)) + x.flat * k) for a in x.shape["slopes"])         # how far the outer end is below the inner one
            o.h, o.state = low(k) + (x.sill + self.sunk - low(0)) * (1 - k) + (x.lie - low(1)) * k, round(100 + 100 * k, 1)
        else:
            x.hit = max(0.0, x.hit)
            o.h, o.state = x.sill + self.sunk, round(x.air - (3.0 * x.hit if x.air >= 100 else 0.0), 1)
        o.pos, o.hdg = e.w(x.f, x.side * x.now), (e.hdg + 90 * x.side) % 360

    def beside(self, x):
        """Those in the water there: (crew, all the others who are seen)."""
        wet = [p for p in self.ev.folk if p.exit is x and p.phase == "swim" and not p.busy and not p.boat]
        return [p for p in wet if p.staff], [p for p in wet if not p.staff]

    def settled(self, x):
        crew, rest = self.beside(x)
        return x.free and not x.under and not crew and len(rest) <= x.keep and not any(p.exit is x and p.busy for p in self.ev.folk)

    def climb_up(self, x):
        """From the water onto the raft, now that it floats: some at a time at its outer end, until only those are left who stay beside it."""
        e = self.e
        crew, rest = self.beside(x)
        n = len(rest) + x.under
        if not x.free or e.clock < x.climbs or not crew and n <= x.keep and not x.under or sum(p.exit is x and p.busy for p in self.ev.folk) >= 5:
            return
        x.climbs = e.clock + 0.65
        lane = int(e.clock * 10) % len(x.sides) if not x.gate else min(range(len(x.sides)), key=lambda k: (sum(p.busy == k + 1 for p in self.ev.folk if p.exit is x), k))
        if crew:                                    # they go to the far end, so they have to be first here
            return self.up(crew[0], x, lane, x.crew.pop(0) if x.crew else None)
        if n <= x.keep:                             # those who stay in the water: all of them are seen by now
            near = [q.spot for q in self.ev.folk if q.spot]
            p = self.appear(x, None, x.spots[0], 1)
            p.spot = next((q for q in x.spots if q not in near), x.spots[0])
            p.act(p.splash(UNDER))
            return
        if x.load is None:                          # the seats at the inner end first: nobody has to crawl over the others
            x.load = n - x.keep, min(n - x.keep, len(x.seats))
            x.first = x.last = -(-x.load[1] // 3)
            x.order = [3 * g + i for g in reversed(range(x.last)) for i in range(3)]
        (much, seats), k = x.load, x.given
        no = x.order[k] if k < len(x.order) else None
        seat = None if no is None else x.seats[no]
        count = max(1, (k + 1) * much // seats - k * much // seats) if k < seats else 1           # more people than seats that are seen: each of them stands for several
        x.given += 1
        p = next((p for p in rest if seat and p.obj.title == seat[4]), None)
        if p is None and x.under:
            count = min(count, x.under)
            z = x.size + self.mount + e.rng.uniform(0.6, 2.0)
            p = self.appear(x, seat and seat[4], x.on(z, x.sides[lane] + e.rng.uniform(-0.6, 0.6))[:2], count)
            p.no = no
            return self.up(p, x, lane, seat, True)
        p = p or min(rest, key=lambda p: geo.dist(p.loc, x.on(x.size + 1, 0.0)[:2]))
        more = min(count - 1, x.under)
        x.under, p.count, p.no = x.under - more, p.count + more, no
        self.up(p, x, lane, seat)

    def up(self, p, x, lane, seat, rising=False):
        p.busy = lane + 1
        p.act(p.onto_raft(lane, seat, rising))

    def appear(self, x, title, at, count):
        """Somebody comes up from under the water: until now one of those who were not seen."""
        x.under -= count
        kind, obj = self.borrow(title)
        kind = kind or self.looks.get(title) or self.kinds[None][self.e.rng.randrange(len(self.kinds[None]))]
        p = self.somebody(x, kind, "slide", 0, obj)
        p.phase, p.loc, p.high, p.dir, p.count = "plunge", at, 0.0, -90.0 * x.side, count
        p.obj.frame, p.obj.h, p.obj.pos, p.obj.alt = float(kind["plunge"][0] + UNDER), 0.0, self.e.w(*at), None
        return p

    def sit_down(self, x):
        """Three beside each other have sat down: from now on they are part of the raft's model."""
        while not self.done:
            for g in (x.last, x.first - 1):
                three = [p for p in self.ev.folk if p.exit is x and p.phase == "sit" and p.no is not None and p.no // 3 == g]
                if len(three) == 3:
                    x.first, x.last = min(x.first, g), max(x.last, g + 1)
                    x.sat += 3
                    x.hidden += sum(p.count for p in three) - 3
                    for p in three:
                        p.obj.dead, p.phase = True, "gone"
                    break
            else:
                return

    def next_off(self, x):
        """Somebody on the raft for the boat: the one furthest out, the crew last. None: not yet."""
        sits = [p for p in self.ev.folk if p.exit is x and p.phase == "sit" and not p.boat]
        folk = [p for p in sits if not p.staff]
        if len(folk) < 3 and x.first < x.last and not x.opening:            # the next three are people of their own again
            for no in range(3 * x.first, 3 * x.first + 3):
                seat = x.seats[no]
                p = self.somebody(x, self.looks[seat[4]], "raft", 0, self.borrow(seat[4])[1])
                p.no, p.chair, p.phase, p.count = no, seat, "hold", 0
                p.loc, p.high, p.dir = x.on(*seat[:2])[:2], x.high(seat[0]) + seat[5], 90 * x.side - seat[2]
                p.obj.frame, p.obj.pos, p.obj.h, p.obj.hdg = float(p.kind[f"sit{seat[3]}"][1]), self.e.w(*p.loc), p.high, (self.e.hdg + p.dir) % 360
                x.opening.append(p)
        who = folk or sits * (x.first >= x.last and not x.opening)
        if not who:
            return None
        p = max(who, key=lambda p: p.loc[1] * x.side)
        more = -(-x.hidden // (x.sat + len(sits)))                          # those who were not seen among them
        x.hidden, p.count = x.hidden - more, p.count + more
        return p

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
        for p in self.ev.folk:
            if p.phase == "gone" and not p.obj.dead:        # under water, for somebody else to use
                e.people.remove(p)
                self.spare.append((p.kind, p.obj, p.loc))
        self.ev.folk = [p for p in self.ev.folk if not p.obj.dead and p.phase != "gone"]
        for q in self.spare[SPARE:] if not (self.done or self.packing) else self.spare:
            q[1].dead = True
        self.spare = [q for q in self.spare if not q[1].dead]
        for _, o, loc in self.spare:
            o.pos = e.w(*loc)
        for x in self.rafts:
            if not x.obj:
                continue
            made = x.obj.sim_id is not None or e.clock - x.start > (4.0 if e.live else 0.0)
            x.hit = max(0.0, x.hit - dt * 1.6)
            if self.packing:
                x.air = max(0.0, x.air - dt * 100 / PACK)
                if x.air <= 0:
                    x.obj.dead, x.obj = True, None
                    continue
            else:
                if e.clock >= x.start and made:
                    x.air = min(100.0, x.air + dt * 100 / OUT)
                self.sit_down(x)
                if x.free:
                    self.haul(x, dt)
                else:
                    self.float_off(x, dt)
                self.climb_up(x)
                if x.opening and all(p.ready for p in x.opening):           # they are there: the model lets go of them
                    x.first, x.sat = x.first + 1, x.sat - 3
                    for p in x.opening:
                        p.phase, p.count = "sit", 1
                    x.opening = []
            self.lay(x)
        for x in self.rafts + self.wings:
            self.ev.attend(x, x.obj and x.air > 70)
            for i, lane in enumerate(x.lanes):
                self.leave_by(x, i, lane)
        if self.packing:
            for p in self.ev.folk:                  # one after the other
                if e.rng.random() < dt * 0.9:
                    p.obj.dead = True
            if not self.ev.folk and not any(x.obj for x in self.rafts):
                self.ev.reset()
        elif not self.done and not self.left and all(p.boat or p.phase in ("sit", "stand", "swim") for p in self.ev.folk) and all(self.settled(x) for x in self.rafts):
            self.done = True
            e.note(f"Everybody is out of the aircraft: {self.count} people")

    def leave_by(self, x, i, lane):
        e, wing = self.e, x in self.wings
        p, ready = lane["who"], e.clock >= x.start and (wing or x.air >= 100)
        pace = (2.0, 3.4) if wing else (1.25, 2.0)
        if self.packing:
            if p:
                p.obj.dead, lane["who"] = True, None
        elif p is None and self.left > 0 and (wing or x.air > 60):
            p = self.next_one(x, i)
            if p:
                self.left -= 1
                lane["who"] = p
        elif p and p.ready and ready and e.clock > lane["t"] and not (p.staff and x.mate and x.mate.leaving):
            p.phase, lane["who"] = "door", None
            lane["t"] = e.clock + e.rng.uniform(*pace)

    def pack(self):
        self.packing, self.left = True, 0

    # ------------------------------------------------ for the others
    def objects(self):
        return [x.obj for x in self.rafts if x.obj] + [q[1] for q in self.spare]

    def sounds(self):
        return [(f"v{x.obj.id}", "water", "water", x.obj.pos, (0.0, 0.0), 1.45) for x in self.rafts if x.obj and 0 < x.air < 92 and not self.packing]

    def snapshot(self):
        folk = self.ev.folk
        wet = sum(p.count for p in folk if p.phase in WET) + sum(x.under for x in self.rafts)
        wing, raft = sum(p.role == "wing" and p.phase in ("legs", "stand") for p in folk), sum(x.sat + x.hidden for x in self.rafts) + sum(p.count for p in folk if p.phase in ON_RAFT)
        text = "Taking the rafts away" if self.packing else "The slides are filling with air" if any(x.air < 100 for x in self.rafts) else \
            f"{self.out} of {self.count} people are out" if self.left or self.out < self.count else "Everybody is out, the slides float as rafts" if not self.done else "Everybody is out, waiting for the rescue"
        more = [f"{raft} on the rafts"] * bool(raft) + [f"{wing} on the wings"] * bool(wing) + [f"{wet} in the water"] * bool(wet)
        return {"stage": "packing" if self.packing else "done" if self.done else "on", "text": text + (". " + ", ".join(more).capitalize() if more and not self.packing else ""), "out": self.out, "count": self.count,
                "water": True, "exits": [x.name for x in self.rafts], "closed": self.closed, "at": [], "rafts": len(self.rafts)}
