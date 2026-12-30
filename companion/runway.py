"""Airport ops check a runway: one or two cars drive along it, stop where something lies, somebody gets out and takes it away. Only while the pilot's aircraft
is on the ground and not on a runway: as soon as it lines up, they drive off."""
import math
import re

import geo
import vehicle_access as access
from people import Person
import response

AGENT = "MX Ops Agent"
FAST = 17.0             # m/s along the runway: 60 km/h, they look at every metre of it
# (words of a story, what they find: "they have found ...", its model: 3 a suitcase, 9 a strip of rubber, 10 a metal part, 11 a runway light; see build/cabin_items.py. 0: nothing lies there)
FINDS = ((r"piece of metal", (("a metal part", 10),)),
         (r"surface.*loose", (("loose surface material in the reported area", 0),)),
         (r"object|luggage", (("a suitcase", 3),)),
         (r"\bhare\b", (("no hare, and it must have heard them coming", 0),)),
         (r"\blights?\b", (("a broken lamp", 11),)),
         (r"\bbirds?\b", (("nothing but a few feathers", 0),)),
         (r"friction|slippery", (("it slippery, but good enough", 0),)),
         (r"", (("a strip of rubber", 9), ("a strip of rubber", 9), ("a metal part", 10), ("a metal part", 10), ("nothing at all", 0))))
NAMES = sorted({t for _, rows in FINDS for t, _ in rows})


def find(text, rng):
    """[what they find, its model] for a story with these words."""
    return list(rng.choice(next(rows for words, rows in FINDS if re.search("(?i)" + words, text))))


class RunwayCheck:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.on, self.broken, self.rwy, self.cars, self.thing, self.found, self.spot, self.held = False, False, None, [], None, ("nothing at all", 0), None, None

    # ------------------------------------------------ which runway, and where on it
    def choose(self):
        """The one the aircraft is close to, from the end where the cars come from. Short ones only if there is nothing else."""
        e, ap = self.e, self.e.airport
        most = max(r.length for r in ap.runways)

        def far(r):
            a, b = r.local(e.pos)
            return math.hypot(max(0.0, -a, a - r.length), b) + (0 if r.length > 0.6 * most else 2500)
        r = ap.runway(e.hint.get("runway")) or min(ap.runways, key=far)
        end = geo.step(r.threshold, r.heading, r.length)
        base = e.base(e.pos)[0]
        return min([r] + [q for q in ap.runways if geo.dist(q.threshold, end) < 60], key=lambda q: geo.dist(q.threshold, base))

    def at(self, along, right):
        return geo.to_world(self.rwy.threshold, self.rwy.heading, along, right)

    def busy_there(self):
        """The aircraft is on this runway, or in the air: no cars there."""
        r, (a, b) = self.rwy, self.rwy.local(self.e.pos)
        return not self.e.ac["ground"] or -60 < a < r.length + 60 and abs(b) < r.width / 2 + 6

    def start(self, found=None, event=0):
        """found: [what, model], see find(). True: on their way. False: not here, or not now."""
        e, ap = self.e, self.e.airport
        if self.on or not e.ac or not ap or e.wild or not ap.runways or not e.ac["ground"] or e.ac.get("water"):
            return False
        self.reset()
        r = self.rwy = self.choose()
        if self.busy_there():
            return False
        n, wide = 2 if r.length > 2400 else 1, max(3.0, min(9.0, r.width / 5))
        scene = {"at": self.at(r.length / 2, 0), "what": f"runway {r.name}", "fire": False}
        cars = e.ensure_units({"ops": n}, False, event, False, scene)
        if not cars:
            return False
        self.on, self.found = True, found or find("", e.rng)
        if not e.mission or e.mission["phase"] == "leaving":
            e.mission = {"where": "spot", "phase": "ready", "want": {}, "label": scene["what"], "event": event or None, "least": False, "says": "being checked"}
        near = max(320.0, min(r.length - 320.0, r.local(e.pos)[0] + e.rng.uniform(-150, 150))) if r.length > 700 else r.length / 2           # where the pilot may see it
        s = e.rng.choice((-1, 1)) if n > 1 else 1
        out = e.rng.choice((-1, 1))
        self.spot = near, s * wide + out * 3.4, out             # ahead, to the right, on which side of the car
        if self.found[1]:
            self.thing = e.effect("MX Cabin Item", self.at(near, self.spot[1]), e.rng.uniform(0, 360), 0.0, float(self.found[1]))
            e.extra.append(self.thing)
        for i, u in enumerate(cars):
            c = {"u": u, "step": "go", "right": (s if i == 0 else -s) * wide, "stops": i == 0, "t": 0.0, "who": None}
            self.cars.append(c)
            p = self.at(60.0 + 30.0 * (len(cars) - 1 - i), c["right"])
            u.allowed = True                    # the tower sent them onto it: they do not ask the pilot
            e.send(u, p, r.heading, f"To runway {r.name}", lambda c=c: self.next(c), lead=8)
            u.goal = p
        e.note(f"Airport ops check runway {r.name}")
        return True

    # ------------------------------------------------ one step after the other
    def next(self, c):
        """The car has come to where it was going."""
        e, u = self.e, c["u"]
        if u.leaving or not self.on:
            return
        if c["step"] == "go":
            c["step"] = "along"
            stop = self.spot[0] - 9.0
            if c["stops"] and stop > self.rwy.local(u.pos)[0] + 25:
                c["step"] = "near"
                return self.along(c, stop)
            return self.along(c, self.rwy.length - 50.0)
        if c["step"] == "near":
            c["step"], c["t"], u.label = "out", 0.0, "Found something on the runway" if self.found[1] else "Has a closer look"
            if not e.config["crew"]:
                return
            s = self.spot[2]
            p = c["who"] = Person(AGENT, geo.to_world(u.pos, u.hdg, 0.6, 1.7 * s), u.hdg, speed=1.5)
            p.wait = 1.0
            u.crew.append(p)
            e.people.append(p)
            e.get_out(u, False)
            access.exit_vehicle(u,p,s)
            there = self.at(self.spot[0] - 0.57, self.spot[1])
            p.go([geo.to_world(u.pos, u.hdg, u.spec["len"] / 2 + 0.6, 2.0 * s), there], lambda: c.update(step="look", t=0.0))
            p.face = self.rwy.heading
        elif c["step"] == "along":
            c["step"] = "off"
            e.leave(u, "Runway checked, driving back")

    def along(self, c, to):
        u = c["u"]
        u.drive([u.pos, self.at(to, c["right"])], f"Checks runway {self.rwy.name}", lambda: self.next(c), FAST)
        u.goal_hdg, u.lead = self.rwy.heading, 8

    def tick(self, dt):
        if not self.on:
            return
        e, ap = self.e, self.e.airport
        if not e.ac or not ap or self.rwy not in ap.runways:
            return self.reset()
        if self.busy_there():
            return self.stop("Airport ops leave the runway for you: they check the rest of it later")
        self.cars = [c for c in self.cars if not c["u"].obj.dead and (c["step"] == "off" or not c["u"].leaving) and c["u"] in e.units]          # not those that were sent home
        for c in self.cars:
            u, p = c["u"], c["who"]
            if c["step"] in ("out", "look", "back", "stow"):
                c["t"] += dt
                if p is None or p.obj.dead or c["t"] > 60:
                    if c["t"] > 6:
                        self.carry_on(c)
                elif c["step"] == "stow":
                    if c["t"]>=1.8:
                        self.carry_on(c)
                    else:
                        response.act(p,"case" if self.found[1]==3 else "pickup",1-.5*c["t"]/1.8)
                elif c["step"] == "look":
                    p.stand = 4.0 if 0.4 < c["t"] < 4.5 else 0.0
                    if self.thing:
                        response.act(p,"case" if self.found[1]==3 else "pickup", (c["t"]-.6)/4.6)
                    if c["t"] > 2.9 and self.thing and not self.held:
                        self.held = p
                    if c["t"] > 5.2:
                        c["step"], p.stand, p.face, c["t"] = "back", 0.0, None, 0.0
                        s = self.spot[2]
                        p.go([geo.to_world(u.pos, u.hdg, u.spec["len"] / 2 + 0.6, 2.0 * s), geo.to_world(u.pos, u.hdg, 0.6, 1.7 * s)], lambda c=c: self.stow(c))
            elif c["step"] == "off" and not ap.on_runway(u.pos, 5):
                c["step"] = "done"
        if self.held and self.thing:
            o = self.held.obj
            case=self.found[1]==3
            if self.held.way:
                response.act(self.held,"carry" if case else "hold",self.held.gait.phase%1)
            c=next((row for row in self.cars if row["who"] is self.held),None)
            if c is None:
                self.take_away()
                return
            lift=min(1.,max(0.,(c["t"]-2.9)/2.3)) if not self.held.way else 1.
            if c["step"]=="stow":
                lift=max(0.,1-c["t"]/1.8)
            lift=lift*lift*(3-2*lift)
            f,r,h=.57-.13*lift,0 if case else -.15*lift,(.25 if case else .92)*lift
            self.thing.pos, self.thing.h, self.thing.hdg = geo.to_world(o.pos, o.hdg, f, r), h, o.hdg + (0 if self.found[1] == 3 else 90)
        if all(c["step"] == "done" for c in self.cars):
            seen = bool(self.cars)
            self.end()
            if seen:
                e.note(f"Runway {self.rwy.name} has been checked: they have found {self.found[0]}")

    def stow(self,c):
        if self.thing and self.held is c["who"]:
            c["step"],c["t"]="stow",0.
            self.held.face=geo.heading(self.held.obj.pos,c["u"].pos)
        else:
            self.carry_on(c)

    def carry_on(self, c):
        """Back in the car, with what lay there, and on to the end of the runway."""
        u = c["u"]
        if c["who"] and not c["who"].obj.dead and c["step"]!="enter":
            self.take_away()
            c["step"]="enter"
            access.enter(u,c["who"],lambda:self.carry_on(c))
            return
        if c["who"]:
            c["who"].obj.dead = True
        u.crew, u.flags, c["who"], c["step"] = [], 0, None, "along"
        u.aim()
        self.take_away()
        self.along(c, self.rwy.length - 50.0)

    def take_away(self):
        if self.thing:
            self.thing.dead = True
        self.thing = self.held = None

    def end(self):
        self.take_away()
        self.on, self.cars = False, []
        m = self.e.mission
        if m and m.get("says"):                 # nobody else was called meanwhile
            self.e.mission = {"where": "now", "phase": "leaving", "want": {}, "label": ""} if not self.e.fleet else {**m, "says": ""}

    def stop(self, why=""):
        """At once: everybody gets in, and off the runway."""
        if not self.on:
            return
        e = self.e
        for c in self.cars:
            if not c["u"].leaving:
                e.recall(c["u"])
                e.leave(c["u"], "Leaving the runway")
        self.end()
        self.broken = True
        if why:
            e.note(why)
