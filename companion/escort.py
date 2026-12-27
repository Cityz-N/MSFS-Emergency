"""Fighter jets beside the pilot. An intercept after a threat or a radio failure: one or two come from behind, stay behind the wings, look into the cockpit if they are
asked to, and leave three miles before the runway or when everything is clear. Or a friendly escort: up to four fly a formation around the pilot, each with smoke in a
colour of its own, or one of them puts on an aerial show.

They are aircraft that every simulator brings along, moved by us like everything else here, so they keep up with any aircraft, however slow. Each has a place seen
from the pilot's aircraft (metres ahead, to the right, up) that it glides to, never through the pilot's aircraft: round behind it, round its nose, or, if it is alone,
over the top and upside down. What is seen follows that place a little late and banks on its own, so that it looks flown. On the way home a jet flies freely: first past
the pilot, so that the pilot sees it, then up and away."""
from __future__ import annotations

import itertools
import math

import geo
from people import Obj

TITLE = "Boeing F/A 18E Super Hornet Asobo"         # MSFS 2020. In MSFS 2024 the simulator is asked, see hangar.py
WING, KEEP, CALM = 6.8, 42.0, 35.0                  # half of its wings; metres from its wing tip to the pilot's beside the pilot, and behind the wings
NEXT = 27.0                                         # from one jet to the next one beside it
BACK, LOOK = 70.0, 22.0                             # metres behind the middle of the pilot's aircraft; seconds beside the cockpit
FAR, GONE = 1700.0, 15000.0                         # metres: where they come into view, and where they are taken away
NEAR = 3 * 1852.0                                   # they leave that far before the runway
LOW = 700.0                                         # feet above the ground: too low for an escort, wherever that is
ETA = (100.0, 240.0)                                # seconds until they are there
MOST, PAIR = 4, 2                                   # so many in a friendly escort, and at an intercept
FORMS = ("escort", "vic", "left", "right", "trail", "spread", "diamond", "show")            # "escort": the intercept
ABOVE, BELOW, BEFORE = 19.0, 30.0, 20.0             # tricks: metres above the pilot, below, and before the nose
LOOPS, ROUND = 3, 13.0                               # so many times around the pilot, and seconds for each
TRICKS = {"over": 14.0, "circle": 3.0 + LOOPS * ROUND + 3.0, "inverted": 17.0, "rolls": 12.0, "cross": 13.0, "corkscrew": 27.0}          # seconds each of them takes, see figure()
DOING = {"over": "Upside down above you", "circle": "Circling around you", "inverted": "Flying upside down", "rolls": "Rolling beside you", "cross": "Crossing before your nose", "corkscrew": "Corkscrew ahead of you"}
FLOWS, SAFE = 4.6, 1200.0                           # seconds before the end of a trick the next one begins; feet above the ground: no tricks below that
AHEAD = 300.0                                       # metres before the pilot's nose: where the show at the end begins
LEAVES = ("roll", "climb", "break")                  # and "turn": no show, it just turns away from its place
SHOWS = {1: (1,), 2: (1, 1, 2), 3: (1, 2, 2), 4: (1, 2, 2, 3)}         # so many of them put on a show when they leave
COLOURS = ("White", "Red", "Blue", "Green", "Orange", "Yellow", "Purple")
GRID = ("FFC7C7 FFD8C7 FFE9C7 FFF8C7 E8FFC7 C7FFD5 C7FFFD C7E1FF DBC7FF FFC7EA "
        "FF9494 FFB494 FFD494 FFF194 D2FF94 94FFAF 94FFFB 94C6FF BB94FF FF94D8 "
        "FC6060 FC8F60 FCBE60 FCE860 BBFC60 60FC87 60FCF7 60A9FC 9960FC FC60C3 "
        "F53131 F56C31 F5A631 F5DB31 A3F531 31F562 31F5EE 318CF5 7931F5 F531AD "
        "E60B0B E64D0B E68E0B E6C80B 8BE60B 0BE642 0BE6DE 0B71E6 5B0BE6 E60B96 "
        "BF0606 BF3D06 BF7506 BFA706 72BF06 06BF34 06BFB9 065CBF 4A06BF BF067B "
        "990505 993105 995E05 998505 5B9905 05992A 059994 054A99 3B0599 990563 "
        "730303 732503 734603 736403 447303 03731F 03736F 033773 2C0373 73034A "
        "4C0404 4C1A04 4C2F04 4C4304 2E4C04 044C16 044C4A 04264C 1E044C 4C0432 "
        "FFFFFF E8E8E8 D1D1D1 BABABA A1A1A1 878787 6E6E6E 525252 333333 141414 ").split()          # the "Color grid" of the panel, ten in a row: the same list is in MEPanel.js
SHINE = ((-14.0, 0.35), (-7.0, 0.7), (-1.0, 1.3), (4.0, 1.0), (12.0, 0.0))          # how high the sun is, in degrees, and how much the smoke shines by itself: in the low sun the sky is
                                                    # bright and white smoke is dark grey against it. By day nothing, and then the simpler model is used
LIT = 128                                           # the state of a piece that shines is that many times its light, in tenths, and then its age
PIECE, LAID = 120.0, 8.0                            # metres of smoke in one piece, and its state once all of it is there: see build/jetsmoke.py. At 100 it is gone
FADES, FLIES = 60.0, 21.0                           # metres a second that old smoke ages at least; how fast the pilot has to go for new one
TAIL = 8.5                                          # metres from the middle of a jet to its engines


def ease(dt, seconds):
    return 1.0 - math.exp(-dt / seconds)


def clamp(v, most):
    return max(-most, min(most, v))


def soft(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def sun(lat, lon, days, zulu):
    """How high the sun stands, in degrees. days: since the beginning of the year 1, as the simulator counts; zulu: seconds since midnight."""
    day = days % 365.2425
    b = 2 * math.pi * (day - 81) / 364
    late = 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)              # minutes that a sundial is ahead
    down = math.radians(-23.44 * math.cos(2 * math.pi * (day + 10) / 365.24))
    turn, up = math.radians((zulu / 3600 + late / 60 - 12) * 15 + lon), math.radians(lat)
    return math.degrees(math.asin(max(-1.0, min(1.0, math.sin(up) * math.sin(down) + math.cos(up) * math.cos(down) * math.cos(turn)))))


def between(x, rows):
    """The value at x of a line through these points."""
    if x <= rows[0][0]:
        return rows[0][1]
    for (a, p), (b, q) in zip(rows, rows[1:]):
        if x <= b:
            return p + (q - p) * (x - a) / (b - a)
    return rows[-1][1]


def shade(colour):
    """Is there smoke of this colour?"""
    return colour in COLOURS or colour in GRID


def lasts(name, loops=LOOPS):
    return TRICKS[name] - (LOOPS - loops) * ROUND * (name == "circle")


def around(at, loops):
    """How far round it is, in turns, at seconds after a circle began: gently into it, evenly, and gently out of it."""
    at, whole, soft_ = at - 1.5, loops * ROUND, 3.0                          # soft_: seconds until it goes round as fast as it will, and for the end
    if at <= 0:
        return 0.0
    if at < soft_:
        return at * at / (2 * soft_) / ROUND
    if at < whole:
        return (at - soft_ / 2) / ROUND
    left = whole + soft_ - at
    return loops - (left * left / (2 * soft_) / ROUND if left > 0 else 0.0)


def figure(name, at, start, nose, wide, loops=LOOPS):
    """A trick, `at` seconds after it began: metres ahead, out to the side where it began (below 0: on the other one), up, and how many degrees it has rolled towards the
    pilot. start: the place where it began, counted the same way. wide: how far out it is safe beside the pilot. Every trick ends beside the pilot, after whole turns."""
    long, (f, out, up) = lasts(name, loops), start
    at = min(at, long)
    there = lambda a, b: soft(at / a) * soft((long - at) / b)               # out to where it happens, and back again
    if name == "over":                                      # one long roll before the windscreen to the other side
        turn = soft(at / long)
        w = out + (wide - out) * turn
        return f + (nose + BEFORE - f) * there(0.36 * long, 0.30 * long), w * math.cos(math.pi * turn), up * (1 - turn) + ABOVE * max(0.0, math.sin(math.pi * turn)) ** 0.8, 360.0 * soft((at - 0.2) / long)
    w = out + (wide - out) * soft(at / 3.0)
    if name == "circle":                                    # over, down the other side, below, and up again, several times, always with its canopy to the pilot
        way = 2 * math.pi * around(at, loops)
        s, a, b = math.sin(way), (ABOVE + 4.0 + BELOW) / 2, (BELOW - ABOVE - 4.0) / 2
        return f + (nose + BEFORE - f) * there(5.0, 5.0), w * math.cos(way), up + a * s - b * s * s, 90.0 * soft(at / 2.4) + math.degrees(way) - 90.0 * soft((at - long + 2.4) / 2.4)
    if name == "inverted":
        return f + (nose + 8.0 - f) * there(4.0, 4.0), w, up + 1.5 * there(3.0, 3.0), 180.0 * (soft(at / 2.6) + soft((at - long + 2.6) / 2.6))
    if name == "rolls":                                     # twice one way, once the other way
        return f + (nose + 35.0 - f) * there(3.0, 3.0), w, up + 3.0 * there(3.0, 3.0), 720.0 * soft((at - 2.5) / 4.6) - 360.0 * soft((at - 8.2) / 2.6)
    if name == "cross":                                     # on its side
        turn = soft((at - 3.2) / (long - 6.4))
        return f + (nose + 75.0 - f) * there(4.5, 4.5), w * math.cos(math.pi * turn), up + 10.0 * there(4.0, 4.0), 90.0 * soft((at - 2.6) / 2.0) * soft((long - 2.6 - at) / 2.0)
    way = 5 * math.pi * soft((at - 6.0) / (long - 12.0))    # corkscrew: two turns and a half around the way ahead, so that the pilot flies through the middle of the smoke
    tight = soft((at - 4.0) / 4.5) * soft((long - 4.0 - at) / 4.5)
    return f + (nose + 140.0 - f) * there(6.0, 6.0), (w + (22.0 - w) * tight) * math.cos(way), up + (20.0 * math.sin(way) + 8.0) * tight, 90.0 * soft((at - 4.0) / 3.0) + math.degrees(way) + 90.0 * soft((at - long + 7.0) / 3.0)


class Smoke:
    """What one jet leaves behind: pieces in a row, each fixed in the air. Only the distance flown since makes them grow, spread and vanish, so the trail is always as
    long, and a piece that is gone is used again at the front."""

    def __init__(self):
        self.pieces, self.free, self.now, self.flown, self.last, self.title = [], [], None, 0.0, None, None

    def tick(self, at, colour, dt, light=0):
        """at: where it comes out, as (east, north, metres above the sea). colour: None while it is off: then it also fades if nobody moves. light: its own, in tenths."""
        title = f"MX Jet Smoke {colour}{' Lit' if light else ''}" if colour else None
        if self.last:
            self.flown += max(math.dist(self.last, at), 0.0 if colour else FADES * dt)
        self.last = at
        if self.now:
            self.lay(at)
            if self.flown - self.now[1] >= PIECE or title != self.title:
                self.now = None
        if title and not self.now:
            self.title = title
            o = next((o for o in self.free if o.title == title), None)
            if o:
                self.free.remove(o)
            else:
                o = Obj(title, at[:2], 0.0)
            self.now = [o, self.flown, at]
            self.pieces.append(self.now)
            self.lay(at)
        for x in list(self.pieces):
            s = LAID * (self.flown - x[1]) / PIECE
            x[0].state = min(100.0, s if x is self.now else round(s * 2) / 2) + LIT * max(1, light) * x[0].title.endswith(" Lit")
            if s >= 100:
                self.pieces.remove(x)
                self.free.append(x[0])

    def lay(self, at):
        """The newest piece always ends at the jet: so the trail has no gaps in a turn."""
        o, _, a = self.now
        d = [q - p for p, q in zip(a, at)]
        flat = math.hypot(d[0], d[1])
        o.pos, o.alt = a[:2], a[2] * 3.28084
        if flat > 0.5:
            o.hdg, o.pitch = math.degrees(math.atan2(d[0], d[1])) % 360, -math.degrees(math.atan2(d[2], flat))

    def moved(self, old, new):
        """The map that all places are on has changed."""
        for x in self.pieces:
            q = new.xy(*old.ll(*x[2][:2]))
            x[2] = (*q, x[2][2])
            x[0].pos = q
        self.last = None

    def objects(self):
        return [x[0] for x in self.pieces] + self.free


class Jet:
    def __init__(self, team, n, at):
        self.t, self.n, self.phase = team, n, "coming"
        e = team.e
        self.q = list(at)                                   # where it is going to be, seen from the pilot: ahead, right, up
        self.v = [0.0, 0.0, 0.0]
        self.way, self.slot = [], tuple(at)
        self.high = self.q[2]
        self.p = self.before = self.turned(self.q)          # where it is seen: metres east and north of the pilot
        self.hdg, self.bank, self.pitch, self.rate, self.push, self.time = e.hdg, 0.0, 0.0, 0.0, 0.0, 13.0 * n
        self.speed, self.climb, self.until, self.home, self.gone, self.style = 0.0, 0.0, 0.0, None, 0.0, "break"
        self.late = 1.0                                     # seconds that it is seen behind its place
        self.roll, self.trick = 0.0, None                   # a roll on top of its bank; the trick it does: its name, for how many seconds, from which side, from where
        self.last = None                                    # the trick before, while that one still ends
        self.bye = None                                     # how it goes home, once that trick is done
        self.obj = Obj(e.planes["jet"][0], e.pos, e.hdg)
        self.obj.plane, self.obj.livery, self.obj.alt = "jet", e.planes["jet"][1], team.alt + self.q[2] * 3.28084
        self.rock = 0.0                                     # seconds that it still rocks its wings
        self.lift, self.rises = 0.0, 0.0                    # metres above its way, while another one crosses it
        self.smoke = Smoke()

    def turned(self, q):
        return geo.to_world((0.0, 0.0), self.t.e.hdg, q[0], q[1])

    @property
    def side(self):
        return -1 if self.q[1] < 0 else 1

    @property
    def label(self):
        k = {"coming": "Closing in", "forward": "Coming forward", "beside": "Beside your cockpit", "back": "Falling back", "trick": DOING.get(self.trick and self.trick[0]), "ahead": "Overtaking you", "leaving": "Going home"}.get(self.phase)
        if k or self.way:
            return k or "Changing its place"
        f, r, _ = self.slot
        return "Behind you" if abs(r) < 5 and f < 0 else "Ahead of you" if abs(r) < 5 else f"{'Far out on your' if abs(r) > self.t.aside() + 130 else 'Behind your' if f < 0 else 'Beside you on the'} {'left' if r < 0 else 'right'}" + (" wing" if f < 0 and abs(r) < self.t.aside() + 130 else "")

    # ------------------------------------------------ its way
    def zone(self, q):
        """Where a place is, seen from the pilot's aircraft with some room around it."""
        t = self.t
        if abs(q[1]) > t.aside() - 9:
            return "L" if q[1] < 0 else "R"             # (behind the wings they are a little nearer than beside them)
        return "B" if q[0] < t.tail() - 35 else "F" if q[0] > t.nose() + 45 else "?"

    def send(self, goal, quick=False):
        """To another place, never through the pilot's aircraft. Each at its own height, so that they do not meet either."""
        t, a, high = self.t, self.t.aside() + 6.0, 9.0 * self.n
        here, there = self.zone(self.q), self.zone(goal)
        behind, front, k = t.tail() - 100.0, t.nose() + 85.0, self.side
        self.slot, self.way = tuple(goal), []
        if there == "B" and self.q[0] < goal[0] - 250.0:    # from far away: straight in from behind, never across the tail
            self.way = [(goal[0] - 190.0, goal[1], goal[2])]
            return
        if here == there or here == "?":
            return
        out = lambda q, s: s * max(a, abs(q[1]))
        if {here, there} == {"L", "R"}:
            if len(t.there) == 1 and not quick and self.phase == "with":
                return self.perform("over")
            self.way = [(behind, out(self.q, k), high), (behind, out(goal, -k), high)]
        elif "B" in (here, there) and "F" in (here, there):
            self.way = [(self.q[0], k * a, high), (goal[0], k * a, high)]
        else:                                               # from a side to the middle, or back
            f = behind if "B" in (here, there) else front
            self.way = [(f, out(self.q if here in "LR" else goal, k if here in "LR" else (-1 if goal[1] < 0 else 1)), high)]

    def perform(self, name):
        self.phase, self.trick, self.last = "trick", [name, 0.0, self.side, tuple(self.q), LOOPS], None

    def glide(self, dt, most, push):
        """A step on its way. Returns how far it still has to go."""
        goal = self.way[0] if self.way else self.slot
        d = [b - a for a, b in zip(self.q, goal)]
        gap = math.sqrt(sum(x * x for x in d))
        rest = gap + sum(math.dist(a, b) for a, b in zip(self.way, [*self.way[1:], self.slot]))
        want = min(most, math.sqrt(push * rest), rest * 0.7)
        if self.way:                                        # slowly round a corner
            a, b = d, [y - x for x, y in zip(goal, self.way[1] if len(self.way) > 1 else self.slot)]
            size = gap * math.sqrt(sum(x * x for x in b))
            if size > 0 and sum(x * y for x, y in zip(a, b)) / size < 0.75:
                want = min(want, math.sqrt(push * (gap + 25.0)))
        for i in range(3):
            self.v[i] += clamp((d[i] / gap * want if gap > 0.01 else 0.0) - self.v[i], push * dt)
            self.q[i] += self.v[i] * dt
        if self.way and gap < 14.0:
            self.way.pop(0)
        return rest

    # ------------------------------------------------ every frame
    def tick(self, dt):
        t, e = self.t, self.t.e
        self.time += dt
        self.rock = max(0.0, self.rock - dt)
        if self.phase == "leaving":
            return self.fly_home(dt)
        was = self.v[1]
        if self.phase == "trick":
            self.go_round(dt)
        else:
            far = bool(self.way) or math.dist(self.q, self.slot) > 40.0
            most, push = {"coming": (75.0, 5.0), "ahead": (42.0, 7.0)}.get(self.phase, (20.0 if far else 6.0, 3.0 if far else 1.3))
            rest = self.glide(dt, most, push)
            self.keep_clear(dt)
            self.roll = 0.0
            if self.phase == "ahead" and self.q[0] > t.nose() + AHEAD * t.short - 25.0:
                return self.off(dt)
            if rest < 4.0:
                if self.phase == "coming" and not any(j.phase != "coming" for j in t.there):
                    t.news.append("there")
                if self.phase in ("coming", "back"):
                    self.phase = "with"
                elif self.phase == "forward":
                    self.phase, self.until, self.rock = "beside", self.time + t.stay, 4.0
        if self.phase == "beside" and self.time > self.until:
            self.phase = "back"
            t.looked()
            self.send(t.place(self))
        self.push += ((self.v[1] - was) / dt - self.push) * ease(dt, 0.6)
        s, calm = self.time, 0.0 if self.phase == "trick" else 1.0         # nobody holds a place to the centimetre
        q = (self.q[0] + 1.1 * calm * math.sin(s / 3.7), self.q[1] + 0.7 * calm * math.sin(s / 2.9), self.q[2] + self.lift + 0.5 * calm * math.sin(s / 2.3))
        self.late += ((0.2 if self.phase == "trick" else 1.0) - self.late) * ease(dt, 0.8)
        goal, k = self.turned(q), ease(dt, self.late)
        self.p = tuple(a + (b - a) * k for a, b in zip(self.p, goal))
        turn = geo.turn(self.hdg, e.hdg) * ease(dt, 1.2)
        self.hdg = (self.hdg + turn) % 360
        self.rate += (turn / dt - self.rate) * ease(dt, 0.5)
        self.lean(0.0 if self.phase == "trick" else math.degrees(math.atan((math.radians(self.rate) * t.fast + self.push) / 9.81)), dt, 25.0)
        self.show(q[2], t.climb, dt)

    def keep_clear(self, dt):
        """Two that are about to meet: the later one climbs over the other."""
        want = 0.0
        for x in self.t.jets:
            if x.n >= self.n or x.phase == "leaving":
                continue
            d, v = (x.q[0] - self.q[0], x.q[1] - self.q[1]), (x.v[0] - self.v[0], x.v[1] - self.v[1])
            speed = v[0] ** 2 + v[1] ** 2
            soon = max(0.0, min(6.0, -(d[0] * v[0] + d[1] * v[1]) / speed)) if speed > 0.5 else 0.0
            if math.hypot(d[0] + v[0] * soon, d[1] + v[1] * soon) < 23.0 or math.hypot(*d) < 21.0:
                want = max(want, x.q[2] + x.lift + 17.0 - self.q[2])
        self.rises += clamp(clamp((want - self.lift) * 1.6, 9.0) - self.rises, 7.0 * dt)
        self.lift += self.rises * dt

    def moment(self, trick, at=None):
        """Where that trick has it now, or at that time: (ahead, right, up), and how far it has rolled."""
        name, now, side, start, loops = trick
        f, out, up, roll = figure(name, now if at is None else at, (start[0], abs(start[1]), start[2]), self.t.nose(), self.t.aside() + 1.0, loops)
        return (f, side * out, up), -side * roll

    def go_round(self, dt):
        """The next moment of its trick. In an aerial show the next one begins while this one ends: what is left of the one is added to what the other has begun with, so that it
        never stands still beside the pilot."""
        t, was = self.t, tuple(self.q)
        self.trick[1] += dt
        at, self.roll = self.moment(self.trick)
        if self.last:
            self.last[1] += dt
            (f, r, up), roll = self.moment(self.last)
            at, self.roll = tuple(a + b - c for a, b, c in zip(at, (f, r, up), self.trick[3])), self.roll + roll
            if self.last[1] >= lasts(self.last[0], self.last[4]):
                self.last = None
        self.q = list(at)
        self.v = [(b - a) / dt for a, b in zip(was, self.q)]
        name, now, _, _, loops = self.trick
        if (self.bye or self is not t.star) and name == "circle":              # wanted somewhere else, or at home: not round and round before that
            self.trick[4] = loops = min(loops, max(1, math.ceil(around(now, LOOPS) + 0.12)))
        left = lasts(name, loops) - now
        if left <= FLOWS and not self.last and not self.bye and self is t.star:
            more = t.next_trick()
            if more:
                end = self.moment(self.trick, 1e9)[0]
                self.last, self.trick = self.trick, [more, FLOWS - left, -1 if end[1] < 0 else 1, end, LOOPS]
                t.flank = self.trick[2]
                return
        if left <= 0:
            self.trick = self.last = None
            self.roll, self.phase, self.v = 0.0, "with", [0.0, 0.0, 0.0]
            t.flank = self.side if self is t.star else t.flank
            if self.bye:
                bye, self.bye = self.bye, None
                return self.leave(*bye)
            self.slot = tuple(self.q)
            t.gather()                                      # all together: the others may have been given places while it was busy

    def lean(self, want, dt, rate):
        """bank: right wing down is positive here."""
        if self.rock:
            want += 22.0 * math.sin(self.rock * math.pi) * min(1.0, self.rock)
            rate = 90.0
        self.bank += clamp((want - self.bank) * ease(dt, 0.35), rate * dt)

    # ------------------------------------------------ home
    def leave(self, quick, style, wait):
        if self.phase in ("leaving", "ahead"):
            return
        if self.phase == "trick":                           # first the end of that: nobody goes home from upside down
            self.bye = quick, style, wait
            return
        self.style, self.gone = style, -wait
        if quick or style == "turn" or self.phase == "coming":
            return self.off(0.0)
        self.rock = 3.0
        t, k = self.t, self.side if abs(self.q[1]) > 5 else -1 if self.n % 2 == 0 else 1
        here = self.zone(self.q)
        goal = (t.nose() + AHEAD * t.short, k * (max(t.aside() + 14.0, abs(self.q[1])) if here in "LR" else t.aside() + 22.0 + 16.0 * self.n), 4.0 + 9.0 * self.n)
        self.phase, self.slot = "ahead", goal
        self.way = [] if here in "LRF" else [(self.t.tail() - 100.0, goal[1], goal[2])]

    def off(self, dt):
        """From now on it flies by itself."""
        s, c = math.sin(math.radians(self.t.e.hdg)), math.cos(math.radians(self.t.e.hdg))
        self.speed, self.climb, self.roll = max(40.0, self.t.fast + self.v[0]), self.t.climb + self.v[2], 0.0
        k = self.side if abs(self.q[1]) > 5 else -1 if self.n % 2 == 0 else 1
        self.home, self.phase = (self.t.e.hdg + k * 115.0) % 360, "leaving"
        self.gamma = math.degrees(math.atan2(self.climb, self.speed))
        if dt:
            self.fly_home(dt)

    def fly_home(self, dt):
        """Up, with a roll or two, and away to its own side. gone: seconds since that began; below 0 it waits for its turn."""
        t = self.t
        self.gone += dt
        g, side = self.gone, 1 if geo.turn(t.e.hdg, self.home) > 0 else -1
        up, spin, turns, rolled = {"roll": (22.0, 1.3, 1, 1.9), "climb": (58.0, 2.2, 2, 3.6), "break": (12.0, 0.0, 0, 0.0), "turn": (7.0, 0.0, 0, 0.0)}[self.style]         # how steep, when the roll begins, how many, how long that takes
        busy = g < spin + rolled + (2.5 if self.style == "climb" else 0.0)
        self.roll = side * 360.0 * turns * max(0.0, min(1.0, (g - spin) / rolled)) if turns and g > spin else 0.0
        if self.roll and abs(self.roll) >= 360.0 * turns:
            self.roll = 0.0
        left = geo.turn(self.hdg, self.home)
        self.lean(0.0 if g < 0 or busy else clamp(left * 3.0, 42.0 if self.style == "turn" else 66.0), dt, 40.0 if self.style == "turn" else 75.0)
        steep = 0.0 if g < 0 else up if busy or self.style == "turn" else 10.0
        self.gamma += clamp(steep - self.gamma, (17.0 if self.style == "climb" else 13.0) * dt)
        self.speed += clamp(max(190.0, t.fast + 45.0) - self.speed, 16.0 * dt)
        self.hdg = (self.hdg + math.degrees(9.81 * math.tan(math.radians(self.bank)) / max(60.0, self.speed)) * dt) % 360
        a, flat = math.radians(self.hdg), self.speed * math.cos(math.radians(self.gamma))
        self.climb = self.speed * math.sin(math.radians(self.gamma))
        self.p = (self.p[0] + (math.sin(a) * flat - t.speed[0]) * dt, self.p[1] + (math.cos(a) * flat - t.speed[1]) * dt)
        self.q[2] += self.lift + (self.climb - t.climb) * dt
        self.lift = 0.0
        self.show(self.q[2], self.climb, dt, flat)
        if math.hypot(*self.p) > GONE:
            self.obj.dead = True

    # ------------------------------------------------ what is seen
    def show(self, up, climb, dt, fast=None):
        t, e, o = self.t, self.t.e, self.obj
        free = not e.unruly
        lead = 0.0 if free else t.lead
        o.vel = (t.speed[0] + (self.p[0] - self.before[0]) / dt, t.speed[1] + (self.p[1] - self.before[1]) / dt) if free else None
        self.before, o.climb = self.p, t.climb + (up - self.high) / dt
        self.high = up
        fast = max(20.0, fast or t.fast)
        air = fast * 1.94384 * math.exp(-max(0.0, t.alt) / 60000.0)                     # about what its speed indicator shows: the slower, the higher it holds its nose
        turned = self.bank + self.roll
        nose = math.degrees(math.atan2(climb, fast)) + max(2.0, min(9.0, 2.0 + (240.0 - air) / 14.0)) * (abs(math.cos(math.radians(self.roll))) if any(x and x[0] == "inverted" for x in (self.trick, self.last)) else math.cos(math.radians(self.roll)))
        self.pitch += (nose - self.pitch) * ease(dt, 0.25)
        o.pos = (e.pos[0] + t.speed[0] * lead + self.p[0], e.pos[1] + t.speed[1] * lead + self.p[1])
        soon = 0.0 if not free else t.lead * 0.65                               # the picture shows it that much later
        o.hdg, o.speed, o.alt = self.hdg, fast, t.alt + t.climb * lead * 3.28084 + up * 3.28084
        o.bank, o.pitch = round(-((turned + 180.0) % 360.0 - 180.0), 3), round(-self.pitch, 3)          # as the simulator counts: left wing down, nose down
        a = math.radians(self.hdg)
        v = o.vel or (0.0, 0.0)
        self.smoke.tick((o.pos[0] + v[0] * soon - TAIL * math.sin(a), o.pos[1] + v[1] * soon - TAIL * math.cos(a), o.alt * 0.3048 + climb * soon - TAIL * math.sin(math.radians(self.pitch))), t.colour_of(self), dt, t.light)


class Escort:
    def __init__(self, engine):
        self.e = engine
        self.own, self.mine = None, Smoke()                 # smoke from the pilot's own aircraft: its colour, or None
        self.reset()

    def reset(self):
        self.jets, self.trails, self.left, self.many, self.event, self.asked = [], [], None, 0, None, False
        self.was, self.speed, self.beat, self.climb, self.alt, self.map = None, (0.0, 0.0), 0.03, 0.0, 0.0, None
        self.over = None                                    # seconds until they leave, once everything is clear
        self.peeked = 0                                     # how often somebody has looked into the cockpit
        self.straight = False                               # the story says that one is there already
        self.stay, self.news = LOOK, []                     # seconds beside the cockpit; what happened, for the story: there, looked, left, clear
        self.form, self.short = "escort", 1.0
        self.colour, self.paints = None, {}                 # smoke of all jets, or None; and of those that have a colour of their own, by their number
        self.flank, self.bill, self.played = -1, [], None   # the aerial show: on which side it goes on, what comes next, and what was last
        self.light, self.looked_up = 0, 0.0                 # what the smoke shines by itself, in tenths, and seconds until that is worked out again

    @property
    def on(self):
        return bool(self.jets) or self.left is not None

    wanted = on                                             # for hangar.py: is an aircraft needed now, or soon?

    @property
    def flying(self):
        """Is there anything of it in the air?"""
        return self.on or bool(self.trails or self.own or self.mine.pieces)

    @property
    def there(self):
        """Those who are with the pilot, not on their way home."""
        return [j for j in self.jets if j.phase not in ("leaving", "ahead") and not j.bye]

    @property
    def star(self):
        """The one that performs in an aerial show."""
        return min(self.there, key=lambda j: j.n, default=None) if self.form == "show" else None

    @property
    def fast(self):
        return math.hypot(*self.speed)

    @property
    def lead(self):
        """The simulator draws them one picture after the pilot's aircraft was where we heard it is."""
        return self.beat * float(self.e.config.get("air_lead", 1.0))

    # ------------------------------------------------ places
    def aside(self):
        return max(5.0, self.e.craft.span / 2) + KEEP + WING

    def nose(self):
        return self.e.craft.nose

    def tail(self):
        return self.e.craft.nose - self.e.craft.length

    def cockpit(self):
        return self.e.craft.nose - 4.0

    def slots(self, n):
        """The places of the formation, for n jets: metres ahead, to the right, up."""
        a, c, tail, k = self.aside(), self.cockpit(), self.tail(), range(n)
        both = lambda f, r, back, out, up=0.0: [(f - back * (i // 2), (-1, 1)[i % 2] * (r + out * (i // 2)), up) for i in k]
        if self.form == "vic":
            return both(-30.0, a, 26.0, NEXT)
        if self.form in ("left", "right"):
            s = -1 if self.form == "left" else 1
            return [(-4.0 - 20.0 * i, s * (a + NEXT * i), 0.0) for i in k]               # the first one beside the wing, not beside the nose
        if self.form == "trail":
            return [(tail - 75.0 - 48.0 * i, 0.0, -5.0 - 3.0 * i) for i in k]
        if self.form == "spread":
            return both(c, a + 170.0, 0.0, 170.0)
        if self.form == "diamond":
            return [(0.0, -a, 0.0), (0.0, a, 0.0), (tail - 75.0, 0.0, -5.0), (self.nose() + 95.0, 0.0, 15.0)][:n]
        if self.form == "show":                             # one beside the cockpit, the others well behind: they leave it the room
            return [(c + 6.0, self.flank * a, 2.0), *both(-BACK - 45.0, a + 30.0, 34.0, NEXT, 10.0)][:n]
        return both(-BACK, a - KEEP + CALM, 34.0, NEXT, 3.0)

    def place(self, j):
        """The one of this jet: all together, so that they have the shortest ways."""
        team = self.there
        if j not in team:
            return j.slot
        slots = self.slots(len(team))
        if len(team) == 1 or j is self.star:
            return slots[0]
        if self.star:
            team, slots = [x for x in team if x is not self.star], slots[1:]
        best = min(itertools.permutations(range(len(team))), key=lambda o: sum(math.dist(x.q, slots[i]) + 200.0 * (x.q[1] * slots[i][1] < -50.0) for x, i in zip(team, o)))
        return slots[best[team.index(j)]]

    def gather(self):
        """Everybody to the places as they are now."""
        goals = [(j, self.place(j)) for j in self.there]
        for j, g in goals:
            if j.phase in ("coming", "with") and math.dist(g, j.slot) > 1.0:
                j.send(g, quick=j.phase == "coming")

    def painted(self, n):
        """The smoke that the pilot has chosen for this jet."""
        return self.paints.get(n, self.colour)

    def colour_of(self, j):
        """What its smoke looks like now. An intercept is no airshow."""
        return None if j.phase == "coming" or self.form == "escort" else self.painted(j.n)

    def shine(self):
        """How strongly the smoke has to shine by itself, in tenths."""
        ac, much = self.e.ac, self.e.config.get("smoke_glow", 100)
        if not much or ac.get("days") is None or ac.get("zulu") is None:
            return 0
        high = sun(ac["lat"], ac["lon"], ac["days"], ac["zulu"]) + 0.0293 * math.sqrt(max(0.0, self.alt * 0.3048))        # from up here it is seen for longer
        return max(0, min(40, round(between(high, SHINE) * much / 10)))

    def next_trick(self):
        """What the star of the aerial show does next, or None: not now."""
        if not self.star or self.e.ac.get("agl", 9999.0) < SAFE or any(x.phase == "coming" for x in self.jets):
            return None
        if not self.bill:                                   # first all of them in their order, then in any
            last, self.bill = self.played, list(TRICKS)
            while last and (self.bill[0] == last or self.bill == list(TRICKS)):
                self.e.rng.shuffle(self.bill)
        self.played = self.bill.pop(0)
        return self.played

    def program(self, dt):
        """The aerial show begins once everybody is in place. From then on one trick follows the other, see Jet.go_round."""
        j = self.star
        if j and j.phase == "with" and not j.way and math.dist(j.q, j.slot) < 5.0:
            name = self.next_trick()
            if name:
                j.perform(name)

    # ------------------------------------------------ orders
    def why_not(self):
        e = self.e
        if not e.config.get("jets", True):
            return "Fighter jets are switched off in the settings"
        if not e.ac or e.ac["ground"] or e.ac.get("agl", 0) < 1500:
            return "Fighter jets only come to you in the air, from 1500 ft on"
        if self.near_runway():
            return "You are too close to the runway for jets"
        return None

    def call(self, many=2, event=None, seconds=None, beside=False, form=None):
        """So many are to come. seconds: until they are there; beside: the first one is next to the cockpit already."""
        many = max(1, min(PAIR if event is not None or (form or self.form) == "escort" else MOST, int(many)))
        if self.why_not():
            return False
        if form in FORMS:
            self.form = form
        if self.left is not None or self.there:
            self.event = event if event is not None else self.event
            self.many = max(self.many, many) if event is not None else many
            if self.left is None:
                for j in self.there[self.many:]:
                    j.leave(False, self.e.rng.choice(LEAVES), 0.0)
                if len(self.there) < self.many:
                    self.left = 20.0                        # the others make room when they come
                else:
                    self.gather()
            return True
        self.many, self.event, self.over, self.peeked, self.straight = many, event, None, 0, beside
        self.left = 0.0 if beside or self.e.config["instant"] else self.e.rng.uniform(*ETA) if seconds is None else max(0.0, seconds)
        self.asked = False
        return True

    def fly(self, form=None, **q):
        """The pilot's wishes for those who are here. colour: smoke for all of them, None: off."""
        if form in FORMS and form != self.form:
            self.form = form
            if form == "escort":
                self.many = min(self.many, PAIR)
                for j in self.there[PAIR:]:
                    j.leave(False, "turn", 0.0)
            self.gather()
        if "colour" in q:
            self.colour, self.paints = q["colour"] if shade(q["colour"]) else None, {}

    def tint(self, n, colour):
        """Smoke of its own for jet number n. None: off."""
        if n in range(MOST):
            self.paints[n] = colour if shade(colour) else None

    def look(self, stay=LOOK):
        """One of them comes up to the cockpit: the left one, if it is there. stay: for so many seconds."""
        self.stay = stay
        if any(j.phase in ("forward", "beside") for j in self.jets):
            return False
        j = next((j for j in sorted(self.there, key=lambda j: (abs(j.q[1]) < 5, j.side, abs(j.q[1]))) if j.phase == "with" and not j.way), None)
        if j:
            side = j.side if abs(j.q[1]) > 5 else -1
            j.send((self.cockpit(), side * self.aside(), 0.5), quick=True)
            j.phase = "forward"
        elif self.there or self.left is not None:
            self.asked = True                               # as soon as one is there
        return bool(j) or self.asked

    def looked(self):
        self.peeked += 1
        self.news.append("looked")

    def home(self, quick=False):
        """All of them at once. Some overtake the pilot and put on a show, each its own; the others turn away from where they are."""
        self.left, self.over = None, None
        team, rng = self.there, self.e.rng
        if not team:
            return
        stars = sorted(team, key=lambda j: (-round(j.q[0] / 12.0), rng.random()))[:rng.choice(SHOWS[len(team)])]        # those in front: nobody turns away across their path
        rest = sorted((j for j in team if j not in stars or quick), key=lambda j: -abs(j.q[1]))
        for j in team:
            if j in rest:                                   # the outer ones a moment earlier: nobody turns into another one
                j.leave(quick, "turn", 0.7 * sum(x.side == j.side for x in rest[:rest.index(j)]))
            else:
                j.leave(False, rng.choice(LEAVES), 0.0)

    def paint(self, colour):
        """Smoke from the pilot's own aircraft, two metres behind its APU. None: off."""
        self.own = colour if shade(colour) else None

    def outlet(self):
        """Where that comes out: (east, north, metres above the sea)."""
        e, c = self.e, self.e.craft
        t = c.targets().get("apu") if c.has_apu() else None
        f, up = (t[1] - 2.0, t[3] - c.datum()) if t else (self.tail() - 1.5, 0.4)
        a = math.radians(e.ac.get("pitch") or 0.0)
        x, y = geo.step((e.pos[0] + self.speed[0] * self.lead * 0.65, e.pos[1] + self.speed[1] * self.lead * 0.65), e.hdg, f * math.cos(a) - up * math.sin(a))
        return x, y, (e.ac.get("alt") or e.ac.get("agl", 0.0)) * 0.3048 + self.climb * self.lead + up * math.cos(a) + f * math.sin(a)

    def clear(self):
        for o in self.objects():
            o.dead = True
        self.own, self.mine = None, Smoke()
        self.reset()

    def failed(self):
        """This simulator does not have that aircraft: the story goes on without anything to see."""
        self.clear()
        self.e.jetless = True

    def event_over(self, n, cancelled):
        if self.on and n is not None and n == self.event and self.over is None:
            self.over = 5.0 if cancelled else 45.0

    def near_runway(self):
        e = self.e
        if not e.airport or not e.frame or e.ac["agl"] > 3500:
            return False
        r = e.airport.landing_runway(e.pos, e.hdg)
        if not r:
            return False
        a, x = r.local(e.pos)
        return -NEAR < a < r.length and abs(x) < 1500

    # ------------------------------------------------ every frame
    def tick(self, dt):
        if not self.flying:
            return
        e, ac = self.e, self.e.ac
        if dt <= 0 or not e.frame:
            return
        if self.map is not e.frame:
            for s in [self.mine, *(j.smoke for j in self.jets), *self.trails] if self.map else ():
                s.moved(self.map, e.frame)
            self.map = e.frame
        if self.was and geo.dist(self.was, e.pos) < 400 * dt + 20:
            v = ((e.pos[0] - self.was[0]) / dt, (e.pos[1] - self.was[1]) / dt)
            k = min(1.0, dt * 3) if self.fast > 1 else 1.0
            v = [a + (b - a) * k for a, b in zip(self.speed, v)]
            told, seen = ac["gs"] * 0.514444, math.hypot(*v)            # how fast: as the simulator says, which is steady; where to: as it is seen to move
            self.speed = tuple(x * told / seen for x in v) if told > 10 and seen > 5 else tuple(v)
        fresh, self.was = self.was is None, e.pos
        self.beat += (min(0.1, dt) - self.beat) * 0.1
        self.climb += (ac.get("vs", 0.0) * 0.00508 - self.climb) * min(1.0, dt * 4)
        alt = ac.get("alt") or ac.get("agl", 0.0)
        self.alt = alt if fresh or abs(alt - self.alt) > 300 else self.alt + self.climb * 3.28084 * dt + (alt - self.alt) * ease(dt, 0.7)            # not every bump that shakes the pilot
        if self.there or self.left is not None:
            if ac["ground"]:                                # landed with them, or came down: they pass overhead and go
                self.home(quick=True)
            elif self.near_runway() or ac.get("agl", 9999) < LOW and self.climb < 1:
                if self.there:
                    self.news.append("left")
                self.short = 0.7                            # the show is a little nearer, and sooner over
                self.home(quick=ac.get("agl", 9999) < LOW)
        if self.over is not None:
            self.over -= dt
            if self.over <= 0:
                if self.there:
                    self.news.append("clear")
                self.home()
        if self.left is not None and not fresh:
            self.left -= dt
            if self.left <= 60.0 or self.there:             # the last minute is seen: they close in from behind
                self.arrive()
        self.looked_up -= dt
        if self.looked_up <= 0:
            self.looked_up, self.light = 2.0, self.shine()
        self.mine.tick(self.outlet(), self.own if self.fast > FLIES else None, dt, self.light)
        if not self.own and not self.mine.pieces:
            for o in self.mine.free:
                o.dead = True
            self.mine = Smoke()
        for j in self.jets:
            j.tick(dt)
        for j in [j for j in self.jets if j.obj.dead]:
            self.trails.append(j.smoke)
        self.jets = [j for j in self.jets if not j.obj.dead]
        for s in self.trails:                               # nobody flies there any more: it is far away
            for o in s.objects():
                o.dead = True
        self.trails = []
        self.program(dt)
        if self.asked and any(j.phase == "with" for j in self.jets):
            self.asked = False
            self.look(self.stay)
        if not self.on:
            keep = self.news, self.was, self.speed, self.beat, self.climb, self.alt, self.map, self.light
            self.reset()
            self.news, self.was, self.speed, self.beat, self.climb, self.alt, self.map, self.light = keep

    def arrive(self):
        here = self.there
        taken, new = {j.n for j in here}, []
        for n in range(MOST):
            if len(here) + len(new) >= self.many:
                break
            if n in taken:
                continue
            side = (-1, 1)[n % 2]
            if self.straight and n == 0:
                at = (self.cockpit(), side * self.aside(), 0.5)
            elif self.straight or self.e.config["instant"]:
                at = (-BACK - 120.0 - 40.0 * n, side * (self.aside() + 40.0 + 25.0 * (n // 2)), 12.0 + 9.0 * n)
            else:
                at = (-FAR - 60.0 * n, side * (self.aside() + 260.0 + 30.0 * n), 60.0 + 20.0 * n)
            j = Jet(self, n, at)
            new.append(j)
            self.jets.append(j)
        for j in new:
            j.send(self.place(j), quick=True)
        if self.straight and new:
            new[0].phase, new[0].until, new[0].rock = "beside", new[0].time + 2.5 * LOOK, 6.0
        self.left, self.straight = None, False
        self.gather()

    # ------------------------------------------------ for the others
    def objects(self):
        return self.mine.objects() + [o for j in self.jets for o in (j.obj, *j.smoke.objects())] + [o for s in self.trails for o in s.objects()]

    def snapshot(self):
        """For the panel. None: nothing to say about jets now."""
        no = self.why_not()
        if not self.e.config.get("jets", True) or not self.e.ac:
            return None
        row = lambda n, label, leaving, o=None, hdg=0: {"id": n, "label": label, "leaving": leaving, "colour": self.painted(n), "x": o and round(o.pos[0]), "y": o and round(o.pos[1]), "hdg": round(hdg)}
        rows = [row(j.n, j.label, j.phase in ("leaving", "ahead") or bool(j.bye), j.obj, j.hdg) for j in self.jets]
        if self.left is not None:                           # those who are still on their way can be given their smoke already
            taken = {j.n for j in self.there}
            rows += [row(n, "On the way", False) for n in [n for n in range(MOST) if n not in taken][:max(0, self.many - len(taken))]]
        return {"jets": sorted(rows, key=lambda q: (q["leaving"], q["id"])), "min": None if self.left is None else max(1, math.ceil(self.left / 60)), "many": self.many, "can": not no, "no": no, "on": bool(self.there or self.left is not None), "form": self.form,
                "colour": self.colour, "own": self.own, "event": self.event is not None,
                "look": bool(self.there or self.left is not None) and not self.asked and not any(j.phase in ("forward", "beside") for j in self.jets), "peeked": self.peeked}
