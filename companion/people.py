"""What the mod puts into the simulator, and people on foot."""
from __future__ import annotations

import math

import geo
import motion


class Obj:
    """One simulator object."""
    n = 0

    def __init__(self, title, pos, hdg, h=0.0, state=0.0):
        Obj.n += 1
        self.id, self.title, self.pos, self.hdg = Obj.n, title, pos, hdg
        self.lift = 0.0             # visual offset on a stair flight, separate from the route
        self.alt = None             # in the air: feet above the sea, instead of h metres above the ground
        self.ground = None          # how high the ground is where it stands, in feet: from the simulator
        self.h, self.pitch, self.bank, self.state, self.frame, self.speed = h, 0.0, 0.0, state, None, 0.0
        self.sim_id = None          # set by the driver once the sim has created it
        self.failed = False
        self.on = None              # inside a vehicle, this one: h is above the ground where that one stands
        self.fly = None             # a helicopter: h is above the ground under it ("own") or around the aircraft ("round"), smoothed over hills
        self.dead = False
        self.plane, self.livery = "", ""        # an aircraft of the simulator: which sort, see escort.py ("jet") and strangers.py
        self.rest = None            # how high that one is when it stands on its wheels, in metres: from the simulator
        self.quiet = False          # an aircraft that rolls: its engines are to be off
        self.climb = 0.0            # metres per second up, for one that flies by itself
        self.vel = None             # metres per second to the east and north: the simulator moves it by itself, and we only steer. None: put where it is to be, in every picture
        self.under = False          # an aircraft rolls over the place: not seen until it has gone by, see others.py
        self.veil = False           # ours stands for it, see far.py: this one waits deep below, so that nobody sees two (user, 2026-12-29)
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
        self.directed = False       # a synchronized scene controls this pose and position
        self.gait = motion.Gait(title, self.obj.id)
        if frames:
            self.obj.frame = float((idle or frames)[0])
        else:
            self.obj.state = stand + 10 * self.load

    def go(self, way, done=None):
        self.way, self.done = [w if len(w) > 2 else (*w, 0.0) for w in way], done
        self.gait.begin(self)

    def tick(self, dt):
        if self.directed:
            return
        if self.wait > 0:
            self.wait -= dt
            return
        o = self.obj
        pace=self.speed
        if getattr(self,"aid",None)=="limp" and self.obj.h<.08:
            pace*=.9+.27*math.sin(2*math.pi*self.gait.phase)
        budget, rotation = pace * dt, 260 * dt
        distance, step, remaining = 0., None, math.inf
        while self.way and budget > 0 and not self.hold:
            q = self.way[0]
            x, y, h = q
            dx, dy = x-o.pos[0], y-o.pos[1]
            d = math.hypot(dx, dy)
            if d < 1e-7:
                o.pos, o.h = (x, y), h
                self.way.pop(0)
                continue
            if abs(h-o.h) > .2*d:
                self.climb = .5
            rate = .55 if self.climb > 0 else 1.
            want = geo.heading(o.pos, (x, y))
            # Anticipate a corner without cutting it. One angular budget per tick.
            if len(self.way) > 1 and d < .4:
                following = self.way[1][:2]
                if geo.dist((x,y), following) > .04:
                    corner = geo.turn(want, geo.heading((x,y), following))
                    want += .48 * (1-d/.4) * corner
                    rate *= 1 - min(.4, abs(corner)/270) * (1-d/.4)
            turn = geo.turn(o.hdg, want)
            change = max(-rotation, min(rotation, turn))
            o.hdg = (o.hdg + change) % 360
            rotation -= abs(change)
            rate *= max(.28, 1 - abs(turn-change)/140)
            if self.climb <= 0:
                rate *= min(1., .48 + 1.7 * (self.gait.moved + distance))
                if len(self.way) == 1:
                    rate *= min(1., .4 + 1.55 * d)
            travel = min(d, budget * rate)
            budget = max(0., budget - travel/rate) if travel == d else 0.
            distance += travel
            self.climb -= travel
            if travel == d:
                o.pos, o.h = (x, y), h
                self.way.pop(0)
            else:
                o.pos, o.h = geo.lerp(o.pos, (x,y), travel/d), o.h + (h-o.h)*travel/d
            step = motion.contact(q, o.pos, (dx,dy)) if isinstance(q, motion.Tread) and not isinstance(self, Stretcher) else None
        if self.way and self.gait.chosen and not step:
            remaining = geo.dist(o.pos, self.way[0][:2])
            for i in range(1, len(self.way)):
                if remaining > max(1.6, self.gait.stop):
                    break
                remaining += geo.dist(self.way[i-1][:2], self.way[i][:2])
        walking = bool(self.way)
        if self.face is not None and not walking:
            turn = min(150 * dt, rotation)
            o.hdg = (o.hdg + max(-turn, min(turn, geo.turn(o.hdg, self.face)))) % 360
        self.gait.pose(self, dt, distance, step, remaining)
        if not walking and self.done:
            d, self.done = self.done, None
            d()


class Clinician(Person):
    """Face the casualty, lower into the care loop and reverse out before walking."""
    care = None

    def examine(self):
        self.care = 0.

    def withdraw(self, way):
        self.depart = way
        self.care = -16.

    def tick(self, dt):
        super().tick(dt)
        if self.care is None or self.way or self.obj.dead:
            return
        if self.care < 0:
            self.care = min(0., self.care + dt*11)
            if self.care == 0:
                self.care, self.face, self.stand = None, None, 0.
                self.go(self.depart)
                return
            frame = -self.care
        else:
            if self.care==0 and self.face is not None and abs(geo.turn(self.obj.hdg, self.face)) > 3:
                return
            self.care += dt * (10 if self.care < 16 else 5)
            frame = self.care if self.care < 16 else 16 + (self.care-16) % 24
        self.obj.state = 8 + frame / 100


class Stretcher(Person):
    """The paramedic with the stretcher. Going up or down, its wheels and the feet stay on the slope: the model bends by itself, as its state says."""
    AHEAD, WHEEL = 0.74, 0.74                        # from its middle: the front wheels and the rear ones
    FEET = ((-40, 0.58), (0, 1.38), (16, 1.70), (28, 1.86), (40, 1.86))         # degrees up, and how far behind it whoever pushes stands: as in the model, see slopes() in build/crew.py

    def __init__(self, at, hdg, speed=1.2):
        super().__init__("MX Medics", at, hdg, speed=speed)
        self.low, self.up, self.trail = self.obj.h, 0.0, [(*self.obj.pos, self.obj.h)]
        self.cruise=speed
        self.roll,self.brake=0.,1.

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
        if self.way:
            bend=abs(geo.turn(o.hdg,geo.heading(o.pos,self.way[0][:2])))
            target=self.cruise*max(.52,1-bend/150)
            self.speed+=min(dt*.8,max(-dt*1.6,target-self.speed))
        origin=o.pos
        before=o.hdg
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
        if self.load in (3,6):
            # Chairs use only level routes. Reuse the slope field for a
            # hundred axle angles and four positions of the parking brake.
            self.roll=(self.roll+geo.dist(origin,o.pos)/(.285*math.tau))%1
            self.brake=max(0.,min(1.,self.brake+dt*(-5 if self.way else 3)))
            o.state+=100*(int(self.roll*100)+100*round(3*self.brake))
            return
        o.state += 100 * (round(self.up * 5) % 400)
        # One full slope period leaves its 0..399 code and the lower gait digits intact.
        turn=geo.turn(before,o.hdg)
        if self.way and abs(turn)>max(.02,dt*7):
            o.state+=40000 if turn>0 else 80000
