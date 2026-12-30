"""Firefighters on foot: the hoses they pull out of their truck, the extinguishers they carry to small fires, where they stand, and what comes out of their hands.

They help the truck's own cannon, and take care of the fires that no truck has time for: up to four from each truck, first to where nobody is yet. While engines run they stay out of their intakes and their blast.
The models are made by build/hoses.py and build/crew.py: "MX Hose" is as long as its state says (0..100 is 0..40 m) and points at the hip of
"MX Firefighter Hose", who stands (0), walks (1) or sprays (2); "MX Firefighter Extinguisher" sprays in state 3."""
from __future__ import annotations

import math

from types import SimpleNamespace

import geo
import vehicle_access as access
import response
from people import Person
from walkways import Field, Ground

MOST, CANS = 8, 12                  # hoses and extinguishers at once
MEN = 4                             # on foot from one truck; two of them with hoses, it has an outlet on each side
LONG = 40.0                         # metres of the model
HIP = (-0.20, 0.27)                 # where the hose ends: forward, right of whoever holds it
TIP = (0.660, 0.063, 1.047)            # the nozzle: forward, right, up
CAN_TIP, REACH = (0.74, -0.11, 1.09), 5.0            # the same of the extinguisher, and how far its powder gets
HOLDER, PLAIN, CARRIER, CAN = "MX Firefighter Hose", "MX Firefighter", "MX Firefighter Extinguisher", "MX Extinguisher"
OUTFITS = ("", " 2", " 3")          # what comes behind both names: the same person in other clothes


# Measured on the braced rig in build/hoses.py, every ten degrees.
# The lateral grip offset is constant when the chest pivots.
MUZZLE = ((.62055,.82485),(.65004,.93353),(.66029,1.04684),(.65071,1.16138),
          (.62126,1.27367),(.57255,1.38029),(.50576,1.47796),(.423,1.565))


def muzzle(elevation):
    t = max(0., min(6.99, (elevation+20)/10))
    i = int(t)
    return tuple(a + (b-a)*(t-i) for a,b in zip(MUZZLE[i], MUZZLE[i+1]))


def aim_hose(man, elevation):
    frame = max(0, min(40, round((elevation+18)/1.5)))
    man.shift = frame / 100
    ahead, height = muzzle(1.5*frame-18)
    return geo.to_world(man.obj.pos, man.obj.hdg, ahead, TIP[1]), height


def outfit(title):
    return title[-2:] if title[-2:] in OUTFITS else ""


class Line:
    def __init__(self, unit, aim, th, foam, wanted, side, outlet, by, spot, key=None, way=None):
        self.u, self.aim, self.th, self.foam, self.wanted = unit, aim, th, foam, wanted
        self.key, self.way = key, way           # key: the fire they fight; way: the corners to an extinguisher's place, which has no outlet
        self.side, self.outlet, self.by, self.spot = side, outlet, by, spot         # by: where one stands to take the hose out
        self.man = self.hose = self.jet = self.partner = None
        self.stage, self.inside, self.since, self.lent = "fetch", False, 0.0, False          # lent: called back because he is needed elsewhere


class Lines:
    def __init__(self, engine):
        self.e, self.all = engine, []

    def men(self):
        return [p for x in self.all for p in (x.man,x.partner) if p]

    def on(self, u):
        """Does somebody of this truck spray by hand?"""
        return any(x.u is u and x.jet for x in self.all)

    def busy(self, u):
        return any(x.u is u for x in self.all)

    def team(self, key):
        """Those who fight this fire on foot."""
        return [x for x in self.all if x.key == key and x.stage != "back"]

    def power(self, f):
        """What they do against a fire: 1 is as much as the cannon of a truck. An extinguisher works in bursts: the moment between two of them counts as well, or the fire grows back and never goes out."""
        return min(1.0, sum((0.6 if x.outlet else 0.7 if f.size < 1.6 else 0.3) for x in self.all if x.jet and x.key == f.target))

    def leave(self, key):
        """The pilot wants no water there."""
        for x in self.team(key):
            if x.stage == "fetch":
                self.all.remove(x)
                self.wait_ahead(x.u, x.man, x.side)
            else:
                self.back(x)

    # ------------------------------------------------ where to stand
    def room(self, q):
        """Metres from somebody on foot to the aircraft. Under the wings of an airliner there is room to stand."""
        return min(geo.poly_dist(q, h) for h in self.walls())

    def walls(self):
        """What the outline of the aircraft is for people on foot. It is asked for many times in a row and hardly ever changes."""
        c = self.e.craft
        key = id(c.hull), id(c.hull[1]), len(c.hull), round(c.sill, 2)
        if getattr(self, "walls_of", None) != key:
            new, old = c.walls(), getattr(self, "known", ())
            self.walls_of = key
            if len(new) != len(old) or any(a is not b for a, b in zip(new, old)):              # the aircraft only settled a little: the map stays as it is
                self.known = new
        return self.known

    def beside(self, key, q, target):
        """Into a cargo door: from in front of it, not along the fuselage."""
        return key == "hold" and abs(q[0] - target[0]) > 1.1 * (q[1] - target[1]) * (1 if target[1] > 0 else -1)

    def look(self, u, key, aim, th, size, at=None):
        """(side of the truck, its outlet, where one takes the hose out, where one sprays from), or None. at: (place, heading) where the truck would stand."""
        e, c = self.e, self.e.craft
        if not u.spec.get("outlet"):
            return None
        pos, hdg = at or (u.pos, u.hdg)
        fwd, wide = u.spec["outlet"]
        half = u.spec["len"] / 2
        near, running = [x for x in e.units if x is not u and not x.hidden and geo.dist(e.place_of(x), pos) < 45], bool(e.ac["engines"]) and not u.scene
        taken = [x.spot for x in self.all]
        hull = [] if key and (key.startswith(("body", "gear"))) else c.hull[0]
        legs = [q[1:] for k, q in c.legs.items() if k != key] if key and key.startswith(("brake", "body", "gear")) else []
        a0, best, target = geo.heading(aim, pos), None, e.l(aim)
        keep = [(p, r) for p, r in e.fires.discs() + e.evac.discs() if geo.dist(p, aim) > 1.0]
        for side in (-1, 1):
            if any(x.u is u and x.outlet and x.side == side for x in self.all):
                continue
            outlet, by = geo.to_world(pos, hdg, fwd, side * wide), geo.to_world(pos, hdg, fwd - 0.2, side * (wide + 0.75))
            for d in (9.0, 10.0, 8.0, 11.0, 12.0, 13.0):
                if d < size / 2 + 3.5 or math.degrees(math.atan2(th - TIP[2], d)) > 40:
                    continue
                for a in (0, 12, -12, 24, -24, 36, -36, 50, -50, 65, -65):
                    p = geo.step(aim, a0 + a, d)
                    q, far = e.l(p), geo.dist(outlet, p)
                    if not 3.0 < far < LONG - 1.5 or self.beside(key, q, target) or self.room(q) < 2.0 or any(geo.dist(q, w[1:]) < 1.5 for w in c.legs.values()) or e.engine_zone(q, running) or any(geo.dist(p, x) < r for x, r in keep) or any(geo.dist(p, x) < 1.8 for x in taken):
                        continue
                    if any(geo.seg_cross(q, target, hull[i - 1], hull[i]) for i in range(len(hull))) or any(geo.seg_point(x, q, target)[0] < 0.9 for x in legs):
                        continue
                    n = max(8, int(far / 1.5))
                    way = [geo.lerp(by, p, k / n) for k in range(n + 1)]
                    if any(abs(f) < half + 0.5 and abs(r) < wide + 0.35 for f, r in (geo.to_local(pos, hdg, x) for x in way)):       # not through the truck itself
                        continue
                    if any(self.room(e.l(x)) < 1.4 or running and e.engine_zone(e.l(x), True) or any(geo.dist(x, e.place_of(o)) < 3.2 for o in near) for x in way[1:]):
                        continue
                    cost = far * 0.3 + abs(a) * 0.05 + abs(d - 9)
                    if best is None or cost < best[0]:
                        best = (cost, side, outlet, by, p)
        return best and best[1:]

    # ------------------------------------------------ out
    def start(self, u, key, aim, th, size, foam, wanted):
        """Somebody of this truck takes a hose to the fire. Called when its cannon starts, with its crew just getting out."""
        e = self.e
        if not e.config["crew"] or sum(bool(x.outlet) for x in self.all) >= e.most(MOST) or u.moving or sum(x.u is u for x in self.all) >= MEN:
            return False
        way = self.look(u, key, aim, th, size)
        if not way:
            return False
        self.send(Line(u, aim, th, foam, wanted, *way, key))
        return True

    def send(self, x):
        """Somebody of the truck goes to where the hose or the extinguisher is."""
        e, u = self.e, x.u
        team = [p for p in u.crew if not p.prop and p.obj.title in [PLAIN + q for q in OUTFITS] and not p.obj.dead and p not in self.men()]
        if team:
            x.man = min(team, key=lambda p: geo.dist(p.obj.pos, x.by))
        else:                                   # both of them are out already, or none: another one
            x.man = Person(PLAIN, u.cab_point(x.side, 0.22), u.hdg, speed=1.5)
            x.man.wait = 1.0 + 1.3 * sum(geo.dist(p.obj.pos, x.man.obj.pos) < 1.2 for p in u.crew if not p.prop)           # one after the other
            access.exit_vehicle(u,x.man,x.side)
            u.crew.append(x.man)
            e.people.append(x.man)
        self.all.append(x)
        x.fetch_at=None
        x.man.go([*self.around(u, x.man.obj.pos, x.by), x.by], lambda: e.after(1.4 if x.outlet else 0.8, lambda: self.take(x)))
        x.man.face = geo.heading(x.by, x.outlet or x.aim)

    @staticmethod
    def around(u, a, b):
        """The corners of the truck between two places on foot next to it."""
        half, wide = u.spec["len"] / 2 + 0.8, 2.1
        (fa, ra), (fb, rb) = geo.to_local(u.pos, u.hdg, a), geo.to_local(u.pos, u.hdg, b)
        n = max(2, int(geo.dist(a, b)))
        if not any(abs(fa + (fb - fa) * k / n) < half - 0.3 and abs(ra + (rb - ra) * k / n) < wide - 0.4 for k in range(1, n)):
            return []
        end = half if fa + fb > -half else -half
        return [geo.to_world(u.pos, u.hdg, end, math.copysign(wide, r)) for r in ((ra, rb) if ra * rb < 0 else (ra,))]

    # ------------------------------------------------ fires that no truck has time for, and small ones
    def fight(self, f, cans=True):
        """Firefighters go to this fire on foot: to a small one with an extinguisher, to a bigger one with a hose if it reaches there. Returned: somebody goes."""
        e, c = self.e, self.e.craft
        key, inside = f.target, f.kind == "inside"
        t = c.targets().get(key)
        if not t or not e.config["crew"] or not e.mission or e.mission["phase"] == "leaving":
            return False
        aim, th, foam, small = e.w(*t[1:3]), t[3], e.fires.foams(key), f.size < 1.6 and f.kind not in ("fuel", "inside")
        wanted = lambda: e.fires.all.get(f.key) is f and (f.out is None or f.out < 4.0) and f.covered is None and not f.fades and (not inside or c.bay and not e.ac["engines"])
        trucks = sorted((u for u in e.around if u.spec.get("fire") and not u.hidden and not u.moving), key=lambda u: geo.dist(u.pos, aim))
        if not any(sum(x.u is u for x in self.all) < MEN for u in trucks):
            if key not in e.hoses and not self.team(key):
                self.spare(trucks, lambda x: True)
            return False
        for hose in (False, True) if small else (True, False):
            if not hose and not small and key not in e.hoses and not any(x.outlet for x in self.team(key)):         # it needs a hose: one that only helps elsewhere comes over
                self.spare(trucks, lambda x: x.outlet and self.reaches(x, key, aim, th, f.size))
            for u in trucks:
                if sum(x.u is u for x in self.all) >= MEN:
                    continue
                if hose:
                    if self.start(u, key, aim, th, f.size, foam, wanted):
                        u.label = u.label if u.jet else f"Hose on {t[0][:1].lower() + t[0][1:]}"
                        return True
                elif cans and f.kind != "fuel" and sum(not x.outlet for x in self.all) < e.most(CANS) and geo.dist(u.pos, aim) < 75:
                    way = self.walk_up(u, key, aim, th, f.size)
                    if way:
                        side = 1 if geo.to_local(u.pos, u.hdg, way[0])[1] > 0 else -1
                        self.send(Line(u, aim, th, False, wanted, side, None, way[0], way[-1], key, way[1:]))
                        return True
        return False

    def spare(self, trucks, fits):
        """Where a truck sprays, or more than one is on foot, somebody can be missed: he goes back, and to the other fire from there."""
        if any(x.stage == "back" and x.u in trucks and x.lent for x in self.all):       # somebody is on his way already
            return
        for x in self.all:
            if x.u in trucks and x.key and x.stage in ("turn", "spray") and (x.key in self.e.hoses or len(self.team(x.key)) > 1) and fits(x):
                x.lent = True
                return self.back(x)

    def reaches(self, x, key, aim, th, size):
        """Could the hose x be used at that fire?"""
        every = self.all
        self.all = [y for y in every if y is not x]
        try:
            return bool(self.look(x.u, key, aim, th, size))
        finally:
            self.all = every

    def recall(self, u):
        """The truck itself is free to go to their fire: they come back first."""
        for x in [x for x in self.all if x.u is u]:
            if x.stage == "fetch":
                self.all.remove(x)
                self.wait_ahead(u, x.man, x.side)
            else:
                self.back(x)

    def walk_up(self, u, key, aim, th, size):
        """[where the extinguisher is, corners ..., where to stand] for a firefighter of this truck, or None."""
        e, c = self.e, self.e.craft
        prop = next((p for p in u.crew if p.prop and p.obj.title == CAN and not p.obj.dead), None)
        by = geo.step(prop.obj.pos, geo.heading(prop.obj.pos, u.pos), 0.5) if prop else geo.to_world(u.pos, u.hdg, u.spec.get("cab", u.spec["len"] * 0.22), 2.3 if geo.to_local(u.pos, u.hdg, aim)[1] > 0 else -2.3)
        by = geo.step(by, u.hdg, -0.9 * sum(x.u is u and x.stage == "fetch" and not x.outlet for x in self.all))            # each of them has a place of his own
        target, legs = e.l(aim), [q[1:] for k, q in c.legs.items() if k != key]
        hull = [] if key.startswith(("body", "gear")) or abs(target[1]) < 1.0 else c.hull[0]
        keep, near = [(p, r) for p, r in e.fires.discs() + e.evac.discs() if geo.dist(p, aim) > 1.0], [x for x in e.units if not x.hidden]
        spots, a0 = [], geo.heading(aim, by)
        for d in (size / 2 + 3.2, size / 2 + 4.0, size / 2 + 2.6):
            for a in range(0, 360, 20):
                p = geo.step(aim, a0 + a, min(d, REACH + size / 2 - 0.3))
                q = e.l(p)
                if e.ac["engines"] and e.engine_zone(q, True) or self.beside(key, q, target) or self.room(q) < 1.0 or any(geo.dist(q, w) < 1.2 for w in legs) or any(geo.dist(p, x) < r for x, r in keep) or any(geo.dist(p, x.spot) < 1.8 for x in self.all):
                    continue
                if any(abs(f) < x.spec["len"] / 2 + 1 and abs(r) < 2.4 for x in near for f, r in [geo.to_local(e.place_of(x), x.goal_hdg if x.moving and x.goal else x.hdg, p)]):
                    continue
                if any(geo.seg_cross(q, target, hull[i - 1], hull[i]) for i in range(len(hull))) or any(geo.seg_point(x, q, target)[0] < 0.7 for x in legs):
                    continue
                spots.append((abs(geo.turn(0, a)) * 0.06 + abs(d - size / 2 - 3.2), p))
        best = None
        for _, p in sorted(spots)[:8]:
            way = self.path(u, by, p)
            if way:                             # not through a gap that is too narrow, as between an engine and the fuselage
                room = min(self.room(e.l(geo.lerp(a, b, k / n))) for a, b in zip([by, *way], way) for n in [max(1, int(geo.dist(a, b) / 0.7))] for k in range(n + 1))
                if room > 0.8:
                    return [by, *way]
                if best is None or room > best[0]:
                    best = (room, [by, *way])
        return best[1] if best and best[0] > 0.4 else None

    def ground(self):
        """The map for people on foot, without the wings of an airliner: there is room under them."""
        c = self.e.craft
        shape = self.walls()
        if getattr(self, "of", None) is not shape:
            self.of, self.map = shape, Ground(SimpleNamespace(tail=c.tail, nose=c.nose, span=c.span, width=c.width, hull=shape))
        return self.map

    def path(self, u, a, b, strict=True):
        """World points from a to b, a left out: around the aircraft, the vehicles and the flames, and past no engine that runs. None: there is no safe way
        (strict), else the least bad one: for somebody who is there already when an engine starts."""
        e, discs = self.e, []
        for x in e.units:
            if not x.hidden:
                at, h, k = e.place_of(x), x.goal_hdg if x.moving and x.goal else x.hdg, x.spec["len"] / 2 - 1.2
                discs += [(e.l(geo.step(at, h, d)), 1.6 if x is u else 2.2, 2.0 if x is u else 3.5) for d in (-k, 0, k)]
        discs += [(e.l(e.fires.place(f)[0]), f.size / 2 + 1.5, f.size / 2 + 5) for f in e.fires.outside() if f.out is None and f.kind != "fuel" and geo.dist(e.fires.place(f)[0], b) > f.size / 2 + 2]
        for q in e.craft.engines if e.ac["engines"] else ():
            discs += [((q[0] + 4, q[1]), 8.0, 13.0, 20.0)] + [((q[0] - d, q[1]), 3 + d * 0.12, 6 + d * 0.12, 6.0) for d in range(4, 66, 4)]
        way = [a, *(e.w(*q) for q in Field(self.ground(), e.l(b), discs).way(e.l(a))[:-1]), b]
        beside = [geo.to_local(u.pos, u.hdg, p) for p in way[1:-1]]             # their own truck stands right beside them: round it, not through it
        way = [a, *(p for p, (f, r) in zip(way[1:-1], beside) if abs(f) > u.spec["len"] / 2 + 0.6 or abs(r) > 1.9), b]
        way = [a, *(p for m, q in zip(way, way[1:]) for p in (*self.around(u, m, q), q))]
        if e.ac["engines"] and strict:
            for p, q in zip(way, way[1:]):
                n = max(1, int(geo.dist(p, q) / 2))
                if any(e.engine_zone(e.l(geo.lerp(p, q, k / n)), True) for k in range(n + 1)):
                    return None
        return way[1:]

    def swap(self, x, title, hdg):
        """The same person, in the same clothes, with something else in the hands: the new one is there before the old one is taken away."""
        e, old = self.e, x.man
        new = Person(title + outfit(old.obj.title), old.obj.pos, hdg, speed={HOLDER: 1.15, CARRIER: 1.7}.get(title, 1.4))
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
        if not x.outlet:                        # the extinguisher that stood there
            for p in [p for p in u.crew if p.prop and p.obj.title == CAN]:
                p.obj.dead = True
                u.crew.remove(p)
            x.stage = "out"
            man = self.swap(x, CARRIER, geo.heading(x.by, x.way[0]))
            if sum(geo.dist(p, q) for p, q in zip([x.by, *x.way], x.way)) > 25:         # round the aircraft: they hurry
                man.speed = 2.4
            man.go(x.way, lambda: self.there(x))
            return
        man = self.swap(x, HOLDER, geo.heading(x.by, x.spot))
        x.hose, x.stage = e.effect("MX Hose", x.outlet, geo.heading(x.outlet, x.by), 0.0, 1.0), "out"
        e.extra.append(x.hose)
        self.pull(x)
        man.go([x.spot], lambda: self.there(x))
        # Reserve a free member of this crew only when there is a clear route.
        for p in u.crew:
            if p.prop or p.obj.dead or p in self.men() or p.obj.title not in [PLAIN+q for q in OUTFITS]:
                continue
            bearing=geo.heading(x.spot,x.by)
            at=geo.to_world(x.spot,bearing,1.5,.46*x.side)
            if geo.dist(at,x.by)<1 or self.room(e.l(at))<1.2 or e.engine_zone(e.l(at)):
                break
            route=self.path(u,p.obj.pos,at)
            if route:
                x.partner=p
                p.go(route)
                p.face=geo.heading(at,x.spot)
                break
        u.flag(2)

    def there(self, x):
        if x in self.all and x.stage == "out":
            x.stage, x.man.face, x.since = "turn", geo.heading(x.man.obj.pos, x.aim), self.e.clock

    def spray(self, x):
        """Water, foam or powder from the hands to the target."""
        e, o = self.e, x.man.obj
        x.started=e.clock
        x.stage, x.man.stand = "spray", 2.0 if x.outlet else 3.0
        if not x.outlet:
            p = geo.to_world(o.pos, o.hdg, *CAN_TIP[:2])
            j = e.effect("MX Smoke Powder", p, geo.heading(p, x.aim), CAN_TIP[2], 99.0)
            j.pitch = -math.degrees(math.atan2(min(x.th, 4.0) - CAN_TIP[2], geo.dist(p, x.aim)))
            j.base = (j.hdg, j.pitch)
            return self.open(x, j)
        height, p = TIP[2], geo.to_world(o.pos, o.hdg, *TIP[:2])
        for _ in range(3):
            rise = math.atan2(x.th-height, geo.dist(p, x.aim))
            p, height = aim_hose(x.man, math.degrees(rise))
        reach = min(e.water["hands"], key=lambda r: abs(r - math.hypot(geo.dist(p, x.aim), x.th-height)))
        j = e.effect(f"MX Water {'Foam ' if x.foam else ''}Hand {reach}", p, geo.heading(p, x.aim), height)
        j.pitch = -math.degrees(rise)
        j.base = (j.hdg, j.pitch)
        self.open(x, j)

    def open(self, x, j):
        e = self.e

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
        release=x.outlet and x.stage=="spray" and not x.inside
        x.stage, home = "back", [x.by]
        x.man.stand, x.man.face, x.man.speed = 0.0, None, 1.7
        if x.way:
            home = [*x.way[:len(x.way) - max(1, len(x.man.way))][::-1], x.by]
            if self.e.ac["engines"] and not x.u.scene:
                x.man.speed, home = 2.4, self.path(x.u, x.man.obj.pos, x.by, False)
        if release:
            x.release,x.home=self.e.clock,home
            x.man.field_action=3.4
        else:
            self.return_line(x,home)

    def return_line(self,x,home):
        if x.partner:
            p,x.partner=x.partner,None
            if p in x.u.crew and not p.obj.dead:
                p.stand=0.
                if x.inside:
                    self.get_in(x.u,p)
                else:
                    self.wait_ahead(x.u,p,-x.side)
        x.release=None
        x.man.go(home, lambda: self.stowed(x))

    def stowed(self, x):
        if x not in self.all:
            return
        self.all.remove(x)
        if x.hose:
            x.hose.dead = True
        elif not any(p.prop and p.obj.title == CAN and not p.obj.dead for p in x.u.crew):
            self.e.put(x.u, CAN, x.u.spec["len"] / 2 + 2.2, -3.1, 20)
        man = self.swap(x, PLAIN, x.man.obj.hdg)
        if x.inside:
            self.get_in(x.u, man)
        else:
            self.wait_ahead(x.u, man, x.side)

    def get_in(self, u, man):
        man.go([u.cab_point(geo.to_local(u.pos, u.hdg, man.obj.pos)[1], 0.22)], lambda: access.enter(u,man,lambda:self.gone(u,man)))

    def gone(self, u, man):
        man.obj.dead = True
        u.crew = [p for p in u.crew if p is not man]

    def wait_ahead(self, u, man, side):
        e = self.e
        half, taken = u.spec["len"] / 2, [q.way[-1][:2] if q.way else q.obj.pos for x in e.units for q in x.crew if q is not man and not q.obj.dead]
        rows = [(s * (half + 2.5 + 1.4 * row), side * (2.4 + 1.2 * k)) for s in (1, -1) for row in (0, 1) for k in range(4)] + [(half * 0.44 - 1.2 * k, s * side * 2.4) for s in (1, -1) for k in range(5)]
        for fwd, right in rows:                 # ahead of the truck, else behind it, else beside it; not where one of the others, or something of theirs, stands or is going to stand
            p = geo.to_world(u.pos, u.hdg, fwd, right)
            if e.craft.clearance(e.l(p)) >= (2 if abs(fwd) > half else 1) and not e.engine_zone(e.l(p)) and not any(geo.dist(q, p) < 1.0 for q in taken) \
                    and not any(x is not u and not x.hidden and geo.dist(e.place_of(x), p) < x.spec["len"] / 2 + 0.8 for x in e.units):
                man.go([*self.around(u, man.obj.pos, p), p])
                break
        else:
            p = man.obj.pos
        man.face = geo.heading(p, e.pos)

    def drop(self, u=None, returning=False):
        """At once: the truck drives off, or everything is cleared."""
        for x in [x for x in self.all if u is None or x.u is u]:
            self.all.remove(x)
            if returning and not x.man.obj.dead and x.man.obj.title.startswith((HOLDER,CARRIER)):
                self.swap(x,PLAIN,x.man.obj.hdg)
            for o in (x.hose, x.jet):
                if o:
                    o.dead = True

    # ------------------------------------------------ every frame
    def pull(self, x):
        """The hose follows the hip of whoever carries it."""
        if not x.hose:
            return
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
            running = e.ac["engines"] and not x.u.scene and any(e.engine_zone(e.l(p), True) for p in (x.spot, x.man.obj.pos))
            if x.stage == "fetch":
                if not x.man.way and x.man.wait<=0:
                    if x.fetch_at is None:
                        x.fetch_at=e.clock
                    response.act(x.man,"retrieve",(e.clock-x.fetch_at)/(1.4 if x.outlet else .8))
                if running:
                    self.all.remove(x)
                    self.get_in(x.u, x.man)
                continue
            self.pull(x)
            if x.stage=="back" and getattr(x,"release",None) is not None:
                # Remain visible while lowering the nozzle and gathering slack.
                elapsed=e.clock-x.release
                if running or x.inside or elapsed>=1.55 or (not x.partner and elapsed>=.45):
                    self.return_line(x,x.home)
                else:
                    x.man.field_action=3+.4*max(0.,1-elapsed/.45)
                    if x.partner and not x.partner.way:
                        response.act(x.partner,"retrieve",(elapsed-.25)/1.3)
            elif x.partner and x.partner.way and x.hose and not x.partner.hold:
                # The actual line can swing as the nozzle operator advances.
                p=x.partner
                end=geo.to_world(x.man.obj.pos,x.man.obj.hdg,*HIP)
                dist,along,_=geo.seg_point(p.obj.pos,x.outlet,end)
                if dist<.52 and .02<along<.98 and geo.seg_cross(p.obj.pos,p.way[0],x.outlet,end):
                    p.over_line=True
                if getattr(p,"over_line",False):
                    if dist>=.52:
                        p.over_line=False
                    else:
                        before=geo.seg_cross(p.obj.pos,p.way[0],x.outlet,end)
                        response.act(p,"over",.5+(-dist if before else dist)/1.04)
            elif x.partner and not x.partner.way:
                x.partner.over_line=False
                response.act(x.partner,"brace" if x.jet else "feed",.46+.2*math.sin(3*e.clock))
            if x.stage=="spray" and x.outlet and not x.jet:
                x.man.field_action=3+.4*min(1.,(e.clock-x.started)/.45)
            if x.stage != "back" and (running or not x.wanted()):
                self.back(x, running)
            elif x.stage == "turn" and (abs(geo.turn(x.man.obj.hdg, x.man.face)) < 3 or e.clock > x.since + 4):
                self.spray(x)
            if x.jet:
                if not x.outlet:
                    burst=(e.clock-x.started-.5)%2.4<1.65
                    x.jet.state=99. if burst else 0.
                    x.man.stand=3. if burst else 0.
                t = e.clock * 1.3 + x.jet.id
                h, pitch = x.jet.base
                if x.foam and x.key and not x.key.startswith("wing"):           # over the ground, to and fro, as far as the hands turn
                    d = max(3.0, geo.dist(x.jet.pos, x.aim))
                    side, up = e.fires.cover(x.key, t)
                    h += max(-15.0, min(15.0, math.degrees(math.atan2(side, d))))
                    pitch = -math.degrees(math.atan2(min(up, x.th + 1.2) - x.jet.h, d))
                x.jet.hdg, x.jet.pitch = (h + 1.1 * math.sin(t * 0.8) + 0.4 * math.sin(t * 2.1)) % 360, pitch + 0.6 * math.sin(t * 1.1)
                if x.outlet:
                    x.man.face = x.jet.hdg
                    x.jet.pos, x.jet.h = aim_hose(x.man, -x.jet.pitch)
                    x.jet.hdg=x.man.obj.hdg
                    x.jet.pitch=18-150*x.man.shift
