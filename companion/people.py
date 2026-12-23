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
        self.fly = None             # a helicopter: h is above the ground under it ("own") or around the aircraft ("round"), smoothed over hills
        self.dead = False


class Person:
    """Someone on foot. Waypoints are (x, y, height above ground)."""

    def __init__(self, title, at, hdg, walk=1.0, stand=0.0, speed=1.35, frames=None, idle=None):
        self.obj = Obj(title, at[:2], hdg, at[2] if len(at) > 2 else 0.0, stand)
        self.walk, self.stand, self.speed, self.frames, self.idle = walk, stand, speed, frames, idle
        self.way, self.done, self.load, self.tilt, self.climb = [], None, 0, False, 0.0
        self.prop = False           # a thing that stands there, not somebody
        self.wait = 0.0             # seconds until anybody sees them: still inside, the door is just opening
        self.face = None            # where to look once they stand
        self.shift = (Obj.n * 37 % 9) / 20          # shifts the movement, so that two of them never walk in step; the model reads it behind the comma
        if frames:
            self.obj.frame = float((idle or frames)[0])

    def go(self, way, done=None):
        self.way, self.done = [w if len(w) > 2 else (*w, 0.0) for w in way], done

    def tick(self, dt):
        if self.wait > 0:
            self.wait -= dt
            return
        o = self.obj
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
            o.pitch = -math.degrees(math.atan(slope)) * 0.6 if self.tilt and abs(slope) > 0.2 else 0.0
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
