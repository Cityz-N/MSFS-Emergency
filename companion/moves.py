"""Orders for one vehicle, from the map: around the aircraft, in line behind it, to a place near it, or gone at once.

Nobody who stands outside is left behind, and nobody vanishes: a crew walks along if the new place is near and there is a way, else it gets in again
before the vehicle drives off. Passengers who are on their way to a vehicle get in first, too; those who come later walk to where it stands then.
People who look at the aircraft go on with that while their car is parked somewhere else, as long as it stays near."""
from __future__ import annotations

import geo
import vehicle_access as access
from survey import detour, in_the_way

REACH = 100.0           # metres from the middle of the aircraft: further away nobody can be sent from the map
WALK = 40.0             # as far as people on foot go along
DETOUR = 1.6            # by how much longer their way may be than the straight one
LINE = 12               # places behind the aircraft to look at
PATIENCE = 75.0         # seconds after which it drives off, whoever is still on the way to it


class Moves:
    def __init__(self, engine):
        self.e = engine

    def loose(self):
        """An order for everybody: also for those that have a place of their own."""
        for u in self.e.units:
            u.fixed = None

    def order(self, oid, do, at=None):
        """"surround": to a free place around the aircraft. "line": behind it, where the vehicles stand as long as nobody told them to surround it.
        "move": to a place on the map. "remove": gone at once. Sending it home is Engine.dismiss_one."""
        e = self.e
        u = next((u for u in e.units if u.obj.id == oid and not u.obj.dead), None)
        if not u or u.kind == "tug" or do not in ("surround", "line", "move", "remove") or do != "remove" and (u.leaving or u.kind == "stairs" or not e.airport or not e.ac):
            return False
        job, load = next((m for m in e.jobs if u in m["team"]), None), e.evac.loads.get(u) if e.evac.on else None
        why = None if u.leaving else self.needed(u, do, job, load)
        if not why and do == "remove":
            return self.remove(u)
        if not why and not e.stopped:
            if do == "line" and e.mission and e.mission["phase"] == "following":
                u.fixed = u.post = None
                if not u.follow:
                    e.join_convoy(u, sum(bool(x.follow) for x in e.units), e.clock)
                return True
            why = "the aircraft has to be stopped"
        spot = None
        if not why:
            spot, why = self.around(u) if do == "surround" else self.behind(u) if do == "line" else self.room(u, at)
        if spot and u in e.survey.team() and geo.dist(u.pos, spot[0]) > WALK:
            why = f"its people look at the aircraft. Choose a place within {WALK:.0f} m of it, or stop the inspection first"
        if spot and not why and job:
            spot, why = self.reachable(u, job, spot[0])
        if why:
            e.note(f"{u.name}: {why}", "warn")
            return False
        self.leave_when_in(u, spot, do, job, load)
        return True

    # ------------------------------------------------ may it go, and where to
    def needed(self, u, do, job, load):
        """Why it has to stay, or None."""
        e, s = self.e, self.e.survey
        if s.going(u) or any(x[0] is u for x in s.homing):
            return "its people are getting in"
        if u in s.team() and do != "move":
            return "its people look at the aircraft: stop the inspection first"
        if job and do == "move" and u is job["amb"] and job["how"] != "ground":
            return None if 4 <= job["step"] <= 6 else "it has to reach the passengers first"
        if job:
            return "it is needed for the passengers. Stop that first, in the PAX tab"
        return "passengers are getting on" if load and do != "move" and (load["n"] or self.boarding(u)) else None

    def others(self, u):
        return [self.e.place_of(x) for x in self.e.everybody() if x is not u and not (x.hidden and not x.moving)]

    def clear_of(self, p):
        """Not where another aircraft stands, and not on a runway unless this one stands there too."""
        e = self.e
        return all(o.craft.clearance(o.l(p)) >= 7 for o in e.fellows if o.ac and o.ac["ground"]) and (e.on_rwy() or not e.airport.on_runway(p, 10))

    def around(self, u):
        e = self.e
        spot = e.spot_for(u, e.share_sides([u])[u], self.others(u), e.front_open() and not u.hidden and e.l(u.pos)[0] > e.craft.nose - 2)
        return spot, None if spot else "no free place around the aircraft"

    def behind(self, u):
        """The first free place of the line that follows the aircraft, on its own track."""
        e, t, used = self.e, self.e.trail.path, self.others(u)
        for k in range(LINE) if t else ():
            s = t.length - e.gap(k)
            if s < 5:
                break
            p = t.at(s)
            if e.free(p, used) and self.clear_of(p):
                return (p, geo.heading(t.at(s - 4), p)), None
        return None, "no free place behind the aircraft"

    def room(self, u, at):
        """The free place next to a point on the map: ((place, heading), None), or (None, why not)."""
        e, c = self.e, self.e.craft
        try:
            at = (float(at[0]), float(at[1]))
        except (TypeError, ValueError, IndexError, KeyError):
            return None, "tap the place on the map"
        if not geo.dist(at, e.pos) <= REACH:
            return None, f"choose a place inside the ring, up to {REACH:.0f} m from the aircraft"
        if not e.airport.near(at, 250):
            return None, "there is no road or taxiway near that place"
        used, open_, stand = self.others(u), e.front_open(), e.at_stand()
        discs = e.keep_off()
        folk = [x.obj.pos for x in e.people if x not in u.crew and not x.obj.dead and not x.way]            # nobody parks on somebody

        def fits(p):
            q = f, r = e.l(p)
            if c.clearance(q) < 7 or e.engine_zone(q) or not open_ and e.blocks(q) or stand and stand.jetway and f > c.wing_le - 2 and -45 < r < 0:          # there the jetway moves
                return False
            return geo.dist(p, e.pos) <= REACH + 2 and all(geo.dist(p, x) >= 8.5 for x in used) and all(geo.dist(p, d) >= r + 4 for d, r in discs) and all(geo.dist(p, x) >= 4 for x in folk) and self.clear_of(p)
        p = next((p for d in range(0, 41, 4) for a in range(0, 360, 30 if d else 360) for p in [geo.step(at, a, d)] if fits(p)), None)
        return ((p, geo.heading(p, e.pos)), None) if p else (None, "there is no room at that place")

    def reachable(self, u, m, p):
        """For a vehicle that passengers are brought to: its rear faces the foot of the stairs, and the way there leads past the aircraft, not through it."""
        e, s = self.e, m["side"]
        f, jet = m["door"][0], m["exit"] == "jetway"
        foot = e.w(f - 3.6, m["foot"] + 1.5 * s) if jet else e.w(f + 1.5 * m["lean"], m["foot"] + 2.2 * s) if m["stairs"] else e.w(f, m["foot"])
        h = geo.heading(foot, p)
        back = u.loading_point(p, h)
        if self.under([foot, back]) or in_the_way(e.l(foot), e.l(back), e.survey.solid(False)) or any(geo.seg_point(e.place_of(x), foot, back)[0] < 3 for x in e.units if x is not u and x is not m["stairs"] and not x.hidden):
            return None, "the passengers could not walk straight to it there. Choose another place, on the side of their door"
        return (p, h), None

    def under(self, way):
        """Does this way lead below the aircraft? Engineers crouch there, nobody else has to."""
        e = self.e
        return any(e.craft.clearance(e.l(geo.lerp(a, b, k / n))) < 0.8 for a, b in zip(way, way[1:]) for n in [max(1, int(geo.dist(a, b)))] for k in range(n + 1))

    # ------------------------------------------------ who is outside
    def boarding(self, u):
        """Passengers who are on their way to it: into a bus, or down the stairs to an ambulance."""
        e = self.e
        return any(p.phase == "bus" and p.bus is u for p in e.evac.folk) or \
            any(p.way and geo.dist(p.way[-1][:2], u.pos) < u.spec["len"] / 2 + 3 for m in e.jobs if u is m["amb"] for p in m["people"])

    def men(self, u):
        return [p for p in u.crew if not p.prop and not p.obj.dead]

    def along(self, u, spot):
        """[(who, the way, where to look)] if all of them can walk to the new place, else None."""
        e, (p, h), men = self.e, spot, self.men(u)
        if geo.dist(u.pos, p) > WALK or u.kind == "tv":
            return None
        solid, out, half = e.survey.solid(moved=(u, p, h)), [], u.spec["len"] / 2
        for i, m in enumerate(men):
            f, r = geo.to_local(u.pos, u.hdg, m.obj.pos)
            side = -1 if r < 0 else 1
            for q in ((f, r), (half + 2.5 + i, 2.4 * side), (-(half + 2.5), 2.4 * side), (u.spec.get("cab", half * 0.45), 2.2 * side)):        # as it was, ahead of the vehicle, behind it, at its door
                to = geo.to_world(p, h, *q)
                if abs(q[0]) < half + 14 and e.craft.clearance(e.l(to)) >= 2 and not e.engine_zone(e.l(to)) and not any(geo.dist(to, e.place_of(x)) < 4.5 for x in e.units if x is not u and not x.hidden):
                    break
            else:
                return None
            a, b = e.l(m.obj.pos), e.l(to)
            way = detour(a, b, solid)
            if way is None or self.under([m.obj.pos, *(e.w(*x) for x in way)]) or sum(geo.dist(x, y) for x, y in zip([a, *way], way)) > DETOUR * geo.dist(a, b) + 8:
                return None
            out.append((m, [e.w(*x) for x in way], geo.heading(to, e.pos) + (m.shift - 0.2) * 100))
        return out

    def get_in(self, u):
        """Back to the vehicle, all of them, and in."""
        e, s, half = self.e, self.e.survey, u.spec["len"] / 2
        e.news.teams.pop(u, None)
        e.lines.drop(u,returning=True)
        for m in self.men(u):
            side = -1 if geo.to_local(u.pos, u.hdg, m.obj.pos)[1] < 0 else 1
            m.stand, m.face = 0.0, None
            if getattr(m,"access",None):
                if m.wait>0:
                    s.get_in(u,m)
                    continue
                m.access=None
                m.obj.on=None
                m.obj.h=0.
            m.directed=False
            m.go(s.way(u,m,u.cab_point(side),None,False) or [u.cab_point(side)],
                 lambda m=m:access.enter(u,m,lambda:s.get_in(u,m)))

    # ------------------------------------------------ off it goes
    def leave_when_in(self, u, spot, do, job, load):
        e, looks = self.e, u in self.e.survey.team()
        e.unhook(u)                             # out of whatever it was doing; its water is off
        for m in [m for m in u.crew if m.wait > 0]:         # not out yet: they stay in
            m.obj.dead = True
            u.crew.remove(m)
        walk = None if looks or do == "line" else self.along(u, spot)
        if load:
            load["hold"] = True                 # nobody else sets out for it
        u.order = key = object()
        wait = self.men(u) if not looks and walk is None else []
        if wait:
            self.get_in(u)
        until, was = e.clock + PATIENCE, u.label

        def ready():
            if u.order is not key or u.obj.dead or u.leaving or not e.stopped:           # something else was ordered meanwhile
                if load:
                    load["hold"] = False
                if u.label in ("Its crew get in first", "Passengers get in first"):
                    u.label = was
                return
            if e.clock < until and (any(m in u.crew for m in wait) or self.boarding(u)):
                u.label = "Its crew get in first" if any(m in u.crew for m in wait) else "Passengers get in first"
                e.after(0.4, ready)
                return
            self.drive(u, spot, do, job, load, looks, walk)
        ready()

    def drive(self, u, spot, do, job, load, looks, walk):
        e, (p, h) = self.e, spot
        u.scene = u.post = None
        if not e.mission or e.mission["phase"] == "leaving":
            e.mission = {"where": "now", "want": {}, "label": "", "phase": "onscene"}
            e.parked_at = e.pos
        u.fixed = p if do != "surround" else None
        u.along = p if looks or walk else None  # who is outside stays there, see Engine.recall

        def there():
            u.along = None
            if load:
                load["hold"], load["walk"] = False, True            # they come to it, wherever it stands
            if do == "line":
                u.label = "In line behind the aircraft"
            elif job and job in e.jobs:
                u.label = "Waiting for the passengers"
                e.rear_open(u)
            elif self.men(u):                   # they came along
                u.label = "In position"
                e.rear_open(u)
                if not looks:
                    e.equip(u)
            else:
                e.on_scene(u)
        e.send(u, p, h, "To its place in line" if do == "line" else "On the way to its place" if do == "move" else "Taking position", there, give=180.0)
        for m, way, face in walk or ():
            m.stand, m.face = 0.0, face % 360
            m.go(way)

    def remove(self, u):
        e = self.e
        if not u.leaving and e.mission and (e.mission.get("asked") or {}).get(u.kind):
            e.mission["asked"][u.kind] -= 1
        u.leaving = u.leaving or "home"
        e.unhook(u)
        e.recall(u)
        u.obj.dead = True
        if e.mission and not e.fleet:
            e.mission = {"where": "now", "phase": "leaving", "want": {}, "label": ""} if any(not x.obj.dead for x in e.units) else None
        return True
