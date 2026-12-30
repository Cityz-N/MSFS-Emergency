"""The aircraft that the pilot puts on the map: they taxi, take off and stop. See placed.py, which imports this file.

A file of its own since 4.5.0: with it inside placed.py, Microsoft Defender's model on VirusTotal took the program for a trojan (2026-12-30)."""
from __future__ import annotations

import crossing
import geo
import math
import strangers
import threading
from placed import ENDS_IN, HALF, TAIL, Thing, _route_slots, log


class Aircraft(Thing):
    """An aircraft out of the simulator's own traffic. MSFS 2024 may need some seconds to make it, see hangar.py. It stands, and the pilot may let it taxi somewhere, take off, and stop (user, 2026-12-30)."""

    def make(self):
        self.pending = self.worker = None
        self.plane, self.job, self.goal, self.halt, self.tries = None, None, None, False, 0         # job: None, plan, tug, push, round, taxi, wait, line, roll, fly
        self.strip, self.table, self.t, self.base, self.gone, self.found, self.asked = None, [], 0.0, 0.0, [], None, 0                     # its runway and its take-off; tugs that drive away
        self.look()

    def look(self):
        e, k, old = self.e, strangers.SORTS[self.kind], self.plane
        at = geo.step(self.spot, self.hdg, -(k["nose"] + k["tail"]) / 2)              # what was tapped is its middle, not the point that the simulator counts from
        title = (old.obj.title, old.obj.livery) if old else e.strangers.title(self.kind)
        self.plane = strangers.Plane(e, self.kind, geo.Path([geo.step(at, self.hdg, -TAIL), geo.step(at, self.hdg, TAIL)]), TAIL, title)
        self.plane.obj.quiet = True

    # ------------------------------------------------ the pilot's orders
    def note(self, text, kind="warn"):
        self.e.note(f"{self.name}: {text}", kind)

    def taxi(self, at):
        """To a stand, or to that place on a taxiway."""
        if self.job in ("roll", "fly"):
            return self.note("it is taking off")
        stand, near = self.e.airport.stand_at(at), None
        if stand and geo.dist(stand.pos, at) < max(12.0, stand.radius):
            k = strangers.SORTS[self.kind]
            if any(geo.dist(stand.pos, p) < r + k["span"] / 2 for p, r in self.others()):
                return self.note(f"{stand.name} is taken")
            self.goal = "stand", stand
        else:
            best = min(((geo.seg_point(at, a, b)[0], geo.seg_point(at, a, b)[2], a, b) for a, b, kind, *_ in self.e.airport.lines if kind in strangers_ways() and min(geo.dist(a, at), geo.dist(b, at)) < 150.0 + geo.dist(a, b)), key=lambda q: q[0], default=None)
            if not best or best[0] > 60.0:
                return self.note("tap a taxiway or a stand")
            self.goal = "at", best[1]
        self.begin()

    def depart(self):
        if self.job in ("roll", "fly"):
            return None
        k, (a, vr, _, _) = strangers.SORTS[self.kind], crossing.FLIES[self.kind]
        need, p = crossing.START + vr * vr / (2 * a) * 1.25, self.plane.obj.pos
        blows, kt = self.e.ac.get("wind") or (0.0, 0.0)
        here = [r for r in self.e.airport.runways if r.under(p) and abs(geo.turn(r.heading, self.hdg)) < 25.0 and r.length - r.local(p)[0] > need]
        if here:                                            # it stands on one already, and the right way round
            self.strip, self.goal = here[0], ("runway", here[0])
            self.lined()
            return None
        good = [r for r in self.e.airport.runways if r.length > need + 60.0]
        if not good:
            return self.note("no runway here is long enough")
        near = sorted(good, key=lambda r: geo.dist(r.threshold, p) + 250.0 * max(0.0, kt * math.cos(math.radians(geo.turn(blows, r.heading + 180.0))) - 2.0))[:3]
        self.goal = "runway", near[0]
        self.begin([("runway", r) for r in near])
        return None

    def stop(self, on=True):
        """Stop, and on again."""
        q = self.plane
        if self.job == "fly":
            return self.note("too late, it is in the air")
        if self.job == "roll":
            if not on:
                return None
            s, high, v, _ = self.now()
            if high > 0.0 or v > 0.92 * crossing.FLIES[self.kind][1]:
                return self.note("too late, it has to take off now")
            r, a = self.strip, self.strip.local(q.obj.pos)[0]                                     # it brakes on what is left of the runway
            q.path = geo.Path([geo.step(r.threshold, r.heading, a - TAIL), geo.step(r.threshold, r.heading, r.length + 200.0)])
            q.s, q.v = TAIL, v
            q.order(min(TAIL + v * v / 2.3 + 6.0, q.path.length - 230.0), 90.0)
            self.job, self.goal, self.strip = "taxi", ("at", q.path.at(q.goal)), None
            self.note("take-off stopped", "info")
            return None
        if self.job == "plan" and on:                       # it has not even set off
            self.job, self.strip, self.asked = None, None, self.asked + 1
        if not self.job:
            return None
        self.halt = bool(on)
        if self.job in ("taxi", "line", "push"):
            if on:
                q.goal = q.s + math.copysign(min(abs(q.v) * abs(q.v) / 2.2 + 0.3, abs(self.end - q.s)), self.end - q.s)
            else:
                q.goal = self.end
        return None

    # ------------------------------------------------ the way
    def others(self):
        """Everybody else on the ground, with the pilot: [(where, half its size)]."""
        e, me = self.e, self.plane.obj.pos
        mine = [(q.spot, HALF[q.kind]) for q in e.placed.all if q is not self and q.kind in HALF]
        return mine + strangers.real(e, own=True) + ([(e.pos, e.craft.span / 2)] if e.ac["ground"] else []) + [(q.obj.pos, 20.0) for s in e.strangers.all if (q := s.plane) and q.obj.pos != me]

    def look_for(self, goal):
        """What has to be known for finding a way to there: quick, and with everything as it is now."""
        e, ap, k, o = self.e, self.e.airport, strangers.SORTS[self.kind], self.plane.obj
        nose = geo.step(o.pos, o.hdg, k["nose"])
        ways = strangers_ways()
        taxi = lambda q, r: [(d, n) for d, n in ap.near(q, r) if any(x in ways for _, _, x, _ in ap.adj[n])]
        starts = [(2.0 * d + 0.6 * abs(geo.turn(o.hdg, geo.heading(o.pos, ap.nodes[n]))), n, None) for d, n in (taxi(nose, 70.0) or taxi(nose, 220.0))[:14]]
        what, to = goal
        if what == "stand":
            line = geo.step(to.pos, to.heading, -50.0)
            goals, tail = {n for _, n in (taxi(line, 60.0) or taxi(line, 200.0))[:4]}, [line, geo.step(to.pos, to.heading, -(k["nose"] + k["tail"]) / 2)]
        elif what == "at":
            goals, tail = {n for _, n in taxi(to, 160.0)[:3]}, [to]
        else:                                               # onto the runway where it begins, from a taxiway beside it
            holds = [n for a, _, n, _ in sorted(ap.runway_holds(to)) if -60.0 < a < max(500.0, to.length - 2200.0)]
            goals, tail = set(holds[:3]), []
        return goal, starts, goals, tail, [(p, r) for p, r in self.others() if geo.dist(p, o.pos) > 25.0], k["span"] / 2

    def find(self, asks):
        """(goal, nodes, points, what comes behind them) of the first one that can be reached. At a large airport it takes a while: in the simulator it runs beside everything else."""
        ap = self.e.airport
        for goal, starts, goals, tail, taken, half in asks:
            if not starts or not goals:
                continue
            what, to = goal
            for shut, sharp in ((ap.lanes(), 120), (None, 120), (None, 170)):
                got = self.e.tug.towing(starts, goals, sharp, shut, taken, half)
                if not got:
                    continue
                pts = [ap.nodes[n] for n in got]
                if what == "stand":                         # the last straight piece is the one of the stand
                    while len(pts) > 1 and geo.dist(pts[-1], to.pos) < 60.0:
                        pts.pop()
                if what == "runway":
                    a = max(30.0, to.local(pts[-1])[0] + 30.0)
                    tail = [geo.step(to.threshold, to.heading, a), geo.step(to.threshold, to.heading, a + 70.0)]
                return goal, got, pts, tail
        return None

    def begin(self, goals=None):
        """It sets off, as soon as a way is found."""
        asks = [self.look_for(g) for g in goals or [self.goal]]
        self.asked += 1
        self.halt = False
        if not self.e.live:
            return self.set_off(self.find(asks))
        self.job, self.found, self.pending = "plan", None, (self.asked, asks)
        self.start_route()
        return True

    def start_route(self):
        # Called on the simulator thread. Keep only the newest waiting route.
        if not self.pending or (self.worker and self.worker.is_alive()):
            return
        if not _route_slots.acquire(blocking=False):
            return
        no, asks = self.pending
        self.pending = None

        def work():
            try:
                got = self.find(asks)
            except Exception:
                log.exception("the way of a placed aircraft")
                got = None
            finally:
                _route_slots.release()
            self.found = (no, got)

        try:
            self.worker = threading.Thread(target=work, daemon=True, name="taxi")
            self.worker.start()
        except RuntimeError:
            _route_slots.release()
            self.found = (no, None)

    def set_off(self, got):
        """Forward if it can; out of a stand a tug pushes it, and small ones turn round on the spot."""
        q, k, o = self.plane, strangers.SORTS[self.kind], self.plane.obj
        if not got:
            self.job, self.strip = None, None
            self.note("it finds no way to a runway from here" if self.goal[0] == "runway" else "it finds no way there")
            return False
        self.goal, *got = got
        self.strip = self.goal[1] if self.goal[0] == "runway" else None
        nodes, pts, tail = got
        front = [p for p in pts + tail if geo.dist(p, o.pos) > k["nose"] + 8.0]
        off = abs(geo.turn(o.hdg, geo.heading(o.pos, front[0]))) if front else 0.0
        q.obj.quiet = False
        if off > 100.0 and self.tries < 2:
            self.tries += 1
            if not k["tug"]:
                self.job = "round"
                q.turn_round()
                return True
            to = geo.heading(front[0], front[1]) if len(front) > 1 else geo.heading(o.pos, front[0])
            path = strangers.smooth([geo.step(front[0], to, -95.0), front[0], geo.step(o.pos, o.hdg, k["tail"] * 0.5), o.pos, geo.step(o.pos, o.hdg, TAIL)], k["radius"])
            q.path = path
            q.s = q.goal = min(range(int(path.length)), key=lambda x: geo.dist(path.at(x), o.pos))
            corner = min(range(int(path.length)), key=lambda x: geo.dist(path.at(x), front[0]))
            self.end, self.job = max(32.0, corner - 38.0), "tug"
            q.fetch_tug()
            return True
        self.tries = 0
        while pts and geo.to_local(o.pos, o.hdg, pts[0])[0] < k["nose"] + 10.0 and geo.dist(pts[0], o.pos) < 90.0:
            pts.pop(0)
        way = [geo.step(o.pos, o.hdg, -TAIL), o.pos, geo.step(o.pos, o.hdg, k["gear"] + 6.0), *pts, *tail]
        last = geo.heading(way[-2], way[-1]) if geo.dist(way[-2], way[-1]) > 1.0 else o.hdg
        path = strangers.smooth([*way, geo.step(way[-1], last, TAIL)], k["radius"])
        q.path = path
        q.s = min(range(int(min(path.length, 160.0))), key=lambda x: geo.dist(path.at(x), o.pos))
        self.end = path.length - TAIL
        self.job = "taxi"
        if self.strip:                                      # before the runway it looks whether that is free
            r = self.strip
            hold = next((x for x in range(int(q.s), int(path.length), 3) if r.under(path.at(x + k["nose"]), 32.0)), None)
            if hold is not None:
                self.end, self.line_up, self.job = max(q.s, float(hold)), path.length - TAIL, "taxi"
        q.order(self.end)
        return True

    # ------------------------------------------------ the take-off
    def clear_runway(self):
        """Nobody is on it, and the pilot is not about to land there."""
        e, r = self.e, self.strip
        on = [p for p, _ in strangers.real(e, own=True)] + [q.obj.pos for q in e.strangers.planes() if q is not self.plane] + ([e.pos] if e.ac["ground"] else [])
        if any(r.under(p, 25.0) for p in on):
            return False
        a, x = r.local(e.pos)
        return e.ac["ground"] or not (-11000.0 < a < r.length and abs(x) < 900.0) and not (0.0 < a < r.length + 11000.0 and abs(x) < 900.0)

    def lined(self):
        r, o = self.strip, self.plane.obj
        self.job, self.t, self.first = "roll", 0.0, max(0.0, r.local(o.pos)[0])
        self.table, o.quiet, self.halt = crossing.departure(self.kind), False, False

    def now(self):
        i = max(0.0, min(len(self.table) - 1.001, self.t / crossing.STEP))
        a, b = self.table[int(i)], self.table[int(i) + 1]
        return tuple(p + (q - p) * (i - int(i)) for p, q in zip(a, b))

    def roll(self, dt):
        """Along the runway and into the air."""
        e, r, o, k = self.e, self.strip, self.plane.obj, strangers.SORTS[self.kind]
        if self.job == "roll" and self.t == 0.0 and not self.clear_runway():
            return
        self.t += dt
        s, high, v, pitch = self.now()
        o.pos = geo.step(r.threshold, r.heading, self.first + s - crossing.START)
        o.hdg = (o.hdg + max(-3.0 * dt, min(3.0 * dt, geo.turn(o.hdg, r.heading)))) % 360
        o.speed, o.pitch = v, pitch
        rest = o.rest or k["h"]
        if high <= 0.0:
            o.h = rest
            ac = e.ac
            self.base = o.ground if o.ground is not None else ac["alt"] - ac["height"] / crossing.FT if ac.get("alt") is not None and ac.get("height") is not None else 0.0
        else:
            self.job = "fly"
            o.alt = self.base + (rest + high) / crossing.FT
        if geo.dist(o.pos, r.threshold) > ENDS_IN or self.t / crossing.STEP >= len(self.table) - 1:
            self.dead = True

    # ------------------------------------------------ every picture
    def blocked(self):
        """The pilot's aircraft stands in its way: it waits."""
        e, q, k = self.e, self.plane, strangers.SORTS[self.kind]
        if not e.ac["ground"] or geo.dist(q.obj.pos, e.pos) > 260.0 or q.goal == q.s:
            return False
        ahead = q.goal > q.s
        far = 14.0 + q.v * q.v / 2.2
        room = k["span"] / 2 + 5.0
        for x in range(0, int(far) + 8, 6):
            p = q.path.at(max(0.0, min(q.path.length, q.s + (k["nose"] + x if ahead else k["tail"] - x))))
            if e.craft.clearance(e.l(p)) < room:
                return True
        return False

    def tick(self, dt):
        q = self.plane
        if q.obj.failed:
            self.e.note(f"The simulator could not make this aircraft ({self.name.lower()})", "warn")
            self.dead = True
            return
        for row in list(self.gone):                         # tugs on their way out of the picture
            row[1] += 4.0 * dt
            row[0].pos, row[0].hdg, row[0].speed = row[2].at(row[1]), geo.heading(row[2].at(row[1]), row[2].at(row[1] + 3.0)), 4.0
            if row[1] > row[2].length - 5.0:
                row[0].dead = True
                self.gone.remove(row)
        if not self.job:
            return
        if self.job in ("roll", "fly"):
            self.roll(dt)
        else:
            if self.job == "plan":
                result = self.found
                if result and result[0] == self.asked:
                    self.found = None
                    self.set_off(result[1])
                else:
                    self.start_route()
                return
            wait = self.blocked()
            if wait:
                keep, q.goal = q.goal, q.s + math.copysign(min(abs(q.v) * abs(q.v) / 2.2, abs(q.goal - q.s)), q.goal - q.s)
            q.tick(dt)
            if wait:
                q.goal = keep
            if self.job == "tug" and q.hooked and not self.halt:
                q.s, self.job = float(q.s), "push"
                q.order(self.end)
            elif self.job == "push" and q.stands and not self.halt and abs(q.s - self.end) < 0.3:
                t = q.tug["obj"]
                q.tug = None
                away = geo.step(t.pos, q.obj.hdg - 90, 45.0)
                self.gone.append([t, 0.0, geo.Path(geo.fillet([t.pos, geo.step(t.pos, q.obj.hdg, 9.0), geo.step(geo.step(t.pos, q.obj.hdg, 14.0), q.obj.hdg - 90, 12.0), away, geo.step(away, q.obj.hdg - 90, 25.0)], 6.0))])
                self.begin()
            elif self.job == "round" and q.pivot is None:
                self.begin()
            elif self.job == "taxi" and q.stands and not self.halt and abs(q.s - self.end) < 0.3:
                if self.strip:
                    self.job = "wait"
                else:
                    self.job, q.obj.quiet = None, self.goal[0] == "stand"
            elif self.job == "wait" and not self.halt and self.clear_runway():
                self.job, self.end = "line", self.line_up
                q.order(self.end)
            elif self.job == "line" and q.stands and not self.halt and abs(q.s - self.end) < 0.3:
                self.lined()
        o, k = q.obj, strangers.SORTS[self.kind]
        self.hdg, self.spot = o.hdg, geo.step(o.pos, o.hdg, (k["nose"] + k["tail"]) / 2)

    def turn(self, to):
        """The same aircraft, standing the other way: it is moved, not made anew."""
        if self.job:
            return
        old, self.hdg = self.plane, to % 360
        self.look()
        new = self.plane.obj
        old.obj.pos, old.obj.hdg, old.obj.h, old.obj.pitch, old.obj.bank = new.pos, new.hdg, new.h, new.pitch, new.bank
        self.plane.obj = old.obj

    def more(self):
        what = {None: "", "plan": "looks for a way", "tug": "waits for its tug", "push": "is pushed back", "round": "turns round", "taxi": "taxis", "wait": "waits before the runway", "line": "lines up", "roll": "takes off", "fly": "has taken off"}[self.job]
        if self.job == "roll" and self.t == 0.0:
            what = "waits until the runway is free"
        return {"plane": True, "does": "stops" if self.halt else what, "go": bool(self.job), "halt": self.halt, "air": self.job == "fly", "turn": not self.job}

    def planes(self):
        return [self.plane] if self.plane and not self.dead and self.job != "fly" else []

    def objects(self):
        return [r[0] for r in self.gone] + ([self.plane.obj] if self.plane and self.job == "fly" else [])             # else they are given to the simulator together with those of the stories

    def take_away(self):
        if self.plane:
            for o in self.plane.objects() + [r[0] for r in self.gone]:
                o.dead = True
        self.plane, self.gone = None, []

    def discs(self):
        return []                                           # its outline is known, see Strangers.close

    def touched(self):
        e = self.e
        if not self.plane or geo.dist(self.spot, e.pos) > 110.0:
            return False
        if self.job == "fly" or not e.ac["ground"]:
            high = e.ac.get("alt")
            return self.job in ("roll", "fly") and (high is None or self.plane.obj.alt is None or abs(high - self.plane.obj.alt) * crossing.FT < 90.0)
        return e.gs > 0.3 and any(e.craft.clearance(e.l(p)) < strangers.CLOSE for p in self.plane.hull())

def strangers_ways():
    import tug
    return tug.WAYS
