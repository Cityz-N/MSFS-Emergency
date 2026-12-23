"""The hoses that firefighters pull out of their truck: who carries them, where they stand, and the water (or foam) from their hands.

The truck's own cannon does the work from further away; the hose comes on top, only while the engines are off. The models are made by build/hoses.py:
"MX Hose" is as long as its state says (0..100 is 0..20 m) and points at the hip of "MX Firefighter Hose", who stands (0), walks (1) or sprays (2)."""
from __future__ import annotations

import math

import geo
from people import Person

MOST = 3                            # hoses at once
LONG = 20.0                         # metres of the model
HIP = (-0.20, 0.27)                 # where the hose ends: forward, right of whoever holds it
TIP = (0.72, 0.05, 1.17)            # the nozzle: forward, right, up
HOLDER, PLAIN = "MX Firefighter Hose", "MX Firefighter"
OUTFITS = ("", " 2", " 3")          # what comes behind both names: the same person in other clothes


def outfit(title):
    return title[-2:] if title[-2:] in OUTFITS else ""


class Line:
    def __init__(self, unit, aim, th, foam, wanted, side, outlet, by, spot):
        self.u, self.aim, self.th, self.foam, self.wanted = unit, aim, th, foam, wanted
        self.side, self.outlet, self.by, self.spot = side, outlet, by, spot         # by: where one stands to take the hose out
        self.man = self.hose = self.jet = None
        self.stage, self.inside, self.since = "fetch", False, 0.0


class Lines:
    def __init__(self, engine):
        self.e, self.all = engine, []

    def men(self):
        return [x.man for x in self.all if x.man]

    def on(self, u):
        """Does somebody of this truck spray by hand?"""
        return any(x.u is u and x.jet for x in self.all)

    # ------------------------------------------------ where to stand
    def room(self, q):
        """Metres from somebody on foot to the aircraft. Under the wings of an airliner there is room to stand."""
        c = self.e.craft
        high = min(v[3] for k, v in c.targets().items() if k in ("wing_l", "wing_r"))
        return min(geo.poly_dist(q, h) for i, h in enumerate(c.hull) if i not in ((1, 2) if high > 2.3 and c.sill > 2.2 else ()))

    def look(self, u, key, aim, th, size):
        """(side of the truck, its outlet, where one takes the hose out, where one sprays from), or None."""
        e, c = self.e, self.e.craft
        if not u.spec.get("outlet"):
            return None
        fwd, wide = u.spec["outlet"]
        half = u.spec["len"] / 2
        near = [x for x in e.units if x is not u and not x.hidden and geo.dist(e.place_of(x), u.pos) < 45]
        hull = [] if key and (key.startswith(("body", "gear"))) else c.hull[0]
        legs = [q[1:] for k, q in c.legs.items() if k != key] if key and key.startswith(("brake", "body", "gear")) else []
        a0, best, target = geo.heading(aim, u.pos), None, e.l(aim)
        keep = [(p, r) for p, r in e.fires.discs() + e.evac.discs() if geo.dist(p, aim) > 1.0]
        for side in (-1, 1):
            outlet, by = geo.to_world(u.pos, u.hdg, fwd, side * wide), geo.to_world(u.pos, u.hdg, fwd - 0.2, side * (wide + 0.75))
            for d in (9.0, 10.0, 8.0, 11.0, 12.0, 13.0):
                if d < size / 2 + 3.5 or math.degrees(math.atan2(th - TIP[2], d)) > 40:
                    continue
                for a in (0, 12, -12, 24, -24, 36, -36, 50, -50, 65, -65):
                    p = geo.step(aim, a0 + a, d)
                    q, far = e.l(p), geo.dist(outlet, p)
                    if not 3.0 < far < LONG - 1.5 or self.room(q) < 2.0 or any(geo.dist(q, w[1:]) < 1.5 for w in c.legs.values()) or e.engine_zone(q, False) or any(geo.dist(p, x) < r for x, r in keep):
                        continue
                    if any(geo.seg_cross(q, target, hull[i - 1], hull[i]) for i in range(len(hull))) or any(geo.seg_point(x, q, target)[0] < 0.9 for x in legs):
                        continue
                    way = [geo.lerp(by, p, k / 12) for k in range(13)]
                    if any(abs(f) < half + 0.5 and abs(r) < wide + 0.35 for f, r in (geo.to_local(u.pos, u.hdg, x) for x in way)):       # not through the truck itself
                        continue
                    if any(self.room(e.l(x)) < 1.4 or any(geo.dist(x, e.place_of(o)) < 3.2 for o in near) for x in way[1:]):
                        continue
                    cost = far * 0.3 + abs(a) * 0.05 + abs(d - 9)
                    if best is None or cost < best[0]:
                        best = (cost, side, outlet, by, p)
        return best and best[1:]

    # ------------------------------------------------ out
    def start(self, u, key, aim, th, size, foam, wanted):
        """Somebody of this truck takes a hose to the fire. Called when its cannon starts, with its crew just getting out."""
        e = self.e
        if not e.config["crew"] or len(self.all) >= MOST or u.moving or any(x.u is u for x in self.all) or e.ac["engines"] and not u.scene:
            return False
        way = self.look(u, key, aim, th, size)
        if not way:
            return False
        x = Line(u, aim, th, foam, wanted, *way)
        team = [p for p in u.crew if not p.prop and p.obj.title in [PLAIN + q for q in OUTFITS] and not p.obj.dead and geo.to_local(u.pos, u.hdg, p.obj.pos)[1] * x.side > 0]
        if team:
            x.man = min(team, key=lambda p: geo.dist(p.obj.pos, x.by))
        else:                                   # both of them are out already, or none: another one
            x.man = Person(PLAIN, geo.to_world(u.pos, u.hdg, u.spec["len"] * 0.22, x.side * 1.9), u.hdg, speed=1.5)
            x.man.wait = 1.0
            u.crew.append(x.man)
            e.people.append(x.man)
        self.all.append(x)
        x.man.go([x.by], lambda: e.after(1.4, lambda: self.take(x)))
        x.man.face = geo.heading(x.by, x.outlet)
        return True

    def swap(self, x, title, hdg):
        """The same person, in the same clothes, with something else in the hands: the new one is there before the old one is taken away."""
        e, old = self.e, x.man
        new = Person(title + outfit(old.obj.title), old.obj.pos, hdg, speed=1.15 if title == HOLDER else 1.4)
        new.shift = old.shift
        x.u.crew = [new if p is old else p for p in x.u.crew]
        e.people.append(new)
        x.man = new
        if e.live:
            e.after(0.35, lambda: setattr(old.obj, "dead", True))
        else:
            old.obj.dead = True
        return new

    def take(self, x):
        if x not in self.all or x.stage != "fetch":
            return
        if not x.wanted():                      # out already
            self.all.remove(x)
            self.wait_ahead(x.u, x.man, x.side)
            return
        e, u = self.e, x.u
        man = self.swap(x, HOLDER, geo.heading(x.by, x.spot))
        x.hose, x.stage = e.effect("MX Hose", x.outlet, geo.heading(x.outlet, x.by), 0.0, 1.0), "out"
        e.extra.append(x.hose)
        self.pull(x)
        man.go([x.spot], lambda: self.there(x))
        u.flag(2)

    def there(self, x):
        if x in self.all and x.stage == "out":
            x.stage, x.man.face, x.since = "turn", geo.heading(x.man.obj.pos, x.aim), self.e.clock

    def spray(self, x):
        """Water from the hands to the target."""
        e, o = self.e, x.man.obj
        x.stage, x.man.stand = "spray", 2.0
        p = geo.to_world(o.pos, o.hdg, *TIP[:2])
        d = geo.dist(p, x.aim)
        rise = math.atan2(x.th - TIP[2], d)
        reach = min(e.water["hands"], key=lambda r: abs(r - d / math.cos(rise)))
        j = e.effect(f"MX Water {'Foam ' if x.foam else ''}Hand {reach}", p, geo.heading(p, x.aim), TIP[2])
        j.pitch = -math.degrees(rise)
        j.base = (j.hdg, j.pitch)

        def on():
            if x in self.all and x.stage == "spray":
                x.jet = j
                e.extra.append(j)
        e.after(0.5, on)

    # ------------------------------------------------ and back
    def back(self, x, inside=False):
        """The hose goes back to the truck. inside: whoever carried it gets in, instead of waiting ahead of the truck."""
        x.inside = x.inside or inside
        if x.jet:
            x.jet.dead, x.jet = True, None
        if x.stage in ("back", "fetch"):
            return
        x.stage = "back"
        x.man.stand, x.man.face, x.man.speed = 0.0, None, 1.7
        x.man.go([x.by], lambda: self.stowed(x))

    def stowed(self, x):
        if x not in self.all:
            return
        self.all.remove(x)
        x.hose.dead = True
        man = self.swap(x, PLAIN, x.man.obj.hdg)
        if x.inside:
            self.get_in(x.u, man)
        else:
            self.wait_ahead(x.u, man, x.side)

    def get_in(self, u, man):
        man.go([geo.to_world(u.pos, u.hdg, u.spec["len"] * 0.22, math.copysign(1.9, geo.to_local(u.pos, u.hdg, man.obj.pos)[1]))], lambda: self.gone(u, man))

    def gone(self, u, man):
        man.obj.dead = True
        u.crew = [p for p in u.crew if p is not man]

    def wait_ahead(self, u, man, side):
        e = self.e
        p = geo.to_world(u.pos, u.hdg, u.spec["len"] / 2 + 2.5, side * 2.4)
        if e.craft.clearance(e.l(p)) >= 2 and not e.engine_zone(e.l(p)):
            man.go([p])
        man.face = None

    def drop(self, u=None):
        """At once: the truck drives off, or everything is cleared."""
        for x in [x for x in self.all if u is None or x.u is u]:
            self.all.remove(x)
            for o in (x.hose, x.jet):
                if o:
                    o.dead = True

    # ------------------------------------------------ every frame
    def pull(self, x):
        """The hose follows the hip of whoever carries it."""
        end = geo.to_world(x.man.obj.pos, x.man.obj.hdg, *HIP)
        far = geo.dist(x.outlet, end)
        x.hose.state = round(max(0.6, min(100.0, far / LONG * 100)), 1)
        if far > 0.3:
            x.hose.hdg = geo.heading(x.outlet, end)

    def tick(self, dt):
        e = self.e
        for x in list(self.all):
            if x.u.obj.dead or x.u.moving or x.man.obj.dead or x.man not in x.u.crew:
                self.drop(x.u)
                continue
            running = e.ac["engines"] and not x.u.scene
            if x.stage == "fetch":
                if running:
                    self.all.remove(x)
                    self.get_in(x.u, x.man)
                continue
            self.pull(x)
            if x.stage != "back" and (running or not x.wanted()):
                self.back(x, running)
            elif x.stage == "turn" and (abs(geo.turn(x.man.obj.hdg, x.man.face)) < 3 or e.clock > x.since + 4):
                self.spray(x)
            if x.jet:
                t = e.clock * 1.3 + x.jet.id
                x.jet.hdg, x.jet.pitch = (x.jet.base[0] + 1.1 * math.sin(t * 0.8) + 0.4 * math.sin(t * 2.1)) % 360, x.jet.base[1] + 0.6 * math.sin(t * 1.1)
