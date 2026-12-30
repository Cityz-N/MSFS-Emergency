"""What is out right now, kept in a small file, so that "Resume last events" can bring it back after the program or the simulator stopped, or after a despawn.

Nothing comes back by itself: only the button does it. On the ground the aircraft has to stand where it stood; anywhere else only the event comes back.
Crews start again from their vehicles, and an evacuation goes on with those who are not out yet. Hoses, boats, helicopters, the tug, a salute and vehicles
at other aircraft are not kept."""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import geo

EVERY = 4.0                             # seconds between two looks
NEAR, TURNED = 30.0, 8.0                # metres and degrees: the aircraft stands where it stood
GROUND, AIR = 12 * 3600, 2 * 3600       # seconds it is offered for
STOPPED = ("Closed: the program had stopped", "Closed when the program stopped")
log = logging.getLogger("resume")


class Resume:
    def __init__(self, app, path=None):
        self.app, self.path, self.next, self.out, self.closed = app, Path(path) if path else None, 0.0, False, False
        self.held = False                       # removed by a despawn: what was out stays kept, although the event goes on
        self.kept, self.crash = None, False
        if self.path and self.path.exists():
            try:
                self.kept = json.loads(self.path.read_text(encoding="utf-8"))
                self.crash = True
            except (OSError, ValueError):
                self.kept = None

    # ------------------------------------------------ keeping
    def tick(self):
        """After every tick of the engine, with the lock held."""
        e, now = self.app.engine, time.monotonic()
        wiped, e.wiped = e.wiped, False
        if self.closed or now < self.next and not wiped:
            return
        self.next = now + EVERY
        q = self.look()
        if wiped and self.out:
            self.held, self.out = True, False
        if self.held and (not q or not any(q[k] for k in ("units", "fires", "jobs", "evac", "standby", "scene"))):
            was = self.kept and self.kept["event"]
            if was and not q:                   # the pilot closed the event meanwhile: it stays closed
                rest = {**self.kept, "event": None}
                self.keep(rest if any(rest[k] for k in ("units", "fires", "jobs", "evac", "standby")) else None)
            return
        self.held = False
        if q:
            self.out = True
            self.keep(q)
        elif self.out:                          # it all came to its end: nothing to bring back
            self.out = False
            self.keep(None)

    def before(self):
        """Somebody is about to remove everything."""
        q = self.look()
        if q:
            self.out = True
            self.keep(q)

    def keep(self, q):
        self.kept, self.crash = q, False
        if not self.path:
            return
        try:
            if q is None:
                self.path.unlink(missing_ok=True)
                return
            new = self.path.with_name(self.path.name + ".new")
            new.write_text(json.dumps(q), encoding="utf-8")
            new.replace(self.path)
        except (OSError, TypeError) as ex:
            log.warning("not kept: %s", ex)

    def look(self):
        """What is out, or None."""
        e, a = self.app.engine, self.app.director.s["active"]
        ac = e.ac
        if not ac:
            return None
        a = a if a and not a["end"] else None
        q = {"at": time.time(), "type": e.type_name(), "ll": [ac["lat"], ac["lon"]], "hdg": e.hdg, "ground": bool(ac["ground"]), "event": a,
             "standby": e.standby, "wait_at": e.wait_at, "units": [], "fires": [], "jobs": [], "evac": None, "scene": False}
        if ac["ground"] and not e.afloat and e.airport:
            for u in e.units:
                if u.leaving or u.kind in ("stairs", "tug") or u.obj.dead:
                    continue
                if u.scene:
                    q["scene"] = True
                    continue
                p = u.goal if u.moving and u.goal and not u.follow else u.pos
                q["units"].append({"kind": u.kind, "at": list(e.l(p)), "turn": geo.turn(e.hdg, u.hdg), "event": u.event, "fixed": bool(u.fixed)})
            for k, f in e.fires.all.items():
                if f.out is None and not f.fades and not f.crew and not k.startswith("put"):
                    q["fires"].append({"key": k, "name": f.name, "size": f.size, "kind": f.kind, "level": f.level, "share": f.share, "event": f.event, "want": f.want,
                                       "part": f.part, "at": list(e.l(f.at)) if f.at else None, "spot": list(e.craft.spots[k]) if k in e.craft.spots else None})
            for m in e.jobs:
                if m["step"] <= 5 and m["how"] != "ground":
                    q["jobs"].append({"n": m["left"] or m["count"], **{k: m[k] for k in ("who", "how", "exit", "cuffs", "item")}, "doctor": m.get("with_doctor")})
            v = e.evac
            if (v.on or v.wait) and not v.packing and not v.sea.on:
                w = v.wait or v.order_
                left = v.count - v.out if v.on and v.count else 0
                if v.wait or left > 0 or not v.count:
                    q["evac"] = {"side": w["side"], "left": left or w["count"], "crew": w["crew"], "rear": bool(w.get("rear")), "bare": bool(w.get("bare")), "event": w["event"]}
        return q if a or q["units"] or q["fires"] or q["evac"] or q["jobs"] or q["standby"] else None

    # ------------------------------------------------ bringing back
    def here(self):
        """Does the aircraft stand where it stood?"""
        e, q = self.app.engine, self.kept
        if not e.ac or not e.ac["ground"] or not q["ground"] or not e.airport or e.afloat or q["type"] != e.type_name():
            return False
        return geo.dist(e.airport.frame.xy(*q["ll"]), e.pos) < NEAR and abs(geo.turn(e.hdg, q["hdg"])) < TURNED

    def can(self):
        """What the button would bring back: "all", "event", or None."""
        e, d, q = self.app.engine, self.app.director, self.kept
        if not q or not (self.held or self.crash) or not e.ac or q["type"] != e.type_name() or e.units or e.fires.all or e.evac.on or e.evac.wait:
            return None
        now, old = d.s["active"], time.time() - q["at"]
        if now and (not q["event"] or now["n"] != q["event"]["n"]):
            return None
        if old < GROUND and self.here():
            return "all"
        return "event" if q["event"] and not now and old < AIR else None

    def snapshot(self):
        how = self.can()
        if not how:
            return None
        q, words = self.kept, []
        if q["event"]:
            words.append(q["event"]["title"])
        n = len(q["units"])
        if how == "all" and n:
            words.append(f"{n} vehicle{'s' * (n > 1)}")
        if how == "all" and q["evac"]:
            words.append("an evacuation")
        elif how == "all" and q["fires"] and not q["event"]:
            words.append("a fire")
        return {"how": how, "what": ", ".join(words) or "what was out", "min": round((time.time() - q["at"]) / 60), "crash": self.crash}

    def back(self):
        """The button."""
        e, d, q, how = self.app.engine, self.app.director, self.kept, self.can()
        if not how:
            e.note("There is nothing to bring back here", "warn")
            return False
        self.crash = False
        if q["event"] and not d.s["active"]:
            self.event(json.loads(json.dumps(q["event"])))
        if how == "event":
            e.note("The event goes on")
            return True
        n = (d.s["active"] or {}).get("n")
        mine = lambda k: k if k is not None and k == n else None                 # of an event that is over: the pilot's own now
        e.event = n
        e.fires.told = n
        for f in q["fires"]:
            self.fire(f, mine(f["event"]))
        want = {}
        for u in q["units"]:
            want[u["kind"]] = want.get(u["kind"], 0) + 1
        if want:
            e.mission = {"where": "now", "want": {}, "label": "", "phase": "onscene", "came": True}
            e.parked_at = e.pos
            new, rows = e.ensure_units(want, True, 0, least=False), list(q["units"])
            for u in new:
                row = next((x for x in rows if x["kind"] == u.kind), None)
                if not row:
                    continue
                rows.remove(row)
                p = e.w(*row["at"])
                u.put(p, e.hdg + row["turn"])
                u.event, u.fixed = mine(row["event"]), p if row["fixed"] else None
                e.on_scene(u)
        if q["evac"]:
            v = q["evac"]
            e.evac.order(v["side"], v["left"], v["crew"], mine(v["event"]), v["rear"], v.get("bare", False))
        else:
            for m in q["jobs"]:
                e.medical_start(m["n"], m["how"], m["who"], m["exit"], m["cuffs"], m["doctor"], m["item"])
        if q["standby"]:
            e.standby, e.wait_at = q["standby"], q["wait_at"]
        if q["scene"] and d.s["active"] and d.s["active"]["units"]:
            self.app.call(d.s["active"], d.s["active"]["units"])
        e.note("Everything is back. The crews start again from their vehicles")
        return True

    def event(self, a):
        """The event that was closed because the program stopped is open again."""
        d = self.app.director
        if a.get("tree") not in d.trees or a.get("node") not in d.trees[a["tree"]]:          # from another version
            return
        rows = [x for x in d.history if not (x.get("n") == a["n"] and x.get("end") in STOPPED)]
        if len(rows) != len(d.history):
            d.history = rows
            d.write_book()
        for k, was, now in (("board", "in", "asked"), ("inspect", "busy", "all"), ("sweep", "busy", "asked")):
            if a.get(k) == was:
                a[k] = now
        d.s["active"], d.unseen = a, True
        d.save()

    def fire(self, f, event):
        e = self.app.engine
        if f["kind"] == "inside":
            ok = e.fires.board(f["key"], f["want"] >= 0.9, f["part"])
        elif f["at"]:
            e.fires.light_at(e.w(*f["at"]), f["name"], f["size"], f["kind"], event)
            ok = True
        else:
            ok = e.fires.light(f["key"], f["kind"], 1.0, event)
        new = e.fires.all.get(f["key"])
        if ok and new:
            new.level, new.share, new.size, new.want, new.event = f["level"], f["share"], f["size"], f["want"], event
            if f["spot"]:
                e.craft.spots[f["key"]] = tuple(f["spot"])
