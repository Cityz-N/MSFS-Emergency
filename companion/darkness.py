"""A section of the runway's edge lights goes out at night, flickers, and comes back once it is repaired (user, 2026-12-28: "how about turning the lights black?").

The simulator lets nobody switch them. So long black boxes stand over them: the user has tried it with closed boxes in MSFS 2024, and neither the lamps nor their glow could be seen any more. In MSFS 2020
nobody has looked yet. Where the lamps are is not known, only how wide the runway is. For the stories it looks like roadworks.py: may, call, state, why, at, release, forget. The model: build/works.py."""
from __future__ import annotations

import logging

import geo
import strangers
from people import Obj

log = logging.getLogger("darkness")
WAIT, FINAL = {"darkwait"}, {"darkfinal"}               # before a take-off; in front of a landing
KINDS = WAIT | FINAL
PIECE, NEAR_ONES, LONG, BESIDE = 30.0, 30, 90.0, 1.3                   # metres: one box; how many of these along each side, then come long ones to the end of the runway (user, 2026-12-29: the last quarter was still lit); the middle of the box outside the edge
HIGHER = (330.0, 750.0, 1300.0, 2300.0)                                 # metres from the pilot: from there on the higher boxes, and then the highest. The glow of a lamp gets larger the farther away it is: from 400 m on it was seen above the low ones (user, 2026-12-29)
LEAST = 5                                               # pieces at least
OUT = (0.0, 0.25, 0.4, 0.9, 1.1, 1.2, 1.9)              # seconds: off, on, off .. when they fail
ON = (0.0, 0.5, 0.7, 1.6, 1.8)                          # on, off, on ... when they come back
SHORTEST = 50.0                                         # seconds that they are out at least: the electrician has to get there
LASTS = 900.0                                           # seconds at most


def dark(t, at, first):
    """Is it dark so many seconds after it began to flicker? first: is it dark after the first of these moments?"""
    n = sum(t >= x for x in at)
    return first if n % 2 else not first


def rolls_over(e, p, hdg, size):
    """Is this box about to be where the aircraft is? It has no body in the simulator as far as we know, but nothing of it may ever be in his way (user, 2026-12-29). Only on the ground or just above it."""
    if not e.ac["ground"] and (e.ac.get("agl") or 0.0) > 100.0 or geo.dist(p, e.pos) > size + e.craft.length + 40.0 + 3.0 * e.gs:
        return False
    for k in range(int(size // 10) + 1):
        f, r = e.l(geo.step(p, hdg, k * 10.0 - size / 2))
        if abs(r) < e.craft.width / 2 + 9.0 and -e.craft.length < f < e.craft.nose + 15.0 + 2.5 * e.gs:
            return True
    return False


class Darkness:
    def __init__(self, engine):
        self.e = engine
        self.reset()

    def reset(self):
        self.phase, self.why, self.show, self.time, self.t = None, "", None, 0.0, 0.0           # coming, there, leaving, gone, no
        self.strip, self.rows, self.hand = None, [], False

    # ------------------------------------------------ for the stories
    def may(self):
        e = self.e
        if self.phase or not e.airport or not e.ac or not e.ac.get("night") or e.wild or e.afloat or not e.frame or not e.config.get("sights", True):
            return set()
        if not e.ac["ground"]:
            return set(FINAL) if (e.final() or 0.0) >= 2.5 else set()
        return set(WAIT) if e.crossing.waiting() else set()

    def call(self, show):
        if show not in self.may():
            return False
        self.reset()
        self.restored = False
        e, self.show = self.e, show
        r = self.strip = e.airport.landing_runway(e.pos, e.hdg) if show in FINAL else e.crossing.waiting()
        if not r:
            self.phase, self.why = "no", "room"
            return True
        first = 330.0 if show in FINAL else max(0.0, r.local(e.pos)[0]) + 130.0
        return self.lay(first, r.length - (60.0 if show in WAIT else 250.0))

    def lay(self, first, end):
        """The boxes, from first to end metres behind the threshold."""
        e, r, show = self.e, self.strip, self.show
        if end - first < LEAST * PIECE:
            self.phase, self.why = "no", "room"
            return True
        real, at, pieces = strangers.real(e), first, []
        while at + PIECE <= end:
            size = LONG if len(pieces) >= NEAR_ONES and at + LONG <= end else PIECE
            pieces.append((at + size / 2, size))
            at += size
        for a, size in pieces:
            word = " Long" if size == LONG else ""
            for side in (-1, 1):
                self.cover("MX Dark Lights" + word, geo.step(geo.step(r.threshold, r.heading, a), r.heading + 90 * side, r.width / 2 + BESIDE), size, real)
            if show in WAIT:                                # the lamps in the middle, only where nobody is going to roll over it before they are back on
                self.cover("MX Dark Centre" + word, geo.step(r.threshold, r.heading, a), size, real, True)
        self.phase = "coming"
        log.info("runway %s: %d pieces of its edge go dark, %.0f m from the threshold on", r.name, len(self.rows), first)
        return True

    def by_hand(self, strip):
        """The whole runway, because the pilot wants it: until he takes it away (see placed.py)."""
        self.reset()
        self.hand, self.restored, self.show, self.strip = True, False, "darkwait", strip
        self.lay(130.0, strip.length - 60.0)

    def extent(self):
        rows = [self.strip.local(o.pos) for o in self.rows if not o.failed and not o.dead]
        if not rows:
            return "Partial edge-light outage reported. Exact extent unknown."
        left = sum(y < 0 for x, y in rows)
        side = "both sides" if 0 < left < len(rows) else "the left side" if left else "the right side"
        first, last = min(x for x, y in rows), max(x for x, y in rows)
        return (f"Outages on {side}, between {round(first-PIECE/2)} and {round(last+PIECE/2)} metres from the threshold. "
                "No failure reported for the threshold or runway end lights.")

    def cover(self, title, p, size, real, middle=False):
        """One box. A long one of which only a part is in somebody's way becomes short ones."""
        e, r = self.e, self.strip
        parts = [geo.step(p, r.heading, d) for d in (-30.0, 0.0, 30.0)] if size == LONG else [p]
        good = [q for q in parts if e.craft.clearance(e.l(q)) > 25.0 and all(geo.dist(q, x) > half + 22.0 for x, half in real) and not self.crossed(r, q, middle)]
        if len(good) == len(parts):
            self.rows.append(Obj(title, p, r.heading))
        else:
            self.rows += [Obj(title.replace(" Long", ""), q, r.heading) for q in good]

    def crossed(self, r, p, middle=False):
        """Another runway or a taxiway leads across there: nothing may stand in anybody's way."""
        ap = self.e.airport
        return any(x is not r and abs(geo.turn(x.heading, r.heading)) % 180 > 4 and -20.0 < x.local(p)[0] < x.length + 20.0 and abs(x.local(p)[1]) < x.width / 2 + PIECE / 2 for x in ap.runways) \
            or not middle and any(geo.dist(a, p) < 400.0 and geo.seg_point(p, a, b)[0] < 19.0 for a, b, *_ in ap.lines)

    @property
    def now(self):
        return self.phase

    @property
    def state(self):
        return self.phase

    @property
    def at(self):
        return self.rows[0].pos if self.rows else None

    def release(self):
        """The electricians have found it."""
        if self.phase == "there" and (self.show in WAIT or self.over()):
            self.repair(max(3.0, SHORTEST - self.t))

    def repair(self, after=3.0):
        self.phase, self.t = "leaving", -after

    def over(self):
        """A landing in the dark: they come back once the pilot has rolled out, or is somewhere else."""
        e = self.e
        return e.ac["ground"] and e.gs < 15.0 or geo.dist(e.pos, self.strip.threshold) > 24000.0 or not e.ac["ground"] and self.strip.local(e.pos)[0] > self.strip.length + 500.0

    def forget(self):
        """The story is over: they come back on. What nobody has seen goes at once."""
        if self.phase in ("coming", "no"):
            self.clear_all()
        else:
            self.release()

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e = self.e
        if not self.phase or self.phase == "no":
            return
        if not e.ac or not e.airport or e.frame is None:
            return self.clear_all()
        self.time += dt
        self.t += dt
        off = False
        if self.phase == "coming":                      # all of them have to be there before the first one goes out
            if (all(o.sim_id is not None or o.failed for o in self.rows) if e.live else self.time > 0.5) or self.time > 12.0:
                if e.live:
                    self.rows = [o for o in self.rows if o.sim_id is not None and not o.failed]
                    if not self.rows:
                        self.phase, self.why = "no", "room"
                        return
                self.phase, self.t = "there", 0.0
                off = True
        elif self.phase == "there":
            off = dark(self.t, OUT, True)
            if self.time > LASTS and not self.hand or not e.ac.get("night") or self.show in FINAL and self.over():
                self.repair()
        elif self.phase == "leaving":
            off = dark(self.t, ON, False)
            if self.t > ON[-1] + 1.0:
                self.restored = True
                return self.clear_all()
        for o in self.rows:
            if off and rolls_over(e, o.pos, self.strip.heading, LONG if "Long" in o.title else PIECE):
                o.dead = True
                continue
            far = geo.dist(o.pos, e.pos)
            o.state = 1.0 + sum(far > x for x in HIGHER) if off and not (self.hand and far < 70.0) else 0.0

    def objects(self):
        return [o for o in self.rows if not o.dead] if self.phase else []

    def clear_all(self):
        for o in self.rows:
            o.dead = True
        self.reset()
