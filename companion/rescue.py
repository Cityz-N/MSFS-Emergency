"""Help that does not come by road. On the water: up to three boats and two helicopters with a searchlight. On land away from an airport: those helicopters,
and up to two others that lower a paramedic with a stretcher on their cable and winch injured people up. The models come from the generator of all the others.

Boats are kept in the aircraft's own plane, as points (metres to the right, metres ahead), so that geo's headings count from its nose; they drift
with it like the rafts do. The search helicopters are kept as a distance from the aircraft, the medical ones in the world: they only work on land."""
from __future__ import annotations

import heapq
import math

import geo
import maritime_motion as motion7
from ditching import FAST, ON_RAFT, WET
from geo import Path as Route
from people import Obj, Person

BOAT, SEARCH, MEDICAL = "MX Rescue Boat", "MX Helicopter Search", "MX Helicopter Medical"
MOST, PAIR = 3, 2                       # boats; helicopters of each sort
OFF, WAIT = 34.0, 900.0                 # metres off the wing tips where they wait, and how many seconds, if nobody gets out
WIDE, BOW = 1.8, 5.3                    # half the width and half the length of a boat
REACH, FLOOR, STEP = 3.6, 0.62, 0.40    # its after deck, where people come aboard: metres behind its middle, how high above the water, and how far from its side they are when they start
CREW = ((-3.15, -0.55, -160.0), (-3.95, 0.50, -200.0))          # its two sailors, as in the model: metres ahead of its middle, to the right, turned to the right
LOW, HOOK = 18.0, (0.25, 1.46)          # as in the models: skids above the ground while it winches; the cable: ahead and right of its middle
OUT_THERE = {"engine": 6, "ambulance": 6, "police": 2, "command": 1, "hazmat": 1}         # who comes by road to an evacuation in open country: no airport is near, so everybody comes from town
AT_HOME = ((250, {"crash": 3, "engine": 2, "ambulance": 4, "police": 2, "command": 1, "ops": 1}), (120, {"crash": 2, "engine": 2, "ambulance": 3, "police": 2, "command": 1, "ops": 1}),
           (30, {"crash": 2, "engine": 1, "ambulance": 2, "police": 1, "ops": 1}), (0, {"crash": 1, "ambulance": 1, "police": 1}))          # and at an airport, from so many seats on: those who are there already count


def approach(value, goal, step):
    return min(goal, value + step) if value < goal else max(goal, value - step)


class Sailor:
    """One of a boat's crew while it lies there: goes to whoever climbs aboard and pulls, and calls out to those who still wait."""

    def __init__(self, boat, k):
        self.b, self.k, self.kind = boat, k, boat.t.e.cast.sailor
        self.at, self.dir = CREW[k][:2], CREW[k][2]
        self.obj, self.born = Obj(self.kind["title"], boat.obj.pos, 0.0, FLOOR), boat.t.e.clock
        self.partner=None
        self.obj.frame, self.does = float(self.kind["idle"][0]), "idle"

    @property
    def ready(self):
        e = self.b.t.e
        return self.obj.sim_id is not None or e.clock - self.born > (3.0 if e.live else 0.2)

    def tick(self, dt, climbing, waiting):
        """A reserved climber or a loose raft, in coordinates on the afterdeck."""
        (z, r, d), does = CREW[self.k], "idle"
        frame=None
        if climbing:
            f,side,p=climbing
            if p is not None:
                (z,r),d,does,frame=motion7.climb_station(self,p,f,side)
            else:
                z,r,d,does=CREW[self.k][0],math.copysign(.72,side),math.copysign(90.,side),"pull"
        elif waiting:
            d = geo.heading((self.at[1], self.at[0]), (waiting[1], waiting[0]))
            does = ("call", "talk", "idle")[int(self.b.t.e.clock / 6 + self.k) % 3]
        gap=geo.dist(self.at,(z,r))
        go=(1.95 if frame is not None else 1.3)*dt
        if gap>max(.25,go):
            # Back up facing the vest during contact, never turn away to
            # follow the moving target.
            if frame is None or gap>.46:
                does="walk"
            if frame is None:
                d=geo.heading((self.at[1],self.at[0]),(r,z))
        self.at=geo.lerp(self.at,(z,r),go/gap) if gap>go else (z,r)
        self.dir += max(-240 * dt, min(240 * dt, geo.turn(self.dir, d)))
        a, e = self.kind[does]
        self.does = does
        f = self.obj.frame if a <= self.obj.frame <= e else a
        if frame is not None and does!="walk":
            self.obj.frame=frame
        elif does=="idle":
            lo,hi=self.kind["balance"]
            self.obj.frame=(lo+hi)/2+4*math.sin(self.b.t.e.clock*1.33+self.k)
        else:
            self.obj.frame = a + (f + 30 * dt - a) % (e - a)
        o = self.b.obj
        self.obj.pos, self.obj.hdg = geo.to_world(o.pos, o.hdg, *self.at), (o.hdg + self.dir) % 360


class Boat:
    def __init__(self, team, wait):
        self.t, self.wait = team, wait
        self.obj, self.goal, self.way = None, None, None
        self.at, self.dir, self.s, self.v = (0.0, 0.0), 0.0, 0.0, 0.0
        self.phase, self.got, self.next, self.idle, self.away = "waiting", 0, 0.0, 0.0, False
        self.out = None                                     # its way out from where it lies, looked for while it is there
        self.after = None                                   # whom it went to last, see Rescue.fetch
        self.look = None
        self.astern, self.then, self.since = False, None, 0.0
        self.held, self.plan = 0.0, None                    # seconds it has been giving way; the search for a place that is going on
        self.later = None                                   # (the place it goes to next, not before, not after): another boat is on its way there
        self.men, self.gate = [], {}                        # its crew, while they move; when the places at its side are free again

    @property
    def label(self):
        return {"waiting": "Getting ready", "coming": "On the way", "there": f"Taking people aboard, {self.got} so far" if self.got else "Standing by" if self.goal and self.goal.get("waits") else "Alongside", "ready": "Going home", "leaving": f"Bringing {self.got} people ashore" if self.got else "Going home"}[self.phase]

    def sail(self, pts, phase):
        self.way, self.s, self.phase, self.astern, self.then = Route(pts), 0.0, phase, False, None
        if self.out == "astern" and self.goal:              # no room to turn round: back the way it came, then round out there
            back = self.goal["way"][::-1]
            h = geo.heading(back[-1], back[-2])
            i = min(range(len(pts)), key=lambda i: abs(geo.dist(pts[i], back[-1]) - 26))
            turned = geo.dubins(back[-1], h, pts[i], geo.heading(pts[max(0, i - 1)], pts[min(len(pts) - 1, i + 1)]), 9.0)
            self.way, self.astern, self.then = Route(back), True, [*(turned[0] if turned else back[-1:]), *pts[i + 1:]]
        self.out = None

    def tick(self, dt):
        t, e = self.t, self.t.e
        if self.obj and self.obj.dead:                      # called off just now
            return
        if self.phase == "waiting":
            self.wait -= dt
            if self.wait > 0:
                return
            if not self.plan:
                if not t.busy(self):
                    self.plan = t.next_place(self)
                return
            self.goal = t.think(self)
            if not self.goal:
                return
            q, d = self.goal["at"], self.goal["dir"]
            if e.config["instant"]:
                self.at, self.dir, self.phase = q, d, "there"
            else:
                way = self.goal["way"]
                self.at = geo.step(way[0], geo.heading(way[1], way[0]), 380)
                self.v, self.dir = 12.0, geo.heading(self.at, way[0])
                self.sail([self.at, *way], "coming")
            self.obj = Obj(BOAT, e.w(self.at[1], self.at[0]), e.hdg + self.dir)
        elif self.way:
            left = self.way.length - self.s
            near = abs(self.at[0]) < e.craft.span / 2 + 45 and e.craft.tail - 60 < self.at[1] < e.craft.nose + 60
            most = 2.2 if self.astern else 5.0 if near else 13.0
            want = min(most, 0.35 + math.sqrt(2 * 0.7 * max(0.0, left))) if self.phase == "coming" else most
            for ahead in (0.0, self.v, self.v * 2.2):                            # slowly round bends: about 30 degrees a second
                want = min(want, max(1.5, 240 / max(1.0, self.way.bend(min(left, ahead) + self.s, 8.0))) + 0.6 * ahead)
            if t.in_the_way(self):
                self.held += dt
                want = 0.0 if self.held < 25 else want                           # two that wait for each other: one goes on after all
            else:
                self.held = max(0.0, self.held - 3 * dt)
            self.v = approach(self.v, want, (3.0 if want < self.v else 1.4) * dt)
            self.s += self.v * dt
            if self.s >= self.way.length - 0.05 and self.then:
                self.way, self.s, self.v, self.astern, self.then = Route(self.then), 0.0, 0.3, False, None
            elif self.s >= self.way.length - 0.05:
                if self.phase == "leaving":
                    self.obj.dead = True
                    return
                self.way, self.v, self.phase, self.next, self.out, self.look = None, 0.0, "there", e.clock + 2.0, None, None
                self.at = self.goal["at"]
                for o in t.boats:                               # it may lie in their way out now: they look again
                    o.out = o.look = None
            else:
                self.at, d = self.way.pose(self.s, 6.0)
                self.dir += max(-45 * dt, min(45 * dt, geo.turn(self.dir, d + 180 * self.astern)))
        elif self.phase == "there":
            self.dir += max(-12 * dt, min(12 * dt, geo.turn(self.dir, self.goal["dir"])))
            if not self.out:                                    # looked for in time, a little in every frame
                self.look = self.look or t.way_in({"at": self.at, "dir": (self.goal["dir"] + 180) % 360, "side": 1 if self.at[0] > 0 else -1}, t.others(self))
                try:
                    next(self.look)
                except StopIteration as end:
                    self.look, self.out = None, end.value[::-1] if end.value else "astern"
            if self.away:
                if self.out and e.clock >= self.since and not self.tied:
                    self.phase = "ready"
                    self.leave()
                return
            if self.later:
                if self.out and e.clock > self.later[1] and not self.tied:
                    t.move(self, self.later[0])
                return
            if self.plan and self.out and not self.tied:
                goal = t.think(self)
                if goal and geo.dist(goal["at"], self.at) > 6:
                    return t.move(self, goal)
            if self.plan:
                return
            if e.clock >= self.next:
                self.next = e.clock + t.gap * e.rng.uniform(0.8, 1.2)
                self.idle = 0.0 if t.fetch(self) else self.idle + t.gap
        o = self.obj
        brace=motion7.deck(self,dt)
        o.pos, o.hdg, o.speed = e.w(self.at[1], self.at[0]), (e.hdg + self.dir) % 360, self.v
        self.crew(dt)
        o.state = float(sum(self.got >= n for n in (2, 5, 8)) + 10 * bool(self.men and all(m.ready for m in self.men)))+brace

    @property
    def tied(self):
        """A raft is at its side, and drifts away again before it goes."""
        sea = self.t.e.evac.sea
        return sea.on and not sea.packing and any(x.boat is self and x.obj for x in sea.rafts)

    def crew(self, dt):
        """While it lies there, its two sailors are people of their own."""
        sea = self.t.e.evac.sea
        if self.phase != "there" or not sea.on:
            for m in self.men:
                m.obj.dead = True
            self.men = []
            return
        self.men = self.men or [Sailor(self, k) for k in range(len(CREW))]
        mine = [p for p in self.t.e.evac.folk if p.boat is self]
        see = lambda p: geo.to_local(self.at, self.dir, (p.loc[1], p.loc[0]))
        climbing=[p for p in mine if p.phase=="climb" and not p.obj.dead]
        for m in self.men:
            if m.partner not in climbing:
                m.partner=None
        for p in sorted(climbing,key=lambda q:q.requested):
            if any(m.partner is p for m in self.men):
                continue
            free=[m for m in self.men if not m.partner]
            if not free:
                break
            f,r=see(p)
            def cost(m):
                target,d,*_=motion7.climb_station(m,p,f,r)
                return geo.dist(m.at,target)+.002*abs(geo.turn(m.dir,d))+abs(f-CREW[m.k][0])
            min(free,key=cost).partner=p
        raft=next(((*geo.to_local(self.at,self.dir,x.on(x.size,0.)[1::-1]),None)
                   for x in sea.rafts if x.boat is self and abs(x.now-x.aim)>.03),None)
        near = min((p for p in self.t.e.evac.folk if p.phase in ("swim", "sit", "stand", "crawl")), key=lambda p: geo.dist(p.loc, (self.at[1], self.at[0])), default=None)
        for m in self.men:
            target=(*see(m.partner),m.partner) if m.partner else raft
            m.tick(dt,target,near and see(near))

    def leave(self, wait=0.0):
        if self.phase == "leaving" or self.away and self.phase != "ready":
            return
        if not self.obj:
            self.obj = Obj(BOAT, (0.0, 0.0), 0.0)
            self.obj.dead = True
            return
        if self.phase == "coming" and self.way.length - self.s > 110:          # still far off: a wide turn, and back
            back = geo.dubins(self.at, self.dir, geo.step(self.at, self.dir, -60), (self.dir + 180) % 360, 16.0)[0]
            return self.sail([*back, geo.step(back[-1], (self.dir + 180) % 360, 300)], "leaving")
        if self.phase != "ready":                                              # first alongside, if it is about to turn in; then away, one after the other
            self.away, self.since = True, self.t.e.clock + wait
            return
        far = self.t.way_out(self)
        self.sail([*far, geo.step(far[-1], geo.heading(far[-2], far[-1]), 420)], "leaving")

    def beside(self, x):
        """How far out on raft x people have to be to crawl over the side of this boat, in metres from the raft's inner end. None: it is too far away for that."""
        a = math.radians(self.goal["dir"])
        z = abs(self.at[0]) - WIDE - STEP - x.now
        return z if abs(math.sin(a)) < 0.05 and -0.5 < z - x.size < 0.65 and abs(self.at[1] - math.cos(a) * REACH - x.f) < 0.9 else None

    def ladders(self):
        """Where swimmers are pulled aboard: [((ahead, right), which way they face, which one)]."""
        out = []
        for s in (-1, 1):
            for k in (-1, 0, 1):
                r, f = geo.step(geo.step(self.at, self.dir, -REACH + 0.6 * k), self.dir + 90, s * (WIDE + STEP))
                out.append(((f, r), self.dir - 90 * s, (s, k)))
        return out

    def take(self, n=1):
        self.got += n
        self.t.saved += n


class Search:
    """Its searchlight on the aircraft, which is always on its left: the first one flies left-hand circles around it, the second one hovers further out on
    the other side and shifts slowly to and fro. So they never meet, and nobody follows anybody."""
    FAST, SLOW = 38.0, 14.0
    SWAY, TIME = 26.0, 100.0                                # degrees around the aircraft to either side, and seconds there and back

    def __init__(self, team, wait, second=False):
        self.t, self.wait, self.obj, self.phase, self.second = team, wait, None, "waiting", second
        c = team.e.craft
        self.r = max(78.0, c.length * 0.55 + 52) + 36 * second + 42 * any(x.phase != "leaving" for t in team.mates(400.0) for x in t.search)       # another one circles close by, around another aircraft: further out, and above it
        self.h = self.r * (0.466 if second else 0.81)       # so that the light, 25 degrees below its own floor, meets the aircraft: the one that circles leans towards it
        self.v, self.bank, self.aim, self.gone, self.b, self.on = self.FAST, 0.0, 0.0, 0.0, 0.0, 0.0
        self.hdg, self.off, self.mid, self.come, self.go_, self.out = 0.0, None, 0.0, 0.0, 0.0, 0.0        # off: since when it wants to go home

    @property
    def label(self):
        whom = "it" if self.t.guest else "you"
        return {"waiting": "Getting ready", "coming": "On the way", "circling": f"Hovering, light on {whom}" if self.second else f"Circling, light on {whom}", "leaving": "Going home"}[self.phase]

    def tick(self, dt):
        e = self.t.e
        if self.phase == "waiting":
            self.wait -= dt
            if self.wait > 0:
                return
            other = next((x for x in self.t.search if x is not self and x.obj and x.phase != "leaving"), None)
            if self.second:                                 # opposite the place where the first one reaches its circle, and from out there
                self.b = self.mid = ((other.first if other else e.hdg) + 180 + e.rng.uniform(-20, 20)) % 360
                self.come = (self.b + e.rng.choice((-1, 1)) * e.rng.uniform(15, 40)) % 360
                self.hdg = (self.come + 180) % 360
            else:                                           # reaches the circle more or less ahead of the nose, from the right: the pilots see it come
                self.b = (other.mid + 180 if other else e.hdg + e.rng.uniform(-45, 45)) % 360
                self.come, self.hdg = (self.b + 90) % 360, (self.b - 90) % 360
            self.first = self.b
            self.left, self.phase = 0.0 if e.config["instant"] else 1300.0, "coming"
            self.obj = Obj(SEARCH, e.pos, 0.0, self.h)
            self.obj.fly = "round"
        if self.off is not None and self.phase == "circling" and self.free_to_go():
            self.phase = "leaving"
            self.go_ = max(((self.b + self.t.e.rng.uniform(15, 75)) % 360 for _ in range(6)), key=lambda h: min(30.0, self.t.apart(h))) if self.second else self.hdg
            self.t.exits.append(self.go_)
        if self.second:
            return self.hover(dt)
        o, turning = self.obj, self.phase == "circling"
        if self.phase == "coming":
            self.v = min(self.FAST, math.sqrt(self.SLOW ** 2 + 2 * 1.1 * self.left))
            self.left -= self.v * dt
            if self.left <= 0:
                self.phase = "circling"
            self.at = geo.step(geo.step((0.0, 0.0), self.b, self.r), self.b - 90, -max(0.0, self.left))
        elif turning:
            self.on += dt
            self.b = (self.b - math.degrees(self.v * dt / self.r)) % 360
            self.at = geo.step((0.0, 0.0), self.b, self.r)
        else:
            self.v = min(45.0, self.v + 2.0 * dt)
            self.gone += self.v * dt
            self.at = geo.step(self.at, self.b - 90, self.v * dt)
            if self.gone > 1600:
                o.dead = True
        self.hdg = (self.b - 90) % 360
        self.show(dt, math.degrees(math.atan(self.v ** 2 / 9.81 / self.r)) if turning else 0.0, turning)

    def hover(self, dt):
        """The second one: straight to its place, round with the light towards the aircraft, and slowly to and fro."""
        want, rate = self.hdg, 26.0
        if self.phase == "coming":
            self.v = min(self.FAST, 0.5 + math.sqrt(2 * 0.9 * max(0.0, self.left)))
            self.left -= self.v * dt
            self.at = geo.step(geo.step((0.0, 0.0), self.b, self.r), self.come, max(0.0, self.left))
            if self.left <= 0:
                self.phase = "circling"
        elif self.phase == "circling":
            self.on += dt
            want = (self.b - 90) % 360
            if abs(geo.turn(self.hdg, want)) < 12 or self.on > 15:          # turned round: from now on it shifts
                self.gone += dt
            s = min(1.0, self.gone / 12)
            self.b = (self.mid + self.SWAY * s * math.sin(2 * math.pi * self.gone / self.TIME)) % 360
            at = geo.step((0.0, 0.0), self.b, self.r)
            self.v = geo.dist(self.at, at) / dt if dt > 0 else 0.0
            self.at = at
        else:
            want, rate = self.go_, min(26.0, 460 / max(1.0, self.v))
            self.v = min(45.0, max(self.v, 0.5) + 2.0 * dt)
            self.at = geo.step(self.at, self.hdg, self.v * dt)
            self.out += self.v * dt
            if self.out > 1600:
                self.obj.dead = True
        self.hdg = (self.hdg + max(-rate * dt, min(rate * dt, geo.turn(self.hdg, want)))) % 360
        self.show(dt, 0.0, self.phase == "circling", min(40.0, self.out * 0.08) if self.phase == "leaving" else 0.0)

    def show(self, dt, bank, on, up=None):
        e, o = self.t.e, self.obj
        self.bank = approach(self.bank, bank, 7 * dt)
        self.aim = approach(self.aim, 100.0 if on else 0.0, 30 * dt)
        o.pos, o.hdg, o.speed = (e.pos[0] + self.at[0], e.pos[1] + self.at[1]), self.hdg, self.v
        o.bank, o.pitch, o.state = round(self.bank, 2), 4.0 * min(1.0, max(0.0, self.v - 18) / 20), round(self.aim, 1)
        o.h = self.h + (min(40.0, self.gone * 0.08) if up is None else up)

    def free_to_go(self):
        """The one that circles does not fly off through the place of the one that hovers. It is round once in half a minute."""
        out = self.b - math.degrees(math.acos(min(1.0, self.r / (self.r + 36))))
        return self.second or self.t.e.clock > self.off + 60 or self.t.apart((self.b - 90) % 360) > 25 and all(abs(geo.turn(out, x.b)) > 32 for x in self.t.search if x.second and x.phase in ("coming", "circling") and x.obj)

    def leave(self):
        if not self.obj:
            self.obj = Obj(SEARCH, (0.0, 0.0), 0.0)
            self.obj.dead = True
            self.phase = "leaving"
        elif self.phase == "coming":                        # turns round out there, or goes home from its place
            if self.left > 500:
                self.phase, self.go_ = "leaving", (self.come + 25) % 360
                self.t.exits.append(self.go_)
            self.off = self.t.e.clock
        elif self.off is None and self.phase != "leaving":
            self.off = self.t.e.clock


class Medical:
    """Hovers beside the people who are hurt, lowers a paramedic with a stretcher on the cable, winches them up and flies away."""
    FAST, HIGH, FAR = 36.0, 34.0, 1300.0

    def __init__(self, team, wait):
        self.t, self.wait, self.obj, self.phase = team, wait, None, "waiting"
        self.crew, self.who, self.pct, self.load, self.got, self.v = None, None, 0.0, 0, 0, self.FAST
        self.h, self.at, self.hdg, self.time = self.HIGH, (0.0, 0.0), 0.0, 0.0
        self.hurt = []                                      # those it is here for, see Rescue.medical_people
        self.goal = self.course = self.way = self.home = None       # way, home: how it comes and goes, see Rescue.air_way
        self.come = self.exit = None                        # from which direction, and where to
        self.bank = self.left = 0.0
        self.town = team.field                              # at an airport: high above the buildings, and down and up only beside the aircraft
        self.high = 36.0 if self.town else self.HIGH        # and under those with the searchlights, which are 50 m up or more

    @property
    def label(self):
        return {"waiting": "Getting ready", "coming": "On the way", "lower": "Lowering a paramedic with a stretcher", "fetch": "The paramedic goes to the injured person", "lift": "Putting the injured person on the stretcher",
                "back": "Back to the cable", "hook": "Lowering the hook", "attach": "Securing the stretcher", "detach": "Releasing the stretcher", "raise": "Winching the injured person up" if self.load == 2 else "Winching the paramedic up", "leaving": f"To the hospital with {self.got} injured" if self.got else "Going home"}[self.phase]

    @property
    def hook(self):
        return geo.to_world(self.at, self.hdg, *HOOK)

    def tick(self, dt):
        t, e = self.t, self.t.e
        self.time += dt
        if self.phase == "waiting":
            self.wait -= dt
            if self.wait > 0:
                return
            self.way = Route(t.air_way(self))
            self.left, self.phase = 0.0 if e.config["instant"] else self.way.length, "coming"
            self.hdg = self.course
            self.obj = Obj(MEDICAL, self.goal, self.hdg, self.high)
            self.obj.fly = "own"
        o = self.obj
        if self.phase == "coming":
            want = min(self.FAST, 0.6 + math.sqrt(2 * 0.9 * max(0.0, self.left)))
            self.v = approach(self.v, want, 2.5 * dt)
            self.left = max(0.0, self.left - self.v * dt)
            self.at, self.hdg = self.way.pose(self.way.length - self.left, 30.0)
            self.h = LOW + (self.high - LOW) * min(1.0, self.left / (45 if self.town else 170))
            if self.left <= 0.02:
                self.v, self.hdg, self.at = 0.0, self.course, self.goal
                self.go("lower", 1)
        elif self.phase == "lower":
            self.pct=100*motion7.smooth((self.time-2)/13)
            if self.pct>=100:
                self.go("detach",1)
        elif self.phase=="detach":
            if self.time>=motion7.TRANSFER:
                self.load = 0
                self.crew = Person("MX Medics", self.hook, self.hdg, speed=1.25)
                e.people.append(self.crew)
                self.fetch()
        elif self.phase == "back":
            if not self.crew.way and abs(geo.turn(self.crew.obj.hdg, self.hdg)) < 1.5:
                self.go("hook", 0)
        elif self.phase == "hook":                      # the cable comes down again
            self.pct = min(100.0, self.pct + dt * 100 / 9)
            if self.pct >= 100 and self.time > 5:
                self.load, self.crew.obj.dead, self.crew = 2 if self.who else 1, True, None
                self.go("attach",self.load)
        elif self.phase=="attach":
            if self.time>=motion7.TRANSFER:
                self.go("raise", self.load)
        elif self.phase == "raise":
            self.pct=100*(1-motion7.smooth((self.time-.4)/13))
            if self.pct <= 0:
                self.got += self.load == 2
                self.load, self.who = 0, None
                if self.hurt and self.got:
                    self.go("lower", 1)
                else:
                    self.phase = "leaving"
                    e.note("The medical helicopter is on its way to the hospital" + (f" with {self.got} injured" if self.got else ""))
        elif self.phase == "leaving":
            self.pct = max(0.0, self.pct - dt * 8)
            up = self.town and self.h < self.high - 1
            self.v = min(42.0, self.v + 2.2 * dt) if not up else 0.0
            self.h = min(self.high if self.town and (self.left or 0.0) < 260 else 70.0, self.h + (4.0 if up else 2.0) * dt)
            if self.home is None:                       # its own way out, from wherever it is
                self.home, self.left = Route(t.air_way(self, True)), 0.0
            self.left += self.v * dt
            self.at, self.hdg = self.home.pose(self.left, 30.0)
            if self.left > 1700:
                o.dead = True
        if self.phase in ("fetch", "back", "lift") and self.pct > 55:       # out of their way
            self.pct = max(55.0, self.pct - dt * 9)
        if self.phase in ("fetch", "lift", "back") and (self.crew.obj.dead or self.time > 120):         # taken away in the meantime, or stuck: nobody waits for ever
            self.crew.obj.dead = True
            self.who = self.crew = None
            self.phase, self.load = "leaving", 0
        o.pos, o.speed, o.h = self.at, self.v, self.h
        lean = geo.turn(o.hdg, self.hdg) / dt if dt > 0 and self.phase in ("coming", "leaving") else 0.0           # degrees a second to the right
        self.bank = approach(self.bank, -math.degrees(math.atan(math.radians(max(-20.0, min(20.0, lean))) * self.v / 9.81)), 9 * dt)
        o.hdg, o.bank = self.hdg % 360, round(self.bank, 2)
        o.pitch = round(6.0 * min(1.0, self.v / 30) - 5.0 * (self.phase == "coming" and self.v < 28) * min(1.0, self.v / 8), 1)
        o.state = motion7.cable(self)             # as the model reads it

    def go(self, phase, load):
        self.phase, self.load, self.time = phase, load, 0.0

    def fetch(self):
        """On foot to the next one who is hurt, and back with them."""
        self.go("fetch", 0)
        t, crew = self.t, self.crew
        self.who = self.hurt.pop(0) if self.hurt else None
        if not self.who:
            crew.face = self.hdg
            self.go("back", 0)
            return
        at, home = self.who.obj.pos, self.hook

        def lift():
            if self.crew is not crew or crew.obj.dead:
                return
            self.who.obj.dead = True
            crew.load, crew.face = 2, self.hdg
            self.go("back", 0)
            crew.go([home])

        def there():
            self.go("lift", 0)
            t.e.after(6.0, lift)
        crew.go([geo.lerp(at, home, min(1.0, 1.7 / max(0.1, geo.dist(at, home))))], there)

    def leave(self):
        for p in self.hurt:
            p.obj.dead = True
        self.hurt = []
        if not self.obj:
            self.obj = Obj(MEDICAL, (0.0, 0.0), 0.0)
            self.obj.dead = True
            return
        if self.phase == "leaving":
            return
        if self.crew:
            self.crew.obj.dead = True
            self.crew = None
        # A recall must not drag the load sideways. Reverse the descent
        # or the release at the current frame and finish the lift in place.
        if self.phase in ("attach","raise"):
            return
        if self.phase=="detach":
            self.phase,self.time="attach",max(0.,motion7.TRANSFER-self.time)
            return
        if self.phase=="lower":
            self.phase,self.time="raise",.4+min(13.,max(0.,15.-self.time))
            return
        self.phase,self.load="leaving",0


# At an airport nobody but them calls in a helicopter: (what they are called, their vehicles, what they say on the radio)
CALLERS = {"search": ("Fire chief", ("command", "crash", "engine"), ("I need a helicopter with a searchlight over the aircraft. We can't see behind the tail from down here.", "Send me a helicopter with a good lamp, please. I'd like to be sure that nobody's left out there.")),
           "medical": ("Paramedic", ("ambulance",), ("I've got people here who can't wait for the road. I need a helicopter, please.", "We need to fly somebody out. There's room for the cable beside the aircraft, and I'll wave."))}


class Rescue:
    wide, reach = WIDE, REACH

    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.boats, self.search, self.medical = [], [], []
        self.saved = self.total = 0
        self.gap, self.since, self.until, self.over, self.event = 2.5, None, None, None, None
        self.called = False                 # for this evacuation, by itself
        self.text = ""
        self.exits = []                     # the directions in which helicopters have left
        self.asked, self.radio = None, 0.0  # at an airport: which helicopters the pilot has asked for, and seconds until somebody has called them in

    @property
    def on(self):
        return bool(self.boats or self.search or self.medical)

    @property
    def guest(self):
        """These are for another aircraft, not for the pilot's own, see others.py."""
        return hasattr(self.e, "main")

    def mates(self, near=None):
        """Those of the other aircraft that are looked after, all of them or only close by."""
        return [f.rescue for f in self.e.fellows if near is None or geo.dist(f.pos, self.e.pos) < near]

    def left(self, k):
        """How many helicopters of that sort are free for this aircraft: all aircraft share what there is for one."""
        away = lambda x: x.phase == "leaving" or getattr(x, "off", None) is not None
        return max(0, PAIR - sum(max(sum(not away(x) for x in getattr(t, k)), (t.asked or {}).get(k, 0)) for t in self.mates()))

    @property
    def field(self):
        """An evacuation at an airport: helicopters come if the pilot calls them, never by themselves."""
        e = self.e
        return bool(e.ac and e.ac["ground"] and e.airport and not e.wild and not e.afloat and e.evac.on and not e.evac.packing)

    @property
    def may(self):
        return self.e.afloat or self.e.wild or self.field

    # ------------------------------------------------ orders
    def usual(self):
        """How many boats such an aircraft needs."""
        n = self.e.evac.seats()
        return 1 if n < 30 else 2 if n < 120 else 3

    def pair(self):
        """How many helicopters of each sort."""
        return PAIR if self.e.evac.seats() >= 120 else 1

    def call(self, q=None, event=None):
        """q: boats, search, medical: how many of each, or yes and no; what is not said comes as usual. More can be called, those who are here stay."""
        e, q = self.e, q or {}
        if self.field and "by" not in q:
            return self.ask(q)
        if not e.ac or not self.may:
            e.note("Helicopters come during its evacuation" if self.guest else "Boats and helicopters come when you are on the water or away from an airport, helicopters also during an evacuation at an airport", "warn")
            return False

        def many(k, most, usual):
            x = q.get(k)
            return usual if x is None or x is True else 0 if x is False or not isinstance(x, (int, float)) else max(0, min(most, int(x)))
        n = many("boats", MOST, self.usual())
        new = []
        have = [b for b in self.boats if b.phase != "leaving"]
        self.event = event if event is not None else self.event
        self.until = self.over = None
        if e.afloat:
            for k in range(len(have), n):
                self.boats.append(Boat(self, 6.0 + 9.0 * k + e.rng.uniform(0, 4)))
            if n > len(have):
                new.append(f"{n - len(have)} rescue boats" if n - len(have) > 1 else "a rescue boat")
        here = [x for x in self.search if x.phase != "leaving" and x.off is None]
        more = min(many("search", PAIR, self.pair()), self.left("search")) - len(here)
        for k in range(more):
            self.search.append(Search(self, 4.0 + 16.0 * k, any(not x.second for x in here)))
            here.append(self.search[-1])
        if more > 0:
            new.append("two helicopters with searchlights" if more > 1 else "a helicopter with a searchlight")
        more = 0 if e.afloat else min(many("medical", PAIR, self.pair()), self.left("medical")) - sum(x.phase != "leaving" for x in self.medical)
        for k in range(more):
            self.medical.append(Medical(self, 22.0 + (42.0 if self.field else 14.0) * k))
            self.medical_people(self.medical[-1])
        if more > 0:
            new.append("two medical helicopters" if more > 1 else "a medical helicopter")
        dry = bool(q.get("medical")) and e.afloat               # asked for, but it cannot help there
        e.note((("On the way: " + ", ".join(new)) if new else "" if dry else "They are all there already") + (". " if new and dry else "") + "Medical helicopters only come on land: on the water the boats take the injured aboard" * dry, "warn" if dry else "info")
        return bool(new)

    def caller(self, what):
        """Who calls in helicopters of this kind: the fire chief those with the light, a paramedic the medical ones. If that one is not coming at all: the other one.
        None: nobody is there yet."""
        team = [u for u in self.e.fleet if not u.scene]
        there = lambda k: any(u.kind in CALLERS[k][1] and not u.hidden and not u.moving for u in team)
        if there(what) or any(u.kind in CALLERS[what][1] for u in team):
            return CALLERS[what] if there(what) else None
        return next((CALLERS[k] for k in CALLERS if there(k)), None)

    def ask(self, q):
        """The pilot would like helicopters. Somebody on the ground has to call them in."""
        e = self.e
        n = {k: max(0, min(PAIR, int(q[k]))) if isinstance(q.get(k), (int, float)) and not isinstance(q[k], bool) else 0 if q.get(k) is False else self.pair() for k in CALLERS}
        here = {k: sum(x.phase != "leaving" and getattr(x, "off", None) is None for x in getattr(self, k)) for k in n}
        n, wish = {k: min(v, self.left(k)) for k, v in n.items() if min(v, self.left(k)) > here[k]}, [k for k, v in n.items() if v > here[k]]
        if not n:
            e.note("The other helicopters are busy at another aircraft: send them home there first" if wish else "They are all there already", "warn" if wish else "info")
            return False
        soon = e.config["rescue"] and not self.called         # more help sets out by itself a few seconds after an evacuation began
        if not soon and not any(u.kind in kinds and not u.scene for u in e.fleet for _, kinds, _ in CALLERS.values()):
            e.note("Call fire trucks or an ambulance first: the fire chief or a paramedic at the aircraft calls in the helicopters", "warn")
            return False
        self.asked, self.radio = n, e.rng.uniform(4.0, 8.0)
        if not any(self.caller(k) for k in n):
            e.note("The fire chief or a paramedic calls them in as soon as they are at the aircraft")
        return True

    def call_in(self, dt):
        """Whoever is there takes the radio."""
        if not self.field:
            self.asked = None
            return
        ready = {k: n for k, n in self.asked.items() if self.caller(k)}
        if not ready:
            return
        self.radio -= dt
        if self.radio > 0:
            return
        self.asked = {k: n for k, n in self.asked.items() if k not in ready} or None
        self.radio = 5.0
        for who, k in {self.caller(k)[0]: k for k in ready}.items():
            self.e.note(f"{who} on the radio: {self.e.rng.choice(CALLERS[k][2])}")
        self.call({**{k: False for k in CALLERS}, **ready, "by": True})

    def send_home(self, who, i=None):
        """One of them: "search", "medical" (number i, else the last one), "boat" (number i, else the one with the least to do) or "boats"."""
        e, fly = self.e, [x for x in {"search": self.search, "medical": self.medical}.get(who, ()) if x.phase != "leaving" and getattr(x, "off", None) is None]
        if fly:
            x = next((x for x in fly if getattr(self, who).index(x) == i), fly[-1])
            x.leave()
            e.note(("A" if len(fly) > 1 else "The") + (" helicopter with a searchlight goes home" if who == "search" else " medical helicopter goes home"))
        elif who in ("boat", "boats"):
            here = sorted((b for b in self.boats if b.phase != "leaving" and not b.away), key=lambda b: (b.phase == "there", b.got, -self.boats.index(b)))
            if who == "boat":
                here = [b for b in here if self.boats.index(b) == i] or here[:1]
            for k, b in enumerate(here):
                b.leave(11.0 * k)
            if here:
                e.note("The rescue boats go home" if who == "boats" else "One rescue boat goes home")
        else:
            return False
        self.boats = [b for b in self.boats if not (b.obj and b.obj.dead)]
        return True

    def home(self):
        """Everybody goes back."""
        self.asked = None
        for i, b in enumerate(sorted(self.boats, key=lambda b: -abs(b.at[0]))):
            b.leave(11.0 * i)
        for x in [*self.search, *self.medical]:
            x.leave()
        self.until = None

    def clear(self):
        for o in self.objects():
            o.dead = True
        self.reset()

    def event_over(self, n, cancelled):
        if self.on and n is not None and n == self.event:
            self.until = self.e.clock + (5.0 if cancelled else 600.0 if self.e.afloat else 90.0)

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        self.by_itself()
        if self.asked:
            self.call_in(dt)
        if not self.on:
            return
        if not self.may or e.gs > (FAST if e.afloat else 3):         # on the water it always drifts a little
            self.over = (self.over or 0.0) + dt
            if self.over > 6:                       # it flies again, or drives away, or the evacuation is over
                self.home()
        else:
            self.over = None
        for x in [*self.boats, *self.search, *self.medical]:
            if not (x.obj and x.obj.dead):
                x.tick(dt)
        for b in self.boats:
            if b.obj and b.obj.dead:
                for m in b.men:
                    m.obj.dead = True
        self.boats = [b for b in self.boats if not (b.obj and b.obj.dead)]
        self.search, self.medical = ([x for x in q if not (x.obj and x.obj.dead)] for q in (self.search, self.medical))
        self.swimmers()
        self.finish()

    def by_itself(self):
        """An evacuation: help comes without being asked, unless that is switched off. On the water boats and helicopters, in open country helicopters and
        everybody from town, at an airport as many vehicles as such an aircraft needs."""
        e, ev = self.e, self.e.evac
        if not ev.on or ev.packing:
            self.since, self.called = None, False
            return
        if self.called or not e.config["rescue"]:
            return
        self.since = e.clock if self.since is None else self.since
        if e.clock - self.since > 8:
            self.called = True
            if not e.afloat and not e.wild:
                self.more_vehicles()
                if e.ac.get("night") and not e.at_stand() and not self.search:           # in the dark, out on a taxiway or runway: the fire chief wants light, without being asked
                    self.asked, self.radio = {"search": 1, **(self.asked or {})}, e.rng.uniform(4.0, 8.0)
                return
            self.call({}, ev.event)
            if e.wild and not (e.around and (e.mission or {}).get("mine")):         # whoever the pilot chose is enough
                e.dispatch({"where": "now", "units": dict(OUT_THERE)}, ev.event)

    def more_vehicles(self):
        """At an airport: whoever is still missing, seen from the size of the aircraft. Not when the pilot has said since the evacuation began who is to come."""
        e, ev = self.e, self.e.evac
        m = e.mission or {}
        if not e.airport or m.get("mine") and m.get("since", 0.0) >= self.since:
            return
        n = min(ev.seats(), 30) if (getattr(ev, "order_", None) or {}).get("crew") else ev.seats()           # a freighter: only its pilots
        want = e.real(next(w for least, w in AT_HOME if n >= least))
        here = [u.kind for u in e.fleet if not u.scene and u.leaving is None]
        fire = [k for k in want if k in ("crash", "engine")]                    # one fire truck is as good as another
        spare = sum(here.count(k) for k in ("crash", "engine")) - sum(min(here.count(k), want[k]) for k in fire)
        for k in reversed(fire):
            less = min(spare, max(0, want[k] - here.count(k)))
            want[k], spare = want[k] - less, spare - less
        want = {k: q for k, q in want.items() if q > here.count(k)}
        if not want:
            return
        e.mission = e.mission or {"where": "now", "want": {}, "label": "", "phase": "onscene"}
        e.parked_at = e.parked_at or e.pos
        new = e.ensure_units(want, False, ev.event or 0, False)
        if new:
            e.station(new)
            e.note(f"More help is on its way to the evacuation: {len(new)} vehicles" if len(new) > 1 else f"More help is on its way to the evacuation: {new[0].name}")

    def finish(self):
        """Who has nothing left to do goes home."""
        e, sea = self.e, self.e.evac.sea
        people = e.afloat and (e.evac.wait or self.waiting())           # nobody leaves as long as somebody is still aboard who wants to get out
        if self.until and e.clock > self.until and not people and all(x.phase in ("waiting", "leaving") for x in self.medical):
            self.home()
        here = [b for b in self.boats if b.phase == "there"]
        if e.afloat and here and self.boats and not any(b.phase == "leaving" or b.away for b in self.boats) and all(b.idle > (14 if self.saved else WAIT) for b in here) and len(here) == len(self.boats) and not people:
            if self.saved:
                e.note(f"Everybody has been rescued: {self.saved} people")
                e.after(20.0, lambda: sea.on and not sea.packing and not self.waiting() and e.evac.pack())
            self.home()
        elif not e.afloat:
            for x in self.search:
                if x.phase == "circling" and x.on > (90 if not self.medical and not self.field else 600) + 20 * x.second:
                    x.leave()

    # ------------------------------------------------ people on the water
    def waiting(self):
        """How many still have to be taken aboard."""
        ev, sea = self.e.evac, self.e.evac.sea
        if not sea.on or sea.packing:
            return 0
        return sea.left + sum(p.count for p in ev.folk if not p.obj.dead) + sum(x.people for x in sea.rafts)

    def there(self, x):
        """How many are on raft x."""
        return x.people + sum(p.count for p in self.e.evac.folk if p.exit is x and p.phase in ON_RAFT and not p.boat and not p.obj.dead)

    def on_side(self, side):
        """Those in the water and on the wing there."""
        return [p for p in self.e.evac.folk if not p.boat and not p.obj.dead and (p.phase in WET or p.role == "wing") and (p.loc[1] if p.phase in WET else p.exit.side) * side > 0]

    def fetch(self, b):
        """The next one for this boat. False: nobody."""
        e, sea, x = self.e, self.e.evac.sea, b.goal["raft"]
        if not sea.on or sea.packing:
            return False
        self.total = max(self.total, self.saved + self.waiting())
        self.gap = max(0.8, min(2.6, 170 * max(1, len(self.boats)) / max(1, self.total)))
        if b.goal.get("waits"):                                     # off the wing tips: closer once the slides float, or to those who stand on a wing or swim
            if self.busy(b) or not sea.done:
                return True
            b.plan = self.next_place(b, True)
            if not b.plan:
                far = [p for p in e.evac.folk if not p.boat and not p.obj.dead and p.phase in ("swim", "stand")]
                if not far:
                    return False
                p = min(far, key=lambda p: geo.dist(p.loc, (b.at[1], b.at[0])))
                b.plan = self.place(None, 1 if p.loc[1] > 0 else -1, self.others(b), p.loc)
            return True
        close = x and self.there(x) and sea.snug(x, b)              # its crew pull the raft over while they help the swimmers
        side, folk = b.goal["side"], self.on_side(b.goal["side"])
        off = lambda p: geo.dist(p.loc, (b.at[1], b.at[0]))
        for p in sorted((p for p in folk if p.phase == "swim" and p.wet > 2), key=off)[:3]:
            way = self.swim(b, p.loc)
            if way:
                p.boat, p.ladder = b, way[2]
                p.act(p.to_boat(way))
                return True
        if x and self.there(x):
            p = sea.next_off(x) if close else None
            if p:
                p.boat = b
                p.act(p.leave_raft())
            return True
        out = [p for p in folk if p.role == "wing" and p.phase == "stand"]
        if out:
            p = min(out, key=off)
            for _ in range(3):                                      # off one edge of the wing or the other, and straight to the boat
                swim = sea.swim_from(p.exit)
                way = swim and self.swim(b, swim[1])
                if way:
                    p.role, p.boat, p.ladder = "water", b, way[2]
                    p.act(p.off_wing(*swim[:2], way))
                    return True
        if any(p.boat is b for p in e.evac.folk) or self.busy(b):
            return True
        if not sea.left and not any(p.exit is x and p.phase != "swim" for p in e.evac.folk):
            b.plan = self.next_place(b, True)
            if b.plan:
                return True
        if sea.left > 0:
            return True
        far = [p for p in e.evac.folk if not p.boat and not p.obj.dead and p.phase in ("swim", "stand") and not any(geo.dist(p.loc, o.goal["at"][::-1]) < 32 for o in self.others(b))]          # another boat is closer, or will be
        if far and b.idle > 8:                                      # out of reach from here: go to them
            p = min(far, key=lambda p: geo.dist(p.loc, (b.at[1], b.at[0])))
            if b.idle > 45:                                         # it cannot get there either: nobody is left behind
                p.obj.dead = True
                b.take(p.count)
                return True
            if b.after is not p:
                b.after, b.plan = p, self.place(None, 1 if p.loc[1] > 0 else -1, self.others(b), p.loc)
        return False

    def swim(self, b, q):
        """The way through the water from q (ahead, right) to the side of boat b, around rafts, boats and the aircraft: (points, which way to face there, which place it is). None: there is none."""
        e, c = self.e, self.e.craft
        rafts = [x for x in e.evac.sea.rafts if x.side * b.at[0] > 0]
        hulls = [o for o in self.boats if o.obj and o.phase in ("there", "ready")]
        taken = [p.ladder for p in e.evac.folk if p.boat is b and p.ladder]
        ends = [(p, d, key, 2.5 * taken.count(key)) for p, d, key in b.ladders()]

        def open_(p):
            if c.within(p, 0.45) or any(abs(p[0] - r.f) < r.half + 0.25 and r.out < p[1] * r.side < max(r.now, r.aim * bool(r.boat)) + r.size + 0.35 for r in rafts):
                return False
            for o in hulls:
                z, w = geo.to_local(o.at, o.dir, (p[1], p[0]))
                if abs(z) < BOW + 0.3 and abs(w) < WIDE + 0.25:
                    return False
            return True

        def free(a, z, first):
            n = max(1, int(geo.dist(a, z) * 2))
            return all(open_(p) for i in range(1, n + 1) for p in [geo.lerp(a, z, i / n)] if not first or geo.dist(a, p) > 0.8)
        side = 1 if b.at[0] > 0 else -1
        bends = [(f, r) for o in hulls for z in (-BOW - 0.9, BOW + 0.9) for s in (-1, 1) for r, f in [geo.step(geo.step(o.at, o.dir, z), o.dir + 90, s * (WIDE + 0.9))]]
        bends += [x.on(x.size + 1.0, s * (x.half + 0.9))[:2] for x in rafts if abs(x.f - q[0]) < 30 for s in (-1, 1)]
        bends += [(q[0] + k, side * r) for k in (0, 4, -4, 9, -9, 14, -14) for r in (abs(q[1]) + 4, (abs(q[1]) + abs(b.at[0])) / 2, c.span / 2 + 3)]
        far = lambda p: min(geo.dist(p, z[0]) + z[3] for z in ends)
        heap, done, n = [(far(q), 0, 0.0, q, None, [])], set(), 0
        while heap and n < 260:                                     # a way is only looked at once it is the most promising one
            _, _, long, p, end, way = heapq.heappop(heap)
            if (p, end is not None) in done or way and not free(way[-1], p, len(way) == 1):
                continue
            done.add((p, end is not None))
            if end:
                return [*way[1:], p], end[1], end[2]
            for z in ends:
                n += 1
                d = long + geo.dist(p, z[0]) + z[3]
                heapq.heappush(heap, (d, n, d, z[0], z, [*way, p]))
            if len(way) < 4:
                for w in bends:
                    if (w, False) not in done:
                        n += 1
                        d = long + geo.dist(p, w) + 0.3
                        heapq.heappush(heap, (d + far(w), n, d, w, None, [*way, p]))
        return None

    def busy(self, b):
        """Is another boat looking for its place? One after the other, so that they never choose the same."""
        return any(o.plan or o.later for o in self.boats if o is not b)

    def swimmers(self):
        """A boat has gone without those who were on their way to it: another one comes."""
        for p in self.e.evac.folk:
            b = getattr(p, "boat", None)
            if b and p.phase not in ("climb", "deck") and (b not in self.boats or b.phase == "leaving" or b.away):
                p.boat = p.ladder = None

    # ------------------------------------------------ where boats go
    def next_place(self, b, more=False):
        """The raft that needs a boat most: {"raft", "at", "dir", "side"}. more: only if somebody is still waiting there."""
        e, sea = self.e, self.e.evac.sea
        others = self.others(b)
        busy, best = {id(o.goal["raft"]) for o in others if o.goal["raft"]}, None
        for x in sea.rafts if sea.done and not sea.packing else []:
            n = self.there(x)
            help_ = len(self.on_side(x.side)) if all(o.goal["side"] != x.side for o in others) else 0
            if id(x) in busy or more and not n + help_ or b.goal and b.goal["raft"] is x:
                continue
            k = n + help_ + (25 if all(o.goal["side"] != x.side for o in others) else 0)
            if best is None or k > best[0]:
                best = (k, x)
        if best:
            return self.place(best[1], best[1].side, others)
        if more:
            return None
        return self.wait_place(others)

    def wait_place(self, others):
        """Well off the wing tips, pointing the way they came: there they wait until somebody needs them. A generator like place(), done at once."""
        c = self.e.craft
        r, side = c.span / 2 + OFF, 1 if sum(o.goal["side"] for o in others) < 0 else -1
        q = next(q for q in [(s * r, f) for f in (c.nose - 12, c.tail + 6, c.nose + 40, c.tail - 45) for s in (side, -side)] if all(geo.dist(q, o.goal["at"]) > 28 for o in others))
        d = 180.0 if q[1] > (c.nose + c.tail) / 2 else 0.0
        return {"raft": None, "waits": True, "at": q, "dir": d, "side": 1 if q[0] > 0 else -1, "way": [geo.step(q, d, -80), q]}
        yield

    def others(self, b):
        """The other boats that have a place."""
        return [o for o in self.boats if o is not b and o.goal and o.phase != "leaving"]

    def in_the_way(self, b):
        """Is another boat where b is about to go? Those who lie still, those further ahead and those with the lower number have priority."""
        reach, k = b.v * b.v / 6 + BOW + 4, self.boats.index(b)
        for i, o in enumerate(self.boats):
            if o is b or not o.obj or geo.dist(o.at, b.at) > reach + 3 * BOW + 12:
                continue
            to = 0.0 if not o.way else o.v * o.v / 6 + 3
            ends = geo.step(o.at, o.dir, -BOW - 1), geo.step(o.at, o.dir, BOW + to)
            mine = geo.step(b.at, b.dir, -BOW), geo.step(b.at, b.dir, BOW)
            if o.way and abs(geo.turn(b.dir, o.dir)) < 60:              # the same way: whoever is behind waits
                if geo.dist(o.at, mine[1]) > geo.dist(o.at, mine[0]) or b.v < o.v - 3 and geo.dist(o.at, b.at) > 3 * BOW:
                    continue
            elif o.way and i > k and geo.seg_point(b.at, *ends)[0] > 2 * WIDE + 1:      # it gives way to b
                continue
            if any(geo.seg_point(b.way.at(b.s + z), *ends)[0] < 2 * WIDE + 2.5 for z in range(int(BOW), int(reach) + 1, 2)) and geo.dist(o.at, mine[1]) < geo.dist(o.at, mine[0]):
                return True
        return False

    def hits(self, q, d, others=()):
        """Would a boat at q, heading d, touch the aircraft, a raft or one of the others where they lie?"""
        c, rafts = self.e.craft, self.e.evac.sea.rafts
        out = [max(x.rest, x.aim) if x.boat in others else x.rest for x in rafts]                # where they lie, or are pulled to by one of the others
        for z in (-BOW, -2.6, 0.0, 2.6, BOW):
            r, f = p = geo.step(q, d, z)
            if c.within((f, r), WIDE + 0.8) or any(abs(f - x.f) < x.half + WIDE + 0.2 and x.out - 1 < r * x.side < far + x.size + WIDE + 0.2 for x, far in zip(rafts, out)):
                return True
            if any(geo.seg_point(p, *(geo.step(o.goal["at"], o.goal["dir"], k) for k in (-BOW, BOW)))[0] < 2 * WIDE + 1.0 for o in others):
                return True
        return False

    def place(self, x, side, others, near=None):
        """Beside the outer end of raft x, with the after deck there. Without a raft: beside somebody in the water, or beside the front of the aircraft.
        A generator, so that no frame takes long: see think()."""
        c, sea, can = self.e.craft, self.e.evac.sea, []
        f0, r0 = (x.f, x.rest + x.size) if x else (near[0], abs(near[1]) + 1.0) if near else (c.nose - 8, c.width / 2 + 4)
        for k in range(0, 70):
            for d in (0.0, 180.0):
                for shift in (REACH, REACH + 0.8, REACH - 0.8):
                    can.append((k + abs(shift - REACH) + 2.0 * ((d == 0) != (f0 > 0)), (side * (r0 + WIDE + 0.5 + 0.5 * k), f0 + (shift if d == 0 else -shift)), d))
        ways = [p for o in others if o.way for p in [*o.way.pts[int(o.way.index(o.s))::3], *(o.then or [])[::3]]]      # nobody lies down where another one is still to pass
        for i, (_, q, d) in enumerate(sorted(can)):
            if i % 40 == 39:
                yield
            ends = [geo.step(q, d, z) for z in (-BOW, BOW)]
            if self.hits(q, d) or any(geo.seg_point((r, f), *ends)[0] < WIDE + 0.7 for f, r in sea.swimmers) or any(geo.dist(q, o.goal["at"]) < 12 for o in others) or any(geo.dist(p, q) < 12 and geo.seg_point(p, *ends)[0] < 2 * WIDE + 1 for p in ways):
                continue
            g = {"raft": x, "at": q, "dir": d, "side": side}
            g["way"] = yield from self.way_in(g, others)
            if g["way"]:
                return g
        k = 0
        while any(geo.dist((side * (c.span / 2 + 20), f0 + k), q) < 15 for q in [*(o.goal["at"] for o in others), *ways * (abs(k) < 90)]):           # no room at all: off the wing tip, pointing at the aircraft
            k = -k if k > 0 else 5 - k
        q = side * (c.span / 2 + 20), f0 + k
        return {"raft": x, "at": q, "dir": -90.0 * side % 360, "side": side, "way": [geo.step(q, 90 * side, 30), q]}

    def think(self, b):
        """A few steps of the search boat b is waiting for. Returns the place once it is found."""
        for _ in range(3):
            try:
                next(b.plan)
            except StopIteration as end:
                b.plan = None
                return end.value
        return None

    def way_in(self, g, others=()):
        """A curve from outside the wing tips to the place g, there alongside. None: there is none that touches nothing. A generator like place()."""
        c, q, side = self.e.craft, g["at"], g["side"]
        wide = max(0.0, c.span / 2 + 14 - abs(q[0])) + 26
        end = geo.step(q, g["dir"], -2.5)
        for r in (11.0, 8.0, 6.0):
            for a in (0, 20, -20, 40, -40, 60, -60):
                h = (90 * side + a) % 360                               # the way out
                far = geo.step(q, h, wide / math.cos(math.radians(a)))
                most = geo.dist(far, q) * 1.35 + 14
                for pts in geo.dubins(far, (h + 180) % 360, end, g["dir"], r)[:3]:
                    if len(pts) > most + 3:                             # about a metre from one to the next
                        break
                    pts = [*pts, *(geo.step(end, g["dir"], z) for z in (1.2, 2.5, 3.7, 4.9))]
                    n = len(pts) - 1                                    # from the end, where it is narrow: most of them fail there
                    if not any(self.hits(pts[i], geo.heading(pts[max(0, i - 3)], pts[min(n, i + 3)]), others) for i in range(n - 2, -1, -2)):
                        return pts[:-2]
                yield
        return None

    def way_out(self, b):
        """The same the other way: from where the boat lies."""
        return b.goal["way"][::-1] if b.out == "astern" or not b.out else b.out

    def move(self, b, goal):
        """To another raft, around the aircraft and its wings, and around the boats that lie still."""
        c, out, into, side, others = self.e.craft, self.way_out(b), goal["way"], b.goal["side"], self.others(b)
        for more in (18, 32, 46, 60, 74):
            a, z = geo.step(out[-1], geo.heading(out[-2], out[-1]), more), geo.step(into[0], geo.heading(into[1], into[0]), more)
            ring = []
            if goal["side"] != side:
                f = min((c.nose + 16 + more, c.tail - 16 - more), key=lambda f: abs(f - a[1]) + abs(f - z[1]))
                ring = [(a[0], f), (z[0], f)]
            pts = geo.fillet([out[-1], a, *ring, z, into[0]], 14.0)
            way = Route(pts)
            if not any(self.hits(*way.pose(s, 6.0), others) for s in range(0, int(way.length), 4)):
                break
        pts = [*out[:-1], *pts, *into[1:]]
        end = b.later[2] if b.later else self.e.clock + 80
        for o in self.boats:                                        # two ways that cross: this one goes when the other boat is through
            if o is not b and o.way and self.e.clock < end:
                left = [*o.way.pts[int(o.way.index(o.s))::4], *(o.then or [])[::4]]
                if any(geo.dist(p, q) < 2 * BOW + 2 for p in pts[::4] for q in left):
                    b.later = goal, self.e.clock + 2.0, end
                    return
        b.later = None
        b.sail(pts, "coming")
        b.goal = goal

    # ------------------------------------------------ the ways through the air
    def apart(self, h):
        """Degrees between h and the nearest direction in which another helicopter has left."""
        self.exits = self.exits if self.search or self.medical else []
        return min((abs(geo.turn(h, x)) for x in self.exits), default=180.0)

    def air_way(self, m, out=False):
        """How medical helicopter m comes to its place, or leaves it (out): from a direction of its own, away from those of all the others, and in a wide
        curve onto the last straight part. Never over the aircraft."""
        e, c = self.e, self.e.craft
        used = [(x.come, 1.0) for x in self.search if x.obj] + [(x.come, 1.0) for x in self.medical if x is not m and x.come is not None] + [(d, 1.0) for d in self.exits]
        used += [(m.come, 0.5)] if out and m.come is not None else []
        at, h = (m.at, m.hdg) if out else (m.goal, m.course)
        best = None
        gate = self.field and e.at_stand()                  # the terminal is somewhere in front of the nose
        for a in range(0, 360, 10):
            to = a + e.rng.uniform(-4, 4)
            turns = abs(geo.turn(h if out else h + 180, to))            # how much of a curve that is
            if turns > 125:
                continue
            joint = geo.step(at, h, 150 if out else -250)
            pts = geo.fillet([at, joint, geo.step(joint, to, 1700 if out else 1100)], 130.0 if out else 150.0)
            over = sum(c.within(e.l(p), 16) for p in Route(pts, 15.0).pts[2:40])
            cost = 200 * over + 150 * bool(gate and abs(geo.turn(e.hdg, to)) < 95) + turns * 0.12 + sum(k * max(0.0, 75 - abs(geo.turn(to, d))) for d, k in used) + 100 * (out and self.apart(to) < 25) + e.rng.uniform(0, 12)
            if best is None or cost < best[0]:
                best = (cost, to % 360, pts)
        if out:
            m.exit = best[1]
            self.exits.append(best[1])
            return best[2]
        m.come = best[1]
        return best[2][::-1]

    def parked(self):
        """Other aircraft at the airport: (where, how far a hovering helicopter has to stay away)."""
        e, room = self.e, lambda span: max(24.0, (span or 36.0) * 0.6 + 12.0)
        m = e.main if self.guest else e                         # for another aircraft the pilot's own one is one of the others
        if not m.others or not e.frame:
            return []
        out = [(e.frame.xy(q["lat"], q["lon"]), room(q.get("span"))) for no, q in m.others.rows.items() if q.get("lat") is not None and not (self.guest and no == e.no)]
        return out + ([(m.pos, room(m.craft.span))] if self.guest and m.ac and m.ac["ground"] else [])

    # ------------------------------------------------ the medical helicopter
    def medical_people(self, m):
        """Chooses where helicopter m hovers, and its heading: against the wind if the way there is free. The injured lie between it and the aircraft."""
        e, c, ev = self.e, self.e.craft, self.e.evac
        others = [x for t in (self, *self.mates()) for x in t.medical if x is not m and x.goal]
        apart = lambda p, h: all(geo.dist(geo.step(p, h, k), x.goal) > 27 and geo.dist(p, geo.step(x.goal, x.course, k)) > 27 for x in others for k in range(-180, 181, 9))        # out of each other's way
        wind, best = (e.wind_to + 180) % 360 if (e.ac.get("wind") or (0, 0))[1] > 3 else e.hdg, None
        cars = [u.goal if u.moving and u.goal else u.pos for u in e.units if not u.hidden]
        folk = [g["at"] for g in ev.spots.values()]
        slides = [e.w(x.f, x.side * x.reach) for x in ev.exits]
        gate, parked = self.field and e.at_stand(), self.parked() if self.field else []
        for a in range(0, 360, 15):
            for d in range(int(c.width), int(c.length / 2 + 60), 5):
                p = geo.step(e.pos, a, d)
                gap = c.clearance(e.l(p))
                if gate and e.l(p)[0] > c.nose - 14 or any(geo.dist(p, q) < room for q, room in parked):
                    continue
                if not 26 <= gap <= 50 or any(geo.dist(p, q) < 17 for q in cars) or any(geo.dist(p, q) < 24 for q in folk + slides):
                    continue
                to = geo.heading(p, e.pos)
                lie = next((geo.step(p, to, k) for k in (15, 12, 9) if c.clearance(e.l(geo.step(p, to, k))) > 7), None)
                if not lie or any(geo.dist(lie, q) < 8 for q in cars) or e.engine_zone(e.l(lie)):
                    continue
                if any(geo.dist(lie, x.goal) < 20 or any(geo.dist(p, q.obj.pos) < 20 for q in x.hurt) for x in others):
                    continue
                for off in (0, 30, -30, 60, -60, 90, -90, 135, -135, 180):
                    h = (wind + off) % 360
                    if apart(p, h) and all(not c.within(e.l(geo.step(p, h, -k)), 24) for k in range(0, 170, 12)) and all(not c.within(e.l(geo.step(p, h, k)), 20) for k in range(0, 90, 12)):
                        cost = abs(gap - 32) + abs(off) * 0.15 + (12 if e.l(p)[0] > c.nose else 0)
                        if best is None or cost < best[0]:
                            best = (cost, p, h, lie, to)
                        break
        if best is None:                                    # nothing fits: well off to one side
            p = e.w(0, (c.span / 2 + 40) * (1 if others and e.l(others[0].goal)[1] < 0 else -1))
            best = (0, p, e.hdg, geo.step(p, geo.heading(p, e.pos), 12), geo.heading(p, e.pos))
        _, p, h, lie, to = best
        m.goal, m.course = p, h
        n = 1 if ev.seats() < 20 else e.rng.choice((1, 1, 2, 2, 3))
        for k in range(n):
            at = geo.step(lie, to + 90, (0, 3.6, -3.6)[k])
            who = Person("MX Injured", at, e.rng.uniform(0, 360), stand=e.rng.choice((0.0, 2.0)))
            m.hurt.append(who)
            e.people.append(who)

    # ------------------------------------------------ for the others
    def objects(self):
        return [x.obj for x in [*self.boats, *(m for b in self.boats for m in b.men), *self.search, *self.medical] if x.obj and not x.obj.dead]

    def sounds(self):
        out = []
        for x in [*self.boats, *self.search, *self.medical]:
            if not x.obj or x.obj.dead:
                continue
            o, a, boat = x.obj, math.radians(x.obj.hdg), isinstance(x, Boat)
            out.append((f"r{o.id}", "truck" if boat else "rotor", "truck" if boat else "rotor", o.pos, (math.sin(a) * o.speed, math.cos(a) * o.speed), 0.62 + 0.03 * o.speed if boat else 1.0 + ((o.id * 37) % 11 - 5) / 200))
        return out

    def snapshot(self):
        e = self.e
        ll = lambda x: {"x": round(x.obj.pos[0]), "y": round(x.obj.pos[1]), "hdg": round(x.obj.hdg)} if x.obj else {}
        n = self.waiting() if self.boats else 0
        row = lambda x: {"label": x.label, "leaving": x.phase == "leaving" or bool(getattr(x, "away", False)) or getattr(x, "off", None) is not None, **ll(x)}
        return {"boats": [row(b) for b in self.boats], "search": [row(x) for x in self.search], "medical": [row(x) for x in self.medical], "pair": self.pair() if e.craft else 1,
                "asked": bool(self.asked), "saved": self.saved, "left": n, "usual": self.usual() if e.craft else MOST, "hurt": sum(len(x.hurt) for x in self.medical)}
