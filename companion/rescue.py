"""Help that does not come by road. On the water: up to three boats and a helicopter with a searchlight. On land away from an airport: that helicopter,
and another one that lowers a paramedic with a stretcher on its cable and winches injured people up. The models come from the generator of all the others.

Boats are kept in the aircraft's own plane, as points (metres to the right, metres ahead), so that geo's headings count from its nose; they drift
with it like the rafts do. The search helicopter is kept as a distance from the aircraft, the medical one in the world: it only works on land."""
from __future__ import annotations

import math

import geo
from ditching import FAST, Afloat
from geo import Path as Route
from people import Obj, Person

BOAT, SEARCH, MEDICAL = "MX Rescue Boat", "MX Helicopter Search", "MX Helicopter Medical"
MOST = 3                                # boats
OFF, WAIT = 34.0, 900.0                 # metres off the wing tips where they wait, and how many seconds, if nobody gets out
WIDE, BOW = 1.8, 5.3                    # half the width and half the length of a boat
REACH, FLOOR = 2.5, 0.62                # its after deck: metres behind its middle, and how high above the water
LOW, HOOK = 18.0, (0.25, 1.46)          # as in the models: skids above the ground while it winches; the cable: ahead and right of its middle
OUT_THERE = {"crash": 1, "engine": 2, "ambulance": 2, "police": 2, "command": 1, "hazmat": 1}         # who comes by road to an evacuation in open country


def approach(value, goal, step):
    return min(goal, value + step) if value < goal else max(goal, value - step)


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
                if self.out and e.clock >= self.since:
                    self.phase = "ready"
                    self.leave()
                return
            if self.plan and self.out:
                goal = t.think(self)
                if goal and geo.dist(goal["at"], self.at) > 6:
                    return t.move(self, goal)
            if self.plan:
                return
            if e.clock >= self.next:
                self.next = e.clock + t.gap * e.rng.uniform(0.8, 1.2)
                self.idle = 0.0 if t.fetch(self) else self.idle + t.gap
        o = self.obj
        o.pos, o.hdg, o.speed = e.w(self.at[1], self.at[0]), (e.hdg + self.dir) % 360, self.v
        o.state = float(sum(self.got >= n for n in (1, 5, 9)))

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

    def deck(self, f, inside):
        """Points at its edge and on its after deck near f metres ahead: (ahead, right, height)."""
        s = (1 if self.at[0] > 0 else -1) * (-1 if inside else 1)           # which of its sides
        a, back = self.goal["dir"], self.at[1] - math.cos(math.radians(self.goal["dir"])) * REACH
        f = max(back - 1.7, min(back + 1.7, f))
        return (f, self.at[0] + s * 1.5, 1.0), (f, self.at[0] + s * 0.4, FLOOR)

    def take(self, n=1):
        self.got += n
        self.t.saved += n


class Search:
    """Flies left-hand circles around the aircraft, its searchlight on it."""
    FAST, SLOW = 38.0, 14.0

    def __init__(self, team, wait):
        self.t, self.wait, self.obj, self.phase = team, wait, None, "waiting"
        c = team.e.craft
        self.r = max(78.0, c.length * 0.55 + 52)
        self.h = self.r * 0.81                              # so that the light, 25 degrees below its own floor, meets the aircraft
        self.v, self.bank, self.aim, self.gone, self.b, self.on = self.FAST, 0.0, 0.0, 0.0, 0.0, 0.0

    @property
    def label(self):
        return {"waiting": "Getting ready", "coming": "On the way", "circling": "Circling, light on you", "leaving": "Going home"}[self.phase]

    def tick(self, dt):
        e = self.t.e
        if self.phase == "waiting":
            self.wait -= dt
            if self.wait > 0:
                return
            self.b = e.hdg                                  # reaches the circle ahead of the nose, from the right: the pilots see it come
            self.left, self.phase = 0.0 if e.config["instant"] else 1300.0, "coming"
            self.obj = Obj(SEARCH, e.pos, 0.0, self.h)
            self.obj.fly = "round"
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
        self.bank = approach(self.bank, math.degrees(math.atan(self.v ** 2 / 9.81 / self.r)) if turning else 0.0, 7 * dt)
        self.aim = approach(self.aim, 100.0 if turning else 0.0, 30 * dt)
        o.pos, o.hdg, o.speed = (e.pos[0] + self.at[0], e.pos[1] + self.at[1]), (self.b - 90) % 360, self.v
        o.bank, o.pitch, o.state, o.h = round(self.bank, 2), 4.0 * min(1.0, max(0.0, self.v - 18) / 20), round(self.aim, 1), self.h + min(40.0, self.gone * 0.08)

    def leave(self):
        if not self.obj:
            self.obj = Obj(SEARCH, (0.0, 0.0), 0.0)
            self.obj.dead = True
        self.phase = "leaving"


class Medical:
    """Hovers beside the people who are hurt, lowers a paramedic with a stretcher on the cable, winches them up and flies away."""
    FAST, HIGH, FAR = 36.0, 34.0, 1300.0

    def __init__(self, team, wait):
        self.t, self.wait, self.obj, self.phase = team, wait, None, "waiting"
        self.crew, self.who, self.pct, self.load, self.got, self.v = None, None, 0.0, 0, 0, self.FAST
        self.h, self.at, self.hdg, self.time = self.HIGH, (0.0, 0.0), 0.0, 0.0

    @property
    def label(self):
        return {"waiting": "Getting ready", "coming": "On the way", "lower": "Lowering a paramedic with a stretcher", "fetch": "The paramedic goes to the injured person", "lift": "Putting the injured person on the stretcher",
                "back": "Back to the cable", "hook": "On the cable", "raise": "Winching the injured person up" if self.load == 2 else "Winching the paramedic up", "leaving": f"To the hospital with {self.got} injured" if self.got else "Going home"}[self.phase]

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
            self.goal, self.hdg = t.hover()
            self.left, self.phase = 0.0 if e.config["instant"] else self.FAR, "coming"
            self.obj = Obj(MEDICAL, self.goal, self.hdg, self.h)
            self.obj.fly = "own"
        o = self.obj
        if self.phase == "coming":
            want = min(self.FAST, 0.6 + math.sqrt(2 * 0.9 * max(0.0, self.left)))
            self.v = approach(self.v, want, 2.5 * dt)
            self.left = max(0.0, self.left - self.v * dt)
            self.at = geo.step(self.goal, self.hdg, -self.left)
            self.h = LOW + (self.HIGH - LOW) * min(1.0, self.left / 170)
            if self.left <= 0.02:
                self.v = 0.0
                self.go("lower", 1)
        elif self.phase == "lower":
            if self.time > 2:
                self.pct = min(100.0, self.pct + dt * 100 / 13)
            if self.pct >= 100 and self.time > 16:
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
                self.go("raise", self.load)
        elif self.phase == "raise":
            if self.time > 1.5:
                self.pct = max(0.0, self.pct - dt * 100 / 13)
            if self.pct <= 0:
                self.got += self.load == 2
                self.load, self.who = 0, None
                if t.hurt and self.got:
                    self.go("lower", 1)
                else:
                    self.phase = "leaving"
                    e.note("The medical helicopter is on its way to the hospital" + (f" with {self.got} injured" if self.got else ""))
        elif self.phase == "leaving":
            self.pct = max(0.0, self.pct - dt * 8)
            self.v = min(42.0, self.v + 2.2 * dt)
            self.h = min(70.0, self.h + 2.0 * dt)
            self.at = geo.step(self.at, self.hdg, self.v * dt)
            if geo.dist(self.at, self.goal) > 1600:
                o.dead = True
        if self.phase in ("fetch", "back", "lift") and self.pct > 55:       # out of their way
            self.pct = max(55.0, self.pct - dt * 9)
        if self.phase in ("fetch", "lift", "back") and (self.crew.obj.dead or self.time > 120):         # taken away in the meantime, or stuck: nobody waits for ever
            self.crew.obj.dead = True
            self.who = self.crew = None
            self.phase, self.load = "leaving", 0
        o.pos, o.hdg, o.speed, o.h = self.at, self.hdg % 360, self.v, self.h
        o.pitch = round(6.0 * min(1.0, self.v / 30) - 5.0 * (self.phase == "coming" and self.v < 28) * min(1.0, self.v / 8), 1)
        o.state = 60.0 * self.load + round(self.pct / 2, 2)             # as the model reads it

    def go(self, phase, load):
        self.phase, self.load, self.time = phase, load, 0.0

    def fetch(self):
        """On foot to the next one who is hurt, and back with them."""
        self.go("fetch", 0)
        t, crew = self.t, self.crew
        self.who = t.hurt.pop(0) if t.hurt else None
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
        if not self.obj:
            self.obj = Obj(MEDICAL, (0.0, 0.0), 0.0)
            self.obj.dead = True
            return
        if self.phase == "leaving":
            return
        if self.crew:
            self.crew.obj.dead = True
            self.crew = None
        self.phase, self.load = "leaving", self.load if self.phase == "raise" else 0


class Rescue:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.boats, self.search, self.medical, self.hurt = [], None, None, []
        self.saved = self.total = 0
        self.gap, self.since, self.until, self.over, self.event = 2.5, None, None, None, None
        self.called = False                 # for this evacuation, by itself
        self.text = ""

    @property
    def on(self):
        return bool(self.boats or self.search or self.medical)

    # ------------------------------------------------ orders
    def usual(self):
        """How many boats such an aircraft needs."""
        n = self.e.evac.seats()
        return 1 if n < 30 else 2 if n < 120 else 3

    def call(self, q=None, event=None):
        """q: boats (a number), search, medical (yes or no); what is not said comes as usual. More can be called, those who are here stay."""
        e, q = self.e, q or {}
        if not e.ac or not e.afloat and not e.wild:
            e.note("Boats and helicopters come when you are on the water or on land away from an airport", "warn")
            return False
        n = q.get("boats")
        n = max(0, min(MOST, int(n))) if isinstance(n, (int, float)) and not isinstance(n, bool) else self.usual()
        new = []
        have = [b for b in self.boats if b.phase != "leaving"]
        self.event = event if event is not None else self.event
        self.until = self.over = None
        if e.afloat:
            for k in range(len(have), n):
                self.boats.append(Boat(self, 6.0 + 9.0 * k + e.rng.uniform(0, 4)))
            if n > len(have):
                new.append(f"{n - len(have)} rescue boats" if n - len(have) > 1 else "a rescue boat")
        if q.get("search", True) and (not self.search or self.search.phase == "leaving"):
            if self.search and self.search.obj:
                self.search.obj.dead = True
            self.search = Search(self, 4.0)
            new.append("a helicopter with a searchlight")
        if q.get("medical", True) and not e.afloat and (not self.medical or self.medical.phase == "leaving"):
            if self.medical and self.medical.obj:
                self.medical.obj.dead = True
            self.medical = Medical(self, 22.0)
            self.medical_people()
            new.append("a medical helicopter")
        dry = bool(q.get("medical")) and e.afloat               # asked for, but it cannot help there
        e.note((("On the way: " + ", ".join(new)) if new else "" if dry else "They are all there already") + (". " if new and dry else "") + "The medical helicopter only comes on land: on the water the boats take the injured aboard" * dry, "warn" if dry else "info")
        return bool(new)

    def send_home(self, who, i=None):
        """One of them: "search", "medical", "boat" (number i, else the one with the least to do) or "boats"."""
        e = self.e
        if who == "search" and self.search:
            self.search.leave()
            e.note("The helicopter with the searchlight goes home")
        elif who == "medical" and self.medical:
            self.medical.leave()
            for p in self.hurt:
                p.obj.dead = True
            self.hurt = []
            e.note("The medical helicopter goes home")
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
        for i, b in enumerate(sorted(self.boats, key=lambda b: -abs(b.at[0]))):
            b.leave(11.0 * i)
        for x in (self.search, self.medical):
            if x:
                x.leave()
        for p in self.hurt:
            p.obj.dead = True
        self.hurt, self.until = [], None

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
        if not self.on:
            return
        if not e.afloat and not e.wild or e.gs > (FAST if e.afloat else 3):         # on the water it always drifts a little
            self.over = (self.over or 0.0) + dt
            if self.over > 6:                       # it flies again, or drives away
                self.home()
        else:
            self.over = None
        for x in [*self.boats, self.search, self.medical]:
            if x:
                x.tick(dt)
        self.boats = [b for b in self.boats if not (b.obj and b.obj.dead)]
        self.search = None if self.search and self.search.obj and self.search.obj.dead else self.search
        self.medical = None if self.medical and self.medical.obj and self.medical.obj.dead else self.medical
        self.swimmers()
        self.finish()

    def by_itself(self):
        """An evacuation on the water or in open country: they come without being asked, unless that is switched off."""
        e, ev = self.e, self.e.evac
        if not ev.on:
            self.since, self.called = None, False
            return
        if self.called or not e.config["rescue"] or not e.afloat and not e.wild:
            return
        self.since = e.clock if self.since is None else self.since
        if e.clock - self.since > 8:
            self.called = True
            self.call({}, ev.event)
            if e.wild and not (e.around and (e.mission or {}).get("mine")):         # whoever the pilot chose is enough
                e.dispatch({"where": "now", "units": dict(OUT_THERE)}, ev.event)

    def finish(self):
        """Who has nothing left to do goes home."""
        e, sea = self.e, self.e.evac.sea
        people = e.afloat and (e.evac.wait or self.waiting())           # nobody leaves as long as somebody is still aboard who wants to get out
        if self.until and e.clock > self.until and not people and (not self.medical or self.medical.phase in ("waiting", "leaving")):
            self.home()
        here = [b for b in self.boats if b.phase == "there"]
        if e.afloat and here and self.boats and not any(b.phase == "leaving" or b.away for b in self.boats) and all(b.idle > (14 if self.saved else WAIT) for b in here) and len(here) == len(self.boats) and not people:
            if self.saved:
                e.note(f"Everybody has been rescued: {self.saved} people")
                e.after(20.0, lambda: sea.on and not sea.packing and not self.waiting() and e.evac.pack())
            self.home()
        elif not e.afloat and self.search and self.search.phase == "circling" and self.search.on > (90 if not self.medical else 600):
            self.search.leave()

    # ------------------------------------------------ people on the water
    def waiting(self):
        """How many still have to be taken aboard."""
        ev, sea = self.e.evac, self.e.evac.sea
        if not sea.on or sea.packing:
            return 0
        return sea.left + len([p for p in ev.folk if not p.obj.dead]) + sum(x.people for x in sea.rafts)

    def there(self, x):
        """How many are on raft x and in the water beside it."""
        return x.people + sum(p.exit is x and p.role == "raft" and not p.boat and not p.obj.dead for p in self.e.evac.folk)

    def on_side(self, side):
        """Those in the water and on the wing there."""
        return [p for p in self.e.evac.folk if not p.boat and not p.obj.dead and (p.phase in ("swim", "leap", "plunge") or p.role == "wing") and (p.loc[1] if p.phase in ("swim", "leap", "plunge") else p.exit.side) * side > 0]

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
        side, folk = b.goal["side"], self.on_side(b.goal["side"])
        off = lambda p: geo.dist(p.loc, (b.at[1], b.at[0]))
        for p in sorted((p for p in folk if p.phase == "swim" and p.wet > 2), key=off)[:3]:
            way = self.swim(b, p.loc)
            if way:
                if p.spot in sea.swimmers:
                    sea.swimmers.remove(p.spot)
                p.boat, p.pace, p.spot, p.via = b, 1.0, way[0], way[1:]
                return True
        if x and self.there(x):
            kinds, much = sea.kinds[0], sum(p.boat is b for p in e.evac.folk) > 4

            def somebody(role, kind):
                p = Afloat(sea, x, 0, kind, role)
                e.evac.folk.append(p)
                e.people.append(p)
                return p
            if x.wet and not x.sink and x.free:                     # one of the groups in the water: from now on each of them swims
                n, k = min(3, x.wet), min(len(x.groups), -(-x.wet // 3)) - 1
                x.wet -= n
                swim = [q for q in kinds if q.get("swim")]
                for q in x.groups[k][:n] if k >= 0 else []:
                    if swim:
                        if q in sea.swimmers:
                            sea.swimmers.remove(q)
                        somebody("water", swim[e.rng.randrange(len(swim))]).drift(q)
                if not swim or k < 0:
                    b.take(n)
                return True
            sits = [p for p in e.evac.folk if p.exit is x and p.role == "raft" and p.phase == "sit" and not p.boat and not p.obj.dead]
            over = [x.on(x.size - 0.2, 0.0), *b.deck(x.f, True)]
            left = x.sat + x.hidden - x.took
            if sits and not left:
                p = max(sits, key=lambda p: abs(p.loc[1]))           # who sits furthest out goes first
                p.boat = b
                p.aboard(over, "saved")
                return True
            if left > 0:
                full, gone = x.rows()
                z, side = x.seats[min(len(x.seats) - 1, 3 * gone + x.took % 3)]
                x.took += 1
                if not kinds or much:                               # without GSX nobody is seen on the way
                    b.take()
                    return True
                p = somebody("raft", kinds[e.rng.randrange(len(kinds))])
                q = x.on(z, side)
                p.obj.pos, p.obj.h, p.obj.hdg, p.boat = e.w(*q[:2]), q[2], (e.hdg + 90 * x.side) % 360, b
                p.aboard(over, "saved")
                return True
        out = [p for p in folk if p.role == "wing" and p.phase == "stand"]
        if out:
            p = min(out, key=off)
            for _ in range(3 if p.kind.get("swim") else 0):           # off one edge of the wing or the other, and straight to the boat
                swim = sea.swim_from(p.exit)
                if swim:
                    sea.swimmers.remove(swim[2])
                    way = self.swim(b, swim[1])
                    if way:
                        p.role, p.splash, p.boat, p.pace, p.spot, p.via = "water", swim[1], b, 1.0, way[0], way[1:]
                        p.aboard(swim[0], "leap")
                        return True
            if not p.kind.get("swim"):
                p.obj.dead = True
                b.take()
                return True
        if any(p.boat is b for p in e.evac.folk) or self.busy(b):
            return True
        if not sea.left and not any(p.exit is x and p.phase != "swim" for p in e.evac.folk):
            b.plan = self.next_place(b, True)
            if b.plan:
                return True
        if sea.left > 0:
            return True
        far = [p for p in e.evac.folk if not p.boat and not p.obj.dead and p.phase in ("swim", "stand")]
        if far and b.idle > 8:                                      # out of reach from here: go to them
            p = min(far, key=lambda p: geo.dist(p.loc, (b.at[1], b.at[0])))
            if b.idle > 45:                                         # it cannot get there either: nobody is left behind
                p.obj.dead = True
                b.take()
                return True
            if b.after is not p:
                b.after, b.plan = p, self.place(None, 1 if p.loc[1] > 0 else -1, self.others(b), p.loc)
        return False

    def swim(self, b, q):
        """The way through the water from q (ahead, right) to boat b, with at most one bend. None: there is none."""
        rafts, x, side = self.e.evac.sea.rafts, b.goal["raft"], b.goal["side"]
        inner = q[1] * side < abs(b.at[0])
        f = x.f + math.copysign(x.half + 0.7, q[0] - x.f) if x and inner else q[0]          # on this side of the raft
        to = (b.deck(f, inner)[0][0], b.at[0] + (-side if inner else side) * (WIDE + 0.4))

        def free(a, z):
            n = max(1, int(geo.dist(a, z) * 2))
            return not any(self.e.craft.within(p, 0.45) or any(abs(p[0] - r.f) < r.half and r.out < p[1] * r.side < r.base + r.size for r in rafts) for i in range(1, n + 1) for p in [geo.lerp(a, z, i / n)])
        if free(q, to):
            return [to]
        far = self.e.craft.span / 2 + 3
        bends = [(q[0] + k, side * r) for k in (0, 2.5, -2.5, 5, -5, 9, -9, 14, -14) for r in (abs(q[1]) + 1, abs(q[1]) + 4, abs(q[1]) + 8, (abs(to[1]) + abs(q[1])) / 2, abs(to[1]), far)]
        for w in sorted(bends, key=lambda w: geo.dist(q, w) + geo.dist(w, to)):
            if free(q, w) and free(w, to):
                return [w, to]
        return None

    def busy(self, b):
        """Is another boat looking for its place? One after the other, so that they never choose the same."""
        return any(o.plan for o in self.boats if o is not b)

    def swimmers(self):
        """Those who have reached the boat climb aboard. A boat that has gone without them: another one comes."""
        for p in self.e.evac.folk:
            b = getattr(p, "boat", None)
            if not b or p.obj.dead:
                continue
            if b not in self.boats or b.phase == "leaving" or b.away:
                p.boat = None
                p.pace, p.via = 0.4, []
            elif p.phase == "swim" and p.via and geo.dist(p.loc, p.spot) < 0.4:
                p.spot = p.via.pop(0)
            elif p.phase == "swim" and geo.dist(p.loc, p.spot) < 0.4 and b.phase == "there":
                p.pull_in(b.deck(p.loc[0], p.loc[1] * b.goal["side"] < abs(b.at[0])))
                p.role = "raft"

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
        for z in (-BOW, -2.6, 0.0, 2.6, BOW):
            r, f = p = geo.step(q, d, z)
            if c.within((f, r), WIDE + 0.8) or any(abs(f - x.f) < x.half + WIDE + 0.2 and x.out - 1 < r * x.side < x.base + x.size + WIDE + 0.2 for x in rafts):
                return True
            if any(geo.seg_point(p, *(geo.step(o.goal["at"], o.goal["dir"], k) for k in (-BOW, BOW)))[0] < 2 * WIDE + 1.0 for o in others):
                return True
        return False

    def place(self, x, side, others, near=None):
        """Beside the outer end of raft x, with the after deck there. Without a raft: beside somebody in the water, or beside the front of the aircraft.
        A generator, so that no frame takes long: see think()."""
        c, sea, can = self.e.craft, self.e.evac.sea, []
        f0, r0 = (x.f, x.base + x.size) if x else (near[0], abs(near[1]) + 1.0) if near else (c.nose - 8, c.width / 2 + 4)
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
        while any(geo.dist((side * (c.span / 2 + 20), f0 + k), o.goal["at"]) < 15 for o in others):           # no room at all: off the wing tip, pointing at the aircraft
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
        b.sail([*out[:-1], *pts, *into[1:]], "coming")
        b.goal = goal

    # ------------------------------------------------ the medical helicopter
    def hover(self):
        """Where it hovers, and its heading: against the wind if the way there is free. The injured lie between it and the aircraft."""
        return self.spot

    def medical_people(self):
        """Chooses the place and puts the injured there."""
        e, c, ev = self.e, self.e.craft, self.e.evac
        wind, best = (e.wind_to + 180) % 360 if (e.ac.get("wind") or (0, 0))[1] > 3 else e.hdg, None
        cars = [u.goal if u.moving and u.goal else u.pos for u in e.units if not u.hidden]
        folk = [g["at"] for g in ev.spots.values()]
        slides = [e.w(x.f, x.side * x.reach) for x in ev.exits]
        for a in range(0, 360, 15):
            for d in range(int(c.width), int(c.length / 2 + 60), 5):
                p = geo.step(e.pos, a, d)
                gap = c.clearance(e.l(p))
                if not 26 <= gap <= 50 or any(geo.dist(p, q) < 17 for q in cars) or any(geo.dist(p, q) < 24 for q in folk + slides):
                    continue
                to = geo.heading(p, e.pos)
                lie = next((geo.step(p, to, k) for k in (15, 12, 9) if c.clearance(e.l(geo.step(p, to, k))) > 7), None)
                if not lie or any(geo.dist(lie, q) < 8 for q in cars) or e.engine_zone(e.l(lie)):
                    continue
                for off in (0, 30, -30, 60, -60, 90, -90, 135, -135, 180):
                    h = (wind + off) % 360
                    if all(not c.within(e.l(geo.step(p, h, -k)), 24) for k in range(0, 170, 12)) and all(not c.within(e.l(geo.step(p, h, k)), 20) for k in range(0, 90, 12)):
                        cost = abs(gap - 32) + abs(off) * 0.15 + (12 if e.l(p)[0] > c.nose else 0)
                        if best is None or cost < best[0]:
                            best = (cost, p, h, lie, to)
                        break
        if best is None:                                    # nothing fits: well off to one side
            p = e.w(0, -(c.span / 2 + 40))
            best = (0, p, e.hdg, geo.step(p, geo.heading(p, e.pos), 12), geo.heading(p, e.pos))
        _, p, h, lie, to = best
        self.spot = p, h
        n = 1 if ev.seats() < 20 else e.rng.choice((1, 1, 2, 2, 3))
        for k in range(n):
            at = geo.step(lie, to + 90, (0, 3.6, -3.6)[k])
            who = Person("MX Injured", at, e.rng.uniform(0, 360), stand=e.rng.choice((0.0, 2.0)))
            self.hurt.append(who)
            e.people.append(who)

    # ------------------------------------------------ for the others
    def objects(self):
        return [x.obj for x in [*self.boats, self.search, self.medical] if x and x.obj and not x.obj.dead]

    def sounds(self):
        out = []
        for x in [*self.boats, self.search, self.medical]:
            if not x or not x.obj or x.obj.dead:
                continue
            o, a, boat = x.obj, math.radians(x.obj.hdg), isinstance(x, Boat)
            out.append((f"r{o.id}", "truck" if boat else "rotor", "truck" if boat else "rotor", o.pos, (math.sin(a) * o.speed, math.cos(a) * o.speed), 0.62 + 0.03 * o.speed if boat else 1.0 + ((o.id * 37) % 11 - 5) / 200))
        return out

    def snapshot(self):
        e = self.e
        ll = lambda x: {"x": round(x.obj.pos[0]), "y": round(x.obj.pos[1]), "hdg": round(x.obj.hdg)} if x.obj else {}
        n = self.waiting() if self.boats else 0
        row = lambda x: x and {"label": x.label, "leaving": x.phase == "leaving" or bool(getattr(x, "away", False)), **ll(x)}
        return {"boats": [row(b) for b in self.boats], "search": row(self.search), "medical": row(self.medical),
                "saved": self.saved, "left": n, "usual": self.usual() if e.craft else MOST, "hurt": len(self.hurt)}
