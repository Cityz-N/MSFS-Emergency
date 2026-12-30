"""A cruise ship that has run aground under the approach, where that leads over the sea (user, 2026-12-28). The ship is the simulator's own, if it has
one under these names; otherwise ours, made by build/ship_models.py.

For the stories it looks like roadworks.py: may, call, state, why, at, release, forget. The simulator is asked how high the ground is along the approach: the sea is where it is 0. The ship lies where the sea
meets the land, its bow on the beach, or on a sandbank if there is no beach in the right place. It is always so far out that the pilot passes well above it."""
from __future__ import annotations

import logging
import math

import geo
from people import Obj

log = logging.getLogger("beached")
KINDS = {"beached"}
TITLES = ("CruiseShip01", "MX Cruise Ship", "CruiseShip02")          # the first one that this simulator has. MSFS 2020 has its own; what they are called in 2024 is not known
HALF, HIGH = 110.0, 47.0                    # metres: half the length of the first one, and its height
NEAREST, FARTHEST, EVERY = 1500.0, 6800.0, 300.0                    # metres before the runway
BEST = 2000.0
SEA = 1.0                                   # feet
LEAN, BOW = 8.0, 2.0                        # degrees: over to one side, and its bow up
WAIT, LATE = 7.0, 8.0                      # seconds for the simulator to say how high the ground is; to make the ship
CLOSEST = 3.9                               # nautical miles before the runway: any nearer it would come too late
LOW = 150.0                                 # feet: an airport by the sea is no higher
FT = 0.3048


class Beached:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.phase, self.why, self.time, self.late, self.name = None, "", 0.0, 0.0, 0          # coming, there, no
        self.probes, self.spots, self.strip, self.ship, self.place, self.map, self.fine = [], [], None, None, None, None, False

    # ------------------------------------------------ for the stories
    def may(self):
        e = self.e
        ok = not self.phase and e.airport and e.ac and not e.ac["ground"] and not e.wild and e.frame and e.config.get("sights", True) and (e.final() or 0.0) >= CLOSEST and e.airport.alt_ft < LOW
        return set(KINDS) if ok else set()

    def call(self, show):
        if show not in self.may():
            return False
        self.reset()
        e = self.e
        self.strip = e.airport.landing_runway(e.pos, e.hdg)
        if not self.strip:
            return False
        self.map, self.phase = e.frame, "coming"
        self.look([NEAREST - EVERY + EVERY * i for i in range(int((FARTHEST - NEAREST) / EVERY) + 3)])
        return True

    @property
    def now(self):
        return self.phase

    @property
    def state(self):
        return self.phase

    @property
    def at(self):
        return self.ship.pos if self.ship else None

    def release(self):
        pass

    def forget(self):
        """A ship does not go away because nobody talks about it any more."""
        if self.phase in ("coming", "no"):
            self.clear_all()

    # ------------------------------------------------ where the sea is
    def axis(self, out):
        return geo.step(self.strip.threshold, self.strip.heading, -out)

    def look(self, spots):
        for o in self.probes:
            o.dead = True
        self.spots, self.time = spots, 0.0
        self.probes = [Obj("MX Meteor Flash", self.axis(x), 0.0) for x in spots]

    def choose(self):
        """(metres before the runway, is there a beach towards the runway (1), away from it (-1) or none (0)), or None without any sea."""
        wet = [o.ground is not None and abs(o.ground) < SEA for o in self.probes]
        dry = [o.ground is not None and abs(o.ground) >= SEA for o in self.probes]
        found = []
        for i, x in enumerate(self.spots):
            if not wet[i] or not NEAREST <= x <= FARTHEST:
                continue
            side = 1 if i and dry[i - 1] else -1 if i + 1 < len(dry) and dry[i + 1] else 0
            found.append((0 if side else 1, abs(x - BEST), x, side))
        return min(found)[2:] if found else None

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if not self.phase or self.phase == "no":
            return
        if not e.ac or e.frame is None:
            return self.clear_all()
        self.time += dt
        if self.map is not e.frame:                         # another airport: all of it moves along on the new map
            for o in [*self.probes, *([self.ship] if self.ship else [])]:
                o.pos = e.frame.xy(*self.map.ll(*o.pos))
            self.map = e.frame
        if self.probes:
            if self.time < 1.0 or any(o.ground is None for o in self.probes) and self.time < WAIT:
                return
            got = self.choose()
            if not got:
                self.stop("dry" if any(o.ground is not None for o in self.probes) else "room")
                return
            out, side = got
            if side and not self.fine:                      # once more, closer to the beach
                self.fine = True
                return self.look([out + EVERY * k / 6 for k in (range(-6, 1) if side > 0 else range(7))])
            for o in self.probes:
                o.dead = True
            self.probes = []
            self.launch(out, side)
            return
        o = self.ship
        if self.phase == "coming":
            self.late += dt
            if o.failed or e.live and o.sim_id is None and self.late > LATE:            # this simulator does not have that one
                o.dead = True
                self.name += 1
                if self.name >= len(TITLES):
                    self.stop("room")
                    return
                self.make()
            elif not e.live or o.sim_id is not None:
                self.phase = "there"
                log.info("%s lies %.1f km before runway %s", o.title, self.place[0] / 1000, self.strip.name)
        elif geo.dist(o.pos, e.pos) > 40000.0:
            self.clear_all()

    def launch(self, out, side):
        rng = self.e.rng
        toward = self.strip.heading if side >= 0 else self.strip.heading + 180
        self.place = out, side, (toward + rng.choice((-1, 1)) * rng.uniform(25, 50)) % 360, rng.choice((-1.0, 1.0)), rng.uniform(-40, 40)
        self.make()

    def make(self):
        out, side, hdg, lean, aside = self.place
        # with a beach: its middle still over the water, the bow on the sand
        p = geo.step(self.axis(out), hdg, -0.45 * HALF if side else 0.0)
        o = self.ship = Obj(self.titles()[self.name], geo.step(p, self.strip.heading + 90, aside), hdg)
        o.spare = True                                      # there may be another one: nobody has to restart anything
        o.alt = 1.5 / FT
        o.pitch, o.bank = -BOW if side else -0.6, lean * LEAN
        self.late = 0.0

    def titles(self):
        """At night ours first: the windows of the simulator's ship stay dark (user, 2026-12-28)."""
        return sorted(TITLES, key=lambda t: not t.startswith("MX Cruise")) if self.e.ac.get("night") else TITLES

    def stop(self, why):
        for o in [*self.probes, *([self.ship] if self.ship else [])]:
            o.dead = True
        self.probes, self.ship, self.phase, self.why = [], None, "no", why

    def objects(self):
        return [o for o in [*self.probes, self.ship] if o and not o.dead] if self.phase else []

    def clear_all(self):
        for o in [*self.probes, *([self.ship] if self.ship else [])]:
            o.dead = True
        self.reset()

    def snapshot(self):
        """For the map: its outline."""
        o = self.ship
        return [{"id": o.id, "x": round(o.pos[0], 1), "y": round(o.pos[1], 1), "hdg": round(o.hdg), "len": round(2 * HALF), "span": 41}] if o and self.phase == "there" else []
