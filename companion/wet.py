"""The water of a salute as time goes by: it is turned on and off, and the ground under it gets wet and dries again.

The ground is a handful of flat patches, each at the height that the simulator gives for its place and tilted like the ground around it. With rain there are none:
then everything is wet anyway.
"""
from __future__ import annotations

import math
import random

import geo

SOAKS = 14.0                    # seconds of water until a patch is as big as it gets
STAYS, DRIES = 240.0, 150.0     # seconds until it begins to dry, and until it is gone
MOST, FAR = 40, 3000.0          # patches at once; metres to the aircraft, beyond which nobody sees them
STEEP = 0.04                    # more than that is no slope but a step in the ground


def places(reach, seed):
    """[(which patch, metres along the arch from its middle, metres to its side, heading, size up to 1)]. In the middle, where both streams come down, water
    stands on it. The ends may lie on grass: there it is only darker."""
    r = random.Random(seed)
    half, out = reach * 0.40, []            # that is where the streams come down
    n = 2 * max(3, round(half / 5.0))
    for i in range(n + 1):                  # in two rows, by turns
        x = -half + 2 * half * i / n
        end = abs(x) / half
        side = (5.4 if i % 2 else -5.4) * (1 - 0.4 * end) + r.uniform(-0.7, 0.7)
        out.append((("wet" if end < 0.5 else "damp") + ("b" if i % 4 > 1 else ""), x + r.uniform(-0.8, 0.8), side, r.uniform(0, 360), 1.0 - 0.14 * end + r.uniform(-0.06, 0.0)))
    return out


class Patch:
    def __init__(self, obj, size, late):
        self.obj, self.size, self.late, self.soaked, self.age = obj, size, late, 0.0, 0.0


class Wet:
    def __init__(self, engine):
        self.e, self.all, self.ebb, self.rains, self.frame = engine, [], [], None, None

    # ---------------------------------------------------------------- the arches
    def runs(self, jet):
        """Seconds from the nozzle until the last of the water is down, for this arch. Its state: seconds since the water was turned on, up to that; from
        then on that + the seconds since it was turned off."""
        return self.e.water["runs"][jet.title.split()[-1]]

    def on(self, jet, dt):
        """An arch that sprays. True once its water has reached the ground, the first of the mist too."""
        jet.state = min(self.runs(jet), jet.state + dt)
        return jet.state >= self.runs(jet) * 0.45

    def off(self, jets):
        """No more water from the nozzles; what is in the air still comes down."""
        for j in jets:
            if j.state < self.runs(j):          # stopped before all of it was there
                j.dead = True
            else:
                self.ebb.append(j)
        self.rains = None

    # ---------------------------------------------------------------- the ground
    def rain(self, at, hdg, reach):
        """The water of a salute lands around `at`; hdg: which way the aircraft passes. Called for as long as it does."""
        key = (round(at[0]), round(at[1]))
        if self.rains == key or {"rain", "snow", "ice"} & set(self.e.ac.get("weather") or ()):
            return
        self.rains, self.frame = key, self.e.frame
        across = self.e.water.get("wet")
        near = [p for p in self.all if geo.dist(p.obj.pos, at) < reach * 0.2]
        if near:                                    # wet from the last one
            for p in self.all:
                if geo.dist(p.obj.pos, at) < reach * 0.4:
                    p.age = 0.0
            return
        for kind, x, side, turn, size in places(reach, key[0] * 7919 + key[1]) if across else ():
            o = self.e.effect(f"ES {kind.title()} Ground {across}", geo.to_world(at, hdg, side, x), turn, 0.05)
            self.all.append(Patch(o, size, abs(x) / reach * 9))
        most = self.e.most(MOST)
        for p in self.all[:-most]:
            p.obj.dead = True
        self.all = self.all[-most:]

    def pour(self, at, size, dt):
        """Water or foam lands around a fire (user, 2026-12-26): the ground there gets wet, wider than the fire. Called for as long as it does."""
        if {"rain", "snow", "ice"} & set(self.e.ac.get("weather") or ()):
            return
        across = self.e.water.get("wet")
        near = [p for p in self.all if getattr(p, "poured", None) and geo.dist(p.poured, at) < 4.0]
        if not near and across:
            self.frame = self.e.frame
            turn = random.Random(round(at[0]) * 7919 + round(at[1])).uniform(0, 360)
            for kind, wide, late, off in (("Damp", size * 3.0 + 6.0, 4.0, 1.2), ("Wet", size * 2.0 + 3.5, 0.0, 0.0)):
                p = Patch(self.e.effect(f"ES {kind} Ground {across}", geo.step(at, turn, off), turn, 0.05), min(1.0, wide / across), late)
                p.poured = at
                self.all.append(p)
                near.append(p)
        for p in near:
            p.soaked, p.age = min(SOAKS + p.late, p.soaked + dt), 0.0

    def lean(self, p):
        """As steep as the ground: a plane through the heights of the patches around it."""
        o, rows = p.obj, []
        for q in self.all:
            if q.obj.ground is not None and geo.dist(q.obj.pos, o.pos) < 24:
                rows.append((*geo.to_local(o.pos, o.hdg, q.obj.pos), q.obj.ground / 3.28084))
        if o.ground is None or len(rows) < 3:
            return
        n = len(rows)
        mf, mr, mh = (sum(x[k] for x in rows) / n for k in range(3))
        ff = sum((f - mf) ** 2 for f, _, _ in rows) + 6.0           # in doubt level: they lie almost in one line
        rr = sum((r - mr) ** 2 for _, r, _ in rows) + 6.0
        fr = sum((f - mf) * (r - mr) for f, r, _ in rows)
        fh, rh = sum((f - mf) * (h - mh) for f, _, h in rows), sum((r - mr) * (h - mh) for _, r, h in rows)
        det = ff * rr - fr * fr
        up, right = (fh * rr - rh * fr) / det, (rh * ff - fh * fr) / det
        steep = math.hypot(up, right)
        k = min(1.0, STEEP / steep) if steep > 0 else 1.0
        pitch, bank = -math.degrees(math.atan(up * k)), math.degrees(math.atan(right * k))      # the simulator counts nose down and left side down
        if abs(pitch - o.pitch) + abs(bank - o.bank) > 0.04:
            o.pitch, o.bank = round(pitch, 2), round(bank, 2)

    def tick(self, dt):
        for j in list(self.ebb):
            j.state += dt
            if j.state >= 2 * self.runs(j) or j.dead:
                j.dead = True
                self.ebb.remove(j)
        if not self.all:
            return
        if self.frame is not self.e.frame:
            return self.clear()
        s = self.e.salute
        wets = self.rains and s and s["on"]
        for p in list(self.all):
            o = p.obj
            if wets and geo.dist(o.pos, s["at"]) < s["reach"] * 0.4 and p.soaked < SOAKS + p.late:
                p.soaked += dt
            elif not wets:
                p.age += dt
            much = max(0.0, min(1.0, (p.soaked - p.late) / SOAKS)) ** 0.5 * (1.0 - max(0.0, p.age - STAYS) / DRIES)
            if (much <= 0.05 and not wets and p.age > 1.0) or geo.dist(o.pos, self.e.pos) > FAR:
                o.dead = True
                self.all.remove(p)
                continue
            o.state = round(99.0 * p.size * much * 2) / 2
            self.lean(p)

    def objects(self):
        return [p.obj for p in self.all]

    def clear(self):
        for x in [p.obj for p in self.all] + self.ebb:
            x.dead = True
        self.all, self.ebb, self.rains = [], [], None
