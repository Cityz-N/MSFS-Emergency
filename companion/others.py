"""Other aircraft around the pilot: VATSIM, AI or other players. The panel's map shows them; vehicles and crews can be sent to those that are picked there.

Each of them has an engine of its own, like the pilot's aircraft, and all of them share what there is for one (Engine.part). Who works for an aircraft that
is finished is free for the others. The simulator's link, or the pretend one, tells where they are: seen() and moved()."""
from __future__ import annotations

import collections
import logging
import math
import re
import time

import geo
from aircraft import TYPES, Aircraft, likely_span, type_key
from engine import KINDS, Engine

log = logging.getLogger("others")
PICKED = 3                          # besides the pilot's own: more of them would leave too little for each
NEAR = 18520.0                      # metres: 10 nautical miles, what the map shows (the user's limit)
REACH = 24000.0                     # metres from the pilot: further away nobody sees what is there, and the simulator may take it away
SHOWN = 75                          # on the map, the nearest first
LOST = 6.0                          # seconds without a word from the simulator until it is gone
ORDERS = {"dispatch", "more", "follow", "form", "unit", "dismiss", "keep", "hose", "water_off", "fire", "evacuate", "pack", "salute", "medical", "board", "inspect", "medical_stop",
          "door", "door_go", "tune", "spot", "slide", "rescue"}                   # go to the aircraft that is chosen; everything else is about the pilot's own
STANDING = {"medical", "board", "inspect", "evacuate", "form", "hose"}  # only once it stands
SLOW = ("bus",)                     # cannot keep up with an aircraft that moves


def kind_of(row):
    """What sort of aircraft it is, in a few letters."""
    m = re.sub(r"(?i)^(\$\$:|ATCCOM\.AC_MODEL[ _]?|TT:)|\.0\.text$", "", row.get("model") or "").strip()
    return m if 1 < len(m) <= 8 else type_key(row.get("title"), m) or "Aircraft"


CALLSIGN = re.compile(r"[A-Z]{2,3}\d{1,4}[A-Z]{0,2}|[A-Z]{1,2}-?[A-Z0-9]{3,5}")
TAXIS, NEXT = 260.0, 110.0              # metres: so far behind somebody sees what falls off, so near stands the one on the next stand


def crews(ac, rows, length=40.0):
    """Which real aircraft could tell the pilot something (user, 2026-12-26): {"behind", "beside", "ahead": how it introduces itself, "some": there is any traffic at all}. Behind him while taxiing, on the stand next to him,
    or ahead of him in the air."""
    out, best = {"some": bool(rows)}, {}
    if not rows or not ac or ac.get("lat") is None:
        return out
    k, c, s = 111320.0 * math.cos(math.radians(ac["lat"])), math.cos(math.radians(ac["hdg"])), math.sin(math.radians(ac["hdg"]))
    for q in rows.values():
        if q.get("lat") is None:
            continue
        x, y = (q["lon"] - ac["lon"]) * k, (q["lat"] - ac["lat"]) * 111320.0
        f, r, d = x * s + y * c, x * c - y * s, math.hypot(x, y)
        if ac["ground"] and q["ground"]:
            facing = abs((q["hdg"] - math.degrees(math.atan2(-x, -y)) + 180) % 360 - 180) < 50          # he looks this way
            how = "behind" if f < -0.4 * length and d < TAXIS and abs(r) < max(25.0, -0.6 * f) and facing and (q["gs"] > 0.5 or any(q.get("running") or ())) else "beside" if d < NEXT and abs(f) < 60 else None
        else:
            how = "ahead" if not ac["ground"] and not q["ground"] and f > 1500 and abs(r) < 0.8 * f and abs((q.get("alt") or 0) - (ac.get("alt") or q.get("alt") or 0)) < 6000 else None
        if how and (how not in best or d < best[how][0]):
            best[how] = d, q
    for how, (_, q) in best.items():
        name = (q.get("name") or "").strip()
        out[how] = (name if CALLSIGN.fullmatch(name) else "the " + kind_of(q)) + {"behind": ", right behind you", "beside": ", on the stand next to you", "ahead": ", ahead of you"}[how]
    return out


class Guest(Engine):
    """Everything that is there for one other aircraft."""

    def __init__(self, main, no, row):
        super().__init__(Aircraft(), None)
        own = main.config.setdefault("others", {})
        for k in ("stairs", "spots", "slides", "stands", "doors"):
            own.setdefault(k, {})
        own.setdefault("measured", [])
        self.config = collections.ChainMap(own, main.config)            # its models differ from the pilot's aircraft: corrections of their own
        self.main, self.no, self.row, self.t = main, no, row, time.time()
        self.name = row["name"]
        self.quiet_for, self.down, self.points, self.doors_open, self.opened = 0.0, bool(row["ground"]), [], {}, {}
        self.live, self.config_path = main.live, None
        self.aloft = False                                  # it has taken off and still burns: only that is still there
        if row["ground"] and row["gs"] < 0.7:          # it stood there before anybody asked
            self.still, self.quiet_for = 5.0, 11.0
        self.craft.load(row.get("title") or "", row.get("model") or "", row.get("span") or 0, [], [])

    def note(self, text, kind="info"):
        self.main.note(f"{self.name}: {text}".replace("stopped with the parking brake set", "parked"), kind)

    def save(self):
        self.main.save()

    def stands(self, height, nose_up):
        if 0.2 < height < 12:
            self.craft.stand = (height, nose_up)

    def locate(self, ac, dt):
        """Only at the airport that the pilot's own engine knows."""

    def ear(self):
        return self.main.ear()

    def shape(self, points, motors=(0, None, ())):
        """Where its doors are, from the simulator: [(forward, right, up, type)]. Without any, typical places for such a type or such a size."""
        self.points = points
        if not self.jobs and not self.evac.on and not self.hoses:
            self.craft.load(self.row.get("title") or "", self.row.get("model") or "", self.row.get("span") or 0, [], [p for p in points if abs(p[0]) + abs(p[1]) > 0.1], (), motors)

    def at_work(self):
        return bool(self.fleet or self.evac.on or self.fires.all or self.jobs or self.survey.on or self.salute or self.rescue.on or self.mission and self.mission["phase"] == "armed")

    def lift_off(self):
        """It takes off with a fire, and fires are shown in flight too: that one goes with it. Vehicles and crews cannot. False: nothing burns."""
        still = self.fires.aloft() if self.config.get("air") else {}
        if not still:
            return False
        here = bool(self.units or self.evac.on)
        self.order_doors()
        self.clear()
        self.fires.all, self.aloft = still, True
        self.note("It has taken off, and it is still burning" + (". Its vehicles and crews are gone" if here else ""), "warn")
        return True

    def reading(self, own, dt):
        """What the engine wants to know about its aircraft."""
        q = self.row
        still = q["ground"] and q["gs"] < 0.7
        self.quiet_for = self.quiet_for + dt if still else 0.0
        run = tuple(bool(x) for x in q["running"])
        self.look_doors()
        return {"lat": q["lat"], "lon": q["lon"], "hdg": q["hdg"], "gs": q["gs"], "ground": bool(q["ground"]), "engines": any(run), "running": run,
                "brake": self.quiet_for > 10 and not any(run),         # others never tell
                "door": any(self.clock > t + 4.0 for k, t in self.opened.items() if k != "hold"),
                "doors": [(*self.points[i][:3], True) for i in self.doors_open if self.points[i][3] == 1 and self.clock > self.opened.get("hold", self.clock) + 4.0], "agl": q["agl"], "vs": q["vs"], "cam": own.get("cam", 2), "wind": own.get("wind"),
                "height": q.get("height"), "alt": q.get("alt"), "pitch": q.get("pitch", 0.0), "bank": q.get("bank", 0.0), "gear": q.get("gear"), "water": False, "sea": False,
                "zulu": own.get("zulu"), "weather": own.get("weather"), "nowhere": False, "night": own.get("night")}

    def look_doors(self):
        """Its own doors open where somebody waits or a slide comes out, as far as its model has any, and close when nobody needs them."""
        want = {id(m): m["door"][:2] for m in self.jobs if m["step"] >= 5}
        if self.evac.on and not self.evac.packing:
            want.update({id(x): (x.f, x.side * x.out) for x in self.evac.exits})
        hold = next((i for i, p in enumerate(self.points) if p[3] == 1 and abs(p[1]) > 0.4), None)
        if hold is not None and self.fires.below(6.0) and self.stopped and self.ac and not self.ac["engines"] and any(u.spec.get("fire") and not u.hidden and (not u.moving or "hold" in self.opened) for u in self.around):
            want["hold"] = self.points[hold][:2]            # the firefighters open it
        for k in [k for k in self.opened if k not in want]:
            del self.opened[k]
        used = set()
        for k, (f, r) in want.items():
            self.opened.setdefault(k, self.clock)
            rows = [(abs(p[0] - f) + abs(p[1] - r), i) for i, p in enumerate(self.points) if p[3] in ((1,) if k == "hold" else (0, 2)) and p[1] * r > 0 and abs(p[1]) > 0.3]
            if rows and min(rows)[0] < 2.5:
                used.add(min(rows)[1])
        drive = self.main.others.driver
        for i in used - set(self.doors_open):
            self.doors_open[i] = True
            drive.door_of(self.no, i, True)
        for i in set(self.doors_open) - used:
            del self.doors_open[i]
            drive.door_of(self.no, i, False)

    # ------------------------------------------------ what can be ordered for it now
    def how(self):
        return how(self.row, self.quiet_for)

    def may(self):
        """What the panel offers."""
        q, all_ = self.row, [k for k in KINDS if k not in ("stairs", "tug")]
        if not q["ground"]:
            return {"where": ["runway", "gate"], "kinds": {"runway": [k for k in all_ if k not in SLOW], "gate": all_}, "still": False, "salute": ["runway", "gate", "map"], "fire": bool(self.config.get("air"))}
        still = self.stopped and self.still > 1
        return {"where": ["now"] if still else ["now", "gate"], "kinds": {"now": all_ if still else [k for k in all_ if k not in SLOW], "gate": all_}, "still": still,
                "salute": ["ahead", "far", "gate", "map"], "fire": True}

    def refuses(self, cmd, q):
        """Why this order cannot be given now, or None."""
        can = self.may()
        if self.aloft and cmd not in ("fire", "water_off"):
            return "It has taken off: only its fire is still there"
        if cmd in STANDING and not can["still"] and not (cmd == "hose" and not q.get("on", True)):
            return "It has to stand still for that"
        if cmd == "follow" and not self.row["ground"]:
            return "They follow it once it has landed"
        if cmd == "salute" and not q.get("at") and q.get("where", "ahead") not in can["salute"]:
            return "Not in that place, choose another one"
        if cmd == "fire" and q.get("on", True) and not can["fire"]:
            return "In flight only with Fires in the air, in the settings"
        if cmd == "dispatch":
            where = q.get("where", "now")
            if where not in can["where"]:
                return "It is in the air: they can wait at the runway or at its gate" if not self.row["ground"] else "It is on the ground already: send them to it"
            q["units"] = {k: n for k, n in (q.get("units") or {}).items() if k in can["kinds"][where]}
        if cmd == "more":                       # where the others are, or where the panel says
            where = (self.mission or {}).get("where") if self.around else q.get("where", "now")
            if where not in can["kinds"]:
                where = "now" if "now" in can["kinds"] else can["where"][0]
            q["where"], q["units"] = where, {k: n for k, n in (q.get("units") or {}).items() if k in can["kinds"][where]}
        return None

    def order_doors(self):
        for i in list(self.doors_open):
            self.main.others.driver.door_of(self.no, i, False)
        self.doors_open, self.opened = {}, {}


def how(q, quiet=99.0):
    """In a few words, what an aircraft is doing."""
    if q["ground"]:
        return "Rolling fast" if q["gs"] > 45 else "Taxiing" if q["gs"] > 0.7 else "Stopped, engines running" if any(q["running"]) else "Parked"
    return "Climbing" if q["vs"] > 300 else "Descending" if q["vs"] < -300 else "Flying"


class Driver:
    """What the simulator's link does for them; here nothing."""

    def watch(self, no, on):
        pass

    def door_of(self, no, i, open_):
        pass


class Others:
    def __init__(self, main, driver=None):
        self.main, self.driver = main, driver or Driver()
        self.rows, self.guests, self.at = {}, {}, 0         # number in the simulator -> what it told; those that were picked; whom orders go to, 0: the pilot's own
        self.looking, self.shapes, self.close = -99.0, {}, False        # when the panel last wanted to see them; {title: Aircraft}; is one of them about to roll over somebody
        main.others = self

    # ------------------------------------------------ told by the link
    def seen(self, no, row):
        """One of those around, every few seconds. row: name title model span lat lon hdg gs(kt) ground agl vs running(4) height alt pitch bank gear"""
        old = self.rows.get(no)
        row["t"] = time.time()
        key = type_key(row.get("title") or "", row.get("model") or "")
        row["span"] = likely_span(key, row.get("span")) or (TYPES[key][1] if key else 0)
        row["name"] = (row.get("name") or "").strip() or (old or {}).get("name") or kind_of(row)
        if old and "told" in old and row["ground"] and old["ground"] and row["gs"] < 0.7 and old["gs"] < 0.7 and row["running"] == old["running"] \
                and abs(row["lat"] - old["lat"]) + abs(row["lon"] - old["lon"]) < 1e-5:
            row["told"] = old["told"]           # parked where it was
        self.rows[no] = row
        g = self.guests.get(no)
        if g:
            g.name = row["name"]
            g.row = {**g.row, "name": row["name"]}

    def moved(self, no, row):
        """One that was picked, in every frame."""
        g = self.guests.get(no)
        if g:
            g.row, g.t = {**g.row, **row}, time.time()

    def shape(self, no, points, motors=(0, None, ())):
        if no in self.guests:
            self.guests[no].shape(points, motors)

    def wanted(self):
        """Seconds between two looks around, or None: nobody needs to know."""
        if self.close:
            return 0.5
        return 2.0 if time.time() - self.looking < 15 or self.guests or any(e.people for e in self.engines()) else None

    # ------------------------------------------------ choosing
    def engines(self):
        return [self.main, *self.guests.values()]

    def who(self):
        """The engine that orders go to."""
        return self.guests.get(self.at) or self.main

    def where(self, q):
        f = self.main.frame
        return f.xy(q["lat"], q["lon"]) if f else None

    def pickable(self, q):
        """None, or why nobody can be sent to it."""
        ap, m = self.main.airport, self.main
        if not ap or ap.wild or not m.ac:
            return "No airport with taxiways in range yet"
        if q["ground"]:
            return None if m.on_field(ap, q["lat"], q["lon"]) else f"Not at {ap.icao}"
        if q["vs"] > 300:
            return "It is climbing"
        p = ap.frame.xy(q["lat"], q["lon"])
        r = ap.landing_runway(p, q["hdg"])
        if not r or abs(geo.turn(q["hdg"], r.heading)) > 40 or q["agl"] > 5000 or math.hypot(*p) > 17000:
            return f"Not on its way in to {ap.icao}"
        a, x = r.local(p)
        return None if a < r.length and abs(x) < 2500 else f"Not on its way in to {ap.icao}"

    def told(self, q, p):
        """(why nobody can be sent to it, what it is doing): worked out once for every word from the simulator, not for every answer to the panel."""
        ap = self.main.airport
        if q.get("told", (None,))[0] is not ap or not ap:
            q["told"] = (ap, self.pickable(q), self.words(q, p, None))
        return q["told"][1:]

    def pick(self, no):
        if no in self.guests:
            self.at = no
            return True
        q = self.rows.get(no)
        why = "It is not there any more" if not q else self.pickable(q)
        if why:
            self.main.note((f"{q['name']}: " if q else "") + why, "warn")
            return False
        if len(self.guests) >= PICKED:
            self.main.note(f"{PICKED} other aircraft at once are the most: let one of them go first", "warn")
            return False
        self.guests[no] = Guest(self.main, no, dict(q))
        self.at = no
        self.introduce()
        self.driver.watch(no, True)
        log.info("picked: %s, %s", kind_of(q), how(q))
        return True

    def drop(self, no, why=""):
        """Nobody looks after it any more, and nothing of it stays."""
        g = self.guests.get(no)
        if not g:
            return
        if why:
            self.main.note(f"{g.name} {why}" + (": its vehicles and crews are gone" if g.units or g.evac.on else ""), "warn")
        g.order_doors()
        g.clear()
        del self.guests[no]
        self.driver.watch(no, False)
        self.at = 0 if self.at == no else self.at
        self.introduce()

    def introduce(self):
        every = self.engines()
        for e in every:
            e.fellows = [x for x in every if x is not e]

    def clear(self):
        for g in self.guests.values():
            g.order_doors()
            g.clear()

    def reset(self):
        """Another flight."""
        for no in list(self.guests):
            self.drop(no)
        self.rows, self.at = {}, 0

    # ------------------------------------------------ every frame
    def busy(self):
        return any(g.units or g.at_work() for g in self.guests.values())

    def tick(self, dt):
        """After the pilot's own engine, in the same frame."""
        m, now = self.main, time.time()
        for no in [n for n, q in self.rows.items() if now - q["t"] > 3 * LOST]:
            del self.rows[no]
        for no, g in list(self.guests.items()):
            why = self.gone(g, now)
            if why:
                self.drop(no, why)
                continue
            g.airport, g.live = m.airport, m.live
            g.native, g.missing, g.lacking, g.gsx, g.cuffed = m.native, m.missing, m.lacking, m.gsx, m.cuffed
            if not g.row["ground"]:
                r = g.airport.landing_runway(g.airport.frame.xy(g.row["lat"], g.row["lon"]), g.row["hdg"])
                g.hint = {"runway": r.name} if r else {}
            g.down = g.down or bool(g.row["ground"])
            g.tick(g.reading(m.ac, dt), dt)
        self.divide()
        self.step_aside()

    def gone(self, g, now):
        q, m, ap = g.row, self.main, self.main.airport
        if now - g.t > LOST:
            return "is not there any more"
        if not ap or ap.wild or not m.ac or g.airport and g.airport is not ap:
            return "is out of reach"
        p = ap.frame.xy(q["lat"], q["lon"])
        if g.down and not q["ground"] and q["agl"] > 60:
            if not g.aloft and not g.lift_off() or not g.fires.all:
                return "has taken off"
            return "has taken off and is more than 10 nm away" if geo.dist(p, m.pos) > NEAR else None        # it burns until then (user, 2026-12-26)
        g.aloft = g.aloft and not q["ground"]
        if geo.dist(p, m.pos) > REACH and m.frame or math.hypot(*p) > 28000:
            return "is out of reach"
        return None

    def divide(self):
        """Everybody who needs something gets a share."""
        m = self.main
        if not self.guests:
            if m.part != 1.0:
                m.shared(1.0)
            return
        own = bool(m.fleet or m.evac.on or m.fires.all or m.jobs or m.survey.on or m.salute or m.rescue.on)
        busy = [g for g in self.guests.values() if g.at_work()] + [m] * own
        weight = lambda e: 2 if any(f.out is None for f in e.fires.all.values()) else 1          # one that burns gets twice as many as one that does not (user, 2026-12-26: fire before evacuation)
        total = sum(map(weight, busy))
        for e in self.engines():
            if e in busy:
                if abs(e.part - weight(e) / total) > 1e-6:
                    e.shared(weight(e) / total)
            else:
                e.part = 1 / (total + 1)                    # what it gets once somebody is sent to it

    def step_aside(self):
        """An aircraft rolls over somebody: nobody is seen there until it has gone by."""
        folk = [p.obj for e in self.engines() for p in e.people if p.wait <= 0 and not p.obj.on]
        self.close = False
        if not folk:
            return
        planes = [(e.pos, e.hdg, e.craft, e.gs > 0.4) for e in self.engines() if e.ac and e.ac["ground"]]
        now, f = time.time(), self.main.frame
        for no, q in self.rows.items() if f else ():
            if no in self.guests or not q["ground"] or q["gs"] < 0.7:
                continue
            p = geo.step(f.xy(q["lat"], q["lon"]), q["hdg"], q["gs"] * 0.514444 * min(3.0, now - q["t"]))
            if min(geo.dist(p, o.pos) for o in folk) > 300:
                continue
            self.close = True
            key = (q.get("title"), q.get("model"))
            if key not in self.shapes:
                self.shapes[key] = Aircraft()
                self.shapes[key].load(q.get("title") or "", q.get("model") or "", q.get("span") or 0, [], [])
            planes.append((p, q["hdg"], self.shapes[key], True))
        for o in folk:
            hidden = False
            for p, h, c, moves in planes:
                if geo.dist(p, o.pos) > c.length / 2 + c.span / 2 + 4 or not (moves or o.under):
                    continue
                at = geo.to_local(p, h, o.pos)
                hidden = hidden or (c.clearance(at) if moves else geo.poly_dist(at, c.hull[0])) < (1.0 if o.under else 0.4)
            o.under = hidden

    # ------------------------------------------------ for the others
    def objects(self):
        return [o for g in self.guests.values() for o in g.things_out()]

    def sounds(self):
        return [(f"{g.no}:{k}", *rest) for g in self.guests.values() if g.ac for k, *rest in g.sounds()]

    def talkers(self):
        """[(chatter, what somebody says now)]"""
        return [(e.chatter, t) for e in self.engines() for t in e.chatter.now]

    def snapshot(self):
        """For the panel: those around, the nearest first, those that were picked in any case."""
        m, out, now = self.main, [], time.time()
        if not m.frame:
            return {"at": 0, "list": [], "units": []}
        for no, q in self.rows.items():
            g = self.guests.get(no)
            q = {**q, **g.row} if g else q
            p = self.where(q)
            told = (None, self.words(q, p, g)) if g else None
            if not g and q["gs"] > 0.7:         # they are heard of every two seconds: in between they go on as they did
                at, p = p, geo.step(p, q["hdg"], q["gs"] * 0.514444 * min(3.0, now - q["t"]))
            d = geo.dist(p, m.pos)
            if d > NEAR and not g:
                continue
            why, words = told or self.told(q, at if q["gs"] > 0.7 else p)
            out.append((0 if g else 1, d, {"id": no, "name": q["name"], "type": kind_of(q), "x": round(p[0], 1), "y": round(p[1], 1), "hdg": round(q["hdg"]), "gs": round(q["gs"]), "ground": bool(q["ground"]),
                                           "agl": round(q["agl"]), "nm": round(d / 1852, 1), "how": words, "picked": bool(g), "why": why, "busy": bool(g and g.at_work()), "n": len(g.units) if g else 0,
                                           "len": round(g.craft.length if g else (q.get("span") or 36) * 1.05), "span": round(g.craft.span if g else q.get("span") or 34)}))
        out.sort(key=lambda x: (x[0], x[2]["why"] is not None, x[1]))
        w = self.who()
        return {"at": self.at, "list": [x[2] for x in out[:SHOWN]], "own": {"x": round(m.pos[0], 1), "y": round(m.pos[1], 1), "hdg": round(m.hdg), "len": round(m.craft.length), "span": round(m.craft.span), "n": len(m.units)} if m.ac else None,
                "fly": [{"x": round(o.pos[0]), "y": round(o.pos[1])} for e in self.engines() if e is not w for x in (*e.rescue.search, *e.rescue.medical) for o in [x.obj] if o and not o.dead],
                "units": [{"id": u.obj.id, "at": getattr(e, "no", 0), "kind": u.kind, "x": round(u.pos[0], 1), "y": round(u.pos[1], 1), "hdg": round(u.hdg)} for e in self.engines() if e is not w for u in e.units if not u.hidden],
                "may": w.may() if w is not m else None, "most": w.most(32), "share": round(1 / w.part) if w.part < 1 else 1}

    def words(self, q, p, g):
        """What it is doing, with how far it still has to go on final."""
        ap = self.main.airport
        if not q["ground"] and ap and not ap.wild and q["vs"] < 300:
            r = ap.landing_runway(p, q["hdg"])
            if r:
                a, x = r.local(p)
                if a < 0 and abs(x) < 600 and abs(geo.turn(q["hdg"], r.heading)) < 15 and -a < 20000:
                    return f"On final {r.name}, {-a / 1852:.1f} nm"
        s = ap and not ap.wild and q["ground"] and q["gs"] < 0.7 and ap.stand_at(p)
        return how(q) + (f", {s.name}" if s else "")
