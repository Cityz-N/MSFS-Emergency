"""What the mod puts into the simulator, and people on foot."""
from __future__ import annotations

import math

import geo


class Obj:
    """One simulator object."""
    n = 0

    def __init__(self, title, pos, hdg, h=0.0, state=0.0):
        Obj.n += 1
        self.id, self.title, self.pos, self.hdg = Obj.n, title, pos, hdg
        self.alt = None             # in the air: feet above the sea, instead of h metres above the ground
        self.ground = None          # how high the ground is where it stands, in feet: from the simulator
        self.h, self.pitch, self.bank, self.state, self.frame, self.speed = h, 0.0, 0.0, state, None, 0.0
        self.sim_id = None          # set by the driver once the sim has created it
        self.failed = False
        self.on = None              # inside a vehicle, this one: h is above the ground where that one stands
        self.fly = None             # a helicopter: h is above the ground under it ("own") or around the aircraft ("round"), smoothed over hills
        self.dead = False
        self.under = False          # an aircraft rolls over the place: not seen until it has gone by, see others.py
        self.ahead, self.flip = 0.0, False      # the simulator's own tug: its model's origin is that far ahead of its middle; it also drives with its other end first


class Person:
    """Someone on foot. Waypoints are (x, y, height above ground)."""

    def __init__(self, title, at, hdg, walk=1.0, stand=0.0, speed=1.35, frames=None, idle=None):
        self.obj = Obj(title, at[:2], hdg, at[2] if len(at) > 2 else 0.0, stand)
        self.walk, self.stand, self.speed, self.frames, self.idle = walk, stand, speed, frames, idle
        self.way, self.done, self.climb = [], None, 0.0
        self.load = int(title.startswith(("MX Engineer", "MX Ops")))         # what they carry; the maintenance crew has its torches in the hand by day too
        self.twin = None            # the same passenger sitting: (title, frame, where the back is, how high the seat and the head are), see Unit.take_in
        self.prop = False           # a thing that stands there, not somebody
        self.hold = False           # lets a vehicle pass, see Engine.let_pass
        self.wait = 0.0             # seconds until anybody sees them: still inside, the door is just opening
        self.face = None            # where to look once they stand
        self.shift = (Obj.n * 37 % 9) / 20          # shifts the movement, so that two of them never walk in step; the model reads it behind the comma
        if frames:
            self.obj.frame = float((idle or frames)[0])
        else:
            self.obj.state = stand + 10 * self.load

    def go(self, way, done=None):
        self.way, self.done = [w if len(w) > 2 else (*w, 0.0) for w in way], done

    def tick(self, dt):
        if self.wait > 0:
            self.wait -= dt
            return
        o = self.obj
        if self.hold and self.way and not self.frames:
            o.state = self.stand + 10 * self.load + self.shift
            return
        move = self.speed * dt
        while self.way and move > 0:
            x, y, h = self.way[0]
            d = math.hypot(x - o.pos[0], y - o.pos[1])
            slope = (h - o.h) / d if d > 0.05 else 0.0
            if d > 0.05:
                want = geo.heading(o.pos, (x, y))
                t = geo.turn(o.hdg, want)
                o.hdg = (o.hdg + max(-260 * dt, min(260 * dt, t))) % 360
            if abs(slope) > 0.2:
                self.climb = 0.5                    # metres: slower on the steps, also on the flat part of each one
            go = move * (0.55 if self.climb > 0 else 1.0)
            self.climb -= min(d, go)
            if d <= go:
                o.pos, o.h, move = (x, y), h, max(0.0, move - d)
                self.way.pop(0)
            else:
                o.pos, o.h, move = geo.lerp(o.pos, (x, y), go / d), o.h + (h - o.h) * go / d, 0
        walking = bool(self.way)
        if self.face is not None and not walking:
            o.hdg = (o.hdg + max(-150 * dt, min(150 * dt, geo.turn(o.hdg, self.face)))) % 360
        if self.frames:
            a, b = self.frames if walking else (self.idle or (self.frames[0], self.frames[0]))
            f = (o.frame if a <= (o.frame or -1) <= b else a) + 30 * dt * (0.7 if walking and o.h > 0.05 else 1)
            o.frame = a if f > b else f
        else:
            o.state = (self.walk if walking else self.stand) + 10 * self.load + (0 if self.prop else self.shift)
        if not walking and self.done:
            d, self.done = self.done, None
            d()


class Stretcher(Person):
    """The paramedic with the stretcher. Going up or down, its wheels and the feet stay on the slope: the model bends by itself, as its state says."""
    AHEAD, WHEEL = 0.74, 0.74                        # from its middle: the front wheels and the rear ones
    FEET = ((-40, 0.58), (0, 1.38), (16, 1.70), (28, 1.86), (40, 1.86))         # degrees up, and how far behind it whoever pushes stands: as in the model, see slopes() in build/crew.py

    def __init__(self, at, hdg, speed=1.2):
        super().__init__("MX Medics", at, hdg, speed=speed)
        self.low, self.up, self.trail = self.obj.h, 0.0, [(*self.obj.pos, self.obj.h)]

    def turn_round(self):
        """In the cabin it is level all around: what was behind it is ahead of it now."""
        self.low, self.up, self.trail = self.obj.h, 0.0, [(*self.obj.pos, self.obj.h)]

    def behind(self, far):
        """The height of the way that many metres back."""
        a = (*self.obj.pos, self.low)
        for q in reversed(self.trail):
            d = math.hypot(q[0] - a[0], q[1] - a[1])
            if d >= far:
                return a[2] + (q[2] - a[2]) * far / d
            a, far = q, far - d
        return a[2]

    def ahead(self, far):
        a = (*self.obj.pos, self.low)
        for q in self.way:
            d = math.hypot(q[0] - a[0], q[1] - a[1])
            if d >= far > 0:
                return a[2] + (q[2] - a[2]) * far / d
            a, far = q, far - d
        return a[2]

    def tick(self, dt):
        o = self.obj
        if math.hypot(o.pos[0] - self.trail[-1][0], o.pos[1] - self.trail[-1][1]) > 1.0:             # somewhere else now: through the door again
            self.low, self.up, self.trail = o.h, 0.0, [(*o.pos, o.h)]
        o.h = self.low
        super().tick(dt)
        if self.obj is not o or self.wait > 0:
            return
        self.low, o.pitch = o.h, 0.0
        if math.hypot(o.pos[0] - self.trail[-1][0], o.pos[1] - self.trail[-1][1]) > 0.05:
            self.trail = [*self.trail[-60:], (*o.pos, o.h)]
        far = next(a + (b - a) * (self.up - x) / (y - x) for (x, a), (y, b) in zip(self.FEET, self.FEET[1:]) if self.up <= y)
        front, feet = self.ahead(self.AHEAD), self.behind(far)
        want = max(-38.0, min(38.0, math.degrees(math.atan2(front - feet, self.AHEAD + far))))
        self.up += max(-70 * dt, min(70 * dt, want - self.up))
        k = math.tan(math.radians(self.up))
        o.h = feet + far * k
        o.h += max(0.0, self.behind(self.WHEEL) - (o.h - self.WHEEL * k)) / 2          # over the edge of the platform
        o.state += 100 * (round(self.up * 5) % 400)
