"""Somebody points a green laser at the pilot's aircraft, at night on the approach (user, 2026-12-27): they stand far out before the runway, where nobody catches them.

For the stories it looks like roadworks.py: may, call, state, why, at, release, forget. The movement is in aim.py, the models are made by build/laser_models.py. The story begins when the beam is
seen for the first time. It goes on for as long as it takes, whatever the pilot answers meanwhile."""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path

import aim
import geo
from people import Obj

log = logging.getLogger("laser")
KINDS = {"laser"}
TIP = json.loads((Path(__file__).resolve().parent / "data" / "laser.json").read_text(encoding="utf-8"))["tip"]       # degrees up, then where the tip of the pen is: left, high, ahead
AHEAD = 1500.0                      # metres that the pilot is still away from them, at least, when they are put there
SEA = 1.0                           # feet: ground as low as that near a coast is water, nobody stands there
TRIES, WAIT = 4, 6.0                # places that are tried; seconds for the simulator to say how high the ground is
CLOSEST = 4.6                       # nautical miles from the runway: nearer than that it would come too late for its story
FT = 0.3048


def tip(up):
    """(left, high, ahead) of the pen's tip, for an arm that points so many degrees up."""
    k = max(0.0, min(len(TIP) - 1.001, up / 4.0))
    a, b = TIP[int(k)], TIP[int(k) + 1]
    return [p + (q - p) * (k - int(k)) for p, q in zip(a[1:4], b[1:4])]


class Pointer:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.phase, self.why, self.time, self.tried, self.placed = None, "", 0.0, 0, 0.0          # looking, coming, there, gone, no
        self.man, self.beam, self.faint, self.hand, self.map = None, None, None, None, None

    # ------------------------------------------------ for the stories
    def may(self):
        e = self.e
        ok = e.airport and e.ac and not e.ac["ground"] and e.ac.get("night") and not e.wild and e.frame and not self.phase and e.config.get("sights", True) and (e.final() or 0.0) >= CLOSEST
        return set(KINDS) if ok else set()

    def call(self, show):
        if show not in self.may() or not self.place():
            return False
        return True

    @property
    def now(self):
        return self.phase

    @property
    def state(self):
        return "coming" if self.phase == "looking" else self.phase

    @property
    def at(self):
        return self.man.pos if self.man else None

    def release(self):
        pass

    def forget(self):
        """Nobody waits for it any more. What has begun goes on."""
        if self.phase in ("looking", "no"):
            self.clear_all()

    # ------------------------------------------------ where
    def place(self):
        """Somewhere before the runway, not too close to the pilot; the other side of the axis each time."""
        e = self.e
        r = e.airport.landing_runway(e.pos, e.hdg)
        if not r:
            return False
        out = -r.local(e.pos)[0]
        lo, hi = aim.AWAY[0][0], min(aim.AWAY[0][1], out - AHEAD)
        if hi < lo:
            return False
        side = (-1) ** self.tried * (getattr(self, "side", None) or e.rng.choice((-1, 1)))
        self.side = side * (-1) ** self.tried
        a, x = -e.rng.uniform(lo, hi), side * e.rng.uniform(*aim.AWAY[1])
        p = geo.step(geo.step(r.threshold, r.heading, a), r.heading + 90, x)
        self.man = Obj("MX Laser Person" + e.rng.choice(("", " 2", " 3")), p, geo.heading(p, e.pos))
        self.beam = Obj("MX Laser Beam", p, 0.0)
        self.faint = Obj("MX Laser Beam Faint", p, 0.0)
        self.beam.alt = self.faint.alt = self.under()
        self.phase, self.map, self.placed, self.hand = "looking", e.frame, self.time, aim.Laser(e.rng.random())
        self.tried += 1
        return True

    def under(self):
        """Feet above the sea: the ground below the pilot."""
        ac = self.e.ac
        return ac["alt"] - ac["height"] / FT if ac.get("alt") is not None and ac.get("height") is not None else 0.0

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if not self.phase or self.phase == "no":
            return
        if not e.ac or e.frame is None or e.ac["ground"]:
            return self.clear_all()
        if self.map is not e.frame:                         # the map that all places are on has changed
            for o in (self.man, self.beam, self.faint):
                o.pos = e.frame.xy(*self.map.ll(*o.pos))
            self.map = e.frame
        self.time += dt
        ground = self.man.ground
        if self.phase == "looking":
            if ground is None and self.time - self.placed < WAIT:
                return
            if ground is not None and abs(ground) < SEA:    # in the water: somewhere else
                self.man.dead = self.beam.dead = self.faint.dead = True
                if self.tried >= TRIES or not self.place():
                    self.phase, self.why = "no", "room"
                return
            self.phase = "coming"
        low = (ground if ground is not None else self.under()) * FT
        high = (e.ac.get("alt") if e.ac.get("alt") is not None else e.ac.get("agl", 0.0)) * FT
        f = e.craft.nose - 3.5
        eyes = (*geo.to_world(e.pos, e.hdg, f, 0.0), high + 2.0 + f * math.sin(math.radians(e.ac.get("pitch") or 0.0)))
        up = self.hand.up if self.hand.on else 0.0
        left, tall, ahead = tip(up)
        spot = geo.to_world(self.man.pos, self.man.hdg, ahead, -left)
        h = self.hand.tick(dt, (*spot, low + tall), eyes)
        self.man.state = round(h.person, 4)
        if h.phase not in ("hide", "done"):
            self.man.hdg = (self.man.hdg + max(-40 * dt, min(40 * dt, geo.turn(self.man.hdg, h.hdg if h.on else geo.heading(self.man.pos, eyes))))) % 360
        b, other = (self.beam, self.faint) if h.bright else (self.faint, self.beam)
        other.state = 0.0
        if h.seen:
            b.pos, b.alt, b.hdg, b.pitch, b.state = spot, (low + tall) / FT, h.hdg, -h.up, max(1.0, round(h.glare, 1))
            if self.phase == "coming":
                self.phase = "there"
                log.info("the laser is on, %.0f m away", math.dist((*spot, low), eyes))
        else:
            b.state = 0.0                                   # off; it stays in the simulator, so that it is there at once when it comes on again
        if h.phase == "done" and self.phase != "gone":
            self.phase = "gone" if self.phase == "there" else "no"
            self.why = "room"
            self.time = 0.0
        if self.phase == "gone" and self.time > 25.0:       # nobody sees them leave in the dark
            self.clear_all()

    def objects(self):
        return [o for o in (self.man, self.beam, self.faint) if o and not o.dead]

    def clear_all(self):
        for o in (self.man, self.beam, self.faint):
            if o:
                o.dead = True
        side = getattr(self, "side", None)
        self.reset()
        self.side = -side if side else None
