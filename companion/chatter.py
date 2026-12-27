"""Crews, passengers and rescuers talk while they work, wait or run, each from where they are; many people together murmur.

What they say is in data/chatter.txt, spoken beforehand into data/chatter.bin (build/build_chatter.py): nothing is made while the simulator runs. Who has something
to say now is looked up three times a second, close to the pilot's camera first. audio.py plays it."""
from __future__ import annotations

import functools
import json
import logging
import math
import random
import re
import struct
from pathlib import Path

import geo

log = logging.getLogger("chatter")
STEP = 0.35                                 # seconds between two looks around
MOST = 4                                    # voices at once; the murmur of the others comes on top
TALK, CALL, INSIDE = 60.0, 150.0, 30.0      # metres: how far somebody who talks, or calls, is worth playing; and from inside the cockpit
WOMEN = {"Cabin Crew", "Cabin Crew 2", "Paramedic 2", "Doctor 2", "Hazmat Specialist", "Reporter", "Person 4", "Person 5", "Person 6"}
WHO = (("Firefighter", "fire"), ("Policeman", "police"), ("Paramedic", "medic"), ("Medic", "medic"), ("Doctor", "doctor"), ("Engineer", "engineer"), ("Ops", "ops"), ("Hazmat", "hazmat"), ("Reporter", "reporter"),
       ("Camera", "camera"), ("Injured", "injured"), ("Cabin", "cabin"), ("Pilot", "pilot"), ("Sailor", "sailor"))
MOVES = re.compile(r"^(Firefighter( Extinguisher| Escort)?|Policeman|Paramedic|Doctor|Engineer|Ops Agent|Hazmat Specialist)( \d)?$")            # they move their hands when their state is 2
NEXT_TO = {"folk": 9.0, "injured": 6.0}     # metres: who answers; the others may be further away


def name_of(title):
    """'MX Vest Cabin Crew 2' is Cabin Crew 2."""
    return title.split(" ", 1)[-1].replace("Vest ", "")


def role_of(title):
    n = name_of(title)
    return next((r for w, r in WHO if n.startswith(w)), "folk")


def sex_of(title):
    n = name_of(title)
    return "f" if n in WOMEN or re.search(r"(^|[_ ])(F|FEMALE|WOMAN|GIRL)([_ ]|\d|$)", title.upper()) else "m"


class Clips:
    """The spoken lines. Only the list is kept in memory; the sound is read when somebody says it."""

    def __init__(self, path):
        self.path, self.rows, self.rate, self.samples, self.block, self.start = path, [], 16000, 512, 262, 0
        try:
            with path.open("rb") as f:
                if f.read(4) != b"CHAT":
                    raise ValueError("not a file of clips")
                n = struct.unpack("<I", f.read(4))[0]
                d = json.loads(f.read(n).decode("utf-8"))
            self.rows, self.rate, self.samples, self.block, self.start = d["clips"], d["rate"], d["samples"], d["block"], n + 8
        except (OSError, ValueError, KeyError, struct.error) as ex:
            log.warning("nobody talks: %s", ex)
        self.by = {}
        for c in self.rows:
            for w in c["when"]:
                self.by.setdefault((c["who"], w), []).append(c)

    def sound(self, c):
        with self.path.open("rb") as f:
            f.seek(self.start + c["at"])
            return f.read(c["size"])


@functools.lru_cache(maxsize=2)
def clips(path):
    """One list for all aircraft."""
    return Clips(path)


class Said:
    """Somebody who is talking now."""
    n = 0

    def __init__(self, clip, key, who, obj, at, person, until):
        Said.n += 1
        self.id, self.clip, self.key, self.who, self.obj, self.at, self.person, self.until = Said.n, clip, key, who, obj, at, person, until
        self.undo = []              # how they stood before

    @property
    def kind(self):
        return "shout" if self.clip["loud"] else "talk"


class Chatter:
    def __init__(self, engine, data):
        self.e, self.clips, self.rng = engine, clips(data / "chatter.bin"), random.Random()
        self.told, self.often = {}, {}          # when a line was heard last; how often somebody of a kind has talked while nothing happens
        self.reset()

    def reset(self):
        self.now, self.crowds, self.due, self.look, self.quiet = [], [], [], 0.0, {}

    # ------------------------------------------------ who could say something
    def places(self):
        """(key, who, [when, ...], how often in a second, object or None, place, height, Person or None)"""
        e, ev, out = self.e, self.e.evac, []
        flames = [f for f in e.fires.all.values() if f.kind != "inside"]
        burning, fuel = any(f.out is None and f.kind != "fuel" for f in flames), any(f.out is None and f.kind == "fuel" for f in flames)
        scene = ["fire"] if burning else ["after"] if any(f.out is not None for f in flames) else []
        weather, night = e.ac.get("weather") or (), bool(e.ac.get("night"))
        around = scene + ["night"] * night + ["cold"] * ("snow" in weather or "ice" in weather) + ["rain"] * ("rain" in weather) + ["wild"] * bool(e.wild)

        def add(p, whens, often, who=None):
            o = p.obj
            if whens and not o.dead and getattr(p, "wait", 0.0) <= 0:
                out.append((o.id, who or role_of(o.title), whens, often, o, None, 0.0, p))

        if ev.on and not (ev.packing or ev.sea.on and ev.sea.packing):
            sea = ev.sea.on
            if sea and ev.sea.left or ev.left and not sea:
                for i, x in enumerate(ev.sea.rafts if sea else ev.exits):          # the cabin crew behind each door
                    if (x.air if sea else x.state) >= 100 or not (sea or x.model):
                        whens, mate = ["raft"] if sea else ["door"] if x.model else ["low"], getattr(x.mate, "obj", None)
                        out.append((mate.id, role_of(mate.title), whens, 0.30, mate, None, 0.0, None) if mate else (f"door{i}", "cabin", whens, 0.30, None, e.w(x.f, x.side * (x.out - 0.6)), x.sill + 1.4, None))
            for p in ev.folk:
                role = p.kind.get("role")
                if sea:
                    if p.phase in ("swim", "plunge"):
                        add(p, ["swim"], 0.05, "folk")
                    elif p.boat and p.phase == "climb":
                        add(p, ["board"], 0.15, "folk")
                    elif p.phase in ("sit", "seat"):
                        add(p, ["sea"] + ["night"] * night, 0.06 if role else 0.022, role or "folk")
                    elif p.phase == "stand":
                        add(p, ["sea"] if role else ["wing"], 0.05 if role else 0.025, role or "folk")
                elif p.phase in ("jump", "slide"):
                    add(p, ["slide"] * (not role), 0.05)
                elif p.phase == "run":
                    add(p, ["run"] * (not role), 0.035)
                elif p.phase == "help":
                    add(p, ["help"], 0.16)
                elif p.phase == "wait":
                    guide = role == "cabin" and ev.coming(p.exit.side, True)
                    add(p, (["guide"] if guide else ["wait"]) + around * (not role), 0.4 if guide else {"cabin": 0.13, "pilot": 0.08}.get(role, 0.02))
                elif p.phase == "bus":
                    add(p, ["bus"] * (not role), 0.06)
            for u, g in ev.loads.items():
                if g["n"] and not u.moving and not u.hidden:
                    out.append((f"bus{u.obj.id}", "driver", ["bus"], 0.10, None, geo.to_world(u.pos, u.hdg, u.spec["len"] * 0.3, 1.5), 1.7, None))
        busy, men = {id(p) for m in e.jobs for p in m["people"]}, {id(p) for p in e.lines.men()}
        hot = {f.key for f in flames if f.out is None}
        for u in e.units:
            if u.hidden:
                continue
            if u.kind in ("command", "ops") and not u.leaving:
                out.append((f"car{u.obj.id}", u.kind, ["idle"] * (not scene and not ev.on) + ["evac"] * bool(ev.on) + scene, 0.03, None, u.pos, 1.5, None))
            if u.kind == "tv":
                continue
            for p in u.crew:
                if p.prop or id(p) in busy or p.way:
                    continue
                who = role_of(p.obj.title)
                looks = e.survey.doing(p)
                if looks:
                    add(p, [looks, "look"], 0.11)
                elif who == "fire":
                    works = id(p) in men or u.jet
                    spill = u.target in hot and u.target.startswith("leak") or fuel and not burning
                    add(p, ["foam"] if spill else ["water"] if works and burning else ["after"] if scene == ["after"] else ["idle"], 0.09 if works else 0.04)
                else:
                    add(p, ["idle"] + ["evac"] * bool(ev.on), 0.05 if ev.on else 0.035)
        for m in e.jobs:
            for p in m["people"]:
                o, who = p.obj, role_of(p.obj.title)
                if who == "injured" or o.dead:
                    continue
                if who == "folk":
                    add(p, ["cuffs"] if m.get("cuffs") else ["patient"], 0.10)
                elif m["how"] == "ground":
                    add(p, ["carry"] if p.load == 2 else ["treat"] if getattr(p, "care", None) is not None or who == "doctor" and not p.way else ["go"] * (m["step"] == 4 and bool(p.way)), 0.16)
                elif m["step"] < 6:
                    add(p, ["go"], 0.07)
                elif who in ("medic", "doctor"):
                    add(p, ["carry"] if p.load == 2 else ["walk"] if m["how"] != "stretcher" else [], 0.13)
                elif who == "police":
                    add(p, ["cuffs"] if m.get("cuffs") else ["walk"], 0.13)
                elif who == "engineer":
                    add(p, ["back"], 0.13)
                elif who == "fire":
                    add(p, ["help"] if m["count"] else ["thing"] * bool(m.get("item")) + ["back"] * (not m.get("item") or m["stage"].startswith("Going")) if m.get("out") is not None else ["go"], 0.13)
        for t in e.news.teams.values():
            first, there = t.first, t.guest and not t.first.way
            for p in t.men:
                if p.way:
                    continue
                who = role_of(p.obj.title)
                if who == "camera":
                    add(p, ["air"] * (not t.guest), 0.03)
                elif p is first and t.guest:
                    add(p, ["ask"] * bool(there), 0.40)
                else:
                    add(p, ["air", "wild" if e.wild else "airport", *scene[:burning]] if p is first else ["idle"], 0.12 if p is first else 0.02)
        for b in e.rescue.boats:
            for m in b.men:
                add(m, ["climb"] if m.does == "pull" else ["wait"] if m.does in ("call", "talk") else [], 0.14 if m.does == "pull" else 0.09, "sailor")
        for x in e.rescue.medical:
            if x.crew:
                add(x.crew, ["fetch"], 0.12, "heli")
        return out

    # ------------------------------------------------ where things are heard from
    def high(self, o):
        """Metres above the ground under the aircraft, about where somebody's head is."""
        ac = self.e.ac
        if o.alt is None:
            return o.h + 1.5
        return (o.alt - ac["alt"]) * 0.3048 + ac["height"] + 1.5 if ac.get("alt") is not None and ac.get("height") is not None else o.h + 1.5

    def spot(self, t):
        """((east, north), height) of somebody who talks."""
        return (t.obj.pos, self.high(t.obj)) if t.obj else t.at

    def far(self, p, h):
        x, y, z, _, seen = self.e.ear()
        d = math.hypot(p[0] - x, p[1] - y, h - z)
        return d if seen or self.e.ac.get("cam") == 2 else d * 0.5             # it is not known where the camera is: assume closer than the aircraft's middle

    # ------------------------------------------------ talking
    def choose(self, who, whens, sex, key, text=None):
        """A line that was not heard lately, in this person's own voice."""
        rows = {id(c): c for w in whens for c in self.clips.by.get((who, w), ()) if text is None or c["text"] == text}.values()
        rows = [c for c in rows if c["sex"] == sex] or list(rows)
        if not rows:
            return None
        if who != "folk":
            own = sorted({c["voice"] for c in rows})
            own = own[(key if isinstance(key, int) else sum(map(ord, key))) % len(own)]
            rows = [c for c in rows if c["voice"] == own]
        t = self.e.clock
        if text is None:
            wait = 9.0 if whens[0] in ("door", "low", "raft", "guide", "climb", "help") else 45.0
            rows = sorted((c for c in rows if t - self.told.get((who, c["text"]), -1e9) > wait), key=lambda c: self.told.get((who, c["text"]), -1e9))
        return self.rng.choice(rows[:max(1, (len(rows) + 1) // 2)]) if rows else None

    def start(self, row, clip, to=None):
        """to: whom they talk to."""
        key, who, whens, _, o, at, h, p = row
        t = Said(clip, key, who, o, (at, h), p, self.e.clock + clip["seconds"] + 0.05)
        self.now.append(t)
        self.told[(who, clip["text"])] = self.e.clock
        if whens and whens[0] == "idle":
            self.often[who] = self.often.get(who, 0) + 1
        self.quiet[key] = t.until + self.rng.uniform(14, 40) * (1.0 if who == "folk" else 0.35)
        if p and not getattr(p, "way", True) and not self.e.evac.sea.on:
            kind, turns = getattr(p, "kind", None), True
            if isinstance(kind, dict) and "talk" in kind and getattr(p, "phase", None) == "wait":
                p.idle, p.speaks = kind["talk"], True
                t.undo.append(lambda: (setattr(p, "idle", kind.get("idle")), setattr(p, "speaks", False)))
            elif MOVES.match(name_of(p.obj.title)) and p.stand == 0:
                p.stand = 2.0
                t.undo.append(lambda: setattr(p, "stand", 0.0 if p.stand == 2.0 else p.stand))
            else:                               # on their knees, or busy
                turns = False
            if to and turns and p.face is None:
                p.face = geo.heading(p.obj.pos, to)
                t.undo.append(lambda: setattr(p, "face", None))
        return t

    def end(self, t):
        for fn in t.undo:
            fn()
        self.now.remove(t)

    def answer(self, rows, due):
        """Whoever stands next to the one who asked."""
        _, who, text, asked = due
        here, high = self.spot(asked)
        best = None
        for row in rows:
            key, w, _, _, o, at, h, p = row
            if w != who or key == asked.key or any(t.key == key for t in self.now):
                continue
            d = geo.dist(o.pos if o else at, here)
            if d < NEXT_TO.get(who, 30.0) and (best is None or d < best[0]):
                best = d, row
        if not best:
            return
        o = best[1][4]
        clip = self.choose(who, ["answer"], sex_of(o.title) if o else "m", best[1][0], text)
        if clip:
            self.start(best[1], clip, here)

    def tick(self, dt):
        e = self.e
        for t in list(self.now):
            if e.clock >= t.until or t.obj and t.obj.dead:
                self.end(t)
        if e.clock < self.look:
            return
        self.look = e.clock + STEP
        if not e.config["talk"] or not e.ac or not self.clips.rows or not (e.units or e.evac.on or e.rescue.on):
            for t in list(self.now):
                self.end(t)
            self.crowds = []
            return
        self.murmur()
        rows = self.places()
        hurt = [(p.obj.id, "injured", [], 0.0, p.obj, None, 0.0, p) for m in e.jobs if (p := m.get("patient")) and not p.obj.dead]
        for due in [d for d in self.due if e.clock >= d[0]]:
            if len(self.now) >= e.most(MOST) and e.clock < due[0] + 2.5:      # too many voices already: the answer waits a moment
                continue
            self.due.remove(due)
            if len(self.now) < e.most(MOST):
                self.answer(rows + hurt, due)
        inside = e.ac.get("cam") == 2
        self.rng.shuffle(rows)
        for row in rows:
            key, who, whens, often, o, at, h, p = row
            if len(self.now) >= e.most(MOST):
                break
            if whens[:1] == ["idle"]:                               # the longer nothing happens, the quieter
                often /= 1 + self.often.get(who, 0) / 5
            if self.rng.random() > often * STEP or e.clock < self.quiet.get(key, 0.0) or sum(t.who == who for t in self.now) >= (3 if whens[:1] == ["guide"] else 2) or any(t.key == key for t in self.now):
                continue
            place, height = (o.pos, self.high(o)) if o else (at, h)
            d = self.far(place, height)
            if d > (INSIDE if inside else CALL):
                continue
            clip = self.choose(who, whens, sex_of(o.title) if o else "fm"[sum(map(ord, key)) % 2] if who == "cabin" else "m", key)
            if not clip or not clip["loud"] and d > TALK or any(geo.dist(self.spot(t)[0], place) < 4 for t in self.now):
                continue
            t = self.start(row, clip)
            if clip.get("reply"):
                self.due.append((t.until + 0.25, *clip["reply"], t))
        if len(self.quiet) > 400:
            self.quiet = {k: v for k, v in self.quiet.items() if v > e.clock}

    def murmur(self):
        """Many people together: [(key, sound, "crowd", place, speed, pitch, how loud)]."""
        ev, self.crowds = self.e.evac, []
        if not ev.on:
            return
        sea, groups = ev.sea.on, {}
        for p in ev.folk:
            loud = sea or p.phase in ("run", "jump", "slide", "up")
            if p.obj.dead or not (loud or p.phase == "wait") or sea and p.phase in ("in", "door", "gone"):
                continue
            g = groups.setdefault((loud, p.exit.side), [0, 0.0, 0.0])
            n = getattr(p, "count", 1)
            g[0], g[1], g[2] = g[0] + n, g[1] + n * p.obj.pos[0], g[2] + n * p.obj.pos[1]
        for x in ev.sea.rafts if sea else ():                       # those who are part of the raft
            if x.people and x.obj:
                g, q = groups.setdefault((True, x.side), [0, 0.0, 0.0]), self.e.w(*x.on(x.size / 2, 0.0)[:2])
                g[0], g[1], g[2] = g[0] + x.people, g[1] + x.people * q[0], g[2] + x.people * q[1]
        for (loud, side), (n, x, y) in groups.items():
            if n >= 5:
                self.crowds.append((f"m{int(loud)}{side}", "crowd_loud" if loud else "crowd", "crowd", (x / n, y / n), (0.0, 0.0), 1.0 + 0.03 * side, math.sqrt(min(1.0, n / 45))))

    def sounds(self):
        return self.crowds
