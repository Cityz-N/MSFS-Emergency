"""A passenger who walks around on the apron, whatever the pilot's aircraft is doing: somebody who has missed a flight, often with a suitcase. Calm, or running away.

As soon as the pilot has answered, the police comes by itself: some cars cut off the way, the others stand in front of the aircraft nearby. Officers get out only once the passenger cannot
get any further, take hold of him (whoever ran is brought to the ground) and lead him to a car. He is never close to an engine: not nearer than FAR metres to any aircraft whose engines
run, and never on a runway (user, 2026-12-26). For the stories it looks like strangers.py: call, state, release, forget."""
from __future__ import annotations

import logging
import math

import geo
import vehicle_access as access
import apron_pickup
from airport import PARKING, PATH, ROAD, TAXI, VEHICLE
from people import Obj, Person

log = logging.getLogger("tarmac")
FAR, NEAR, SAFE = 48.0, 15.0, 30.0      # metres to an aircraft with running engines, to the pilot's without, and to all the others from the middle of their wing tip on
TELL = 75.0                             # that close to the pilot's aircraft the tower says that the engines have to stop
CALM, RUN, HURRY = 1.3, 3.0, 3.4        # metres per second: he walks, he runs, and the officers, who run as well (user, 2026-12-28)
FASTER = 1.45                           # than usual: the police cars, for the same reason
LATER = 22.0                            # seconds after the police: the television, from somewhere else (user, 2026-12-29)
CATCH = 17.0                            # so close have two cars to be before he stops
HUNTERS = 3                             # so many of the police cars go after him, the others stand in front of the aircraft
READY = 45.0                            # seconds that the police takes at most until the others are protected; until then he is only followed
LONG, LAST = 170.0, 330.0               # seconds since the police set out: then he gives up; and then it is over in any case
ROADS = (TAXI, PATH, VEHICLE, ROAD, 0)
KINDS = {"walker", "runner", "strolling"}                # any of them, one who runs, one who takes his time


class Tarmac:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.now = None                                     # the passenger, a Person, as long as there is one
        self.phase, self.time, self.why = None, 0.0, ""     # asked, seen, hunted, stopped, held, led, gone, no
        self.runs, self.kind, self.case, self.show, self.text = False, None, None, "walker", ""
        self.at_, self.was, self.pause, self.shift = None, None, 0.0, 0.0          # the node he is at, the one before, seconds he stands still, metres beside the line
        self.wish, self.by_hand = None, None                # placed by hand: where, and by which thing
        self.scene, self.cars, self.guards, self.officers, self.event = None, [], [], [], None
        self.pickup, self.around = None, {}
        self.held_up = None                                 # his way, while he lets a car pass
        self.since, self.told, self.news, self.fled, self.look, self.taker = 0.0, set(), [], 0, 0.0, None

    # ------------------------------------------------ for the stories, as strangers.py
    def may(self):
        e = self.e
        ok = e.airport and e.ac and e.ac["ground"] and not e.wild and not e.afloat and not e.evac.on and not self.now and e.config.get("strangers", True) and e.gs < 14
        return set(KINDS) if ok and not e.airport.on_runway(e.pos, 10) else set()

    def call(self, show="walker", text=""):
        if show not in self.may():
            return False
        self.reset()
        self.phase, self.show, self.text = "asked", show, text
        return True

    @property
    def state(self):
        return {None: None, "asked": "coming", "no": "no", "gone": "gone"}.get(self.phase, "there")

    @property
    def at(self):
        return self.now and self.now.obj.pos

    def release(self):
        """The story has nothing to say about when he goes: that is up to the police."""

    def forget(self):
        """The story is over. Without the police he walks off behind the next building; they finish their work in any case."""
        if self.phase in ("asked", "seen"):
            self.vanish("gone")
        if self.phase in ("no", "gone") and not self.cars:
            self.reset()

    # ------------------------------------------------ where he may go
    def free(self, p, room=0.0):
        """Nobody gets hurt there."""
        e = self.e
        own = e.craft.clearance(e.l(p))
        if own < (FAR if e.ac["engines"] or e.gs > 0.5 else NEAR) + room or e.engine_zone(e.l(p), True) and e.ac["engines"] or e.airport.on_runway(p, 45):
            return False
        if any(k.clearance(geo.to_local(o, h, p)) < SAFE for o, h, k in e.neighbours()):
            return False
        return all(geo.dist(p, q) > r + 7.0 for q, r in e.rescue.parked())

    def nodes(self, lo, hi):
        ap, e = self.e.airport, self.e
        return [(d, i) for d, i in ap.near(e.pos, hi) if d > lo and any(k in ROADS for _, _, k, _ in ap.adj[i]) and self.free(ap.nodes[i], 6.0)]

    def steps(self, i):
        """The points next to that one that he can walk to."""
        ap = self.e.airport
        return [v for v, _, k, _ in ap.adj[i] if k in ROADS + (PARKING,) and self.free(ap.nodes[v])]

    def place(self, p):
        """By hand, on the map: one who runs, near there. Something to know him by, or None."""
        if not self.call("runner"):
            return None
        self.wish, self.by_hand = p, object()
        return self.by_hand

    def begin(self):
        """Somewhere on the apron, in sight of the cockpit if there is such a place."""
        e, ap = self.e, self.e.airport
        spots = [(d, i) for d, i in self.nodes(60.0, 260.0) if len(self.steps(i)) >= 1]
        if self.wish:
            spots = [(geo.dist(ap.nodes[i], self.wish), i) for d, i in ap.near(self.wish, 90.0) if any(k in ROADS for _, _, k, _ in ap.adj[i]) and self.free(ap.nodes[i], 6.0) and self.steps(i)]
        if not spots:
            self.phase, self.why = "no", "room"
            return
        cost = lambda q: abs(q[0] - 115.0) * 0.5 + max(0.0, abs(geo.turn(e.hdg, geo.heading(e.pos, ap.nodes[q[1]]))) - 60.0) * 0.9 + e.rng.uniform(0, 25)
        i = min(spots, key=(lambda q: q[0]) if self.wish else cost)[1]
        folk = [k for k in e.cast.folk if k.get("run")] or e.cast.folk
        variants = [k["motion"] for k in e.gsx if k.get("motion", {}).get("bands") and k["motion"].get("bound_board")]
        seated = [k for k in variants if k.get("sits") and k["sits"][4]<=1.48]
        self.kind = e.rng.choice(seated or variants or folk)
        self.runs = self.show == "runner" or self.show == "walker" and e.rng.random() < 0.5
        self.shift = e.rng.uniform(-3.0, 3.0)
        self.at_, self.was = i, None
        p = self.now = Person(self.kind["title"], ap.nodes[i], e.rng.uniform(0, 360), speed=RUN if self.runs else CALM, frames=self.kind["run" if self.runs and "run" in self.kind else "walk"], idle=self.kind.get("idle"))
        p.kind = self.kind
        p.twin, p.passenger = self.kind.get("sits"), True
        if "suitcase" in self.text or not self.text and e.rng.random() < (0.35 if self.runs else 0.7):
            self.case = Obj("MX Cabin Item", p.obj.pos, p.obj.hdg, 0.0, 3.0)
        e.people.append(p)
        self.phase, self.time = "seen", 0.0
        log.info("a passenger on the apron, %s%s, %.0f m from the pilot", "running" if self.runs else "calm", " with a suitcase" if self.case else "", geo.dist(p.obj.pos, e.pos))

    # ------------------------------------------------ what the pilot's answer starts
    def hunt(self, want, event):
        """The police, airport ops and a TV team set out. Nobody else is needed at the aircraft because of it."""
        e = self.e
        if not self.now or self.phase not in ("seen", "hunted"):
            return False
        self.event, self.phase = event, "hunted" if self.phase == "seen" else self.phase
        self.scene = self.scene or {"at": self.now.obj.pos, "what": "the passenger on the apron", "fire": False}
        e.mission = e.mission or {"where": "spot", "phase": "ready", "want": {}, "label": "Passenger on the apron", "event": event, "least": False}
        tv = want.get("tv", 0)
        new = e.ensure_units({k: n for k, n in want.items() if k != "tv"}, False, event, False, self.scene)
        for u in new:
            u.start, u.brisk = u.pos, u.kind == "police"                    # these cars can do 130 km/h
        if tv and not any(u.kind == "tv" for u in self.guards):
            e.after(LATER, lambda: self.television(tv, event))
        police = [u for u in new if u.kind == "police"]
        police.sort(key=lambda u: geo.dist(u.pos, self.e.pos))
        first = 0 if self.guards or len(police) < 2 else 1             # the nearest one puts itself between the pilot and him
        self.guards += police[:first]
        self.cars += police[first:first + HUNTERS]
        self.guards += police[first + HUNTERS:] + [u for u in new if u.kind != "police"]
        self.since = 0.0
        self.post()
        for u in self.cars:
            self.chase(u)
        return bool(new)

    def television(self, n, event):
        """They have heard of it on the radio, and do not come from where the police comes from."""
        e = self.e
        if self.phase not in ("hunted", "stopped", "held", "led") or not self.scene or not e.airport:
            return
        first = next((u.start for u in self.cars + self.guards if getattr(u, "start", None)), None)
        for u in e.ensure_units({"tv": n}, False, event, False, self.scene):
            other = first and e.base(geo.step(e.pos, geo.heading(first, e.pos), 300.0))[0]
            if other and geo.dist(other, first) > 120.0 and geo.dist(other, e.pos) > 150.0:
                u.put(other, geo.heading(other, e.pos))
            self.guards.append(u)
        self.post()

    def places(self):
        """Where the other cars stand: between him and the aircraft nearby, the pilot's first: [(point, heading)]."""
        e, at = self.e, self.now.obj.pos
        out = []

        def before(pos, far):
            to = geo.heading(pos, at)
            for turn in (0, 25, -25, 50, -50, 80, -80):
                p = geo.step(pos, to + turn, far)
                if e.airport.near(p, 60) and self.clear(p, [q for q, _ in out]):
                    return out.append((p, (to + 90) % 360))
        half = max(e.craft.span, e.craft.length) / 2
        before(e.pos, half + 20.0)
        for q, r in sorted(e.rescue.parked(), key=lambda x: geo.dist(x[0], at)):
            if geo.dist(q, at) < 260 and len(out) < 6:
                before(q, r + 9.0)
        before(e.pos, half + 34.0)
        return out

    def clear(self, p, used):
        e = self.e
        return e.craft.clearance(e.l(p)) > 13 and not (e.ac["engines"] and e.engine_zone(e.l(p), True, 6.0)) and not e.airport.on_runway(p, 30) and all(geo.dist(p, q) > 11 for q in used) \
            and all(geo.dist(p, q) > r - 3 for q, r in e.rescue.parked()) and all(k.clearance(geo.to_local(o, h, p)) > 9 for o, h, k in e.neighbours())

    def post(self):
        """The guards, airport ops and the TV van drive to their places."""
        e, spots, at = self.e, self.places(), self.now.obj.pos
        used = [p for p, _ in spots]
        for u in self.guards:
            if u.goal:
                continue
            if u.kind == "police" and spots:
                p, h = spots.pop(0)
                what = "Protecting an aircraft"
            else:
                far = 110.0 if u.kind == "tv" else 32.0
                p = next((q for d in (0, 12, 24, 40, -15, -30) if far + d > 25.0 for a in range(0, 360, 30) for q in [geo.step(at, a, far + d)] if e.airport.near(q, 45) and self.clear(q, used)), None)
                if not p:
                    continue
                h, what = geo.heading(p, at), "Watching from a distance" if u.kind == "tv" else "Keeping the way clear"
            used.append(p)
            e.send(u, p, h, "On the way: passenger on the apron", lambda u=u, what=what: self.stand(u, what), lead=6, vmax=u.spec["vmax"] * FASTER if u.kind == "police" else None, give=180.0)
            u.goal = p

    def stand(self, u, what):
        if u.leaving or not u.scene:
            return
        u.label = what
        self.e.deploy_crew(u)

    def chase(self, u):
        """A police car drives to him: ahead of him, behind him, or to his side."""
        e, p = self.e, self.now.obj
        k = self.cars.index(u)
        way = p.hdg if self.now.way else geo.heading(e.pos, p.pos)
        for turn in ((0, 180, 90)[k % 3], 45 + 90 * k, 135 + 90 * k, 225 + 90 * k, 315 + 90 * k):
            q = geo.step(p.pos, way + turn, 10.5)
            if self.clear(q, [x.goal for x in self.cars if x is not u and x.goal]):
                break
        u.asked = e.clock
        e.send(u, q, geo.heading(q, p.pos), "After the passenger", None, lead=3.0, vmax=u.spec["vmax"] * (FASTER if geo.dist(u.pos, p.pos) > 80.0 else 0.6), give=180.0)
        u.goal = q

    # ------------------------------------------------ every frame
    def tick(self, dt):
        if not self.phase:
            return
        e = self.e
        self.time += dt
        if self.phase == "asked":
            if e.others and not e.others.rows and self.time < 2.5:
                import time as clock
                e.others.looking = clock.time()             # who else is parked here?
                return
            return self.begin()
        if self.cars or self.guards:
            self.cars, self.guards = ([u for u in q if not u.obj.dead and u.scene is self.scene] for q in (self.cars, self.guards))
        if self.phase in ("gone", "no"):
            return
        if not self.now or (self.now.obj.dead and not (self.pickup and self.pickup.seated)) or not e.ac or not e.airport or not e.ac["ground"] or e.wild:
            return self.vanish("gone")
        self.since += dt * (self.phase != "seen")
        getattr(self, "run_" + self.phase)(dt)
        if self.pickup and self.pickup.seated:
            return
        self.look_out()
        self.drag()
        self.warn()
        if self.now and self.phase != "seen":
            self.status(self.doing())

    def look_out(self):
        """He stops for a car that drives past, instead of walking into its side. Whoever is in front of one already goes on."""
        p = self.now
        if not p or self.phase not in ("seen", "hunted", "led"):
            return
        at, danger = p.obj.pos, False
        way = p.way or (self.held_up and self.held_up[0])
        to = geo.step(at, geo.heading(at, way[0][:2]), 1.8) if way else at
        for u in self.e.everybody():
            if u.hidden or geo.dist(u.pos, at) > 42:
                continue
            if u.v < 0.8:
                if self.phase != "led":
                    self.round(u, at, to)
                continue
            half, (a, b), (c, d) = u.spec["len"] / 2, geo.to_local(u.pos, u.hdg, at), geo.to_local(u.pos, u.hdg, to)
            if -half - 1.0 < c < half + 1.5 + 1.6 * u.v and abs(d) < 2.6 and not (abs(b) < 1.5 and a > half):
                danger = True
        if danger and p.way:
            self.held_up, p.way, p.done = (p.way, p.done), [], None
        elif self.held_up and not danger:
            if not p.way and self.phase != "stopped":
                p.way, p.done = self.held_up
            self.held_up = None

    def round(self, u, at, to):
        """A car that stands in his way: he goes around it, not through it."""
        p, half = self.now, u.spec["len"] / 2 + 1.1
        (a, b), (c, d) = geo.to_local(u.pos, u.hdg, at), geo.to_local(u.pos, u.hdg, to)
        if not p.way or abs(c) > half or abs(d) > 1.7 or self.time < self.around.get(u, -9.0) + (5.0 if abs(b) > 1.5 else 1.5):
            return
        self.around[u] = self.time
        side, end = math.copysign(2.5, b), math.copysign(half + 0.4, a)
        goal = geo.to_local(u.pos, u.hdg, p.way[0][:2])
        by = [(end, side)] if abs(a) > half - 0.6 else [(a, side)] if abs(b) < 1.6 else []
        by += [(-end, side)] if goal[0] * end < 0 or not by else []
        p.way[:0] = [(*geo.to_world(u.pos, u.hdg, *q), 0.0) for q in by]

    def drag(self):
        """The suitcase rolls behind him, or lies where he fell."""
        if self.case and self.now and self.phase not in ("held", "led"):
            o = self.now.obj
            self.case.pos, self.case.hdg = geo.to_world(o.pos, o.hdg, -0.55, 0.32), o.hdg

    def warn(self):
        """What the tower has to say about it."""
        e, p = self.e, self.now
        if not p:
            return
        gap = e.craft.clearance(e.l(p.obj.pos))
        if gap < TELL and self.phase in ("seen", "hunted") and "near" not in self.told and self.time > 6:
            self.told.add("near")
            self.news.append("near_on" if e.ac["engines"] else "near")
        if "near" in self.told and "off" not in self.told and not e.ac["engines"] and "near_on" in self.said_():
            self.told.add("off")
            self.news.append("off")
        # an aircraft that rolls towards him: he gets out of its way
        if e.gs > 0.8 and gap < 32 and not getattr(p, "flees", False) and self.phase in ("seen", "hunted"):
            p.flees = True
            away = [v for v in self.steps(self.at_) if e.craft.clearance(e.l(e.airport.nodes[v])) > gap]
            p.go([e.airport.nodes[away[0]] if away else geo.step(p.obj.pos, geo.heading(e.pos, p.obj.pos), 30.0)], lambda: setattr(p, "flees", False))

    def said_(self):
        return self.told | ({"near_on"} if getattr(self, "on_then", False) else set())

    def take(self):
        """What has happened since the last time, for the story."""
        out, self.news = self.news, []
        self.on_then = getattr(self, "on_then", False) or "near_on" in out
        return out

    def pace(self, runs):
        p, k = self.now, self.kind
        p.frames = k["run"] if runs and "run" in k else k["walk"]
        p.speed = RUN if runs else CALM
        p.idle = k.get("idle")

    def stroll(self, dt):
        """On along the lines of the apron, with a rest now and then. Somewhere in between he has seen the pilot's aircraft, and wants to get there."""
        e, ap, p = self.e, self.e.airport, self.now
        if p.way or self.held_up:
            return
        self.pause -= dt
        if self.pause > 0:
            return
        if e.rng.random() < (0.10 if self.runs else 0.22) and self.time > 4:          # looks around, waves, or argues with somebody who is not there
            self.pause = e.rng.uniform(2.0, 5.0) * (0.5 if self.runs else 1.0)
            p.idle, p.face = self.kind.get(e.rng.choice(("idle", "wave", "talk"))) or self.kind.get("idle"), geo.heading(p.obj.pos, e.pos)
            return
        p.face = None
        next_ = [v for v in self.steps(self.at_) if v != self.was] or self.steps(self.at_)
        if not next_:
            back = [i for d, i in ap.near(p.obj.pos, 60.0) if self.free(ap.nodes[i])]
            if not back:
                self.pause = 3.0
                return
            next_ = back[:1]
        cars = [u.pos for u in self.cars if not u.hidden and geo.dist(u.pos, p.obj.pos) < 90]
        wants = self.time > 9 and not cars and not self.fled

        def cost(v):
            q = ap.nodes[v]
            c = e.rng.uniform(0, 14) + 0.25 * max(0.0, geo.dist(q, e.pos) - 190)
            if wants:
                c += 1.6 * geo.dist(q, e.pos) / 10 * 2.0
            return c + sum(max(0.0, 60 - geo.dist(q, x)) for x in cars) * (1.0 if self.runs else 0.15)
        v = min(next_, key=cost)
        h = geo.heading(p.obj.pos, ap.nodes[v])
        q = geo.step(ap.nodes[v], h + 90, self.shift)
        p.go([q if self.free(q) else ap.nodes[v]])
        self.was, self.at_ = self.at_, v

    def run_seen(self, dt):
        self.stroll(dt)

    def run_hunted(self, dt):
        e, p = self.e, self.now
        self.stroll(dt)
        for u in self.cars + self.guards:                           # never into him: he may turn round
            a, b = geo.to_local(u.pos, u.hdg, p.obj.pos)
            if u.v > 0.5 and 0.0 < a < u.spec["len"] / 2 + 3.0 + u.v * u.v / 14.0 and abs(b) < 2.8:
                u.v = max(0.0, u.v - 11.0 * dt)
            if abs(a) < u.spec["len"] / 2 + 0.5 and abs(b) < 1.7:             # he is right at it: it waits until he has gone round
                u.v = min(u.v, 0.5)
        for u in self.cars + self.guards:                           # fast only as long as he is far away
            if u.kind == "police" and u.moving and u.vmax > u.spec["vmax"] * 0.6 and geo.dist(u.pos, p.obj.pos) < 60.0:
                u.vmax = u.spec["vmax"] * 0.6
        self.look -= dt
        if self.look <= 0:
            self.look = 1.0
            for u in self.cars:
                if not u.hidden and (not u.goal or geo.dist(u.goal, p.obj.pos) > 24) and e.clock - getattr(u, "asked", -9.0) > 4.0 and e.plans > 0:
                    self.chase(u)
            for u in self.guards:
                if not u.goal and not u.hidden:
                    self.post()
                    break
        close = [u for u in self.cars if not u.hidden and geo.dist(u.pos, p.obj.pos) < CATCH + 4]
        cops = [u for u in self.guards if u.kind == "police"]
        safe = self.since > READY or any(u.label == "Protecting an aircraft" for u in cops[:1])            # first the aircraft are protected, then he is caught
        if safe and len(close) >= min(2, max(1, len(self.cars))) or self.since > LONG and close or self.since > LAST:
            if self.runs and self.fled < 2 and self.since < LONG and e.rng.random() < 0.55:         # once more between the cars, and away
                self.fled += 1
                self.news.append("flees")
                far = [v for d, v in e.airport.near(p.obj.pos, 95.0) if d > 45 and self.free(e.airport.nodes[v]) and all(geo.dist(e.airport.nodes[v], u.pos) > 25 for u in close)]
                if far:
                    v = e.rng.choice(far)
                    p.way, self.pause = [], 0.0
                    p.go([e.airport.nodes[v]])
                    self.was, self.at_ = self.at_, v
                    self.look = 2.0
                    return
            self.stop()

    def stop(self):
        """He cannot get any further. Now the officers get out."""
        e, p = self.e, self.now
        p.way, p.done, self.pause, self.held_up = [], None, 0.0, None
        p.idle, p.face = self.kind.get("ready") or self.kind.get("idle"), geo.heading(p.obj.pos, min((u.pos for u in self.cars), key=lambda q: geo.dist(q, p.obj.pos), default=e.pos))
        self.phase, self.time = "stopped", 0.0
        near = sorted((u for u in self.cars if not u.hidden), key=lambda u: geo.dist(u.pos, p.obj.pos))[:2]
        for u in near:
            u.path = u.done = u.later = None
            u.v = u.obj.speed = 0.0
            u.label = "Taking hold of the passenger"
            e.get_out(u)
            side = 1 if geo.to_local(u.pos, u.hdg, p.obj.pos)[1] > 0 else -1
            door = u.cab_point(side)
            m = Person(e.somebody("MX Policeman"), door, u.hdg, speed=HURRY)
            m.wait = 1.0 + 0.4 * len(self.officers)
            access.exit_vehicle(u,m,side)
            # The second officer stands clear of the paired animation.
            spot = geo.step(p.obj.pos, geo.heading(p.obj.pos, door), 1.90 if self.officers else .74)
            m.face = geo.heading(spot, p.obj.pos)
            m.go([spot], lambda m=m: self.reached(m))
            u.crew.append(m)
            e.people.append(m)
            self.officers.append((m, u))

    def run_stopped(self, dt):
        if not self.officers or self.time > 45:             # nobody could get there on foot
            self.over()

    def reached(self, m):
        """The first officer has him."""
        if self.phase != "stopped" or not self.now:
            return
        self.phase, self.time = "held", 0.0
        self.taker = next(q for q in self.officers if q[0] is m)
        if geo.dist(m.obj.pos,self.now.obj.pos)>.8:
            # The backup officer arrived first. Close the gap before reaching.
            m.go([geo.step(self.now.obj.pos, geo.heading(self.now.obj.pos,m.obj.pos),.74)])
        for other, car in self.officers:
            if other is not m:
                other.go([geo.to_world(car.pos, car.hdg, 0., 1.9 if geo.to_local(car.pos,car.hdg,other.obj.pos)[1]>0 else -1.9)])
                other.face = geo.heading(car.pos,self.now.obj.pos)
        self.news.append("tackled" if self.runs else "held")

    def run_held(self, dt):
        """The responding officer braces the runner during a controlled kneel."""
        m, u = self.taker
        if u.obj.dead or m.obj.dead:
            return self.over()
        if m.way:
            self.time = 0.
            return
        if self.runs:
            if not apron_pickup.restrain(self.now, m, self.time, dt):
                return
        elif self.time < 5.:
            return
        elif self.now.kind.get("bands") and not getattr(self.now, "cuffs", None):          # in handcuffs as well, whoever is calm (user, 2026-12-29)
            self.now.cuffs = Obj("MX Handcuffs", self.now.obj.pos, self.now.obj.hdg)
            self.now.cuffs.on = self.now.obj
        self.phase, self.time = "led", 0.
        self.pickup = apron_pickup.Pickup(self.now, m, u)

    def run_led(self, dt):
        pickup = self.pickup
        if pickup.car.obj.dead or self.time > 90:
            pickup.cancel()
            self.over()
        elif pickup.tick(dt, self.held_up is not None):
            self.over()

    def over(self):
        """He is off the apron. The car with him drives away, everybody else a little later."""
        e = self.e
        self.pickup = None
        self.news.append("caught")
        taker = self.taker and self.taker[1]
        if self.now:
            self.now.obj.dead = True
        if self.case:
            self.case.dead = True
        team = [u for u in [*self.cars, *self.guards] if u is not taker]
        for u in [*self.cars, *self.guards]:
            u.scene = None
        for u in self.cars:
            u.label = "The passenger is safe"
        if taker and not taker.obj.dead:
            taker.leaving = "away"
            e.after(3.0, lambda: e.leave(taker, "To the police station", True))
        e.after(16.0, lambda: e.send_home([u for u in team if not u.obj.dead and not u.leaving and u in e.units]))
        self.now, self.phase, self.cars, self.guards, self.officers, self.taker, self.case = None, "gone", [], [], [], None, None
        self.status("They have the passenger")

    def vanish(self, phase):
        if self.pickup:
            self.pickup.cancel()
            self.pickup = None
        for m,_ in self.officers:
            m.directed = False
        for o in ([self.now.obj] if self.now else []) + ([self.case] if self.case else []):
            o.dead = True
        for u in [*self.cars, *self.guards]:
            u.scene = None
        team = [u for u in [*self.cars, *self.guards] if not u.obj.dead and not u.leaving]
        if team and self.e.airport:
            self.e.send_home(team)
        self.now, self.case, self.phase, self.cars, self.guards, self.officers = None, None, phase, [], [], []

    # ------------------------------------------------ for the engine
    def runners(self, p, far):
        """He counts as somebody on foot: every vehicle stops for him."""
        return [self.now.obj.pos] if self.now and not self.now.obj.dead and geo.dist(self.now.obj.pos, p) < far else []

    def objects(self):
        return ([self.case] if self.case and not self.case.dead else []) + apron_pickup.handcuffs(self.now)

    def clear_all(self):
        if self.pickup:
            self.pickup.cancel()
        for m,_ in self.officers:
            m.directed = False
        for o in ([self.now.obj] if self.now else []) + ([self.case] if self.case else []):
            o.dead = True
        self.reset()

    def status(self, says):
        """In the line at the top of the panel."""
        m = self.e.mission
        if m and m.get("event") == self.event and m["where"] == "spot":
            m["says"] = says

    def doing(self):
        if self.pickup and self.pickup.stage in ("opening","approach","boarding"):
            return "Getting into the police car"
        if self.pickup and self.pickup.seated:
            return "In the police car"
        if getattr(self.now,"cuffs",None):
            return "In handcuffs" if self.phase=="held" else "In handcuffs, walking to the police car"
        return {"seen": "Walking around", "hunted": "The police are after them", "stopped": "Surrounded", "held": "Held by the police", "led": "On the way to the police car"}.get(self.phase, "")

    def snapshot(self):
        p = self.now
        return None if not p else {"x": round(p.obj.pos[0], 1), "y": round(p.obj.pos[1], 1), "hdg": round(p.obj.hdg, 1), "what": self.doing()}
