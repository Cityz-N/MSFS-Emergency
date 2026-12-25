"""The simulator's own tug, for an aircraft that cannot move by itself. It takes the nose wheel up and drives as the pilot says with four arrows.

Its model carries the wheel where its origin is, 2.4 m ahead of its middle, and drives with that end first; with an empty fork it also drives the other way
round. The aircraft is moved by its own speed and turn: the tug only shows what does that. What the nose wheel does decides everything: it rolls where the
tug points, and the main wheels follow.

An aircraft shorter than SMALLEST gets the pusher for small aircraft, which one person steers by its handle. Its plate for the wheel is at the model's origin
and the rest of it, 3 m, behind that."""
import logging
import math

import geo

log = logging.getLogger("tug")
KT = 0.514444
TITLES = ("ASO_Pushback_Blue", "ASO_Pushback_White")
FORK = 2.4              # from its middle to the wheel it carries
STRAIGHT, BEND = 6.0, 7.0           # the last metres to the nose wheel, and the bend before them: it comes from the side, a terminal may be ahead
START, FAST, FAST_BACK = 5, 25, 10                      # knots
FINE, WIDEST = 15, 60                                   # degrees: up to FINE one by one, then five at a time
SIDEWAYS = 1.2          # m/s² in a turn: slower than asked for if it has to be
SMALLEST = 14.0         # metres: whatever is shorter is lower than the tug
#            titles, from its middle to the wheel, the last metres, the bend before them, its length and speed (m/s); knots: at first, forward, back
BIG = dict(titles=TITLES, fork=FORK, straight=STRAIGHT, bend=BEND, len=10.5, vmax=12, start=START, fast=FAST, back=FAST_BACK, what="tug")
PUSHER = dict(titles=("ASO_Aircraft_Caddy",), fork=1.35, straight=3.5, bend=4.0, len=3.3, vmax=6, start=2, fast=8, back=5, what="small aircraft tug")


def faster(kt, most, start=START):
    return start if not kt else min(most, kt + 1)


def slower(kt):
    """Five knots at a time down to ten, then one by one."""
    return max(10, kt - 5) if kt > 10 else max(0, kt - 1)


class Tug:
    def __init__(self, engine):
        self.e, self.u = engine, None
        self.sign = 1.0                 # which way round the simulator turns, found out by looking
        self.how = BIG                  # which of the two it is
        self.broken = False             # the aircraft's track: it was pushed back, nobody can follow that
        self.reset()

    def reset(self):
        if self.u:
            self.u.obj.dead = True
        self.forget()

    def forget(self):
        self.u, self.step = None, None              # coming, hook, on, down
        self.kt, self.v, self.want, self.angle = 0, 0.0, 0, 0.0             # asked for: knots (less than 0: backwards), degrees to the right; as it is: m/s and degrees
        self.side, self.place, self.there, self.s, self.off, self.t = 1, None, False, 0.0, None, 0.0
        self.why, self.asked, self.waited, self.lost, self.stuck, self.seen, self.goal, self.last, self.ending = "", -9.0, 0.0, 0.0, 0.0, 0.0, None, None, False
        self.tries, self.far = 0, 0.0               # far: metres it has moved the aircraft

    # ------------------------------------------------ for the others
    @property
    def on(self):
        return self.step == "on"

    @property
    def backing(self):
        return self.on and (self.v < -0.05 or self.kt < 0)

    @property
    def starting(self):
        """It is about to move the aircraft: whoever is in the way makes room now."""
        return self.on and self.kt != 0 and abs(self.v) < 1.0

    def has(self, u):
        """It drives by itself there, not along a road."""
        return u is self.u and self.step in ("hook", "on", "down")

    def base(self):
        """(where the main wheels are, metres from there to the nose wheel)"""
        c = self.e.craft
        main = (c.gear["L"][0] + c.gear["R"][0]) / 2
        return main, max(1.0 if c.length < SMALLEST else 3.0, (c.nose if c.nose_gear is None else c.nose_gear) - main)

    def turning(self, v, angle):
        """Degrees per second."""
        return math.degrees(v * math.sin(math.radians(angle)) / self.base()[1])

    def push(self):
        """How the aircraft has to move now: metres per second ahead and to the right, degrees per second to the right. None: that is not ours."""
        a = self.e.ac
        if not self.on or not a or not a["ground"] or a["brake"]:
            return None
        rate = self.turning(self.v, self.angle)
        fix = 0.8 * geo.turn(self.e.hdg, self.goal) if self.goal is not None and abs(self.v) > 0.05 else 0.0
        return self.v * math.cos(math.radians(self.angle)), -self.base()[0] * math.radians(rate), (rate + fix) * self.sign

    def sweep(self, until):
        """Where the aircraft will be over the next seconds."""
        v = self.v if abs(self.v) > 0.6 else math.copysign(2.2, self.kt) if self.kt else 0.0
        p, h, out, a = self.e.pos, self.e.hdg, [], self.angle
        for tm in range(int(until) + 1):
            out.append((float(tm), p, h))
            a += max(-8.0, min(8.0, self.want - a))
            rate = self.turning(v, a)
            p = geo.step(geo.step(p, h + rate / 2, v * math.cos(math.radians(a))), h + 90, -self.base()[0] * math.radians(rate))
            h += rate
        return out

    # ------------------------------------------------ orders
    def refused(self):
        """Why it cannot come, or None."""
        e = self.e
        if not e.ac or not e.airport or not e.ac["ground"] or e.ac.get("water") or e.afloat:
            return "Only on the ground, at an airport"
        if e.wild:
            return "There is no tug out here, away from an airport"
        if not e.stopped:
            return "Stop the aircraft first"
        if e.craft.nose_gear is None:
            return "This aircraft has a tail wheel: the tug needs a nose wheel"
        if e.craft.down:
            return f"The aircraft is {e.craft.down[3]}: it cannot be towed like that"
        if any(f.out is None and not f.at for f in e.fires.all.values()):
            return "Something burns or leaks: that comes first"
        v = e.evac
        if v.wait or v.on and (v.left > 0 or v.folk):
            return "People are still around the aircraft: buses fetch them, or end the evacuation in the PAX tab"
        return None

    def order(self, do, hold=False):
        """call, away, forward, back, left, right, straight, stop. hold: the button is held down, which never turns the direction round."""
        e = self.e
        if do == "call":
            why = "The tug is here already" if self.u else self.refused()
            if why:
                e.note(why, "warn")
                return False
            return self.call()
        if do == "away":
            return self.away()
        if not self.on or self.ending:
            return False
        if do in ("forward", "back"):
            s, kt = 1 if do == "forward" else -1, self.kt
            if kt * s < 0:
                self.kt = -s * slower(abs(kt))
            elif kt or not hold and abs(self.v) < 0.3:              # stands still before it goes the other way
                if not kt:
                    self.waited, self.asked, self.stuck = 0.0, -9.0, 0.0
                    if e.ac["brake"]:
                        e.note("Release the parking brake first, then the tug can move the aircraft", "warn")
                        return False
                self.kt = s * faster(abs(kt), self.how["fast" if s > 0 else "back"], self.how["start"])
        elif do in ("left", "right"):
            s, a = 1 if do == "right" else -1, self.want
            if a * s < 0:
                self.want = -s * (max(FINE, abs(a) - 5) if abs(a) > FINE else abs(a) - 1)
            elif not (hold and a == 0 and self.angle * s < -0.5):
                self.want = s * (min(WIDEST, abs(a) + 5) if abs(a) >= FINE else abs(a) + 1)
        elif do == "straight":
            self.want = 0
        elif do == "stop":
            self.kt = 0
        return True

    def call(self):
        from engine import Unit
        e = self.e
        self.forget()
        at, hdg = e.base(e.pos)
        self.how = PUSHER if e.craft.length < SMALLEST else BIG
        u = self.u = Unit("tug", 0, at, hdg, e.rng.choice(self.how["titles"]))
        u.spec = {**u.spec, "len": self.how["len"], "vmax": self.how["vmax"]}
        u.vmax = u.spec["vmax"]
        u.obj.ahead, u.event, u.since = self.how["fork"], None, e.clock
        u.scene = {"at": e.w(e.craft.nose_gear, 0), "what": "the nose wheel", "fire": False}
        e.units.append(u)
        self.step, self.last = "coming", e.pos
        s = e.at_stand()
        f, r = e.l(at)
        self.side = 1 if s and s.jetway or r >= 0 else -1           # jetways are on the left
        self.approach()
        e.note("The tug is on its way" + ("" if self.place == "front" else ". " + self.needs()))
        return True

    def needs(self):
        a = self.e.ac
        lack = ["set the parking brake"] * (not a["brake"]) + ["shut the engines down"] * bool(a["engines"])
        return (" and ".join(lack).capitalize() + ": then it comes to the nose wheel") if lack else ""

    def approach(self):
        """To the place where it turns in towards the nose wheel; beside the aircraft's way as long as that could start to roll."""
        e, c, u = self.e, self.e.craft, self.u
        self.place, self.there = "front" if e.front_open() or e.stopped and e.ac["brake"] and not e.ac["engines"] else "side", False
        f = c.nose_gear + self.how["fork"] + self.how["straight"] + self.how["bend"]
        r = self.how["bend"] + 2.0 if self.place == "front" else c.span / 2 + 15

        def there():
            self.there = True
        e.send(u, e.w(f, self.side * r), (e.hdg - 90 * self.side) % 360, "On the way to the nose wheel", there, lead=6)

    def away(self):
        """Not needed any more. If it holds the aircraft: once that stands."""
        e, u = self.e, self.u
        if not u:
            return False
        if self.step == "coming":
            self.forget()
            u.scene = None
            e.leave(u, "Returning to base")
        elif self.step == "hook":
            self.let_go()
        elif self.step == "on" and not self.ending:
            self.kt, self.ending, self.t = 0, True, 0.0
            if not e.ac["brake"]:
                e.note("Set the parking brake, then the tug lets go", "warn")
        return True

    def let_go(self):
        """The other end first now, straight away from the aircraft, and home."""
        e, u = self.e, self.u
        moved = self.far > 25
        self.forget()
        u.obj.hdg, u.obj.flip, u.obj.speed, u.v = (u.obj.hdg + 180) % 360, True, 0.0, 0.0
        u.scene, u.leaving, u.label = None, "home", "Returning to base"
        u.path = u.follow = u.evade = u.after_evade = None
        u.done = lambda: e.leave(u, "Returning to base")
        u.creep = (12.0, 2.4)
        if moved and e.mission and e.mission["phase"] in ("onscene", "ready", "following") and e.around:
            e.after(6.0, lambda: e.stopped and not self.u and e.around and e.form_up())

    # ------------------------------------------------ every frame
    def tick(self, dt):
        e, u = self.e, self.u
        if not u:
            return
        a, gone = e.ac, self.last is not None and geo.dist(self.last, e.pos) > 40
        self.last = e.pos
        if gone or not a or not a["ground"] or not e.airport or u.obj.dead or a.get("water"):
            return self.reset()
        if u.obj.failed:
            self.tries += 1
            others = [t for t in self.how["titles"] if t != u.obj.title]
            if self.tries > 1 or not others:
                e.note(f"This simulator does not have the {self.how['what']} of MSFS", "warn")
                return self.reset()
            o = type(u.obj)(others[0], u.pos, u.hdg)
            o.ahead, u.obj = self.how["fork"], o
        if dt <= 0:
            return
        getattr(self, "run_" + self.step)(dt)

    def run_coming(self, dt):
        e, u = self.e, self.u
        self.lost = self.lost + dt if e.gs > 0.8 else 0.0
        if self.lost > 4:
            e.note("The aircraft moves by itself: the tug drives back", "warn")
            return self.away()
        free = e.front_open()
        if (free and self.place == "side" or not free and e.still > 3 and self.place == "front") and not u.evade:
            if self.place == "front":
                e.note(self.needs(), "warn")
            return self.approach()
        if self.there and not u.moving:
            if self.place == "side":
                u.label = "Waits beside the aircraft: " + (self.needs()[:1].lower() + self.needs()[1:].split(":")[0] or "a moment")
            elif free:
                pf, pr = e.l(u.pos)
                f, r, h = self.pose(0.0)
                self.step, self.s, self.off, u.v = "hook", 0.0, (pf - f, pr - r, geo.turn(h, u.hdg - e.hdg)), 0.0
                u.label = "Taking up the nose wheel"

    def pose(self, s):
        """(ahead, right, heading) of its middle as the aircraft sees it, s metres into the last bit of its way."""
        BEND, straight = self.how["bend"], self.how["straight"]
        f = self.e.craft.nose_gear + self.how["fork"] + straight
        if s < 2.0:
            return f + BEND, self.side * (BEND + 2.0 - s), -90.0 * self.side
        t = (s - 2.0) / BEND
        if t < math.pi / 2:
            return f + BEND * math.cos(t), self.side * BEND * (1 - math.sin(t)), math.degrees(math.atan2(-self.side * math.cos(t), -math.sin(t)))
        return f - (s - 2.0 - BEND * math.pi / 2), 0.0, 180.0

    def run_hook(self, dt):
        e, u, o = self.e, self.u, self.u.obj
        if e.gs > 0.5:
            e.note("The aircraft moved: the tug drives back", "warn")
            return self.let_go()
        whole = 2.0 + self.how["bend"] * math.pi / 2 + self.how["straight"]
        left = whole - self.s
        if left > 0.01:
            ahead = geo.step(u.pos, u.hdg, u.spec["len"] / 2 + 1.5)
            block = any(p.wait <= 0 and not p.prop and not p.obj.dead and p.obj.on is None and p.obj.h < 2 and geo.dist(p.obj.pos, ahead) < 2.6 for p in e.people) and self.waited < 12
            self.waited = self.waited + dt if block else self.waited
            u.v = 0.0 if block else min(1.9, u.v + 0.8 * dt, math.sqrt(2 * 0.45 * left) + 0.15)
            d = min(left, u.v * dt)
            self.s += d
            f, r, h = self.pose(self.s)
            k = max(0.0, 1 - self.s / 6.0)
            k = k * k * (3 - 2 * k)
            o.pos, o.hdg, o.speed = e.w(f + self.off[0] * k, r + self.off[1] * k), (e.hdg + h + self.off[2] * k) % 360, u.v
            self.t = 0.0
            return
        u.v = o.speed = 0.0
        self.t += dt
        u.label = "Lifting the nose wheel"
        if self.t > 4.0:
            self.step, self.t, self.goal, self.far, self.waited = "on", 0.0, e.hdg, 0.0, 0.0
            u.label = "Holds the nose wheel"
            e.note("The tug holds the nose wheel. Release the parking brake, then move the aircraft with the arrows in the Dispatch tab")

    def in_way(self):
        """What has to be done before the aircraft can move, or None; asks for it too."""
        e = self.e
        if e.evac.on:
            if not e.evac.packing:
                e.evac.pack()
            return "The slides come off first"
        if e.jobs or e.queue:
            return "Crews are still at the doors"
        if any(f.out is None and not f.at for f in e.fires.all.values()):
            return "Something burns or leaks: that comes first"
        if e.hoses:
            e.stop_water()
        if e.survey.on:
            e.survey.stop("The tug moves the aircraft")
        stairs = [u for u in e.units if u.kind == "stairs" and not u.hidden and e.craft.clearance(e.l(u.pos)) < 5]
        if stairs:
            e.send_home([u for u in stairs if not u.leaving])
            return "The stairs drive away first"
        way, folk, trucks = self.sweep(9.0), False, False
        teams = e.teams()
        for u in e.units:
            if u is self.u or u.hidden or u.kind == "stairs":
                continue
            if any(not p.prop and not p.obj.dead and p.obj.h < 2 and e.swept(way, p.obj.pos) < 3.0 for p in u.crew) and u not in teams:
                e.recall(u)
            half = u.spec["len"] / 2
            trucks = trucks or min(e.swept(way, geo.step(u.pos, u.hdg, s)) for s in (-half, 0, half)) < 3.0
        folk = any(not p.prop and not p.obj.dead and p.obj.on is None and p.wait <= 0 and p.obj.h < 2 and e.swept(way, p.obj.pos) < 2.5 for p in e.people)
        return "People are in the way" if folk else "Vehicles make room" if trucks else None

    def run_on(self, dt):
        e, u, brake = self.e, self.u, bool(self.e.ac["brake"])
        if brake and (self.kt or abs(self.v) > 0.05):
            if abs(self.v) > 0.3:
                e.note("Parking brake set: the tug stops", "warn")
            self.kt, self.v = 0, 0.0
        goal, self.why = self.kt * KT, self.why if self.kt else ""
        if self.kt and abs(self.v) < 0.2:
            if e.clock > self.asked + 0.5:
                self.asked, self.why = e.clock, self.in_way() or ""
            if self.why:
                goal, self.waited = 0.0, self.waited + dt
                if self.waited > 60:
                    e.note("The tug cannot move the aircraft: " + self.why[:1].lower() + self.why[1:], "warn")
                    self.kt = 0
        s = abs(math.sin(math.radians(max(abs(self.angle), abs(self.want)))))
        most = math.sqrt(SIDEWAYS * self.base()[1] / s) if s > 0.01 else 99.0
        goal = max(-most, min(most, goal))
        pace = (0.45 if abs(goal) > abs(self.v) and goal * self.v >= 0 else 0.8) * dt
        self.v += max(-pace, min(pace, goal - self.v))
        self.far += abs(self.v) * dt
        swing = min(10.0, 1.0 + 4.0 * abs(self.v)) * dt if abs(self.v) > 0.05 else 0.0
        self.angle += max(-swing, min(swing, self.want - self.angle))
        rate = self.turning(self.v, self.angle)
        self.goal = e.hdg + max(-2.0, min(2.0, geo.turn(e.hdg, self.goal + rate * dt)))
        self.watch(rate, dt)
        self.carry()
        way = "Pushing back" if self.v < -0.05 else "Pulling forward" if self.v > 0.05 else None
        u.label = way or ("Waits for the parking brake to be released" if brake and not self.ending else "Holds the nose wheel")
        if self.ending and abs(self.v) < 0.05:
            self.t += dt
            if brake and self.t > 1.0 or self.t > 25.0:
                self.step, self.t, u.label = "down", 0.0, "Putting the nose wheel down"

    def carry(self):
        """The tug itself: under the nose wheel, turned as that rolls."""
        e, o = self.e, self.u.obj
        h = (e.hdg + 180 + self.angle) % 360
        o.pos, o.hdg, o.speed = geo.step(e.w(e.craft.nose_gear, 0), h, -self.how["fork"]), h, -self.v

    def watch(self, rate, dt):
        """Does the aircraft do it? And the right way round?"""
        e = self.e
        if abs(rate) > 0.6 and abs(e.yaw) > 0.25:
            self.seen = max(-9.0, min(1.0, self.seen + math.copysign(dt, rate * e.yaw)))
            if self.seen < -1.5:
                self.sign, self.seen, self.goal = -self.sign, 0.0, e.hdg
                log.info("turns the other way round: %.0f", self.sign)
        self.stuck = self.stuck + dt if abs(self.v) > 1.0 and e.gs < 0.25 else 0.0
        if self.stuck > 4.0:
            self.stuck, self.kt, self.v = 0.0, 0, 0.0
            e.note("The aircraft does not move. Are there chocks, or is a brake still on?", "warn")

    def run_down(self, dt):
        self.t += dt
        self.carry()
        if self.t > 3.0:
            self.let_go()

    # ------------------------------------------------ the panel
    def snapshot(self):
        if not self.u:
            return {"step": None, "no": self.refused()}
        return {"step": self.step, "kt": self.kt, "want": self.want, "v": round(self.v / KT), "angle": round(self.angle), "why": self.why, "label": self.u.label, "ending": self.ending,
                "brake": bool(self.e.ac and self.e.ac["brake"]), "no": None}
