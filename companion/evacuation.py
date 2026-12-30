"""Everybody off the aircraft, now: slides at the doors, passengers who slide down, run to a safe place and are taken away by bus.

The slides are our own models (build/slides.py), and so are the cabin crew and the pilots, who leave last; the passengers are GSX's, as everywhere in
this mod, or our own where there is no GSX (cast.py)."""
from __future__ import annotations

import json
import math

import cast
import cabin_actions as cues
import evacuation_flow as flow
import doorset
import geo
import vehicle_access as access
import motion
import plainway
import retarget
from people import Person
from walkways import Field, Ground

MOST = 88                   # people outside at once; when more have to come, the one furthest away makes room for the next
AHEAD, STAY = 2.0, 2.5      # seconds somebody is behind the door before stepping out, and at least at the meeting point before making room
SEATS = 70                  # in one bus
CALM = 120.0                # seconds after the last passenger is out and the last fire is, until buses come by themselves
OUT, PACK = 4.6, 4.0        # seconds until a slide is ready, and until it is packed up again
STEP = 2.2                  # metres: a door without a slide that is higher than this is of no use
CLEAR = 0.17                # metres from the feet's axis to the back: how far a sitting person is above the slide
HANDS = 12                  # from this many people on, some help the others: the crew in the doorways, two at the foot of each slide (one where more than FEET slides are out)
FEET = 6


class Exit:
    def __init__(self, name, f, r, sill, side):
        self.name, self.f, self.out, self.sill, self.side = name, f, abs(r), sill, side
        self.model, self.tip, self.obj, self.state, self.hit = None, 0.0, None, 0.0, 0.0
        self.hangs = False
        self.lanes, self.line, self.long, self.start = [], [(0.0, 0.0), (0.9, -sill)], 0.0, 0.0
        self.land = 0.0             # height of what they step onto: a raft, a wing
        self.level, self.base = None, None      # feet above the sea: of the sill, and of the ground where the slide ends
        self.asked, self.looks = 0.0, 0         # when the simulator was asked for that, and how often
        self.mate, self.manned, self.tasks = None, False, []        # who stands in the doorway, and whether anybody does; what the first ones out do: (crew?, which side of the slide's foot they help at, None: they show the way at the meeting point)
        self.way, self.link, self.unit, self.points, self.no = None, None, None, [], None          # without slides, see plainway.py: how they leave here, over what, and why nobody can
        self.path = None            # (time, points) of the last way from here to the meeting point, in the aircraft's coordinates

    def fit(self, models, any_way=False):
        """The slide for this door height, tipped so that its foot touches the ground. any_way: also if that makes it very flat."""
        self.model = min(models, key=lambda m: abs(math.log(m["sill"] / self.sill)))
        end = self.model["line"][-1]
        t = max(-6.0, min(10.0, math.degrees((self.sill - self.model["sill"]) / end[0]))) if not any_way else \
            math.degrees(math.asin(min(1.0, max(0.1, self.sill - 0.2) / math.hypot(*end))) + math.atan2(end[1], end[0]))
        self.incline(t)

    def incline(self, t):
        c, s = math.cos(math.radians(t)), math.sin(math.radians(t))
        self.tip, self.line = t, [(z * c + y * s, y * c - z * s) for z, y in self.model["line"]]
        self.long = sum(geo.dist(a, b) for a, b in zip(self.line, self.line[1:]))
        self.hangs = self.sill + self.line[-1][1] > 0.7             # the aircraft leans: no slide reaches the ground from here

    def moved(self, f, r, h):
        """The pilot has moved this exit a little, with its slide out or before: the same slide, its foot on the ground again."""
        self.f, self.out, self.sill = self.f + f, max(0.4, self.out + r), max(0.3, self.sill + h)
        if self.level is not None:
            self.level += h * 3.28084
        if self.model:
            end = self.model["line"][-1]
            self.incline(max(-9.0, min(13.0, math.degrees((self.sill - self.model["sill"]) / end[0]))))
        self.path = None

    def measured(self, models):
        """The ground at the foot is known: another slide, longer or shorter, steeper or flatter. Too high even for the longest one, or against the
        ground: hangs."""
        self.sill = (self.level - self.base) / 3.28084
        if self.sill >= 1.6:
            self.fit(models)
        else:                                   # they step out
            self.model, self.tip, self.line, self.long = None, 0.0, [(0.0, 0.0), (0.9, -self.sill)], 0.0
            self.hangs = self.sill < 0.1

    def foot(self, s):
        """Where somebody helps at the bottom, on side s of the slide: (ahead, right), and the place they look at."""
        off = 0.53 * (len(self.lanes) > 1)
        return (self.f + s * (off + 0.74), self.side * (self.reach + 0.62)), (self.f + s * off, self.side * (self.reach + 0.30))

    @property
    def reach(self):
        """Metres from the middle of the aircraft to where people stand on the ground."""
        return self.out + self.line[-1][0]

    def at(self, s):
        """(metres out, height, slope in degrees down) at s metres along the slide."""
        for a, b in zip(self.line, self.line[1:]):
            d = geo.dist(a, b)
            if s <= d or b is self.line[-1]:
                k = max(0.0, s / d)
                return a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, math.degrees(math.atan2(a[1] - b[1], b[0] - a[0]))
            s -= d


class Evacuee(Person):
    """in: still in the cabin, behind the door. jump, slide, up: on the slide. After that an ordinary walker, who runs."""

    def __init__(self, ev, x, lane, kind, obj=None):
        """obj: a figure that is in the simulator already and is needed no more where it is. Making a new one costs far more than moving one."""
        self.ev, self.exit, self.kind, self.phase, self.t, self.s, self.v = ev, x, kind, "in", 0.0, 0.0, 0.0
        e = ev.e
        self.role = kind.get("role")            # None: a passenger; "cabin", "pilot"
        self.off = 0.0 if len(x.lanes) < 2 else (lane - 0.5) * 1.06
        super().__init__(kind["title"], (*e.w(x.f + self.off, x.side * (x.out - 1.3)), x.sill), (e.hdg + 90 * x.side) % 360, speed=e.rng.uniform(2.4, 3.2),
                         frames=kind["walk"], idle=kind.get("idle"))
        if obj:
            new, self.obj = self.obj, obj
            obj.pos, obj.hdg, obj.h, obj.pitch, obj.bank, obj.speed = new.pos, new.hdg, new.h, 0.0, 0.0, 0.0
        if x.base is not None:
            self.obj.alt = x.base + x.sill * 3.28084
        self.obj.lift = 0.
        self.stoop = float(kind.get("stoop") or kind["walk"][0])
        self.obj.frame, self.born, self.since, self.quick, self.bus = self.stoop, e.clock, 0.0, 2.0, None
        self.held, self.speaks = 0.0, False         # speaks: see chatter.py
        self.to, self.lane = None, e.rng.uniform(-1.1, 1.1)         # where to (see Evacuation.field), and how far to the side of the others
        self.order,self.pause,self.pace=ev.count-ev.left,0.,1.
        self.low,self.landing,self.wants_help="hop","rise",False
        self.slot,self.center,self.gesture=None,None,None
        self.checked=False
        self.final_signal,self.signal_time=None,0.
        self.partner,self.next_reaction=None,.65+.21*(self.order%6)
        self.post = None            # helps at the foot of the slide: on which side of it
        self.put(-1.3, x.sill, 0.0)

    @property
    def ready(self):
        """The simulator has made it. If it never says so, do not wait for ever."""
        e = self.ev.e
        return self.obj.sim_id is not None or e.clock - self.born > (3.0 if e.live else 0.2)

    def put(self, out, h, pitch):
        e, x, o = self.ev.e, self.exit, self.obj
        off = self.off
        if x.manned or x.model and len(x.lanes) > 1:            # through the doorway one behind the other, past the one who stands in it
            k = min(1.0, max(0.0, (out - 0.3) / 0.5))
            off = off * (0.35 + 0.65 * k) + 0.14 * x.manned * (1 - k)
        o.pos, o.h, o.pitch, o.hdg = e.w(x.f + off, x.side * (x.out + out)), max(0.0, h), pitch, (e.hdg + 90 * x.side) % 360
        o.alt = x.base + o.h * 3.28084 if x.base is not None else None      # above the ground at the foot of the slide, not above the ground right below

    def seat(self, s):
        """(metres out, height, pitch) with the feet s metres down the slide: leaning back, the legs along it."""
        x = self.exit
        z, y, _ = x.at(s)
        a = math.radians(x.at(max(0.0, s - 0.45))[2])
        return z + CLEAR * math.sin(a), x.sill + y + CLEAR * math.cos(a), math.degrees(a) - 90

    def over(self):
        """Over the sill: onto the slide, down with a jump, or on foot over what is connected there."""
        x, self.t = self.exit, 0.0
        if x.way not in plainway.JOINED:
            self.phase = "jump"
            return
        self.phase, self.hurry = "down", (self.speed, self.quick)
        self.speed, self.quick = plainway.EASY, 1.1
        self.obj.pitch, self.obj.alt = 0.0, None

        def done():
            if x.way == "jetway":                       # through the jetway into the terminal: safe
                self.obj.dead = True
                self.ev.out += 1
                return
            (self.speed, self.quick), self.phase, self.obj.h = self.hurry, "walk", 0.0
            self.ev.landed(self)
        self.go(x.points, done)

    def exit_pose(self, name, u):
        # Local variants share our animation phases. Unmodified GSX figures
        # can still use their own stooping clips without the optional extras.
        k = self.kind
        clip = k.get(name)
        if not clip and k.get("walks"):
            clip = k.get({"launch":"bend", "ride":"bent", "rise":"straight"}.get(name))
            if name == "hop":
                clip = k.get("bend" if u < .5 else "straight")
                u = 2*u if u < .5 else 2*u-1
        if clip:
            self.obj.frame = motion.sample(clip, u)

    def tick(self, dt):
        x = self.exit
        if self.obj.dead or self.phase=="in":
            return
        if self.phase == "door":                        # the last steps in the cabin
            if self.t>=1 and self.pause:
                self.t+=dt/self.pause
                if self.kind.get("hesitate"):
                    self.exit_pose("hesitate",self.t-1)
                if self.t>=2:
                    self.over()
                return
            self.t += dt / 0.55
            if self.kind.get("launch") or self.kind.get("walks"):
                self.obj.frame = motion.sample(self.kind.get("short") or self.frames,
                                               min(1., self.t) / (1 if self.kind.get("short") else self.kind.get("cycles", 1)))
            self.put(-1.3 * (1 - min(1.0, self.t)), x.sill, 0.0)
            if self.t>=1:
                self.t=1.
                if not self.pause:
                    self.over()
        elif self.phase == "jump":
            self.t += dt / (0.45 if x.model else max(0.45, math.sqrt(max(0.0, x.sill - x.land) / 4.9)))         # without a slide: as long as a fall takes
            k = min(1.0, self.t)
            if x.model:
                self.exit_pose("launch", k)
                z, h, p = self.seat(0.95)
                self.put(z * k, x.sill + (h - x.sill) * k * k + 0.25 * k * (1 - k), p * k)
            else:                                       # a low door: one step down
                self.exit_pose(self.low, .5*k)
                u=k*k if self.low=="hop" else flow.ease((k-.22)/.78)
                self.put(k, x.sill+(x.land-x.sill)*u,0.)
                if not self.ev.sea.on and self.t>=.45 and self.low=="hop" and not self.checked:
                    self.checked=True
                    flow.select_helper(self)
            if k >= 1:
                self.phase, self.t, self.s, self.v = ("slide" if x.model else "up"), 0.0, 0.95, 1.9
                x.hit = 1.0
        elif self.phase == "slide":
            a = math.radians(x.at(self.s)[2])
            self.v = max(1.2, min(4.6, self.v + 9.8 * (math.sin(a) - 0.33 * math.cos(a)) * dt))
            remaining=x.long-self.s
            self.s = min(x.long, self.s + self.v * dt)
            if not self.ev.sea.on and remaining>1.5>=x.long-self.s:
                flow.select_helper(self)
            self.exit_pose("ride", (self.s-.95)/max(.01, x.long-.95))
            self.put(*self.seat(self.s))
            if self.s >= x.long - 0.01:
                self.phase, self.t = "up", 0.0
        elif self.phase == "up":                        # on the feet again
            self.t+=dt/(.6 if self.landing=="rise" else 34/30)
            k=min(1.,self.t)
            if x.model:
                self.exit_pose(self.landing,k)
                z,h,p=self.seat(x.long)
                # Heel strike shares the clean rise timing. The extra frames
                # recover balance on the ground, without stretching the fall.
                contact=min(1.,k*(1 if self.landing=="rise" else 34/18))
                end=x.line[-1][0]+.75+CLEAR*.3
                pitch=1-contact if self.landing=="rise" else 1-flow.ease(contact*1.65)
                self.put(z+(end-z)*k,x.land+(h-x.land)*(1-contact)**2,p*pitch)
                if self.landing=="steady" and self.helper.partner is self:
                    flow.contact(self.helper,self,dt)
            else:
                self.exit_pose(self.low,.5+.5*k)
            if k >= 1:
                self.gait.phase = .78 if self.kind.get("run") else 0.
                self.phase, self.t = "walk", 0.0
                self.put((x.line[-1][0] + 0.75 + CLEAR * 0.3) if x.model else 1.0, x.land, 0.0)
                self.obj.alt = None                     # from here on over hill and dale
                self.ev.landed(self)
        else:
            on = bool(self.way)
            if on and self.phase != "down" and self.look(dt):
                self.gait.pose(self, dt, 0., None, math.inf, paused=True)
                return
            speed=self.speed
            if on:
                self.speed*=self.pace
            super().tick(dt)
            if self.way:
                self.speed=speed
            else:
                self.since+=dt
                if self.phase=="help":
                    self.assist(dt)
                elif self.role and self.phase=="wait":
                    self.direct()
                elif self.phase=="wait":
                    flow.reaction(self)

    def assist(self,dt):
        """At the foot of the slide: a hand for everybody who arrives, until nobody comes any more."""
        x,ev=self.exit,self.ev
        if self.partner and not ev.packing:
            flow.assist(self,dt)
            return
        if ev.packing or not ev.left and not any(p.exit is x and p.phase in ("in", "door", "jump", "slide", "up") for p in ev.folk):
            self.face = None
            return ev.run(self)

    def direct(self):
        """The crew at the meeting point: they wave the others over, and talk to them."""
        k, o = self.kind, self.obj
        if not self.ev.sea.on and cues.assembly(self):
            return
        if self.speaks or o.frame + 3 < self.idle[1]:          # once a movement is over
            return
        does = int(self.ev.e.clock / 7 + self.shift * 40) % 3
        self.idle = k["wave"] if does == 0 and self.ev.coming(self.exit.side, True) else k["talk"] if does == 1 and "talk" in k else k["idle"]

    def look(self, dt):
        """Vehicles: wait for one that drives past, walk around one that stands in the way. True: stay where you are for now."""
        o, e = self.obj, self.ev.e
        a, near = o.pos, [u for u in e.everybody() if not u.hidden and u is not self.bus and geo.dist(u.pos, o.pos) < u.spec["len"] / 2 + 8]
        self.t -= dt
        if not near:
            self.held = 0.0
            return False
        h, far = geo.heading(a, self.way[0]), geo.dist(a, self.way[0])
        b = geo.step(a, h, min(5.0, far))
        for u in near:
            ends = [geo.step(u.pos, u.hdg, d * (u.spec["len"] / 2 - 0.6)) for d in (-1, 1)]
            now = geo.seg_point(a, *ends)[0]
            if u.v >= 0.6 and now > 1.3 and any(geo.seg_point(geo.step(a, h, min(d, far)), *ends)[0] < min(2.3, now) for d in (0.8, 1.6, 2.6)):
                return True
            if self.phase == "away" and u.v < 0.6 and geo.dist(self.way[-1][:2], u.pos) < u.spec["len"] / 2 + 2:       # somebody stands where this one was going: far enough
                o.dead = True
                return True
            if u.v < 0.6 and self.t <= 0 and any(geo.seg_point(geo.lerp(a, b, k / 5), *ends)[0] < min(1.7, now - 0.05) for k in range(1, 6)):
                self.way = [(*p, 0.0) for p in self.ev.way(a, self.to, self.way[-1][:2], self.lane)]
                self.t = 1.5
                h, far = geo.heading(a, self.way[0]), geo.dist(a, self.way[0])
            if u.v < 0.6 and now > 1.2 and self.held < 6 and any(geo.seg_point(geo.step(a, h, min(d, far)), *ends)[0] < min(1.25, now) for d in (0.5, 1.0)):
                self.held += dt                        # it has only just stopped, and the way round it is not known yet
                self.t = min(self.t, 0.4)
                return True
        self.held = max(0.0, self.held - dt * 0.2)
        return False


class Mate(Person):
    """One of the crew in the doorway, beside those who jump: a hand on every back. Goes in again when only the crew is left, who leave last."""
    BESIDE, INSIDE = 0.46, -1.5

    def __init__(self, ev, x, kind, out=0.0):
        """out: how far they stand outside the sill."""
        self.ev, self.exit, self.kind, self.z, self.out, self.leaving = ev, x, kind, self.INSIDE, out, False
        super().__init__(kind["title"], (*ev.e.w(x.f - self.BESIDE, x.side * (x.out + self.INSIDE)), x.sill), ev.e.hdg + 90 * x.side, frames=kind["walk"], idle=kind["ready"])
        self.elapsed,self.checked,self.cue=0.,False,None
        self.redirect=getattr(x,"redirect",False)
        self.tick(0.0)

    def tick(self, dt):
        e, x, o, k = self.ev.e, self.exit, self.obj, self.kind
        far = (self.INSIDE if self.leaving else self.out) - self.z
        self.z += max(-1.4 * dt, min(1.4 * dt, far))
        h = x.sill + (self.ev.sea.sunk if self.ev.sea.on else 0.0)
        o.pos, o.h = e.w(x.f - self.BESIDE, x.side * (x.out + self.z)), max(0.0, h)
        o.alt = x.base + o.h * 3.28084 if x.base is not None else None
        going = abs(far) > 0.02
        if self.leaving and not going:
            o.dead, x.mate = True, None
            return
        if going:
            want = e.hdg + 90 * x.side + 180 * self.leaving
        else:
            want = e.hdg + 48 * x.side              # half to those who come, half to the slide
            if any(p.exit is x and p.phase in ("door", "jump") for p in self.ev.folk) and self.idle == k["ready"]:
                self.idle = k["usher"]
            elif self.idle == k["usher"] and o.frame + 2 >= self.idle[1]:
                self.idle = k["ready"]
        o.hdg = (o.hdg + max(-260 * dt, min(260 * dt, geo.turn(o.hdg, want)))) % 360
        if not going and not self.ev.sea.on:
            if cues.check_exit(self,dt):
                return
            if self.cue:
                self.elapsed+=dt
                if cues.play(self,self.cue,self.elapsed):
                    return
                self.cue=None
            self.idle=k["ready"]
        a, b = self.frames if going else self.idle
        f = (o.frame if a <= (o.frame or -1) <= b else a) + 30 * dt
        o.frame = a if f > b else f


class Evacuation:
    def __init__(self, engine, data):
        self.e = engine
        made = json.loads((data / "slides.json").read_text(encoding="utf-8"))
        self.models, self.flat, self.swim = made["models"], made["flat"], made["swim"]          # the last two: as rafts, see ditching.py
        self.sea = None             # the same on the water, see ditching.py
        self.reset()

    def aside(self, u):
        """Somebody stands in front of vehicle u and it cannot go: those near its path take a few steps to the side."""
        e = self.e
        if e.clock < self.asked.get(u.obj.id, 0.0):
            return
        self.asked[u.obj.id] = e.clock + 2.5
        path = [u.path.at(u.s + z) for z in range(-2, 19, 2)]
        for p in self.folk:
            if p.obj.dead or p.way or p.phase not in ("wait", "away", "walk") or geo.dist(p.obj.pos, u.pos) > 24:
                continue
            q = p.obj.pos
            k = min(range(len(path) - 1), key=lambda k: geo.seg_point(q, path[k], path[k + 1])[0])
            d = geo.seg_point(q, path[k], path[k + 1])[0]
            if d >= 3.0:
                continue
            h = geo.heading(path[k], path[k + 1])
            right = geo.to_local(path[k], h, q)[1]
            for s in ((1, -1) if right > 0 else (-1, 1)):
                to = geo.step(q, h + 90 * s, 3.4 + e.rng.uniform(0, 0.8) - right * s)
                if e.craft.clearance(e.l(to)) > 1.5 and all(x is u or x.hidden or geo.dist(x.pos, to) > x.spec["len"] / 2 + 1 for x in e.units):
                    p.way = [(*to, 0.0)]
                    break

    def reset(self):
        self.check_at=0.
        self.asked = {}             # vehicle: when to ask people to step aside again
        if self.sea:
            self.sea.reset()
        self.wait = None            # asked for, but the aircraft still moves or its engines run
        self.on, self.probing = False, []       # probing: doors whose slide is still looking for the ground
        self.exits, self.folk, self.spots, self.loads, self.closed = [], [], {}, {}, []
        self.room, self.paced = MOST, 0.0                   # how many may be outside at once, and when that was last looked at, see crowd()
        self.left = self.count = self.out = 0
        self.packing, self.event, self.warned, self.next_bus, self.done, self.staff, self.bused = False, None, False, 0.0, False, (0, 0), False
        self.beat, self.feet = 1.5, 0           # feet: how many help at the bottom
        self.calm, self.sent = None, None       # since when nothing is dangerous any more; the buses that came by themselves
        self.smoke = False          # thick smoke on board: the doors where it is stay shut
        self.quiet = None           # while engines run: tells whether a door is far enough from them
        self.ground, self.fields, self.lines, self.look_bus = None, {}, [], 0.0         # the map for people on foot, its goals, and the ways they take now

    # ------------------------------------------------ orders
    def possible(self):
        e = self.e
        if e.afloat:
            return self.sea.possible()
        return bool(e.airport and e.stopped and e.still > 1.5 and (not e.ac["engines"] or self.wait and self.wait.get("rear")))

    def order(self, side="auto", count=None, crew=False, event=None, rear=False, bare=False):
        """side: auto (away from the fire), both, left, right. count: how many people; None: as many as fit in. crew: a freighter.
        rear: an engine cannot be shut down, so they leave at the end of the aircraft that is away from the engines, all the same.
        bare: without slides, see plainway.py."""
        e = self.e
        if self.on or not e.ac:
            return False
        if not e.ac["ground"] and not e.afloat and event is None:
            e.note("Only on the ground", "warn")
            return False
        if bare and e.afloat:
            e.note("On the water the slides are the rafts: they are needed", "warn")
            return False
        self.wait = {"bare": bool(bare), "side": side if side in ("auto", "both", "left", "right") else "auto", "count": count, "crew": crew, "event": event, "rear": rear}
        if self.possible():
            return self.begin()
        e.note(("Evacuation: people leave as soon as the " if bare else "Evacuation: the slides come out as soon as the ") + ("engines are off" if e.afloat and e.stopped else "aircraft stands still" + (" and the engines are off" if not rear else "")), "warn")
        return True

    def cannot_stop(self):
        """The engines cannot be shut down: nobody waits for that any longer."""
        if self.wait and not self.e.afloat:
            self.wait["rear"] = True

    def pack(self):
        """Slides in again; who is still waiting outside walks away."""
        self.wait = None
        if self.on and not self.packing:
            self.packing, self.left = True, 0
            if self.sea.on:
                self.sea.pack()

    def clear(self):
        for o in self.objects():
            o.dead = True
        for p in self.folk + [x.mate for x in self.exits + (self.sea.rafts if self.sea else []) if x.mate and not isinstance(x.mate, tuple)]:          # (a tuple: not there yet)
            p.obj.dead = True
        self.reset()

    def over(self, n):
        if self.wait and self.wait["event"] == n:
            self.wait = None

    # ------------------------------------------------ the doors
    def shift(self, name):
        """(forward, outwards, up): how far the pilot has moved the slides of this aircraft, all of them and the ones at this door ("front left": "front")."""
        t = self.e.slide_spots()
        return tuple(sum(t.get(k, {}).get(a, 0.0) for k in ("all", name.rsplit(" ", 1)[0])) for a in "frh")

    def move(self, f=0.0, r=0.0, h=0.0, door="all"):
        """Slides that are out follow at once."""
        for x in self.exits if self.on and not self.sea.on and not self.probing else ():
            if door in ("all", x.name.rsplit(" ", 1)[0]):
                x.moved(f, r, h)
                if x.obj:
                    x.obj.h, x.obj.pitch = x.sill, x.tip
                    if x.obj.alt is not None and x.level is not None:
                        x.obj.alt = x.level

    def names(self):
        """The doors by their names, one for both sides, front to back."""
        out = []
        for x in sorted(self.doors(), key=lambda x: -x.f):
            n = x.name.rsplit(" ", 1)[0]
            if n not in out:
                out.append(n)
        return out

    def smoky(self):
        """The doors that stay shut because of thick smoke, by their names for both sides; [] as well if it is at all of them."""
        if not self.e.ac or not self.e.fires.thick():
            return []
        out = {n: self.e.fires.smoky(x.f) for x in self.doors() for n in [x.name.rsplit(" ", 1)[0]]}
        return [] if all(out.values()) else [n for n, x in out.items() if x]

    def doors(self):
        """Every passenger door on both sides, front to back, as the pilot wants them: see doorset.py."""
        c, out = self.e.craft, []
        for name, s, f, r, sill in doorset.every(c):
            x = Exit(f"{name} {'left' if s < 0 else 'right'}", f, max(r, c.width * 0.42), max(0.3, sill), s)
            x.moved(*self.shift(x.name))
            out.append(x)
        return out

    def slides(self):
        """Has this aircraft any?"""
        c = self.e.craft
        return (c.normal[1] if c.normal else c.sill) >= 1.6 and c.key not in ("AT7", "DH8", "CRJ") and not c.light

    def over_wing(self, x):
        """Would the slide of this door end on the wing, or against an engine? Then it has none, and the door stays shut."""
        c, a, b = self.e.craft, (x.f, x.side * (x.out + 0.8)), (x.f, x.side * (x.reach + 2.5))
        n = max(2, int(geo.dist(a, b)))
        return any(geo.poly_dist((q[0] + d, q[1]), h) < 0.4 for q in (geo.lerp(a, b, i / n) for i in range(n + 1)) for h in ([] if c.light else [c.hull[1], *c.hull[3:]]) for d in (-0.9, 0.9))

    def blocked(self, x, side):
        """Why this door cannot be used, or None."""
        e, c = self.e, self.e.craft
        if x.no:
            return x.no
        if side != "both" and x.way not in plainway.JOINED and x.side != (-1 if side == "left" else 1):
            return "side"
        if x.hangs:
            return "too high"
        if self.quiet and not self.quiet(x):
            return "engines running"
        if self.smoke and e.fires.smoky(x.f):
            return "smoke"
        a, b = (x.f, x.side * (x.out + 0.8)), (x.f, x.side * (x.reach + 2.5))
        for f in e.fires.outside():
            if f.out is None and f.kind == "flames":
                p = e.l(e.fires.place(f)[0])
                if geo.seg_point(p, a, b)[0] < f.size / 2 + 6:
                    return "fire"
        if x.way in plainway.JOINED:            # it is in use already: nothing else can be in its way
            return None
        if self.over_wing(x):
            return "wing"
        st = e.at_stand()
        if st and getattr(st, "jetway", False) and x.side < 0 and x.f > c.boarding_door()[0] - 1.5:
            return "jetway"
        for u in e.units:
            if self.fixed(u) and geo.seg_point(e.l(e.place_of(u)), a, b)[0] < 4.5:
                return "vehicle"
        return None

    def fixed(self, u):
        """Vehicles that are needed where they stand."""
        e = self.e
        return not u.hidden and (self.holds(u) or u.kind == "stairs" and not u.moving or e.busy(u) or u in e.hoses.values())

    def holds(self, u):
        """People leave over these stairs: they stay where they are."""
        return self.on and not self.packing and any(x.unit is u for x in self.exits)

    def side_of_fire(self):
        """The side to leave by, when it burns on one side only."""
        e = self.e
        sides = {math.copysign(1, r) for f in e.fires.outside() if f.out is None for r in [e.l(e.fires.place(f)[0])[1]] if abs(r) > 1.2}
        return "both" if len(sides) != 1 else "right" if sides == {-1.0} else "left"

    def seats(self):
        """About how many people such an aircraft carries."""
        c = self.e.craft
        if c.light:
            return 3 if c.length < 13 else 6 if c.length < 16 else 9 if c.length < 20 else 12
        row = next(n for w, n in ((2.0, 2), (3.2, 4), (4.3, 6), (5.3, 7), (5.9, 8), (6.9, 10), (99, 14)) if c.width < w)
        return max(3, round((c.length - 10) * row * (0.92 if row < 7 else 0.55)))

    def away_from_engines(self, every):
        """Which doors are left while engines run: the last ones on both sides, or the first ones where the engines are at the back. If only the engines
        of one side run, the other side alone. Returned is what tells whether a door is one of them."""
        c = self.e.craft
        back = bool(c.engines) and all(q[0] < c.wing_te for q in c.engines)
        ends = {s: (max if back else min)((x.f for x in every if x.side == s), default=0.0) for s in (-1, 1)}
        on = self.e.ac.get("running") or ()
        sides = {math.copysign(1, q[1]) for q, runs in zip(c.engines, on) if runs and abs(q[1]) > 1.0}
        return lambda x: abs(x.f - ends[x.side]) < 2.5 and not (len(sides) == 1 and x.side in sides)

    # ------------------------------------------------ out
    def begin(self):
        e, c, w = self.e, self.e.craft, self.wait
        self.wait = None
        if e.afloat:
            self.on = self.sea.begin(w)
            self.event = w["event"] if self.on else None
            return self.on
        if e.ac.get("height") is not None:              # every slide at the sill as high as it is right now
            e.settle(e.ac)
        side = self.side_of_fire() if w["side"] == "auto" else w["side"]
        every = self.doors()
        slides, bare = self.slides() and not w.get("bare"), bool(w.get("bare"))
        for x in every:
            if slides and x.sill >= 1.6:            # on its belly some are so low that people just step out
                x.fit(self.models)
            elif not slides and c.down and not bare:
                x.hangs = x.sill > STEP         # no slides on this type, and the aircraft leans
        for prepare in plainway.tiers(e, every) if bare else (None,):
            if prepare:
                prepare()
            for self.smoke in (True, False) if e.fires.thick() else (False,):          # through the smoke only if there is no other way
                self.quiet = self.away_from_engines(every) if e.ac["engines"] or w.get("rear") else None        # "rear" holds even if they have stopped by now: that is what everybody was told
                why = {x.name: self.blocked(x, side) for x in every}
                if self.quiet and all(why.values()):        # no way there: the end of the aircraft counts for less than getting out, but nobody goes past an intake
                    self.quiet = lambda x: not e.engine_zone((x.f, x.side * x.reach), True)
                    why = {x.name: self.blocked(x, "both" if w["side"] == "auto" else side) for x in every}
                if w["side"] == "auto" and side != "both" and all(why.values()):        # better past the fire than not at all
                    why = {x.name: self.blocked(x, "both") for x in every}
                can = [x for x in every if not why[x.name]]
                if w["crew"] and not bare:                               # a freighter has a slide at its front doors only
                    front = max(x.f for x in every)
                    can = [x for x in can if x.f > front - 3][:1]
                if can:
                    break
            if can:
                break
        self.closed = [f"{n}: {r}" for n, r in why.items() if r and r not in ("side", "nothing connected")]
        for x in every if any(r == "too high" for r in why.values()) else ():          # what counts is how it looks where the slide ends
            x.level = e.over_sea(x.f, x.side * x.out, x.sill)
            if x.level is not None and why[x.name] == "too high" and not w["crew"]:
                x.hangs = False
                if not self.blocked(x, side):
                    can.append(x)
                    self.closed.remove(f"{x.name}: too high")
        self.rejected=[x for x in every if why[x.name] and why[x.name]!="side"]
        self.order_, self.probing = w, []
        for x in can:
            x.level = e.over_sea(x.f, x.side * x.out, x.sill)
            if x.level is not None and (x.model or slides):
                if not x.model:
                    x.fit(self.models)
                x.obj = e.effect(x.model["title"], e.w(x.f, x.side * x.reach), e.hdg + 90 * x.side, -30.0)        # out of sight below the ground, where its foot will be
                x.asked = e.clock
                self.probing.append(x)
        if self.probing:
            self.on, self.packing, self.done, self.exits, self.event = True, False, False, can, w["event"]
            return True
        return self.open(can)

    def probe(self):
        """The slides look how high the ground is where they will end. Twice, if that makes them a good deal longer or shorter."""
        e = self.e
        for x in list(self.probing):
            wait = e.clock - x.asked
            if x.obj.ground is None and wait < 3.5 or x.looks and wait < 1.6:
                continue
            if x.obj.ground is None:            # it does not say: as if the ground was level
                x.level = None
            else:
                was, x.base = x.reach, x.obj.ground
                x.measured(self.models)
                if x.model and not x.hangs and abs(x.reach - was) > 1.0 and not x.looks:
                    x.obj.pos, x.asked, x.looks = e.w(x.f, x.side * x.reach), e.clock, 1
                    continue
            self.probing.remove(x)
        if not self.probing:
            high = [x for x in self.exits if x.hangs]
            self.closed += [f"{x.name}: " + ("too high above the ground here" if x.sill > 1 else "against the ground") for x in high]
            can = [x for x in self.exits if not x.hangs]
            for x in [x for x in can if x.model and self.blocked(x, "both") == "wing"]:           # a longer one than was thought
                can.remove(x)
                self.closed.append(f"{x.name}: wing")
            for x in self.exits:
                if x not in can:
                    x.obj = None
            self.on, self.exits = False, []
            self.open(can)

    def open(self, can):
        """Out with the slides at these doors."""
        e, c, w = self.e, self.e.craft, self.order_
        if not can:
            e.note("No door can be used for an evacuation: " + ", ".join(self.closed or ["nothing is connected and the doors are too high to jump: use the slides" if w.get("bare") else "none on that side"]), "warn")
            return False
        folk = [g for g in e.gsx if g.get("stoop") and not (g.get("staff") or g.get("trolley"))
                and not any(t in g["title"].upper() for t in ("PILOT", "LOADMASTER"))] or e.cast.folk
        self.kinds = {None: retarget.choose(folk), "cabin": e.cast.cabin, "pilot": e.cast.pilots}
        n = e.rng.randint(2, 4) if w["crew"] else max(1, min(900, int(w["count"] or self.seats())))
        self.on, self.packing, self.done, self.exits = True, False, False, can
        self.count = self.left = n
        self.staff = cast.staff(n, w["crew"])
        self.out, self.event = 0, w["event"]
        e.news.ordered()
        for x in can:
            x.start = e.clock + e.rng.uniform(0.0, 1.6)
            x.lanes = [{"t": 0.0, "who": None} for _ in range(x.model["lanes"] if x.model else 1)]
            if x.model:
                if not x.obj or x.obj.title != x.model["title"]:
                    x.obj = e.effect(x.model["title"], e.w(x.f, x.side * x.out), e.hdg + 90 * x.side, x.sill)
                x.obj.pos, x.obj.h, x.obj.alt, x.obj.pitch = e.w(x.f, x.side * x.out), x.sill, x.level if x.base is not None else None, x.tip
            else:
                x.obj = None
        self.ground = Ground(c)
        self.spots = {s: {"at": self.meeting(s), "n": 0} for s in {x.side for x in can if x.way != "jetway"}}
        self.share_work()
        stations=[x for x in can if x.manned]
        for x in can:
            x.redirect=False
        for door in getattr(self,"rejected",[]):
            if stations and door not in can:
                min(stations,key=lambda x:abs(x.f-door.f)).redirect=True
        for x in can:
            self.path_of(x)
        self.set_pace()
        self.make_room()
        slides = any(x.model for x in can)
        how = " and ".join(sorted({plainway.WORDS[x.way] for x in can if x.way}))
        e.note("Evacuation" + (f" without slides: {how}" if how else "" if slides else ": no slides on this aircraft, they step out" if c.light else ": the doors are low, no slides needed") + (". Not used: " + ", ".join(self.closed) if self.closed else ""))
        return True

    def share_work(self):
        """What the crew and the first passengers do. One of the cabin crew on each side goes early and shows the others where to go; one stands in every
        doorway, the pilots at the front; two people help at the foot of each slide, some of them crew if there are enough."""
        x_ = sorted(self.exits, key=lambda x: -x.f)
        cabin, pilots = self.staff
        guides = sorted(self.spots)[:max(0, cabin - 1)]
        for s in guides:
            next(x for x in x_ if x.side == s and x.way != "jetway").tasks.append((True, None))
        cabin -= len(guides)
        low = [x for x in x_ if x.model or x.sill >= 0.9 and x.way not in plainway.JOINED]
        if self.count >= HANDS and not self.order_["crew"]:
            doors = self.man([x for x in x_ if x.model], (cabin, pilots), self.kinds)
            spare = max(0, min(cabin, cabin + pilots - doors))
            some = max(0, self.left - cabin - pilots - len(guides)) // 4            # not more than a quarter of the passengers
            for s in (1, -1)[:2 if len(low) <= FEET else 1]:
                for x in low[::-1]:
                    staff = s > 0 and spare > 0 and self.e.rng.random() < 0.8
                    if staff or some > 0:
                        x.tasks.append((staff, s))
                        spare, cabin, some = spare - staff, cabin - staff, some - (not staff)
        self.feet = sum(t[1] is not None for x in x_ for t in x.tasks)
        self.staff = cabin, pilots

    def man(self, doors, staff, kinds):
        """Somebody of the crew into each of these doorways, as far as there are enough. How many it are."""
        cabin, pilots = staff
        n = min(len(doors), cabin + pilots)
        first = min(pilots, max(n - cabin, n > 2))
        for i, x in enumerate(doors[:n]):
            who = kinds["pilot" if i < first else "cabin"]
            x.manned = True
            x.mate = (who[i % len(who)], 0.0 if x.model else -0.25)           # they come once the slide is there: see tick()
        return n

    def attend(self, x, there):
        """The one in the doorway: comes, and goes in again."""
        if isinstance(x.mate, tuple):
            if self.packing or self.sea.on and self.sea.packing:
                x.mate = None
            elif there:
                x.mate = Mate(self, x, *x.mate)
                self.e.people.append(x.mate)
        elif x.mate:
            left, staff, over = (self.sea.left, self.sea.staff, self.sea.packing) if self.sea.on else (self.left, self.staff, self.packing)
            x.mate.leaving = over or left <= sum(staff)

    def crowd(self):
        """How many people may be outside at once: all aircraft that are evacuated now share what the simulator can show, each by how many it has on board. Who is finished only counts with those
        who still stand there."""
        rest, others = MOST, 0
        for f in self.e.fellows:
            v = f.evac
            if v.on and not v.done:
                others += v.count
            elif v.on:
                rest -= len(v.folk)
        return max(20, int(rest * self.count / max(1, self.count + others)))

    def set_pace(self, again=False):
        """again: another aircraft has begun or finished meanwhile, so that there is less or more room. One steady stream from the first to the last. All lanes of all slides take turns, no faster than those who are in safety can make room."""
        lanes = sorted(((i, n, lane) for n, x in enumerate(self.exits) for i, lane in enumerate(x.lanes)), key=lambda q: q[:2])
        self.beat, self.room = 1.5, self.crowd()            # seconds from one to the next on each lane
        if self.count > self.room:
            run = [sum(geo.dist(a, b) for a, b in zip(w, w[1:])) / 2.7 for w in map(self.path_of, self.exits)]
            self.beat = max(self.beat, len(lanes) * (AHEAD + 4.5 + sum(run) / len(run) + STAY) / max(4, self.room - 3 - self.feet))
        if again:
            return
        first = max(x.start for x in self.exits) + (OUT if any(x.model for x in self.exits) else 0.0) + 0.3
        for k, (_, _, lane) in enumerate(lanes):
            lane["t"] = first + k * self.beat / len(lanes)

    def furthest(self):
        """Who makes room for the next one: of the passengers in safety the one furthest from the aircraft. Nobody there yet: whoever has run far enough. The crew stays."""
        e = self.e
        folk = [p for p in self.folk if not p.role]
        safe = [p for p in folk if p.phase in ("wait", "away")] or [p for p in folk if p.phase == "run" and e.craft.clearance(e.l(p.obj.pos)) > 22]
        return max(safe, key=lambda p: geo.dist(p.obj.pos, e.pos), default=None)

    def next_one(self, x, lane):
        """Somebody new behind this door. None: too many outside, and nobody of them far enough away."""
        e, old = self.e, None
        if len(self.folk) >= self.crowd():
            old = self.furthest()
            if old is None:
                return None
        cabin, pilots = self.staff              # they leave last, the pilots after everybody else
        task = x.tasks[0] if x.tasks and self.left > pilots + cabin else None
        role = "pilot" if self.left <= pilots else "cabin" if self.left <= pilots + cabin or task and task[0] else None
        if role and not task and any(p.role != role and p.phase in ("in", "door") for p in self.folk):
            return None                         # somebody who goes before them is still on the way to another door
        if old and not role and not task and not old.role and not old.obj.failed:
            self.folk.remove(old)
            e.people.remove(old)
            return Evacuee(self, x, lane, old.kind, old.obj)
        if old:
            self.folk.remove(old)
            old.obj.dead = True
        kinds = self.kinds[role] if role or not task else e.cast.folk            # GSX's passengers cannot help anybody up
        if not role and not task and self.left % 2 == 0 and not kinds[0].get("retargeted"):
            kinds = e.cast.folk
        p = Evacuee(self, x, lane, kinds[self.left % len(kinds) if role else e.rng.randrange(len(kinds))])
        if role and not task:
            if role=="pilot" and self.left==1:
                p.duty="captain"
            elif self.order_["crew"] and self.count>=3 and self.left==self.count:
                p.duty="loadmaster"
            p.final_signal=cues.clip(p,"lastlook",x.side)
        if task:
            x.tasks.pop(0)
            p.post = task[1]
        return p

    def meeting(self, s):
        """Where they gather on side s: past the wing tip or well behind, away from the runway, the fire and its smoke, other stands and vehicles."""
        e, c, ap, g = self.e, self.e.craft, self.e.airport, self.ground
        mine = [x for x in self.exits if x.side == s]
        mid, half = sum(x.f for x in mine) / len(mine), c.span / 2
        burning = [(x.fires.place(f)[0], f.size) for x in (e, *e.fellows) if x.ac and x.ac["ground"] for f in x.fires.outside() if f.out is None and x.fires.place(f)]         # and the fire at the aircraft next to it
        here, best = e.at_stand(), None
        near, beside = [q for q in e.neighbours() if geo.dist(q[0], e.pos) < 260], [q for q in e.rescue.parked() if geo.dist(q[0], e.pos) < 260]
        taken = [g["at"] for x in e.fellows for g in x.evac.spots.values()]                  # where the others gather
        slides = [q for x in e.fellows for q in x.evac.discs() + [(p, 2.0) for p, _ in x.evac.paths()] * x.evac.on]
        others = [t for t in ap.stands if t is not here and geo.dist(t.pos, e.pos) < 190]
        parked, running = [e.place_of(u) for u in e.everybody() if not u.leaving], bool(e.ac["engines"])
        for f in range(int(c.nose) - 2, int(c.tail) - 60, -4):
            for out in range(8, int(half) + 62, 4):
                q = (f, s * out)
                gap = g.gap[g.cell(*q)]
                if gap < 18 or any(geo.dist(q, (x.f, x.side * x.reach)) < 16 for x in self.exits):
                    continue
                p = e.w(*q)
                cost = abs(f - mid) * 0.5 + abs(gap - 28) + (15 if f > c.wing_le and here else 0)
                if running and e.engine_zone(q, True, 3.0):
                    cost += 300
                if out < half + 6 and f > c.tail - 14:          # between the wing and the tailplane: too close to be a safe place
                    cost += 45
                cost += 400 * bool(ap.on_runway(p, 10.0)) + 150 * any(geo.dist(p, t.pos) < t.radius + 3 for t in others)
                cost += sum(60 for u in parked if geo.dist(u, p) < 13)
                if near or beside:                              # two aircraft side by side: not under the wing of the other one, nor among its people
                    cost += sum(300 for o, h, k in near if k.clearance(geo.to_local(o, h, p)) < 16) + sum(200 for q, room in beside if geo.dist(q, p) < room)
                    cost += sum(12.0 * max(0.0, 26 - geo.dist(q, p)) for q in taken) + 90 * any(geo.dist(q, p) < r + 7 for q, r in slides)
                for b, size in burning:
                    d = geo.dist(b, p)
                    cost += max(0.0, 34 + size * 3 - d) * 8
                    if abs(geo.turn(geo.heading(b, p), e.wind_to)) < 35 and d < 90:        # in the smoke
                        cost += 40
                if best is None or cost < best[0]:
                    best = (cost, p)
        return best[1] if best else e.w(mid, s * (half + 25))

    def make_room(self):
        """Vehicles leave the ground that the slides and the passengers need, and those on their way choose another one."""
        e = self.e
        for u in list(e.units):
            if u.leaving or self.fixed(u) or u.scene:
                continue
            place = e.place_of(u)
            if any(geo.dist(place, p) < r + 4.5 for p, r in self.discs() + self.paths()):
                e.move_aside(u, "Making room for the passengers")
            elif u.moving and u.goal and not u.follow:
                e.send(u, u.goal, u.goal_hdg, u.label, u.done, u.lead, u.vmax)

    # ------------------------------------------------ people
    def field(self, to):
        """The map to one goal: ("meet", side), ("far", side) or ("bus", unit). Drawn again when vehicles, hoses or fires have changed."""
        e = self.e
        still = [u for u in e.everybody() if not u.hidden and u.v < 0.6 and u is not to[1] and geo.dist(u.pos, e.pos) < 160]
        fires = [(e.fires.place(f)[0], f.size) for f in e.fires.outside() if f.out is None]
        jets = [(u.pos, e.w(*e.craft.targets()[t][1:3])) for t, u in e.hoses.items() if u.jet and t in e.craft.targets()]
        goal = self.spots[to[1]]["at"] if to[0] == "meet" else self.far(to[1]) if to[0] == "far" else self.beside(to[1])
        sign = (tuple(sorted((round(u.pos[0]), round(u.pos[1])) for u in still)), tuple(sorted((round(p[0]), round(p[1]), round(s)) for p, s in fires)), len(jets), round(goal[0]), round(goal[1]), bool(e.ac["engines"]))
        old = self.fields.get(to)
        if old and (old[0] == sign or e.clock - old[1] < 2.5):
            return old[2]
        discs = []
        for u in still:
            k = u.spec["len"] / 2 - 1.2
            discs += [(e.l(geo.step(u.pos, u.hdg, d)), 2.4, 4.5) for d in (-k, 0, k)]
        discs += [(e.l(p), s / 2 + 6, s / 2 + 15) for p, s in fires]
        discs += [((x.f, x.side * (x.out + x.line[-1][0] * k)), 1.6, 3.5) for x in self.exits if x.model for k in (0.3, 0.65, 0.95)]
        for q in e.craft.engines if e.ac["engines"] else ():           # never near an intake, and out of the blast by the shortest way
            discs += [((q[0] + 4, q[1]), 8.0, 13.0, 20.0)] + [((q[0] - d, q[1]), -1.0, 4 + d * 0.12, 6.0) for d in range(6, 62, 5)]
        a = math.radians(geo.turn(e.hdg, e.wind_to))
        new = Field(self.ground, e.l(goal), discs, [(e.l(p), e.l(q)) for p, q in jets], [(e.l(p), (math.cos(a), math.sin(a)), 40.0) for p, _ in fires])
        self.fields[to] = (sign, e.clock, new)
        return new

    def far(self, s):
        """Out of sight: further away from the aircraft than the meeting point, not on the runway."""
        e, g = self.e, self.spots[s]
        if "far" not in g:
            out = geo.heading(e.pos, g["at"])
            g["far"] = next((q for d in (0, 30, -30, 60, -60, 90, -90) for q in [geo.step(g["at"], out + d, 65)] if not e.airport.on_runway(q, 5.0)), geo.step(g["at"], out, 65))
        return g["far"]

    def beside(self, u):
        """In front of a bus's door."""
        return geo.to_world(u.pos, u.hdg, u.spec["len"] * 0.28, 2.9)

    def way(self, a, to, end, lane=0.0):
        """On foot from a to `end`, which is at the goal `to`: world points. lane: metres to the side, so that they do not walk in single file."""
        e = self.e
        pts = [e.l(a), *self.field(to).way(e.l(a))]
        return [*self.beside_line(pts, lane), end]

    def beside_line(self, pts, lane):
        """The corners between the first and the last point, moved to the side."""
        out = []
        for p, q, n in zip(pts, pts[1:], pts[2:]):
            a, b = geo.heading(p, q), geo.heading(q, n)
            out.append(self.e.w(*geo.step(q, a + geo.turn(a, b) / 2 + 90, lane)))
        return out

    def path_of(self, x):
        """From the foot of a slide straight away from the aircraft, then the safest way to the meeting point."""
        e = self.e
        if x.way == "jetway":
            return [(x.f, x.side * x.out)]
        if x.path is None or e.clock - x.path[0] > 3.0:
            to = self.field(("meet", x.side))
            foot, room = (x.f, x.side * (x.reach + 1.0)), next((d for d in (9.0, 6.0, 3.5) if to.toll((x.f, x.side * (x.reach + 2.5)), (x.f, x.side * (x.reach + d))) < d * 8), 0.0)
            first = [(x.f, x.side * (x.reach + room))] if room else []
            x.path = (e.clock, [foot, *first, *to.way((first or [foot])[0])])
        return x.path[1]

    def paths(self):
        """The ways people take now, as discs: vehicles that look for a place leave them free."""
        out = []
        if self.on and (self.left or self.folk):
            for x in self.exits:
                pts = x.path[1] if x.path else []
                for p, q in zip(pts, pts[1:]):
                    n = max(1, int(geo.dist(p, q) / 6))
                    out += [(self.e.w(*geo.lerp(p, q, k / n)), 1.8) for k in range(n)]
        return out

    def landed(self, p):
        """On the ground: run to the others."""
        e, x = self.e, p.exit
        if self.sea.on:
            return self.sea.landed(p)
        self.out += 1
        if p.post:
            at, look = x.foot(p.post)
            p.phase, p.idle = "help", p.kind["ready"]
            p.go([self.e.w(*at)], lambda: setattr(p, "face", geo.heading(p.obj.pos, e.w(*look))))
        else:
            self.run(p)

    def run(self, p):
        """To the meeting point."""
        e, x = self.e, p.exit
        p.idle = p.kind.get("idle")
        g = self.spots[x.side]
        n = g["n"] = g["n"] + 1
        spot=flow.place(self,p,g,n,MOST)
        p.phase, p.to = "run", ("meet", x.side)
        if p.kind.get("run"):
            p.frames, p.quick = p.kind["run"], p.speed / 2.9

        def there():
            p.phase, p.speed, p.quick, p.frames = "wait", 1.3, 1.0, p.kind["walk"]
            g["arrived"]=g.get("arrived",0)+1
            p.face=geo.heading(p.obj.pos,e.pos if p.role else p.center)
            p.since=0.
        p.go([*self.beside_line(self.path_of(x), p.lane), spot], there)

    def walk_off(self, p):
        """To the terminal on foot: out of sight."""
        p.phase, p.speed, p.quick, p.to = "away", 1.6, 1.2, ("far", p.exit.side)
        end = geo.step(self.far(p.exit.side), self.e.rng.uniform(0, 360), self.e.rng.uniform(0, 6))
        p.go(self.way(p.obj.pos, p.to, end, p.lane), lambda: setattr(p.obj, "dead", True))

    def coming(self, s, folk=False):
        """How many people on side s still need a bus. folk: how many passengers are still on their way to the meeting point there."""
        if folk:
            return sum(not p.role and p.phase in ("in", "door", "jump", "slide", "up", "down", "help", "run") and p.exit.way != "jetway" and p.exit.side == s for p in self.folk) + max(0, self.left - sum(self.staff))
        return sum(p.phase in ("wait", "run", "help") and p.exit.side == s for p in self.folk) + self.left / max(1, len(self.spots))

    def call_buses(self):
        """Every bus stops beside a meeting point, on the far side of it: nobody has to walk around the aircraft."""
        e = self.e
        for u in e.around:
            if u.kind == "bus" and not u.hidden and u not in self.loads:
                self.loads[u] = {"n": 0, "side": None, "walk": False}
        for u, g in self.loads.items():
            if u.obj.dead or u.leaving:
                continue
            if any(p.phase == "bus" and p.bus is u for p in self.folk) or g["n"] >= SEATS or g["side"] in self.spots and self.coming(g["side"]):
                continue
            want = [s for s in self.spots if self.coming(s)]
            if not want:
                continue
            g["side"] = min(want, key=lambda s: (sum(o["side"] == s and o["n"] < SEATS for k, o in self.loads.items() if k is not u), -self.coming(s)))
            if u.fixed or g.get("hold"):         # the pilot has put it somewhere: they come to it
                g["walk"] = True
                continue
            spot, g["walk"] = self.bus_stop(u, g["side"]), False
            if spot:
                e.send(u, *spot, "To the passengers", lambda u=u: e.on_scene(u), give=0.0)
            else:
                g["walk"] = True                    # they come to it, wherever it stands

    def fetch(self):
        """At an airport, once everybody is out and nothing burns or leaks any more: buses come by themselves, unless some are here or were."""
        from engine import MOST as ROOM
        e = self.e
        if self.sent:
            if not any(self.coming(s) for s in self.spots):         # somebody else has taken them all
                for u in self.sent:
                    if not u.leaving and not u.obj.dead and not self.loads.get(u, {"n": 0})["n"]:
                        e.leave(u, "Back to the terminal, nobody left to pick up")
            return
        if self.sent is not None or not e.config["buses"] or e.wild or self.bused or self.packing or not self.done or not any(p.phase == "wait" for p in self.folk) \
                or any(f.out is None for f in e.fires.all.values()) or any(u.kind == "bus" for u in e.units) or sum(u.kind != "stairs" and not u.leaving for u in e.units) >= e.most(ROOM):
            self.calm = None
            return
        self.calm = e.clock if self.calm is None else self.calm
        if e.clock < self.calm + CALM:
            return
        n = 1 if self.count <= 30 else 2 if self.count < 100 else 3 if self.count <= 210 else 4
        e.mission = e.mission or {"where": "now", "want": {}, "label": "", "phase": "onscene"}
        e.parked_at = e.parked_at or e.pos
        self.sent = e.ensure_units({"bus": n}, False, 0, False)
        for u in self.sent:
            u.event = None                      # they do their work, even if the story is over before
        if self.sent:
            e.note(f"Everybody is out and safe: {len(self.sent)} buses are" + " coming for the passengers" if len(self.sent) > 1 else "Everybody is out and safe: a bus is coming for the passengers")

    def bus_stop(self, u, s):
        e, at = self.e, self.spots[s]["at"]
        used, out = [e.place_of(x) for x in e.everybody() if x is not u], geo.heading(e.pos, at)
        for d in (15, 19, 24, 30):
            for a in (0, 30, -30, 60, -60, 90, -90):
                p = geo.step(at, out + a, d)
                if not e.airport.on_runway(p, 6.0) and e.free(p, used):
                    return p, (geo.heading(p, at) - 90) % 360           # its door is on the right
        return None

    def board(self, dt):
        """One after the other into the bus on their side."""
        e = self.e
        if e.clock > self.look_bus:
            self.look_bus = e.clock + 1.0
            self.fetch()
            self.call_buses()
        waiting = [p for p in self.folk if p.phase == "wait"]
        for u, g in list(self.loads.items()):
            if u.obj.dead or u.leaving:
                for p in access.queue(self,u):
                    p.phase,p.bus,p.directed="wait",None,False
                    p.obj.on,p.obj.h=None,0.
                    p.way,p.done=[],None
                del self.loads[u]
                continue
            access.board(self,u,dt)
            walking=len(access.queue(self,u))
            if g["n"] and not walking and (g["n"] >= SEATS or not any(self.coming(s) for s in self.spots)):
                del self.loads[u]
                self.bused = True
                e.note(f"{u.name}: leaving with {g['n']} passengers")
                e.leave(u, "Taking the passengers to the terminal")
        ready = [u for u, g in self.loads.items() if g["n"] < SEATS and not g.get("hold") and (not u.moving or u.waits == "people" and u.blocked > 12)
                 and (g["walk"] or g["side"] in self.spots and geo.dist(u.pos, self.spots[g["side"]]["at"]) < 55)]
        for u in ready:
            if not u.flags & 2:                 # its doors
                u.flag(2)
        if waiting and e.clock > self.next_bus and ready:
            self.next_bus = e.clock + 0.9 / len(ready)
            for bus in sorted(ready, key=lambda u: self.loads[u]["n"]):
                index=len(access.queue(self,bus))
                if index>=6:
                    continue
                door=access.line(bus,index)
                side = self.loads[bus]["side"]
                mine = [p for p in waiting if p.exit.side == side]
                mine = [p for p in mine if not p.role] or mine * (not self.coming(side, True))        # the crew after all the others, and the pilots last
                if mine:
                    p = min(mine, key=lambda p: (p.role == "pilot", geo.dist(p.obj.pos, door)))
                    p.phase, p.bus, p.speed, p.quick, p.to = "bus", bus, 1.6, 1.2, ("bus", bus)
                    self.loads[bus]["n"] += 1
                    p.ticket,p.board_time=self.loads[bus]["n"],None
                    p.gesture=None
                    p.go(self.way(p.obj.pos,p.to,door))
                    break
        elif waiting and (self.packing or not self.loads):
            p = max(waiting, key=lambda p: (not p.role, p.since))
            if self.packing or self.bused and p.since > 45 and e.clock > self.next_bus:     # the buses are full and gone
                self.next_bus = e.clock + 0.5 * (not self.packing)
                self.walk_off(p)

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if self.wait and self.possible():
            self.begin()
        if not self.on:
            return
        if self.sea.on:
            return self.sea.tick(dt)
        if self.probing and e.ac["ground"] and e.gs <= 1.0 and not self.packing:
            return self.probe()
        if not e.ac["ground"] or e.gs > 1.0:
            e.note("The aircraft moved: the evacuation is over" if self.bare() else "The aircraft moved: the slides are gone", "warn")
            self.clear()
            return
        if e.ac["engines"] and not self.warned and not self.quiet:
            self.warned = True
            e.note("People are around the aircraft: keep the engines off", "warn")
        self.folk = [p for p in self.folk if not p.obj.dead]
        if self.left > 0 and e.fellows and not self.packing and e.clock > self.paced + 2.0:
            self.paced = e.clock
            if abs(self.crowd() - self.room) > 3:
                self.set_pace(True)
        for x in self.exits:
            busy = any(p.exit is x and p.phase in ("door", "jump", "slide", "up") for p in self.folk)
            if x.model and x.obj:
                made = x.obj.sim_id is not None or e.clock - x.start > (4.0 if e.live else 0.0)
                if self.packing:
                    x.state = max(0.0, x.state - (0 if busy else dt * 100 / PACK))
                    if x.state <= 0:
                        x.obj.dead, x.obj = True, None
                        continue
                elif e.clock >= x.start and made:
                    x.state = min(100.0, x.state + dt * 100 / OUT)
                x.hit = max(0.0, x.hit - dt * 1.6)
                x.obj.state = round(x.state - (3.0 * x.hit if x.state >= 100 else 0.0), 1)
                x.obj.pos, x.obj.hdg = e.w(x.f, x.side * x.out), (e.hdg + 90 * x.side) % 360
            self.attend(x, x.state > 70)
            open_ = self.connected(x)
            for i, lane in enumerate(x.lanes):
                p = lane["who"]
                if p and self.packing:
                    p.obj.dead, lane["who"] = True, None
                elif p is None and self.left > 0 and open_ and e.clock > lane["t"] - AHEAD and (x.state > 40 or not x.model):
                    p = lane["who"] = self.next_one(x, i)
                    if p:
                        self.left -= 1
                        self.folk.append(p)
                        e.people.append(p)
                elif p and p.ready and open_ and e.clock > lane["t"] and (x.state >= 100 or not x.model) and not (p.role and x.mate and x.mate.leaving):
                    if x.mate and (isinstance(x.mate,tuple) or not x.mate.checked):
                        continue
                    if cues.last(p,dt):
                        continue
                    if not flow.clear(x,lane) or e.clock<getattr(x,"door_free",0.):
                        continue
                    p.phase,lane["who"]="door",None
                    extra=flow.release(p,lane)
                    cues.signal(x.mate,p)
                    x.door_free=e.clock+(.73 if x.mate else .53)+p.pause
                    lane["t"]=e.clock+self.beat*e.rng.uniform(.94,1.06)+extra
        self.board(dt)
        flow.traffic(self,dt)
        if self.packing and not self.folk and not any(x.obj for x in self.exits):
            self.reset()
        elif not self.done and not self.packing and not self.left and not any(p.phase in ("in", "door", "jump", "slide", "up", "down") for p in self.folk) and all(x.state >= 100 or not x.model for x in self.exits):
            self.done = True
            if self.count:
                e.note(f"Everybody is out of the aircraft: {self.count} people")

    def bare(self):
        """Is this one without slides?"""
        return any(x.way for x in self.exits)

    def connected(self, x):
        """Can they still leave here? The jetway or the stairs may have been taken away."""
        if x.way not in plainway.JOINED:
            return True
        ok = plainway.there(self.e, x)
        if not ok and not x.no and self.left > 0:
            self.e.note(f"The {'jetway' if x.way == 'jetway' else 'stairs'} at the {x.name} door went away: nobody can leave there now", "warn")
        x.no = None if ok else "gone"
        return ok

    # ------------------------------------------------ for the others
    def objects(self):
        return [x.obj for x in self.exits if x.obj] + (self.sea.objects() if self.sea else [])

    def discs(self):
        """Ground that vehicles keep off: (point, radius)."""
        if not self.on:
            return []
        out = [(self.e.w(x.f, x.side * (x.out + x.reach + 1.5) / 2), (x.reach - x.out) / 2 + 1.5) for x in self.exits if x.obj]
        return out + [(g["at"], 6.0) for g in self.spots.values()] * bool(self.folk or self.left)

    def zone(self, start, goal):
        """The same ground, and the ways that people run on, as a test for world points, or None: where a vehicle comes from and goes to is left out."""
        discs = [(p, min(r + 1.0, geo.dist(p, start) - 2, geo.dist(p, goal) - 2)) for p, r in self.discs() + [(p, 2.4) for p, _ in self.paths()] * bool(self.left)]
        discs = [(p, r) for p, r in discs if r > 1.0]
        discs = [(p[0], p[1], r * r) for p, r in discs]

        def inside(q):
            for x, y, r2 in discs:
                if (q[0] - x) ** 2 + (q[1] - y) ** 2 < r2:
                    return True
            return False
        return inside if discs else None

    def runners(self, p, far):
        """Everybody on foot within far metres of p: vehicles stop for them."""
        return [q.obj.pos for q in self.folk if q.phase in ("run", "wait", "away", "bus", "help") and geo.dist(q.obj.pos, p) < far] if self.on else []

    def sounds(self):
        """The air rushing into the slides."""
        if self.sea.on:
            return self.sea.sounds()
        return [(f"v{x.obj.id}", "water", "water", x.obj.pos, (0.0, 0.0), 1.45) for x in self.exits if x.obj and 0 < x.state < 92 and not self.packing]

    def snapshot(self):
        if self.wait:
            e, rear = self.e, self.wait.get("rear")
            return {"stage": "waiting", "text": "Waiting: " + " and ".join(["stop the aircraft"] * (not e.stopped) + ["shut the engines down"] * (not rear) or ["one moment"]), "rear": bool(e.stopped and e.ac["engines"] and not rear and not e.afloat)}
        if not self.on:
            return None
        if self.sea.on:
            return self.sea.snapshot()
        out = [p for p in self.folk if p.phase in ("run", "wait", "bus")]
        n = sum(p.phase == "wait" for p in out)
        bare = self.bare()
        lost = bare and self.left > 0 and all(x.no for x in self.exits)
        text = "The evacuation is over" if self.packing and bare else "Nobody can leave now: connect the jetway or stairs again, or end this and use the slides" if lost else "Packing the slides up" if self.packing else "The slides are coming out" if any(x.model and x.state < 100 for x in self.exits) else \
            f"{self.out} of {self.count} people are out" if not self.done else "The doors are open" if not self.count and bare else "The slides are out" if not self.count else \
            "Everybody is out. " + (f"{n} waiting" + ("" if self.loads or self.sent is not None else ": buses come once the danger is over" if self.e.config["buses"] and not self.e.wild and not self.bused else ": call a bus in Dispatch") if n else "They went through the jetway" if bare and not self.spots else "On their way to the meeting point" if out else "They are all in safety")
        return {"stage": "packing" if self.packing else "done" if self.done else "on", "text": text, "out": self.out, "count": self.count, "bare": bare,
                "exits": [x.name for x in self.exits], "closed": self.closed,
                "at": [[round(g["at"][0]), round(g["at"][1])] for g in self.spots.values()]}
