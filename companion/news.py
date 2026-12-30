"""The TV teams: one or two vans come by themselves a minute or two after an evacuation has begun (not on the water), each with a presenter and somebody
with a camera. They report with the aircraft behind them, and leave when there is nothing more to see. An airport is no public place: there they stay well
away from the aircraft and the passengers. In open country they come closer and ask somebody who is out already how it was. They also come when the pilot
asks for them in Dispatch."""
from __future__ import annotations

import random
from types import SimpleNamespace

import geo
import vehicle_access as access
from people import Person

SOON, LATE = 60.0, 120.0        # seconds after the order
FACES = ("MX Reporter", "MX Reporter 2")
GAP = 65.0                      # metres that they keep from the aircraft at an airport


class News:
    def __init__(self, engine):
        self.e, self.rng = engine, random.Random(11)
        self.reset()

    def reset(self):
        self.at, self.sent, self.teams = None, {}, {}           # when they set out; vans that came by themselves: since when there is nothing more to see; who is at work

    def ordered(self):
        e = self.e
        if any(f.news.at is not None or f.news.teams or any(u.kind == "tv" and not u.leaving for u in f.units) for f in e.fellows):
            return                                          # they are at another aircraft already: one story at a time
        if e.config["news"] and not e.afloat and not any(u.kind == "tv" and not u.leaving for u in e.units):
            self.at = e.clock + self.rng.uniform(SOON, LATE)

    # ------------------------------------------------ the van
    def call(self):
        from engine import MOST
        e = self.e
        if sum(u.kind != "stairs" and not u.leaving for u in e.units) >= e.most(MOST):
            return
        e.mission = e.mission or {"where": "now", "want": {}, "label": "", "phase": "onscene"}
        e.parked_at = e.parked_at or e.pos
        new = e.ensure_units({"tv": self.rng.randint(1, 2)}, False, e.evac.event or 0, False)
        for u in new:
            self.sent[u], spot = None, self.spot(u)
            if spot:
                e.send(u, *spot, "To a place with a good view", lambda u=u: e.on_scene(u), give=180.0)
            else:
                e.station([u])
        if new:
            e.note("Two TV teams are on their way" if len(new) > 1 else "A TV team is on its way")

    def subject(self, p):
        """What they show: the part of the fuselage that is nearest to p."""
        c = self.e.craft
        return self.e.w(max(c.tail + 6, min(c.nose - 6, self.e.l(p)[0])), 0.0)

    def spot(self, u):
        """(place, heading): some way out on the side where the passengers gather, not among them, beside the way of nobody."""
        e, ev, c, ap = self.e, self.e.evac, self.e.craft, self.e.airport
        used, st, best = [e.place_of(x) for x in e.units if x is not u], e.at_stand(), None
        others = [x for x in ap.stands if x is not st and geo.dist(x.pos, e.pos) < 260]
        if not e.wild:
            return self.far_spot(u, used, st, others)
        for s in list(ev.spots) or [-1, 1]:
            meet = ev.spots[s]["at"] if s in ev.spots else None
            for f in range(int(c.tail) - 24, int(c.wing_te if st else c.nose - 4), 6):
                for out in range(int(c.span / 2) + 14, int(c.span / 2) + 74, 6):
                    p = e.w(f, s * out)
                    d = geo.dist(p, meet) if meet else 26.0
                    if d < 19 or ap.on_runway(p, 24) or not e.free(p, used, 11.0) or any(geo.dist(p, x.pos) < x.radius + 4 for x in others):
                        continue
                    cost = abs(d - 26) + 0.5 * abs(c.clearance((f, s * out)) - 38)
                    if best is None or cost < best[0]:
                        best = (cost, p)
        return (best[1], e.hdg) if best else None

    def far_spot(self, u, used, st, others):
        """At an airport: 65 to 120 m from the aircraft, well away from the passengers and from everybody who works there, on no runway and no taxiway."""
        e, c, ap = self.e, self.e.craft, self.e.airport
        meet, half = [g["at"] for g in e.evac.spots.values()], c.span / 2
        ways = [(a, b, w) for a, b, k, w, _ in ap.lines if k != 3 and geo.seg_point(e.pos, a, b)[0] < c.length + 160]
        near = [e.place_of(x) for x in e.around if x is not u and x.kind != "tv"]
        for least, apart in ((GAP, 45.0), (45.0, 32.0), (30.0, 22.0)):          # closer only where there is no other place
            best = None
            for f in range(int(c.tail) - 110, int(c.wing_te if st else c.nose + 60), 9):
                for r in range(-int(half) - 120, int(half) + 121, 9):
                    gap = c.clearance((f, r))
                    if not least <= gap <= 125:
                        continue
                    p = e.w(f, r)
                    if any(geo.dist(p, q) < apart for q in meet) or ap.on_runway(p, 30) or any(geo.dist(p, x.pos) < x.radius + 6 for x in others) or not e.free(p, used, 13.0):
                        continue
                    road = min((geo.seg_point(p, a, b)[0] - w / 2 for a, b, w in ways), default=20.0)
                    cost = 0.6 * abs(gap - 85) + 0.12 * min((abs(geo.dist(p, q) - 80) for q in meet), default=0.0) + 3.0 * max(0.0, 7 - road) + 0.5 * max(0.0, road - 45)
                    cost += sum(max(0.0, 26 - geo.dist(p, q)) for q in near) + 0.1 * abs(e.l(u.pos)[1] - r) * (abs(e.l(u.pos)[1]) < 400)
                    if best is None or cost < best[0]:
                        best = (cost, p)
            if best:
                return best[1], (geo.heading(best[1], self.subject(best[1])) + 90) % 360             # side on, so that the team stands clear of it
        return None

    # ------------------------------------------------ the team
    def deploy(self, u):
        """Out of the van: whoever has the camera, and the presenter, between it and the aircraft. The next van brings the other presenter."""
        e = self.e
        if u.crew or not e.config["crew"]:
            return
        e.get_out(u)
        to, half = geo.heading(u.pos, self.subject(u.pos)), u.spec["len"] / 2
        side = 1 if geo.turn(u.hdg, to) > 0 else -1
        door, room = geo.to_world(u.pos, u.hdg, half * 0.45, side * 1.9), e.craft.clearance(e.l(u.pos)) - 7
        far = 5.6 if room > 9.5 else max(2.6, room - 3.6)
        cam, there = geo.step(u.pos, to, far), [t.first.obj.title for t in self.teams.values()]
        who = min(self.rng.sample(FACES, 2), key=there.count)
        men = []
        for i, (title, p, face) in enumerate([("MX Camera Operator", cam, to), (who, geo.step(cam, to, 3.3), (to + 180) % 360)]):
            if e.engine_zone(e.l(p)) or e.craft.clearance(e.l(p)) < 4:
                p = geo.to_world(u.pos, u.hdg, half * 0.45 - 1.4 * i, side * 2.4)
            m = Person(title, door, u.hdg, speed=1.5)
            m.wait, m.face, m.home = 1.0 + 0.9 * i, face, (p, face)
            m.go([p])
            access.exit_vehicle(u,m,side)
            men.append(m)
        u.crew += men
        e.people += men
        self.teams[u] = SimpleNamespace(camera=men[0], first=men[1], men=men, door=door, next=e.clock + 45, guest=None, going=False)

    def guest(self, u, t):
        """Somebody who waits at the edge of the crowd, and can be reached straight across the grass. Not at an airport: there nobody lets them through."""
        if not self.e.wild:
            return None
        e, best, asked = self.e, None, [x.guest for x in self.teams.values()]          # not whoever the other team is talking to
        for p in e.evac.folk:
            if p.phase != "wait" or p.since < 4 or any(p is x for x in asked):
                continue
            a, b = t.first.obj.pos, p.obj.pos
            d = geo.dist(a, b)
            if d < 75 and (best is None or d < best[0]) and all(x.hidden or geo.seg_point(x.pos, a, b)[0] > x.spec["len"] / 2 + 1 for x in e.units if x is not u)                     and all(e.craft.clearance(e.l(geo.lerp(a, b, k / 8))) > 3 for k in range(9)):
                best = (d, p)
        return best[1] if best else None

    def work(self, u, t):
        e, g = self.e, t.guest
        if t.going:
            if all(m.obj.dead for m in t.men):
                u.crew, u.flags = [], 0
                u.show()
                del self.teams[u]
                e.leave(u, "Back to the studio")
            return
        if g and (g.phase != "wait" or g.obj.dead) and t.next > e.clock + 2:
            t.next = e.clock + 2.0              # called to the bus: thank you and goodbye
        if e.clock < t.next:
            return
        if g:
            g.face, t.guest, t.first.stand = None, None, 0.0
            for m in (t.camera, t.first):
                m.face = m.home[1]
                m.go([m.home[0]])
            t.next = e.clock + self.rng.uniform(45, 70)
            return
        g = self.guest(u, t)
        t.next = e.clock + (geo.dist(t.first.obj.pos, g.obj.pos) / 1.5 + 26 if g else 6.0)
        if not g:
            return
        a = g.obj.pos
        back = geo.heading(a, t.first.obj.pos)
        t.guest, g.face, t.first.face, t.camera.face = g, back, (back + 180) % 360, (back + 212) % 360
        t.first.go([geo.step(a, back, 1.3)], lambda: setattr(t.first, "stand", 2.0 if t.guest else 0.0))
        t.camera.go([geo.step(a, back + 32, 3.3)])

    def tick(self, dt):
        e, ev = self.e, self.e.evac
        if self.at and e.clock >= self.at:
            self.at = None
            if ev.on and not ev.packing and not e.afloat and e.airport and e.stopped:
                self.call()
        for u, t in list(self.teams.items()):
            if u.obj.dead or u.leaving or not u.crew:           # called away: its crew went with it
                del self.teams[u]
            else:
                self.work(u, t)
        for u, since in list(self.sent.items()):
            if u.obj.dead or u.leaving:
                del self.sent[u]
            elif ev.on and not ev.packing and (ev.left or ev.folk):
                self.sent[u] = None
            elif since is None:
                self.sent[u] = e.clock
            elif e.clock > since + 60 and not u.moving and not u.hidden:
                t = self.teams.get(u)
                if not t:
                    e.leave(u, "Back to the studio")
                elif not t.going:
                    t.going = True
                    if t.guest:
                        t.guest.face = None
                    for m in t.men:
                        m.face = None
                        m.go([t.door], lambda m=m: setattr(m.obj, "dead", True))

    def snapshot(self):
        return {"soon": round(self.at - self.e.clock)} if self.at else None
