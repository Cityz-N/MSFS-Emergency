"""The pushback tug breaks down or catches fire. The one that is there burns, if it can be recognised: our own one, the simulator's, or one of GSX. Otherwise one of ours is put in front of the
nose wheel at once (user, 2026-12-26). It stays there until the fire is out and the story is over."""
from __future__ import annotations

import logging
import re
import time

import geo
from people import Obj
from tug import BIG, PUSHER, SMALLEST

log = logging.getLogger("tugfire")
TUG = re.compile(r"(?i)push.?back|\btug\b|_tug|tug_|tow.?(truck|tractor|bar)|goldhofer|lektro|aircraft.?(mover|caddy)|tpx|tmx|mototok|trepel|schopf|douglas.?tbl")
NOT = re.compile(r"(?i)pointer|driver|spacer|baggage|cargo|fsdt_tug_|staircase|gpu")        # arrows on the ground, people, and the tractors that pull the baggage
BAR = re.compile(r"(?i)tow.?bar")
REACH = 16.0                    # metres from the nose wheel: further away it has nothing to do with this aircraft
SEEK = 2.2                      # seconds until the simulator has told what stands there
STAYS = 40.0                    # seconds after the story until the burnt one is gone


class TugFire:
    def __init__(self, engine):
        self.e = engine
        self.known = {}                                     # what the simulator says about the vehicles near the nose: number -> (title, where, heading, when)
        self.reset()

    def reset(self):
        self.phase, self.time, self.burns, self.event = None, 0.0, True, None            # seek, there, over
        self.obj, self.at, self.whose, self.out = None, None, "", 0.0
        self.no, self.still, self.stop_it = None, 0.0, False          # its number; seconds that it has been standing; GSX is to stop, see simlink.py

    # ------------------------------------------------ told by the simulator's link
    @property
    def sought(self):
        return self.phase == "seek"

    @property
    def asks(self):
        """The link goes on asking where the tug of somebody else is: it may still be pushing."""
        return self.phase == "seek" or self.phase == "there" and self.whose == "theirs"

    @property
    def rolling(self):
        """It still pushes the aircraft, burning as it is: the trucks set out when it stands (GSX does not mind the parking brake; user, 2026-12-26)."""
        return self.sought or self.phase == "there" and self.time < 90.0 and self.still < 2.0

    def seen(self, no, title, p, hdg):
        if TUG.search(title) and not NOT.search(title):
            self.known[no] = (title, p, hdg, time.time())

    # ------------------------------------------------ for the stories
    def call(self, burns, event):
        e = self.e
        if self.phase or not e.ac or not e.ac["ground"] or not e.airport or e.afloat:
            return False
        self.reset()
        self.phase, self.burns, self.event = "seek", burns, event
        self.known = {k: v for k, v in self.known.items() if time.time() - v[3] < 3}
        return True

    def nose(self):
        c = self.e.craft
        return self.e.w(c.nose_gear if c.nose_gear is not None else c.nose - 2.0, 0.0)

    def find(self):
        """(whose it is, where its middle is), putting one there if there is none."""
        e, nose = self.e, self.nose()
        u = e.tug.u
        if u and not u.hidden and geo.dist(u.pos, nose) < REACH:
            e.tug.fail()
            return "ours", u.pos
        near = sorted((bool(BAR.search(t)), geo.dist(p, nose), p, t, no) for no, (t, p, _, _) in self.known.items() if geo.dist(p, nose) < REACH)
        if near:
            log.info("the tug that is there: %s, %.1f m from the nose wheel", near[0][3], near[0][1])
            self.no, self.stop_it = near[0][4], near[0][3].startswith("FSDT")
            if self.stop_it:
                e.gsx_wish = "pause"
            return "theirs", near[0][2]
        if u:
            e.tug.reset()
        log.info("no tug found: one of ours is put there. Around the nose: %s", sorted({t for t, *_ in self.known.values()})[:12])
        return "new", self.own()

    def own(self):
        """One of ours at the nose wheel."""
        e = self.e
        how, h = PUSHER if e.craft.length < SMALLEST else BIG, (e.hdg + 180) % 360
        p = geo.step(self.nose(), h, -how["fork"])
        if not self.obj:
            self.obj = Obj(e.rng.choice(how["titles"]), p, h)
            self.obj.ahead = how["fork"]
        self.obj.pos, self.obj.hdg = p, h
        return p

    def follow(self, dt):
        """It stays at the nose wheel, whoever still moves the aircraft."""
        e, was = self.e, self.at
        self.still = 0.0 if e.gs > 0.15 else self.still + dt
        if self.whose == "theirs":
            _, p, _, when = self.known.get(self.no, (0, None, 0, 0))
            if p and time.time() - when < 3:
                self.at = geo.step(was, geo.heading(was, p), min(geo.dist(was, p), 3.0 * dt)) if geo.dist(was, p) > 0.02 else p
            if self.still > 1.0 and (time.time() - when > 4 or geo.dist(p, self.nose()) > REACH):         # taken away by whoever it belongs to: a burnt one does not drive off
                self.whose, self.at = "new", self.own()
        elif self.whose == "new" and e.gs > 0.05:
            self.at = self.own()
        elif self.whose == "ours" and e.tug.u:
            self.at = e.tug.u.pos
        f = e.fires.all.get("spot") if self.burns else None
        if f and self.at != was:
            f.at = (float(self.at[0]), float(self.at[1]))

    # ------------------------------------------------ every frame
    def tick(self, dt):
        if not self.phase:
            return
        e = self.e
        self.time += dt
        if not e.ac or not e.ac["ground"] or not e.airport:
            return self.clear()
        if self.phase == "seek":
            if self.time > (SEEK if e.live and not e.tug.u else 0.1):
                self.whose, self.at = self.find()
                self.phase, self.time = "there", 0.0
                if self.burns:
                    e.fires.light_at(self.at, "The pushback tug", 2.4, "flames", self.event)
                    f = e.fires.all.get("spot")
                    if f:
                        f.rise = 0.9
            return
        if self.phase == "there":
            self.follow(dt)
        f = e.fires.all.get("spot") if self.burns else None
        if f and f.out is None and self.phase == "there":
            return
        if self.phase == "over":
            self.out += dt
        if self.phase == "over" and self.out > STAYS or e.gs > 1.2 and geo.dist(self.at, self.nose()) > 6.0:
            self.clear()

    def release(self):
        """The story is over: it is pulled away a little later. A new tug may come at once."""
        if self.phase in ("seek", "there"):
            self.phase, self.out = "over", 0.0

    def clear(self):
        if self.obj:
            self.obj.dead = True
        if self.whose == "ours" and self.e.tug.u and self.e.tug.failed:
            self.e.tug.reset()
        self.reset()

    def make_way(self):
        """A new tug has been called: the broken one is gone by then."""
        if self.phase:
            if self.burns and "spot" in self.e.fires.all:       # long out: it is gone by itself
                self.e.fires.remove("spot")
            self.clear()

    def objects(self):
        return [self.obj] if self.obj and not self.obj.dead and not self.obj.failed else []
