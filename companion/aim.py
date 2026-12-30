"""Somebody on the ground points a green laser at an aircraft: how the hand moves, where the beam goes, how much it dazzles.

Nothing here knows the simulator or the stories (see laser.py): tick() gets where the laser and the cockpit are, and says how the beam object ("MX Laser Beam") and the person ("MX Laser Person") are to
be posed.

Rules: the beam never goes through the cockpit itself (it would be a green wall in front of the camera): it passes close by, and the glare around its source stands for the hit. The glare swells
and fades slowly, never more often than once in GAP seconds: nothing flashes."""
from __future__ import annotations

import math
import random

LONG = 6000.0                       # metres of the beam in the model
STAND, AIM = 0, 3                   # states of the person: stands, or AIM + 0.4 * how far the arm is on its way: LIFT parts from hanging down to straight ahead, then one for each degree up
LIFT = 20.0
AWAY = (4500.0, 8000.0), (900.0, 2200.0)          # metres before the runway and beside its axis: far from the airport, nobody wants to be caught (user, 2026-12-27)
HIGH = 80.0                         # degrees that the arm goes up at most
SMALL, STEP = 0.5, 1.05             # the glare: its radius in metres in state 0 of the beam, and how much bigger with each one up to 100
AHEAD = 14.0                        # so many times its radius it is ahead of the source: it must not cut into the ground
DOT, DAZZLE = 0.05, 1.3             # degrees from its middle to its edge, seen from the cockpit: just seen, and when it hits
CLEAR = 1.6                         # metres that the edge of the beam stays away from the eyes: it is aimed at the cockpit (user, 2026-12-29)
SEEN = 45.0                         # metres from the eyes: only a beam that comes so close is noticed at all, and its source with it (user, 2026-12-28)
BRIGHT = 5.0                        # metres beside the closest that it gets: only then it is bright, else a thread that is hardly there (user, 2026-12-28)
SEEK = 1.2                          # seconds until the hand has found the aircraft again
SLIP = 9.0, 0.95                    # seconds: now and then the hand slips off the cockpit, and for how long
GAP = 2.4                           # seconds from the beginning of one hit to the next, at least


def half(z):
    """Half the width of the beam after so many metres."""
    return 0.04 + 0.0002 * z


def radius(state):
    return SMALL * STEP ** state


def glare(size):
    """The state of the beam for a glare of that radius in metres."""
    return max(0.0, min(100.0, math.log(max(size, SMALL) / SMALL) / math.log(STEP)))


def smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


class Laser:
    """on: is the beam to be seen. hdg, up: its way in degrees. glare: its state. hit: 0..1. person: the state of the person."""

    def __init__(self, seed=None):
        self.rng = random.Random(seed)
        self.t, self.on, self.hit, self.hdg, self.up, self.glare, self.miss = 0.0, False, 0.0, 0.0, 0.0, 0.0, 0.0
        self.person = float(STAND)
        self.phase, self.since, self.raised = "wait", 0.0, 0.0             # wait, seek, on, off, hide, done
        self.left, self.bursts = self.rng.uniform(0.6, 1.4), self.rng.randint(3, 4)
        self.seen = self.bright = False
        self.a = [self.rng.uniform(0, math.tau) for _ in range(6)]
        self.began, self.lit = -9.0, False                 # the last hit
        self.beat = GAP * self.rng.uniform(1.05, 1.35)
        self.w, self.side = 0.0, 0.0                       # seconds that the side on which it passes has changed; from where it comes back

    def stop(self):
        """The police is coming, or the aircraft is past: it goes off, and the arm goes down."""
        if self.phase not in ("hide", "done"):
            self.phase, self.since = "hide", 0.0

    def tick(self, dt, source, eyes):
        """source, eyes: (east, north, metres above the sea) of the laser and of the cockpit."""
        self.t += dt
        self.since += dt
        x, y, z = (b - a for a, b in zip(source, eyes))
        flat = math.hypot(x, y)
        far = math.hypot(flat, z)
        hdg, up = math.degrees(math.atan2(x, y)) % 360, math.degrees(math.atan2(z, flat))
        self.left -= dt
        if self.phase in ("seek", "on", "off", "wait") and (far > LONG * 0.95 or up > HIGH - 2 or up < 0.8):
            if self.phase != "wait":
                self.stop()
        elif self.phase in ("wait", "off") and self.left <= 0.0:
            self.phase, self.since, self.left = "seek", 0.0, SEEK
        elif self.phase == "seek" and self.left <= 0.0:
            self.phase, self.since, self.left = "on", 0.0, self.rng.uniform(15.0, 21.0)         # it stays on the aircraft, about nine tenths of the time (user, 2026-12-29)
        elif self.phase == "on" and self.left <= 0.0:
            self.bursts -= 1
            self.phase, self.since, self.left = "off", 0.0, self.rng.uniform(0.9, 1.3)
            if self.bursts <= 0:
                self.stop()

        # the arm goes up before the light comes on, and stays up between two times
        want = 0.0 if self.phase in ("wait", "hide", "done") and not (self.phase == "wait" and self.left < 0.9) else 1.0
        self.raised += max(-1.1 * dt, min(1.1 * dt, want - self.raised))
        self.on = self.phase in ("seek", "on") and self.raised > 0.95

        # around the cockpit, not across it: how far beside it, and on which side, both change slowly
        t, a = self.t, self.a
        near = half(far) + CLEAR
        slip = (t + a[0]) % SLIP[0]
        swing = math.sin(math.pi * slip / SLIP[1]) ** 2 if slip < SLIP[1] else 0.0          # 0: as close as it gets
        shake = 0.10 * math.sin(7.1 * t + a[1]) + 0.06 * math.sin(11.3 * t + a[2])          # a hand is never still
        off = near + (0.0020 * far + 2.0) * (swing ** 3 + 0.25 * (1.0 + math.sin(0.61 * t + a[3])) * swing) + (1.0 + shake) * 0.0004 * far
        self.w += dt if self.phase in ("on", "hide") else 0.0
        way = a[4] + 1.5 * math.sin(0.43 * self.w + a[5]) + 0.7 * math.sin(0.97 * self.w + a[1])
        sx, sy = off * math.cos(way), off * math.sin(way)
        self.side = math.copysign(1.0, sx) if self.phase == "on" or not self.side else self.side
        # while it is off the hand sinks to one side, and it comes back from there, never across
        k = 1.0 if self.phase == "wait" else smooth(self.since / 1.4) if self.phase == "off" else 1.0 - smooth(self.since / SEEK) if self.phase == "seek" else 0.0
        sx += self.side * 0.15 * k * far
        self.miss = math.hypot(sx, sy)
        up_ = up + math.degrees(math.atan2(sy, far))
        if up_ < 0.5:                                       # not into the ground: beside the aircraft instead
            low = far * math.tan(math.radians(0.5 - up))
            sx, sy, up_ = math.copysign(math.sqrt(max(0.0, off * off - min(off * off, low * low))), sx), low, 0.5
            self.miss = math.hypot(sx, sy)
        self.hdg = (hdg + math.degrees(math.atan2(sx, far)) / max(0.2, math.cos(math.radians(up)))) % 360
        self.up = up_

        goal = math.exp(-((max(0.0, self.miss - near) / (0.0022 * far + 3.0)) ** 2)) if self.on else 0.0
        if not self.lit and goal > 0.25 and self.t - self.began >= GAP:
            self.lit, self.began = True, self.t
        elif self.lit and goal < 0.2:
            self.lit = False
        goal = goal if self.lit else min(goal, 0.2)
        self.hit += max(-1.6 * dt, min(2.2 * dt, goal - self.hit))
        self.seen = self.on and self.miss < half(far) + SEEN
        self.bright = self.seen and self.miss < near + BRIGHT
        self.glare = glare(math.tan(math.radians(DOT + (DAZZLE - DOT) * self.hit)) * far) if self.on else 0.0

        if self.phase == "hide" and self.raised <= 0.0:
            self.phase = "done"
        self.person = AIM + 0.4 * max(0.0, min(1.0, smooth(self.raised) * (LIFT + self.up) / (LIFT + HIGH))) if self.raised > 0.0 else float(STAND)
        return self
