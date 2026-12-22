"""Flames, smoke and steam: on the aircraft (engines, wings, brakes, APU), on the ground beside it, or where a story happens.

A fire grows, burns until water has been on it for a while, and then steams for a moment. What it looks like is made by build/fire.py;
here is only where it burns, how big it is, and when it is out."""
from __future__ import annotations

import json
import math
import re

import geo

GROWS, DROWNS = 18.0, 30.0          # seconds from the first flame to the full fire, and of water until it is out
TITLES = {"flames": "ME Flames", "smoke": "ME Smoke", "steam": "ME Steam"}
MOST = 6                            # fires at once: each one is two or three objects for the simulator
SMOKY = 3                           # of these have their own smoke: it is what costs most to draw, and close to each other it is one cloud anyway

# Which stories show a fire, and where. By title; the first that fits. place: a part of the aircraft (side: left or right as the story says,
# or as it falls), or "spot": where the story happens. size: a share of what the part would have when fully on fire
STORIES = [
    (r"(?i)^tailpipe fire", "eng_1", "flames", 0.55), (r"(?i)^wheel on fire", "brake_l", "flames", 1.0), (r"(?i)^brake caught fire", "brake", "flames", 0.7),
    (r"(?i)^hot brakes", "brake", "smoke", 0.9), (r"(?i)^flames under the wing", "gnd", "flames", 0.8),
    (r"(?i)^apu fire (light flickers|bottle)", "apu", "smoke", 0.6), (r"(?i)^apu fire", "apu", "flames", 0.9),
    (r"(?i)^fire at the next stand|^aircraft on fire", "spot", "flames", 4.5), (r"(?i)^fire in a waste container", "spot", "flames", 1.8),
    (r"(?i)^grass fire", "spot", "flames", 4.0), (r"(?i)^smoke over the taxiway", "spot", "smoke", 7.0), (r"(?i)^fire in the terminal", "spot", "smoke", 3.0),
]


def widths(path):
    return sorted(w / 100 for w in json.loads(path.read_text(encoding="utf-8"))["widths"])


class Fire:
    def __init__(self, key, name, size, kind="flames", at=None, event=None):
        self.key, self.name, self.size, self.kind, self.at, self.event = key, name, size, kind, at, event
        self.level, self.wet, self.steam = 0.10, False, 0.0
        self.out = None                 # seconds since the last flame; None: still burning
        self.fades = False              # goes out by itself: the story is over
        self.soaked = 0.0               # seconds the water still runs after that
        self.again = 0.0                # not before this time do the trucks start by themselves
        self.objs = {}


class Fires:
    def __init__(self, engine, data):
        self.e, self.all, self.widths = engine, {}, widths(data / "fire.json")
        self.told = None                # number of the story whose fire was lit

    # ------------------------------------------------ lighting and putting out
    def light(self, key, kind="flames", share=1.0, event=None):
        """A part of the aircraft, or the ground beside it, catches fire."""
        e = self.e
        t = e.craft.targets().get(key)
        if not t or not e.ac or not e.ac["ground"]:
            e.note("Only on the ground", "warn")
            return False
        old = self.all.get(key)
        if old and old.out is None:
            if kind == "flames":
                old.kind = kind
            return True
        if sum(f.out is None for f in self.all.values()) >= MOST:
            e.note("Enough fires for one aircraft: put one out first", "warn")
            return False
        if old:
            self.remove(key)
        size = e.craft.fire_size(key) * share
        if key.startswith("gnd"):
            e.craft.spots[key] = self.free_ground(key, size)
        self.all[key] = Fire(key, t[0], size, kind, None, event)
        if key.startswith("gnd"):
            self.make_room(self.place(self.all[key])[0], size)
        return True

    def light_at(self, p, name, size, kind="flames", event=None):
        """Somewhere on the airport."""
        self.all["spot"] = Fire("spot", name, size, kind, (float(p[0]), float(p[1])), event)
        self.make_room(p, size)

    def put_out(self, key=None):
        """At once, without water."""
        for k in [key] if key else list(self.all):
            if k in self.all:
                self.remove(k)
                self.e.stop_water(k) if k in self.e.hoses else None

    def remove(self, key):
        for o in self.all.pop(key).objs.values():
            o.dead = True

    def over(self, n, cancelled=False):
        """The story is over: what still burns goes out by itself."""
        for f in self.all.values():
            if n is not None and f.event == n and f.out is None:
                f.fades = True

    def free_ground(self, key, size):
        """Where the pool burns: behind the outer wing, but not where a vehicle stands or is going to stand."""
        e, c = self.e, self.e.craft
        f0, r0 = c.ground_spot(key)
        s = 1 if r0 > 0 else -1
        best = None
        for df in (0, -3, -6, -9, 3):
            for dr in (0, 3, -3, 6):
                f, r = f0 + df, r0 + s * dr
                if abs(r) < c.width / 2 + size / 2 + 2:
                    continue
                room = min((geo.dist(e.w(f, r), u.goal if u.moving and u.goal else u.pos) for u in e.units if not u.leaving), default=99.0)
                cost = abs(df) + abs(dr) + max(0.0, size / 2 + 8 - room) * 5
                if best is None or cost < best[0]:
                    best = (cost, (f, r))
        return best[1]

    def make_room(self, p, size):
        """Nobody keeps standing in the flames."""
        for u in self.e.units:
            if not u.leaving and not u.hidden and geo.dist(u.goal if u.moving and u.goal else u.pos, p) < size / 2 + 6 and u not in self.e.hoses.values():
                self.e.move_aside(u, "Moving away from the fire", [p])

    # ------------------------------------------------ stories
    def follow(self, a):
        """a: the open event, or None. A story with flames lights them, once."""
        e = self.e
        n = a["n"] if a and not a.get("end") else None
        if n is None or not e.config.get("flames", True) or not e.ac or not e.ac["ground"]:
            return
        if self.told == n:
            for f in self.all.values():
                if f.event == n and f.kind == "smoke" and a.get("trend") == "worse":        # it catches fire after all
                    f.kind = "flames"
            return
        self.told = n
        row = next((r for r in STORIES if re.search(r[0], a["title"])), None)
        if not row:
            return
        _, place, kind, share = row
        side = str((a.get("words") or {}).get("side") or ("left", "right")[n % 2])[0]
        if place == "spot":
            a["at"] = a.get("at") or (e.pick_spot(a["spot"]) if a.get("spot") else None)
            if a["at"]:
                self.light_at(a["at"], a["title"], share, kind, n)
            return
        key = {"brake": "brake_" + side, "gnd": "gnd_" + side}.get(place, place)
        self.light(key, kind, share, n)

    # ------------------------------------------------ every frame
    def place(self, f):
        """(world point, height, heading the flames lean to)."""
        e = self.e
        if f.at:
            return f.at, 0.0, e.wind_to
        t = e.craft.targets().get(f.key)
        if not t:
            return None
        fwd, right, h = e.craft.fire_base(f.key)
        back = e.gs > 8 or f.key == "apu" or f.key.startswith("eng") and f.size < e.craft.fire_size(f.key) * 0.7         # a tailpipe fire blows out backwards
        return e.w(fwd, right), h, (e.hdg + 180) % 360 if back else e.wind_to

    def watered(self, f):
        """Is somebody's water on it right now?"""
        e = self.e
        if f.at:
            return any(u.jet and not u.jet.dead and u.scene and geo.dist(u.scene["at"], f.at) < 6 for u in e.fleet)
        u = e.hoses.get(f.key)
        return bool(u and u.jet and not u.jet.dead)

    def rest(self, key=None):
        """The pilot turned the water off: nobody starts again by himself for a while."""
        for f in self.all.values():
            if key in (None, f.key):
                f.again = self.e.clock + 90.0

    def attack(self):
        """Fire trucks that are here and free go to work by themselves."""
        e = self.e
        if not e.stopped or e.salute or not e.mission or e.mission["phase"] == "leaving":
            return
        for f in self.all.values():
            if f.out is None and not f.at and not f.fades and f.key not in e.hoses and f.level > 0.25 and e.clock > f.again \
                    and not (f.kind == "smoke" and f.key.startswith("brake")):            # brakes that only smoke cool down by themselves
                f.again = e.clock + 6.0
                if any(u.spec.get("fire") and not u.hidden and not u.moving and u not in e.hoses.values() for u in e.around):
                    e.hose(f.key)
                    return

    def tick(self, dt):
        e = self.e
        if not self.all:
            return
        if not e.ac or not e.ac["ground"]:
            self.put_out()
            return
        if dt > 0:
            self.attack()
        black = sorted((f for f in self.all.values() if f.out is None), key=lambda f: (f.kind != "smoke", -f.size))[:SMOKY]
        for f in list(self.all.values()):
            where = self.place(f)
            if where is None:                       # another aircraft was loaded
                self.remove(f.key)
                continue
            f.wet = self.watered(f)
            if f.out is not None:
                f.out += dt
                f.steam = max(0.0, min(f.steam, (28.0 - f.out) / 14.0))
                if f.soaked > 0 and f.out > f.soaked:
                    f.soaked = 0.0
                    if f.at:
                        for u in e.fleet:
                            if u.scene and geo.dist(u.scene["at"], f.at) < 6 and u.jet:
                                u.jet.dead, u.jet, u.obj.state = True, None, 0.0
                                u.label = "At the scene: " + u.scene["what"]
                    elif f.key in e.hoses:
                        e.stop_water(f.key)
                if f.out > 28.0:
                    self.remove(f.key)
                    continue
            elif f.fades:
                f.level -= dt / 9.0
            elif f.wet:
                f.level -= dt / DROWNS
                f.steam = min(1.0, f.steam + dt / 6.0)
            else:
                f.level = min(1.0, f.level + dt / GROWS)
                f.steam = max(0.0, f.steam - dt / 8.0)
            if f.out is None and f.level <= 0.03:
                f.level, f.out, f.soaked = 0.0, 0.0, 6.0
                if not f.fades:
                    e.note(f"The fire is out: {f.name[:1].lower() + f.name[1:] if not f.name.startswith('APU') else f.name}")
            self.show(f, *where, f in black)

    def show(self, f, p, h, lean, black=True):
        high = f.size * (1.45 if f.size > 1 else 1.25)
        want = {"flames": f.level if f.kind == "flames" and f.out is None else 0.0,
                "smoke": (f.level ** 0.7 if f.kind == "flames" else min(1.0, f.level * 1.6)) * (1.0 - 0.55 * f.steam) if f.out is None and black else 0.0,       # water makes steam of it
                "steam": f.steam}
        for kind, level in want.items():
            o = f.objs.get(kind)
            if level <= 0.02:
                if o:
                    o.dead = True
                    del f.objs[kind]
                continue
            size = f.size * (1.3 if kind == "steam" else 1.0)
            w = next((x for x in self.widths if x >= size - 0.02), self.widths[-1])
            if o is None:
                o = f.objs[kind] = self.e.effect(f"{TITLES[kind]} {round(w * 100)}", p, lean)
            o.state = round(min(99.0, 99.0 * level * min(1.0, size / w)) * 2) / 2
            o.pos, o.hdg = p, (o.hdg + max(-2.0, min(2.0, geo.turn(o.hdg, lean)))) % 360
            o.h = h + (high * 0.40 * level if kind == "smoke" and f.kind == "flames" else 0.0)

    def objects(self):
        return [o for f in self.all.values() for o in f.objs.values()]

    def sounds(self):
        return [(f"f{o.id}", "flames", "flames", o.pos, (0.0, 0.0), 1.12 - 0.05 * f.size) for f in self.all.values() for k, o in f.objs.items() if k == "flames"]

    def discs(self):
        """Ground that vehicles keep off: (point, radius)."""
        out = []
        for f in self.all.values():
            if f.out is None and (f.at or f.key.startswith("gnd")):
                p = self.place(f)
                if p:
                    out.append((p[0], f.size / 2 + 2.5))
        return out

    def snapshot(self):
        return {k: {"name": f.name, "level": round(f.level, 2), "wet": f.wet, "out": f.out is not None, "kind": f.kind, "mine": f.event is None} for k, f in self.all.items()}
