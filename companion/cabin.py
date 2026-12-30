"""What is seen inside the aircraft while a crew is on board: whoever needs them, or the thing that burns, in the aisle near the door that they use; somebody
of the cabin crew beside it; the crew at work; a little smoke.

Nobody knows how the seats stand in an add-on aircraft. So everything is in the aisle within a few metres of the door, lower than a ceiling and well away from
the skin: nothing of it can show outside. A cabin that is too narrow stays empty, and the crew are out of sight behind the door, as they are in a cockpit."""
from __future__ import annotations

from people import Obj, Person
import apron_pickup
import motion
import cabin_actions as cues

NARROW, WIDE = 2.6, 4.7             # metres: from here on there is room for people to stand and lie in the aisle; and there are two aisles
TARGET = 2.6                        # metres from the door to whoever lies there, or what burns
PLACES = (1.5, 0.75, -0.75)         # and to where the crew stand, the first one closest
FAR = 9.0                           # where somebody who walks away is not seen any more
THROUGH = 4.0                       # seconds through a jetway


class Scene:
    def __init__(self, e, side, way, m=None):
        self.e, self.m, self.s, self.way = e, m, side, way
        self.f, self.r, self.sill, _ = e.craft.way_out(way)
        self.d = 1 if way in ("rear", "rear_r") else -1                     # from the door into the cabin: ahead or aft
        self.aisle = 1.2 * side if e.craft.width > WIDE else 0.0
        self.mates, self.guests, self.lying, self.things, self.gone = [], [], [], [], None
        self.item = None
        self.handoff=None
        self.shown=False
        self.securing = None

    # ------------------------------------------------ places
    @property
    def into(self):
        return (self.e.hdg + (0 if self.d > 0 else 180)) % 360

    def spot(self, along, aside=0.0):
        """(x, y, metres above the ground) in the aisle, so far from the door."""
        c, f = self.e.craft, self.f + self.d * along
        return *self.e.w(f, self.aisle + aside), (self.m["door"][2] if self.m else self.sill) + c.floor(f) - c.floor(self.f)

    def level(self, along):
        """The same height in feet above the sea, if the simulator says enough for that: on a slope too."""
        c, f = self.e.craft, self.f + self.d * along
        return self.e.over_sea(f, self.aisle, self.sill + c.floor(f) - c.floor(self.f))

    def put(self, title, along, turned=0.0, state=0.0, aside=0.0):
        x, y, h = self.spot(along, aside)
        o = self.e.effect(title, (x, y), self.into + turned, h, state)
        o.alt = self.level(along)
        self.things.append(o)
        return o

    def person(self, k, along, idle="idle"):
        p = Person(k["title"], self.spot(along), (self.into + 180) % 360, speed=1.0, frames=k["walk"], idle=k.get(idle) or k.get("idle"))
        p.obj.alt, p.kind = self.level(along), k
        return p

    # ------------------------------------------------ before they come
    def fill(self):
        e, m = self.e, self.m
        n, last = m["count"], TARGET
        if m["who"] == "board":
            if m["item"]:
                self.item = self.put("MX Cabin Item", TARGET, e.rng.uniform(-30, 30), float(m["item"][1]))
            last = TARGET + (1.0 if m["item"] else 2.0)
            self.put("MX Extinguisher", last + 0.3, 180, aside=0.22)
        elif m["how"] == "stretcher":                   # the head away from the door
            for i in range(min(n, 3)):
                last = TARGET + 2.0 * i
                self.lying.append(self.put("MX Injured", last, 180, e.rng.choice((0.0, 2.0))))
            last += 0.6
        else:
            for i in range(n):
                k = e.pick_guest(m)
                own = next((g for g in e.gsx if g["title"].split("_Passenger_")[-1] == k["title"].split()[-1]), k) if m["cuffs"] and not k.get("secure") else k          # not in handcuffs yet
                last = 2.2 + 0.8 * i
                p = self.person(own, last)
                p.later = k
                self.guests.append(p)
        if e.cast.cabin and not e.craft.freighter:
            self.row=last+.9
            self.mates.append(self.person(e.rng.choice(e.cast.cabin), self.row, "talk"))

    # ------------------------------------------------ the crew
    def enter(self, p):
        """One of the crew has come through the door, and goes on to where they are needed."""
        jet = self.way == "jetway"
        path=cues.bridge(self) if jet and not p.obj.title.startswith("MX Medics") else []
        if not self.shown and self.mates and self.m["who"]=="medic":
            self.shown=True
            self.handoff=self.mates[0],-THROUGH if jet else 0.
        if jet:
            o = p.obj
            o.dead = True
            p.obj = Obj(o.title, self.e.w(self.f, self.r - 0.4 * self.s), self.e.hdg - 90 * self.s, self.spot(0)[2], o.state)
            p.wait = THROUGH
            if path:
                p.obj.pos,p.obj.h=path[-1][:2],path[-1][2]
                p.wait=max(.1,THROUGH-2.35/p.speed)
        if p.obj.title.startswith("MX Medics"):         # the stretcher waits at the door
            p.go([self.spot(0)] if jet else [])
            return
        crew = self.m["people"]
        i = 0 if self.m["how"] == "stretcher" else min(crew.index(p), len(PLACES) - 1) if p in crew else 0
        p.face, p.stand = self.into, 0.0 if self.m["who"] == "board" else 2.0
        p.go([*reversed(path[:-1]),self.spot(0),self.spot(PLACES[i])])

    def work(self, long):
        """Everybody is there. long: seconds until they come out."""
        e, m = self.e, self.m
        after = lambda t, fn: e.after(t, lambda: m in e.jobs and self.gone is None and fn())
        if m["who"] in ("medic", "fire"):
            after(2.5, lambda: self.put("MX Medical Bag", 1.85, 180, aside=0.28) if m["who"] == "medic" else None)
        elif m["who"] == "police" and m["cuffs"]:
            if self.guests and self.guests[0].kind.get("secure"):
                after(3.,lambda: self.start_restraint(0))
            else:
                after(long * 0.5, self.cuff)
        elif m["who"] == "board":
            first, second = m["people"][0], m["last"]
            jet = THROUGH if self.way == "jetway" else 0.0

            def spray():
                first.stand = 3.0
                x, y, h = self.spot(PLACES[0] + 0.5, 0.05)
                j = e.effect("MX Smoke Powder", (x, y), self.into, h + 0.75, 26.0)
                j.pitch = 28.0
                self.things.append(j)
                after(1.5,lambda:(setattr(j,"state",0.),setattr(first,"stand",0.)))
                after(2.2,lambda:(setattr(j,"state",26.),setattr(first,"stand",3.)))
                after(4.0, lambda: (setattr(j, "dead", True), setattr(first, "stand", 0.0)))

            def swap():                                 # the other one takes it along
                first.go([self.spot(0.8, 0.45), self.spot(PLACES[2])])
                after(2.2, lambda: second.go([self.spot(TARGET - 0.75)]))
            after(jet + 5.0, spray)
            if m["item"]:
                after(max(jet + 11.0, long * 0.6 + 2.0), swap)

    def start_restraint(self,i):
        officer = self.m["people"][0]
        along = 2.2+.8*i
        path = [] if not i else [self.spot(along-.8,.58)]
        officer.go([*path,self.spot(along-.69)])
        officer.face = self.into
        self.securing = (i,officer,0.)
        self.m["stage"] = "Applying handcuffs"

    def secure_tick(self,dt):
        i,m,t = self.securing
        if m.way or m.wait>0:
            return
        p = self.guests[i]
        t += dt
        p.directed = m.directed = True
        apron_pickup.turn(p,self.into,dt)
        u = max(0.,min(1.,(t-1.)/2.5))
        p.obj.frame = motion.sample(p.kind["secure"],u)
        m.obj.state = 5+.4*u
        if u>=.61 and not getattr(p,"cuffs",None):
            frame = p.obj.frame
            apron_pickup.bind(p)
            p.obj.frame = frame
        self.securing = i,m,t
        if u>=1:
            m.directed = p.directed = False
            self.securing = None
            if i+1<len(self.guests):
                self.start_restraint(i+1)
            else:
                if i:
                    m.go([self.spot(2.2+.8*i-.7,.58),self.spot(1.5,.58),self.spot(1.5)])
                self.m["stage"] = "Passengers in handcuffs"

    def cuff(self):
        for i, p in enumerate(self.guests):
            o, k = p.obj, p.later
            if k["title"] != o.title:
                q = self.person(k, 2.2 + 0.8 * i)
                q.later = k
                self.guests[i], o.dead = q, True

    def out(self, p, then):
        """Back to the door; through a jetway nobody is seen for a moment."""
        p.face, p.stand = None, 0.0
        if self.way != "jetway" or p.obj.dead:
            then()
            return

        path=cues.bridge(self) if not p.obj.title.startswith("MX Medics") else []
        def away():
            p.obj.dead = True
            self.e.after(max(.1,THROUGH-2.35/p.speed) if path else THROUGH, then)
        p.go([self.spot(0),*(path or [(*self.e.w(self.f,self.r-.4*self.s),self.spot(0)[2])])],away)

    def take(self):
        """What burnt is in somebody's hand, or the first patient on the stretcher."""
        o, self.item = self.item or (self.lying.pop(0) if self.lying else None), None
        if o:
            o.dead = True

    def guest(self):
        """The next passenger who goes: (who, a Person who already stands in the cabin; None: they come through a jetway)."""
        if not self.guests:
            return None
        p = self.guests.pop(0)
        p.obj.alt = None
        if self.way != "jetway":
            return p.kind, p
        self.mates.append(p)                            # it is one more who walks away
        path=cues.bridge(self)
        p.go([self.spot(0),*(path or [(*self.e.w(self.f,self.r-.4*self.s),self.spot(0)[2])])],lambda:setattr(p.obj,"dead",True))
        return p.kind, None

    # ------------------------------------------------ and after
    def close(self, now=False):
        """They are done. The cabin crew goes back to work."""
        for o in self.things:
            o.dead = True
        self.securing = None
        for p in self.guests:
            p.directed = False
        self.handoff=None
        self.gone = 0.0
        for i, p in enumerate(self.mates + self.guests):
            if now:
                p.obj.dead = True
            elif not p.way:
                p.obj.alt = None
                p.go([self.spot(FAR + i)], lambda p=p: setattr(p.obj, "dead", True))
        self.mates, self.guests = self.mates + self.guests, []

    def tick(self, dt):
        if self.securing and self.gone is None:
            self.secure_tick(dt)
        for p in self.mates + self.guests:
            p.tick(dt)
        if self.handoff and self.gone is None:
            cues.handover(self,dt)
        self.mates, self.things = [p for p in self.mates if not p.obj.dead], [o for o in self.things if not o.dead]

    def objects(self):
        people = self.mates + self.guests
        return self.things + [p.obj for p in people] + [o for p in people for o in apron_pickup.handcuffs(p)]


class Cabin:
    def __init__(self, e):
        self.e, self.scenes = e, []

    def room(self):
        return self.e.craft.width >= NARROW

    def open(self, m):
        """A crew is on the way to this door."""
        if self.room() and m["who"] != "tech" and m["exit"]:
            m["scene"] = s = Scene(self.e, m["side"], m["exit"], m)
            s.fill()
            self.scenes.append(s)

    def smoke(self):
        """Where smoke is seen inside: [(name, place, height, the same above the sea, heading)]. Where the firefighters look for it, else behind the front door."""
        e = self.e
        if not self.room() or not e.stopped or e.afloat:
            return []
        s = next((s for s in self.scenes if s.m["who"] == "board" and s.gone is None), None)
        one = bool(s and s.m["item"])
        if not s:
            s = Scene(e, -1, "front_l")
        out = []
        for i, along in enumerate((TARGET,) if one else (TARGET + 0.4, TARGET + 1.6)):
            x, y, h = s.spot(along)
            out.append((f"in {i}", (x, y), h + 0.1, s.level(along), s.into + 180 * i))
        return out

    def tick(self, dt):
        for s in list(self.scenes):
            if not self.e.stopped:
                s.close(True)
            elif s.gone is None and s.m not in self.e.jobs:
                s.close()
            s.tick(dt)
            if s.gone is not None and not s.mates:
                self.scenes.remove(s)

    def clear(self):
        for s in self.scenes:
            s.close(True)
        self.scenes = []

    def objects(self):
        return [o for s in self.scenes for o in s.objects()]
