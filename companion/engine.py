"""Dispatch: which vehicles go where, how they drive, spray and help passengers. Knows nothing about SimConnect:
it keeps a set of Obj (title, place, state) that the simulator driver copies into the sim every frame."""
from __future__ import annotations

import json
import math
import random
import time
from pathlib import Path

import activity
import airport
import cabin
import apron_pickup
import doorset
import geo
import placed
import plainway
import vehicle_access as access
import motion
import retarget
import items
import look
from geo import Path as Route
from ditching import SLOW, Ditching
import cast
from aircraft import pair
from chatter import Chatter
from evacuation import Evacuation
from hazards import Fires
from jetway import Jetway
from lines import CAN_TIP, Lines
from moves import Moves
from news import News
from people import Obj, Person, Stretcher, Clinician
import response
import lookover
import notams
import beached
import crossing
import fall
import darkness
import far
import floating
import laser
import launch
import missiles
import bags
import roadworks
import medical_moves
from planner import MARGIN, Obstacles, plan, room_behind
from survey import Survey
import escort
import strangers
import regions
import tarmac
import tugfire
from rescue import Rescue
from runway import RunwayCheck
from tug import Tug
from wet import Wet

DATA = Path(__file__).resolve().parent / "data"
G_KT = 0.514444


KINDS = {
    #  title, length, crew, muzzle (forward of origin, height), cannon pivot
    "crash": dict(name="Airport fire truck", title="MX Crash Tender", len=10.0, fire=True, muzzle=(1.5, 3.1), pivot=3.32, outlet=(0.5, 1.45), vmax=23),
    "engine": dict(name="City fire engine", title="MX Fire Engine", len=9.6, fire=True, muzzle=(0.6, 3.2), pivot=0.5, outlet=(-0.2, 1.15), vmax=22),
    "ambulance": dict(name="Ambulance", title="MX Ambulance", len=7.4, vmax=23),
    "police": dict(name="Police car", title="MX Police Car", len=5.2, vmax=25),
    "ops": dict(name="Airport ops", title="MX Airport Ops", len=5.4, vmax=20),
    "command": dict(name="Command car", title="MX Command Car", len=5.2, vmax=24),
    "hazmat": dict(name="Hazmat truck", title="MX Hazmat Truck", len=9.6, vmax=22),
    "engineer": dict(name="Engineers", title="MX Service Van", len=5.8, vmax=20),
    "bus": dict(name="Passenger bus", title="MX Passenger Bus", len=10.4, vmax=14),
    "tv": dict(name="TV van", title="MX TV Van", len=7.4, vmax=21),
    "stairs": dict(name="Stairs", title="MX Stairs", len=8.0, vmax=8),
    "tug": dict(name="Tug", title="ASO_Pushback_Blue", len=10.5, vmax=12),              # comes by itself, see tug.py
}
AT_AIRPORTS = ("ops", "engineer")        # they do not leave it: nobody of them comes to open country. Nor do the airport's fire trucks: the city's come instead
MOST = 32               # vehicles at once, shared freely between the kinds; the stairs do not count
SMALL = 100             # aircraft with fewer seats: "Dispatch all" sends half as many
ORDER = ["crash", "engine", "ambulance", "police", "command", "hazmat", "ops", "engineer", "bus", "tv", "stairs"]
OWN = {"engine", "ambulance", "police", "command", "hazmat", "engineer", "bus", "tv"}         # our own models: doors that open, and a crew inside
CAB, REAR, OUTSIDE = 1, 2, 4                                # what they show, behind the comma of their state, see build/fleet.py
# where passengers sit in our vehicles: metres ahead of the middle and to the right of it of the corner between seat and backrest, how high that is, which way
# they look (degrees to the right) and how far the seat leans back. As in build/pack_models.py. None: a car, see recline()
# Inner halves of the two-seat benches opposite the built-in window figures.
SEATS = {"bus": ((1.6,.40,1.02,0,0),(.8,.40,1.02,0,0),(-2.4,.40,1.02,0,0),(-3.2,.40,1.12,0,0)),
         "police": ((-0.82, 0.42, None, 0, None), (-0.82, -0.42, None, 0, None)), "ambulance": ((-1.42, 0.96, 1.25, -90, 0), (-2.05, 0.96, 1.25, -90, 0)),
         "engine": ((1.57, 0.0, 1.365, 0, 0), (2.47, -0.62, 1.365, 180, 0), (2.47, 0.62, 1.365, 180, 0))}
CAR = 0.25, 1.38                    # a police car: how high the feet are, and the head may be; nobody who is taller than that sitting on a chair gets into one


def recline(up, top):
    """(How high the seat is, how far it leans back) in a car, so that who sits as if on a chair fits in between its floor and its roof."""
    for lean in range(16, 40, 2):
        s, c = math.sin(math.radians(lean)), math.cos(math.radians(lean))
        if top * c - 0.30 * s <= CAR[1] - CAR[0]:
            break
    return CAR[0] + up * c - 0.42 * s, lean


WALKERS = ("engineer", "hazmat")                            # their crews walk up to the aircraft once its engines are off
#         person, name in sentences, vehicle, its name, where it goes
ESCORT = {"medic": ("MX Paramedic", "Paramedics", "ambulance", "ambulance", "To the hospital"),
          "fire": ("MX Firefighter Escort", "Firefighters", "engine", "fire truck", "Taking the passengers to the terminal"),
          "police": ("MX Policeman", "Officers", "police", "police car", "To the police station"),
          "board": ("MX Firefighter Extinguisher", "Firefighters", "engine", "fire truck", ""),          # nobody comes out: they go in, put the fire out and come back
          "tech": ("MX Engineer", "Engineers", "engineer", "service van", "")}          # nor here: they have a look at the cockpit
INSIDE = ("board", "tech")
OUTFITS = {"MX Firefighter": ("MX Firefighter", "MX Firefighter", "MX Firefighter 2", "MX Firefighter 2", "MX Firefighter 3"), "MX Policeman": ("MX Policeman", "MX Policeman 2"),
           "MX Firefighter Escort": ("MX Firefighter Escort", "MX Firefighter Escort 2", "MX Firefighter Escort 3"),         # who takes passengers off has no mask on
           "MX Firefighter Extinguisher": ("MX Firefighter Extinguisher", "MX Firefighter Extinguisher 2", "MX Firefighter Extinguisher 3"),
           "MX Paramedic": ("MX Paramedic", "MX Paramedic 2", "MX Paramedic 3"), "MX Doctor": ("MX Doctor", "MX Doctor 2"), "MX Engineer": ("MX Engineer", "MX Engineer 2")}         # the same work, other people
CREWS = ("MX Paramedic", "MX Doctor", "MX Medics", "MX Firefighter", "MX Policeman")            # everybody else who gets in is a passenger
DOOR_WAIT = 30.0        # seconds a crew waits for a door. Then they go through it as it is: many aircraft never say that theirs is open
STUCK = 90.0            # seconds without anything moving, until they carry on all the same

#         siren and its pitch: elsewhere, and in North America
SIRENS = {"crash": (("fire", 1.0), ("wail", 0.92)), "engine": (("pinpon", 1.0), ("wail", 1.06)), "ambulance": (("ambulance", 1.0), ("yelp", 1.0)),
          "police": (("police", 1.0), ("yelp", 1.14)), "command": (("hilo", 1.0), ("wail", 1.18)), "hazmat": (("pinpon", 0.94), ("wail", 1.0))}
MOTORS = {"crash": ("truck", 0.8), "engine": ("truck", 0.95), "hazmat": ("truck", 1.0), "bus": ("truck", 0.9), "ambulance": ("truck", 1.15), "tv": ("truck", 1.2), "stairs": ("truck", 1.25),
          "police": ("car", 1.5), "command": ("car", 1.4), "ops": ("car", 1.35), "engineer": ("car", 1.2), "tug": ("truck", 1.3)}


FAR = 40.0              # metres to what is sprayed while the engines run; otherwise 24
# MSFS 2024 streams its own vehicles: no files to make ours from, but it places them itself by these names
NATIVE = {"crash": "ASO_Firetruck02", "stairs": "ASO_Boarding_Stairs", "ops": "ASO_Operation_Truck_Yellow"}
SWAP = {"crash": "engine", "ops": "command"}           # who comes when those vehicles could not be made on this PC


def the(name):
    return name.lower() if name[-1:].isdigit() else "the " + (name if name.isupper() else name.lower())


class Unit:
    @property
    def body(self):
        """The line from its rear to its nose, a metre short of both."""
        d = max(0.5, self.spec["len"] / 2 - 1)
        return geo.step(self.pos, self.hdg, -d), geo.step(self.pos, self.hdg, d)

    @property
    def goal_hdg(self):
        """How it will stand there. While it only follows somebody nobody has told it: as it stands now."""
        return self.hdg if self.told_hdg is None else self.told_hdg

    @goal_hdg.setter
    def goal_hdg(self, hdg):
        self.told_hdg = hdg

    def __init__(self, kind, num, pos, hdg, title):
        self.told_hdg, self.lead = None, 9.0
        self.kind, self.num, self.spec = kind, num, {**KINDS[kind], **regions.spec(kind, title)}
        self.seats = regions.seats(kind, title) or SEATS.get(kind)
        if kind == "police" and "bench" in self.spec:
            self.seats = tuple((self.spec["bench"], *seat[1:]) for seat in self.seats)
        self.name = f"{self.spec['name']} {num}" if num else self.spec["name"]
        self.obj = Obj(title, pos, hdg)
        self.path, self.s, self.v, self.limit, self.caps = None, 0.0, 0.0, 0.0, []
        self.task, self.label, self.done = "idle", "Standing by", None
        self.vmax = self.spec["vmax"]
        self.wait = 0.0
        self.blocked = 0.0
        self.waits = None           # "plane": stopped for the aircraft; "queue": behind one that is. Never pushes through then
        self.behind = None          # who is in its way
        self.back = None            # [metres left, for whom, until]: reversing a little so that somebody else gets through first
        self.pull = None            # [poses, metres done, seconds waited]: backs out of its place before it drives off
        self.give, self.want = 0.0, 0.0     # by how many degrees it may stand differently from what was asked for, and what that was
        self.forward = -1.0         # until then it does not try to reverse: there was no room
        self.retry = None           # the place it already looked for a way around to
        self.jam = 0.0              # seconds it has stood nose to nose with somebody
        self.kept, self.kept_at = 0.0, None         # seconds it has stood behind a vehicle of GSX, and where it was going when it looked for a way around that
        self.through = -1.0         # until then, nobody holds it up
        self.force = -1.0           # until then, squeeze past whoever is in the way
        self.side = 0.0             # metres driven to the right of the path
        self.goal = None
        self.asks = None            # it waits before a runway for the pilot's word, see Engine.hold_short
        self.allowed, self.told = False, -99.0      # it may drive onto the runway, this once; when the pilot was told
        self.evade = None           # short arc out of the aircraft's way: [direction, curvature, metres left]
        self.after_evade = None     # what it was doing before
        self.creep = None           # (metres left, speed): slow straight move, negative = backwards
        self.target = None          # what it is spraying
        self.cannon, self.flags = 0.0, 0        # where the cannon points (0: ahead, 1 to 101 from left to right), and what is open or outside
        self.lying, self.sitting, self.aboard = 0, 0, 0         # passengers inside, and which of them are seen there: the second digit behind the comma, see the "guests" of build/fleet.py
        self.rear_side = 0         # police car only, -1 left, +1 right, zero opens both
        self.riders = []            # the very passengers who got in: [(object, ahead, right, turned to the right)], see SEATS
        self.jet = None
        self.follow = None
        self.crew = []
        self.born = 0.0             # leaves the garage at this time; until then nobody sees it
        self.hidden = False
        self.later = None           # (goal, heading, lead, strict): a way still to be looked for, see Engine.send
        self.spin = 0.0             # degrees per second it is turning with
        self.leaving = None         # "home" or "away" (to the hospital): not counted or used any more
        self.event = None           # number of the event it came for; None: the pilot's own choice, it stays
        self.since = 0.0
        self.home = None            # (place, heading) beside the stand, for the stairs
        self.scene = None           # works somewhere else than at the aircraft: {"at", "what", "fire"}
        self.post = None            # "gate": waits at the stand while the others are at the runway
        self.fixed = None           # the place that the pilot chose for it, near the aircraft: it stays there until the aircraft moves on, it is told otherwise, or it is in the way
        self.along = None           # while it drives there: who is outside walks along, or goes on with the inspection
        self.order = None           # what it waits to do until everybody is in, see moves.py

    def show(self):
        if self.kind != "stairs":
            select = self.cannon
            if self.kind == "police" and self.flags & REAR:
                select = {0:0, 1:1, -1:2}[self.rear_side]
            self.obj.state = select + (self.flags / 10 + self.aboard / 100 if self.kind in OWN else 0.0)

    def cab_point(self, side, fraction=0.225):
        """Stand outside the working door on the selected side of this body."""
        if self.kind in access.CABS:
            return access.cab(self,side)
        return geo.to_world(self.pos, self.hdg, self.spec.get("cab", self.spec["len"] * fraction),
                            math.copysign(self.spec.get("cab_side", 1.9), side))

    def loading_point(self, at, heading):
        """Stage the trolley outside the open doors, aligned with the actual cot."""
        return geo.to_world(at, heading, -self.spec["len"] / 2 - 0.95, self.spec.get("bed", (0, 0))[1])

    def take_in(self, lying=False, twin=None):
        """Somebody is inside now, and is seen there as it drives away. twin: the same passenger sitting, if there is one; everybody else is one of the
        figures that belong to the vehicle."""
        if twin and self.seats:
            if len(self.riders) < len(self.seats):
                ahead, right, high, turned, lean = self.seats[len(self.riders)]
                if self.kind == "police" and self.rear_side and not self.riders:
                    right = abs(right) * self.rear_side
                title, frame, back, up, top = twin
                if lean is None:
                    high, lean = recline(up, top)
                s, c, a = math.sin(math.radians(lean)), math.cos(math.radians(lean)), math.radians(turned)
                z = back * c - up * s                   # how far ahead of their feet the seat's corner is, once they lean back
                o = Obj(title, self.pos, self.hdg, high - up * c - back * s)
                o.on, o.frame, o.pitch = self.obj, frame, -float(lean)
                self.riders.append((o, ahead - z * math.cos(a), right - z * math.sin(a), turned))
            return
        if lying:
            self.lying += 1
        else:
            self.sitting += 1
        n = self.sitting
        self.aboard = ((3 if n else 1) if self.lying else 2 if n == 1 else 4) if self.kind == "ambulance" else sum(n >= k for k in (1, 5, 11, 18)) if self.kind == "bus" else min(4, n + self.lying)
        self.show()

    def inside(self):
        """The passengers on its seats, where they are now."""
        for o, ahead, right, turned in self.riders:
            o.pos, o.hdg, o.speed = geo.to_world(self.pos, self.hdg, ahead, right), (self.hdg + turned) % 360, self.obj.speed * round(math.cos(math.radians(turned)), 3)
        return [q[0] for q in self.riders]

    def flag(self, bit, on=True):
        self.flags = self.flags | bit if on else self.flags & ~bit
        self.show()

    def aim(self, to=0.0):
        self.cannon = to
        self.show()

    @property
    def pos(self):
        return self.obj.pos

    @property
    def hdg(self):
        return self.obj.hdg

    @property
    def moving(self):
        return self.path is not None or self.creep is not None or self.evade is not None

    @property
    def stands(self):
        """Parked, or in the convoy behind a stopped aircraft: it won't get out of the way by itself."""
        return not self.moving or bool(self.follow and self.path and self.v < 0.3 and self.limit - self.s < 1.0)

    def drive(self, pts, label, done=None, vmax=None):
        self.path = Route(pts)
        self.s, self.limit = 0.0, self.path.length
        self.caps = caps(self.path)
        self.task, self.label, self.done = "drive", label, done
        self.vmax = vmax or self.spec["vmax"]
        self.goal, self.blocked, self.creep, self.side, self.later, self.back, self.pull, self.asks = pts[-1], 0.0, None, 0.0, None, None, None, None

    def put(self, p, h):
        """There at once, without driving."""
        self.path = self.follow = self.evade = self.after_evade = self.creep = self.later = self.pull = self.asks = None
        self.hidden, self.v, self.spin, self.side, self.task = False, 0.0, 0.0, 0.0, "idle"
        self.obj.pos, self.obj.hdg, self.obj.speed, self.goal = p, h % 360, 0.0, p


def caps(path, a=2.4, lateral=2.6, start=0):
    """Speed allowed at each path point: slow for bends, with room to brake before them."""
    out = []
    n = len(path.pts)
    for i in range(n):
        j, k = max(0, i - 4), min(n - 1, i + 4)
        if k - j < 3:
            out.append(30.0)
            continue
        ln = path.s[k] - path.s[j]
        m = (j + k) // 2
        th = abs(math.radians(geo.turn(geo.heading(path.pts[j], path.pts[m]), geo.heading(path.pts[m], path.pts[k]))))
        out.append(30.0 if th < 0.02 else max(2.0, math.sqrt(lateral * (ln / 2) / th)))
    for i in range(n - 2, -1, -1):
        out[i] = min(out[i], math.sqrt(out[i + 1] ** 2 + 2 * a * (path.s[i + 1] - path.s[i])))
    return out


def stair_line(treads, reach, smooth=False):
    """[(distance ahead of the stairs' origin, height)] from the ground to the top, with the feet never below a step.
    smooth: a slope from edge to edge, for the stretcher."""
    out = [(treads[0][0] - 0.3, 0.0)]
    if smooth:
        (z0, h0), (z1, h1) = treads[0], next(t for t in treads if t[0] > treads[0][0] + 1.5)
        steep = (h1 - h0) / (z1 - z0)
        out = [(z0 - 0.01 - h0 / steep, 0.0), (z0 - 0.01, h0)]
        for (za, ha), (z, h) in zip(treads, treads[1:]):
            if h < ha:
                out.append((z, ha))                                  # down again: from the end of one to the end of the next
            else:
                if z - za > 0.42 and h > ha + 0.05:                  # after the flat part between two flights
                    out.append((z - 0.01 - (h - ha) / steep, ha))
                out.append((z - 0.01, h))
    else:
        last = 0.0
        for z, h in treads:
            if h - last > 0.08 and last:
                out.append((max(z - 0.13, out[-1][0]), last))        # the foot lifts before the edge
            if h < last - 0.03:
                out.append((z, last))               # on the flat until the edge, then down
            out.append((z - 0.01 if h > last else z + 0.01, h))
            last = h
    return out + [(reach, treads[-1][1])]


class Trail:
    """Where the aircraft has been, so a convoy can follow its exact track."""

    def __init__(self):
        self.path, self.fresh = None, 0

    def add(self, p, hdg):
        if self.path is None or geo.dist(self.path.pts[-1], p) > 120:
            self.path = Route([geo.step(p, hdg, -160), p], 2.0)
            self.fresh += 1
        elif geo.dist(self.path.pts[-1], p) > 2.0:
            self.path.extend([p])


class Job(dict):
    """Something a crew does at one door, or beside the aircraft. Several can go on at once: each is only like itself."""
    __eq__, __ne__, __hash__ = object.__eq__, object.__ne__, object.__hash__


class Engine:
    def __init__(self, craft, config_path=None):
        self.craft = craft                      # aircraft.Aircraft
        self.ac = None                          # latest aircraft state from the sim
        self.pos, self.hdg, self.yaw = (0.0, 0.0), 0.0, 0.0     # yaw: degrees per second
        self.airport = None
        self.frame = None                       # what the metres count from: the airport, or on the open water a place of its own
        self.units, self.people, self.extra, self.onward = [], [], [], None
        self.trail = Trail()
        self.mission = None                     # {'where','runway','stand','phase'}
        self.hoses = {}                         # target id -> unit
        self.salute = None
        self.things = []                        # what firefighters brought out of a cabin and put on the ground, see bring_out
        self.jobs, self.queue, self.job_no, self.look_queue = [], [], 0, 0.0          # crews at the doors, see medical_start; those that wait for a free door
        self.handed = False                     # set once when an escort has been completed
        self.notices = []
        self.missing = set()                    # kinds of vehicles that are not on this PC
        self.lacking = "The ones of MSFS were not found on this PC"        # why there are no stairs, or what to do about it
        self.native = set()                     # kinds that the simulator places itself, see NATIVE
        self.steps_seen = {}                    # stairs of GSX and of the simulator near the aircraft, see plainway.py
        self.guides, self.service_sightings, self.service_status, self.service_still = {}, {}, {}, {}
        self.gsx = []                           # GSX passenger titles with their walk cycles
        self.cuffed = []                        # the same people in handcuffs, see passengers.py
        self.clock = 0.0
        self.still = 0.0
        self.ordered = 0.0
        self.was_air = None
        self.parked_at = None                   # aircraft position the current formation was made for
        self.water = json.loads((DATA / "water.json").read_text())
        d = json.loads((DATA / "stairs.json").read_text())
        self.stairs_rows, self.stairs_treads = d["rows"], {r[0]: t for r, t in zip(d["rows"], d["treads"])}
        self.part = 1.0                         # how much of everything it may have: less while other aircraft are looked after too, see others.py
        self.wiped = False                      # everything was removed at once: picked up by resume.py
        self.others = None                      # the other aircraft that vehicles are sent to; only the pilot's own engine has them
        self.fellows = []                       # the engines of the other aircraft that are looked after now
        self.config_path = config_path
        self.config = {"livery": "", "region": "", "crew": True, "wing_walkers": True, "autoform": True, "gap": 38, "away": airport.AWAY, "stairs": {}, "spots": {}, "slides": {}, "doors": {}, "offset": 0.0,
                       "siren": 70, "volume": 70, "runway_entry": True, "instant": False, "metar": True, "hold_keys": True, "flames": True, "air": False, "air_lead": 1.0, "rescue": True, "news": True, "buses": True, "jets": True, "smoke_glow": 100, "strangers": True, "surprise": False, "selfstart": True, "sights": True, "conflicts": False, "notams": True, "talk": 80, "nearer": 2}
        if config_path and Path(config_path).exists():
            try:
                saved = look.older(json.loads(Path(config_path).read_text(encoding="utf-8")))
                if "siren" not in saved:            # up to 4.0.0: on or off, and as loud as the vehicles
                    saved["siren"] = saved.get("volume", 70) if saved.pop("sirens", True) else 0
                if saved.get("away") == 950 and not saved.get("nearer") or saved.get("away") == 625 and saved.get("nearer") != 2:       # what it always was until 2026-12-27, and then until 2026-12-29: 300 to 600 m now
                    saved["away"] = airport.AWAY
                saved["nearer"] = 2
                self.config.update(saved)
                if self.config.get("shape", 1) < 2:       # stairs adjustments made while the doors were in the wrong place
                    self.config["stairs"], self.config["shape"] = {}, 2
            except ValueError:
                pass
        self.rng = random.Random(5)
        self.later = []                         # (clock time, function)
        self.dodges = 1                         # vehicles that may look for a way out of the aircraft's way in this frame
        self.plans = 1                          # ways that may still be looked for in this frame: at a big airport one takes up to 50 ms
        self.hint = {}                          # stand, runway and taxi route from GateFinder for the loaded airport
        self.standby = None                     # vehicles asked for during the flight, sent when the aircraft arrives
        self.wait_at = {}                       # where they should wait: {"icao", "runway", "stand"}, as far as the pilot said
        self.standby_event = None               # (number, everybody to the runway)
        self.event = None                       # number of the event that is going on and has called somebody
        self.ended = {}                         # events that are over: number -> (clock, cancelled)
        self.over = {}                          # their vehicles still here: number -> seconds until they go
        self.came = {}                          # from which side vehicles reach the aircraft, see approach
        self.wind_to = 0.0                      # heading that the wind blows to
        self.fires = Fires(self, DATA)
        self.wet = Wet(self)
        self.lines = Lines(self)                # hoses in the hands of firefighters
        self.evac = Evacuation(self, DATA)
        self.doors = doorset.Doors(self)
        self.evac.sea = Ditching(self.evac)
        self.rescue = Rescue(self)              # boats and helicopters
        # aircraft that this simulator can show; whether it has no jets
        self.planes, self.jetless = {"jet": (escort.TITLE, "")}, False
        self.stray, self.paved, self.soft_for = None, None, 0.0             # off the pavement, see watch_ground
        self.unruly = False                     # aircraft do not follow the speed they are told in this simulator, see SimLink.steer
        self.escort = escort.Escort(self)
        self.strangers = strangers.Strangers(self)          # other aircraft that a story is about, on taxiways and runways
        self.closed = notams.Closed(self)                   # what the real NOTAMs close here
        self.bags = bags.Bags(self)             # a bag that is looked for in the hold
        self.placed = placed.Placed(self)                # those that the pilot has put somewhere on the map
        self.works = roadworks.Roadworks(self)              # a building site on the taxiway or the runway
        self.laser = laser.Pointer(self)                    # somebody who points a laser at the aircraft
        self.falling = fall.Falling(self)                   # a meteor, or a satellite that breaks up
        self.beached = beached.Beached(self)                # a cruise ship that has run aground under the approach
        self.crossing = crossing.Crossing(self)             # another aircraft on a runway that crosses the pilot's
        self.far = far.Far(self)                        # what is too far away for the simulator
        self.darkness = darkness.Darkness(self)             # the edge lights of a runway fail
        self.floating = floating.Floating(self)             # drones, and a balloon without a pilot
        self.missiles = missiles.Missiles(self)             # missiles over an area of conflict, and what intercepts them
        self.launch = launch.Launch(self)                   # a rocket that takes off somewhere near
        self.tarmac = tarmac.Tarmac(self)                   # a passenger who walks around on the apron
        self.tugfire = tugfire.TugFire(self)                # the tug at the nose wheel breaks down or burns
        self.gsx_wish, self.gsx_paused = None, False        # what GSX is to do with its pushback: pause, go, end (see simlink.py)
        self.touched, self.felt, self.outlines = None, 0.0, {}              # what the aircraft has touched: (whose, which part, side); when that was last looked at; outlines of other aircraft
        self.berth, self.astern, self.before = None, 0.0, None              # where it stood last, and the way since then, see watch_berth; metres per second backwards; where it was a moment ago
        self.cast = cast.load(DATA)             # our own pilots, cabin crew and passengers
        self.cabin = cabin.Cabin(self)          # what is seen on board while a crew is there
        self.news = News(self)                  # the TV team
        self.moves, self.jetway = Moves(self), Jetway(self)
        self.survey = Survey(self)              # engineers who look at the aircraft
        self.tug = Tug(self)                    # moves the aircraft when it cannot do that itself
        self.sweep_rwy = RunwayCheck(self)      # airport ops who look for something on a runway
        self.chatter = Chatter(self, DATA)      # what everybody says
        self.ears = None                        # where the camera is, see ears.py
        self.looked = self.up = 0.0             # when to look next whether this is still an airport; seconds in the air after open country
        self.settled = 0.0                      # when to look next how high the doors are
        self.named = (None, [])                 # the names of the doors, see door_names
        self.live = False                       # a simulator really makes the objects, which takes it a moment

    # ------------------------------------------------ small helpers
    def save(self):
        if self.config_path:
            Path(self.config_path).write_text(json.dumps(self.config, indent=1), encoding="utf-8")

    def note(self, text, kind="info"):
        if self.notices and self.notices[-1]["text"] == text:
            self.notices[-1]["t"] = time.time()
            return
        self.notices = (self.notices + [{"t": time.time(), "text": text, "kind": kind}])[-12:]

    def after(self, seconds, fn):
        self.later.append((self.clock + seconds, fn))

    def most(self, n):
        """How many of something it may have: all aircraft that are looked after share what there is for one."""
        return max(1, int(n * self.part + 1e-6))

    def everybody(self):
        """The vehicles of all aircraft: they meet on the same roads."""
        return self.units + [u for e in self.fellows for u in e.units] if self.fellows else self.units

    @property
    def pushing(self):
        """It is being pushed back, by whomever: the simulator, GSX or our own tug."""
        return bool(self.ac and self.ac["ground"] and self.astern > 0.12 and self.gs < 6.0)

    def watch_berth(self, dt):
        """Where the aircraft stood last with its engines off, and how it has moved since: the tug can take it back there on exactly that way, on the second and third flight too."""
        ac, was, self.before = self.ac, self.before, self.pos
        if not ac["ground"] or not self.airport or self.wild or self.afloat:
            self.berth, self.astern = None, 0.0
            return
        if dt > 0 and was and geo.dist(was, self.pos) < 5.0:
            self.astern += (-geo.to_local(was, self.hdg, self.pos)[0] / dt - self.astern) * min(1.0, 3.0 * dt)
        b, here = self.berth, self.at_stand()
        if self.stopped and self.still > 6.0 and not ac["engines"] and (here or b is None) and (b is None or geo.dist(b["way"][-1][0], b["pos"]) > 4.0 and here and here.name != b["name"] or geo.dist(self.pos, b["pos"]) < 0.4):
            self.berth = {"pos": self.pos, "hdg": self.hdg, "name": here.name if here else "where you stood", "way": [(self.pos, self.hdg)], "long": 0.0}
            return
        if b:
            p, h = b["way"][-1]
            d = geo.dist(p, self.pos)
            if d > 0.5 or abs(geo.turn(h, self.hdg)) > 1.0:
                b["long"] += d
                if b["long"] < 420.0 and d < 20.0:
                    b["way"].append((self.pos, self.hdg))
                elif b["way"]:
                    b["long"] = 1e9                         # too far for a tug, or it has jumped

    def watch_touch(self):
        """Has the aircraft really touched another one while it was pushed or taxied slowly? Then self.touched says whose, and with what."""
        if not self.ac["ground"] or self.gs < 0.15 or self.gs > 9.0 or self.clock < self.felt + 0.25 or not self.others or not self.frame or not self.airport:
            self.touched = None if not self.ac["ground"] or self.gs > 9.0 else self.touched
            return
        self.felt = self.clock
        c, mine = self.craft, None
        for no, q in self.others.rows.items():
            if not q["ground"] or q["gs"] > 1.0 or q.get("lat") is None:
                continue
            p, span = self.frame.xy(q["lat"], q["lon"]), q.get("span") or 36.0
            if geo.dist(p, self.pos) > c.farthest() + span * 0.75 + 4:
                continue
            key = q.get("title"), q.get("model")
            if key not in self.outlines:
                k = self.outlines[key] = type(c)()
                k.load(q.get("title") or "", q.get("model") or "", q.get("span") or 0, [], [])
            k = self.outlines[key]
            mine = mine or [x for h in c.hull[:3] for x in h]
            f, r = min(mine, key=lambda x: k.clearance(geo.to_local(p, q["hdg"], self.w(*x))))
            if k.clearance(geo.to_local(p, q["hdg"], self.w(f, r))) < 0.25:
                part = "wing tip" if abs(r) > 0.3 * c.span else "tailplane" if f < c.tail + 0.2 * c.length else "fuselage"
                self.touched = q.get("name") or "the aircraft next to you", part, "left" if r < 0 else "right"
                return

    def neighbours(self):
        """The other aircraft that are looked after, and those of ours that stand in the way: [(where, heading, outline)]."""
        return [(f.pos, f.hdg, f.craft) for f in self.fellows if f.ac and f.ac["ground"]] + [(p.obj.pos, p.obj.hdg, p.craft) for f in (self, *self.fellows) for p in f.strangers.planes()]

    def keep_off(self):
        """Ground at all aircraft that nobody drives on: fires, slides, meeting points: [(where, radius)]."""
        return [q for f in (self, *self.fellows) for q in f.fires.discs() + f.evac.discs()]

    def on_foot(self, p, far):
        """Everybody within far metres of p who runs away from an aircraft, whichever it is."""
        return [q for f in (self, *self.fellows) for q in f.evac.runners(p, far) + f.tarmac.runners(p, far)]

    def watch_ground(self, dt):
        """Has the pilot's aircraft run off the pavement? Then self.stray says from where: "side" or "end" of a runway, or "verge" of a taxiway. What the simulator says about the ground
        alone is not enough, some airports are drawn on top of grass: it has to be off everything that the airport's map knows, and it has to have rolled there from something hard."""
        ac, ap = self.ac, self.airport
        soft = ac.get("soft")
        if soft is None or not ac["ground"] or not ap or self.wild or self.afloat or self.craft.span < 14.0:         # small ones park on the grass
            self.stray, self.paved, self.soft_for = None, None, 0.0
            return
        if not soft:
            self.soft_for = 0.0
            if self.gs > 1.0:
                self.paved = self.clock, self.pos
                self.stray = None
            return
        self.soft_for += dt
        if self.stray or not self.paved or self.soft_for < 1.0:
            return
        (when, at), self.paved = self.paved, None               # looked at once
        if self.clock - when > 4.0 or geo.dist(at, self.pos) < 2.0 or ap.on_runway(self.pos, 2):
            return
        if any(geo.dist(s.pos, self.pos) < 60 for s in ap.stands) or any(geo.seg_point(self.pos, a, b)[0] < w / 2 + 5 for a, b, _, w, _ in ap.lines):
            return
        r = next((r for r in ap.runways if r.under(at, 4) and abs(geo.turn(r.heading, geo.heading(at, self.pos))) < 90), None)
        self.stray = "verge" if not r else "end" if r.local(self.pos)[0] > r.length else "side"

    def final(self):
        """Nautical miles to the runway that the aircraft is lined up with on its way down, or None."""
        ac = self.ac
        if not ac or ac["ground"] or not self.airport or self.wild or not self.frame or ac.get("agl", 1e9) > 4500 or ac.get("vs", 0) > 300:
            return None
        r = self.airport.landing_runway(self.pos, self.hdg)
        a, x = r.local(self.pos) if r else (0.0, 0.0)
        return -a / 1852 if r and -12 * 1852 < a < 0 and abs(x) < 350 - a * 0.05 else None

    def sky_busy(self):
        """One spectacle in the sky at a time."""
        return any(x.phase for x in (self.launch, self.falling, self.missiles))

    def objects(self):
        return self.things_out() + (self.others.objects() if self.others else [])

    def things_out(self):
        out = [o for u in self.units if not u.hidden and not u.obj.dead for o in (u.obj, *u.inside())] + [p.obj for p in self.people if p.wait <= 0] + self.extra + self.fires.objects() + self.wet.objects() + self.evac.objects() + self.rescue.objects() + self.escort.objects() + self.strangers.objects() + self.tarmac.objects() + self.tugfire.objects() + self.cabin.objects() + self.works.objects() + self.placed.objects() + self.bags.objects() + self.closed.objects() + self.laser.objects() + self.launch.objects() + self.falling.objects() + self.missiles.objects() + self.crossing.objects() + self.floating.objects() + self.darkness.objects() + self.far.objects() + self.beached.objects()
        out.extend(o for p in self.people if p.wait<=0 and getattr(p,"cuffs",None) and p is not self.tarmac.now for o in apron_pickup.handcuffs(p))
        return [o for o in out if not o.dead]

    def settle(self, ac):
        """How high the doors are, measured. The stairs were lined up by hand before that was known: that correction is no longer needed."""
        c = self.craft
        if not c.stand and c.title in self.config.get("stands", {}):
            c.stand = tuple(self.config["stands"][c.title])
        if ac.get("water") and not -4 < ac["height"] < 12:          # measured from the sea floor, or nonsense
            return
        gear = ac.get("gear")
        how = None if ac.get("water") else c.lying(ac["height"], ac.get("pitch", 0.0), ac.get("bank", 0.0), gear)
        if how and c.down and how[3] == c.down[3] and all(abs(a - b) < d for a, b, d in zip(how, c.down, (0.05, 0.2, 0.2))):
            return
        if how:
            if not c.down:
                self.note(f"The aircraft is {how[3]}: slides, stairs and fires follow the real height of its doors and engines", "warn")
            c.lie(how)
            return
        if c.down or c.normal:
            c.lie(None)
        if not ac.get("water") and (gear is None or min(gear) > 0.98) and abs(ac.get("bank", 0.0)) < 2:
            self.stands(ac["height"], ac.get("pitch", 0.0))
        if c.settle(ac["height"], ac.get("pitch", 0.0), bool(ac.get("water"))) and c.streamed and not ac.get("water"):
            k, known = c.key or c.title or "?", self.config.setdefault("measured", [])
            if k not in known:
                known.append(k)
                if self.config["stairs"].get(k, {}).get("h"):
                    self.config["stairs"][k]["h"] = 0.0
                self.save()

    def stands(self, height, nose_up):
        """This is how high the aircraft stands on its wheels: remembered, also for a flight that starts in the air."""
        c, known = self.craft, self.config.setdefault("stands", {})
        up = [q[2] for q in c.raw]
        if not 0.2 < height < 12 or up and abs(height + sum(up) / len(up) - c.typical) > 1.0:           # on a platform that the simulator does not count as ground
            return
        c.stand, was = (height, nose_up), known.get(c.title)
        if c.title and (not was or abs(was[0] - height) > 0.15 or abs(was[1] - nose_up) > 1.0):
            known.pop(c.title, None)
            known[c.title] = [round(height, 2), round(nose_up, 1)]
            while len(known) > 60:
                known.pop(next(iter(known)))
            self.save()

    def effect(self, title, pos, hdg, h=0.0, state=0.0):
        """An object that is only to be looked at: flames, smoke, a slide. Whoever makes it keeps it."""
        return Obj(title, pos, hdg % 360, h, state)

    def over_sea(self, f, r, h):
        """Feet above the sea of a door sill that is h metres over level ground: on a slope, and with the aircraft tilted, the ground beside it is not
        as high as under its middle. None: the simulator does not say."""
        ac = self.ac or {}
        if ac.get("alt") is None or ac.get("height") is None or ac.get("water"):
            return None
        up = self.craft.rise(f, r, h, ac.get("pitch", 0.0), ac.get("bank", 0.0))
        return None if up is None else ac["alt"] + up * 3.28084

    def w(self, fwd, right):
        return geo.to_world(self.pos, self.hdg, fwd, right)

    def l(self, p):
        return geo.to_local(self.pos, self.hdg, p)

    @property
    def medical(self):
        """The crew at the doors that has been at it longest, or None."""
        return self.jobs[0] if self.jobs else None

    def teams(self):
        """Vehicles that are needed at a door."""
        return {u for m in self.jobs for u in m["team"]} | self.survey.team()

    def somebody(self, title):
        """The title of one of those who do this work: not all of them are twins."""
        return self.rng.choice(OUTFITS.get(title, (title,)))

    @property
    def gs(self):
        return self.ac["gs"] * G_KT if self.ac else 0.0

    @property
    def stopped(self):
        return bool(self.ac and self.ac["ground"] and self.gs < (SLOW if self.ac.get("water") else 0.4))          # on the water it never stops drifting

    @property
    def afloat(self):
        """On the water, where nobody can drive to it."""
        return bool(self.ac and self.ac.get("water"))

    def dry(self):
        """Can vehicles reach the aircraft? Says so if not."""
        if self.afloat:
            self.note("The aircraft is on the water: only boats and a helicopter get there. Call them in Dispatch; an evacuation is possible, in the PAX tab", "warn")
        return not self.afloat

    @property
    def wild(self):
        """On land away from any airport."""
        return bool(self.airport and self.airport.wild)

    @staticmethod
    def on_field(ap, lat, lon):
        """Is that place at this airport: near its taxiways, or on a runway?"""
        p = ap.frame.xy(lat, lon)
        return bool(any(-400 < a < r.length + 400 and abs(x) < 400 for r in ap.runways for a, x in [r.local(p)]) or ap.near(p, 120, False) or ap.near(p, 800, False))

    def locate(self, ac, dt):
        """On land away from any airport: open country takes its place, as long as the aircraft stays there. "nowhere" in ac says that there is no
        airport here; being far from the loaded one is not enough, it may be the one of the last flight."""
        ap = self.airport
        if self.wild:
            self.up = 0.0 if ac["ground"] else self.up + dt
            if self.up > 5 or ac.get("water") or geo.dist(ap.frame.xy(ac["lat"], ac["lon"]), ap.centre) > 330 and not self.units:
                for u in self.units:
                    self.recall(u)
                    u.obj.dead = True
                self.units, self.airport, self.mission, self.up = [], None, None, 0.0
            return
        if not ac["ground"] or ac.get("water") or ac["gs"] > 6 or self.clock < self.looked:
            return
        self.looked = self.clock + 3.0
        if not ac.get("nowhere") or ap and self.on_field(ap, ac["lat"], ac["lon"]):
            return
        frame, want, event = self.frame if self.frame and math.hypot(*self.frame.xy(ac["lat"], ac["lon"])) < 40000 else None, {}, (self.mission or {}).get("event")
        for u in self.fleet:                        # they wait at the airport: as many set out for where it came down
            want[u.kind] = want.get(u.kind, 0) + (u.kind != "stairs")
        for u in self.units:
            self.recall(u)
            u.obj.dead = True
        self.units, self.mission, self.trail.path = [], None, None
        self.airport = airport.field(ac["lat"], ac["lon"], frame)
        if want:
            self.frame, self.pos = self.airport.frame, self.airport.centre
            self.dispatch({"where": "now", "units": want}, event)

    def front_open(self):
        """May vehicles be in front of the aircraft? Only while it cannot roll: parking brake set and engines off."""
        return self.stopped and self.still > 3 and bool(self.ac["brake"]) and not self.ac["engines"]

    def in_front(self, q, far=120.0):
        """Is the point (forward, right) ahead of the nose, where the aircraft would roll?"""
        c = self.craft
        return c.nose < q[0] < c.nose + far and abs(q[1]) < c.span / 2 + 8

    def in_way(self, q):
        """Ahead of the wing and within its span: the wing would hit it if the aircraft rolled. Beside the nose is only for those who have to be there."""
        c = self.craft
        return q[0] > c.nose - 2 or q[0] > c.wing_le - 2 and abs(q[1]) < c.span / 2 + 3

    def blocks(self, q):
        """Would the aircraft roll over the point (forward, right) before long? For those whom the pilot has put somewhere: they may stand further ahead of it."""
        return self.in_front(q) or self.in_way(q) and q[0] <= self.craft.nose and abs(q[1]) < self.craft.span / 2 + 8

    def front_zone(self, start, goal=None):
        """The ground in front of the aircraft that nobody may drive on, as a test for world points; None when the goal lies there (the salute).
        Whoever stands there now may leave: outwards, never along the nose. Also while the aircraft cannot roll nobody passes in front of it who
        has nothing to do there: it looks lost."""
        if not self.ac or not self.ac["ground"] or self.front_open() and self.in_front(self.l(start)):
            return None
        far = 60.0 if self.stopped and self.at_stand() else 120.0         # at a stand the terminal is there
        if goal is not None and self.in_front(self.l(goal), far):
            return None
        f0, r0 = self.l(start)
        if far > 100 and self.stopped:          # nor far ahead of it, unless that is where they are, or have to be
            far = max(far, min([400.0] + [f - self.craft.nose - 15 for f, r in ((f0, r0), self.l(goal) if goal is not None else (0, 1e9)) if self.in_front((f, r), 420)]))
        inside = self.in_front((f0, r0), far)
        s = math.copysign(1, r0 if abs(r0) > 4 or goal is None else self.l(goal)[1])

        def zone(p):
            q = self.l(p)
            return self.in_front(q, far) and not (inside and q[1] * s > r0 * s - 3 and q[0] > f0 - 6)
        return zone

    def replan(self, u):
        """The aircraft stopped, or turned, after this way was chosen, and it now leads across in front of the nose: another way, once for every place."""
        zone = self.front_zone(u.pos, u.path.pts[-1])
        key = (round(self.pos[0] / 5), round(self.pos[1] / 5), u.path.pts[-1])
        if zone is None or getattr(u, "asked", None) == key or not any(zone(u.path.at(u.s + d)) for d in range(3, 120, 5) if u.s + d < u.path.length):
            return
        u.asked = key
        if u.follow:
            self.start_follow(u, u.follow["k"])
        else:
            goal = u.goal
            self.send(u, u.path.pts[-1], getattr(u, "goal_hdg", u.hdg), u.label, u.done, getattr(u, "lead", 9.0), u.vmax)
            u.goal = goal and u.goal

    def at_stand(self):
        return self.airport.stand_at(self.pos) if self.airport else None

    @property
    def fleet(self):
        """Everybody who is not on the way home."""
        return [u for u in self.units if not u.leaving]

    @property
    def around(self):
        """Those who are here for the aircraft."""
        return [u for u in self.units if not u.leaving and not u.scene]

    def obstacles(self, me=None, aircraft=True):
        o = Obstacles()
        if aircraft and self.ac and self.ac["ground"]:
            o.aircraft(self.pos, self.hdg, self.craft)
        for e in self.fellows:
            if aircraft and e.ac and e.ac["ground"]:
                o.aircraft(e.pos, e.hdg, e.craft)
        for e in (self, *self.fellows):
            own = e.placed.planes()
            for p in e.strangers.planes():
                (o.aircraft_soft if p in own else o.aircraft)(p.obj.pos, p.obj.hdg, p.craft)
        for u in self.everybody():
            if u is me or u.hidden and not u.moving:     # still in the garage: only its place to park counts
                continue
            if u.stands:                    # a parked truck is long: two discs cover it better than one big one
                q = u.spec["len"] * 0.27
                for s in (-q, q):
                    o.disc(geo.step(u.pos, u.hdg, s), 3.0)
            elif u.goal and me is not None and u.task == "drive":
                o.disc(u.goal, 3.0)
                if u.v < 0.3 and geo.dist(u.pos, me.pos) < 20:          # held up right here
                    o.disc(u.pos, 3.4)
        for p, r in self.keep_off():
            o.disc(p, r)
        for e in (self, *self.fellows):
            for p, r in e.works.discs() + e.placed.discs() + e.closed.discs() + e.bags.discs():
                o.disc_soft(p, r)
        for p in response.parked(self):         # those of GSX that stand there
            o.disc(p, 3.8)
        return o

    def arrive(self, u, goal, hdg, label, done, lead=9.0, tries=3, missed=None, give=0.0):
        """Like send, but done only once it really stands there: a drive cut short (blocked too long) is tried again.
        missed: what to do when it still could not get there; else done anyway."""
        def check():
            if u.obj.dead or u.leaving:
                return
            if geo.dist(u.pos, goal) <= 6.0:
                done()
            elif tries > 0:
                self.after(1.0, lambda: self.arrive(u, goal, hdg, label, done, lead, tries - 1, missed, give))
            else:
                (missed or done)()
        self.send(u, goal, hdg, label, check, lead=lead, give=give)

    def open_ground(self):
        """The aircraft is on a runway or a taxiway, not between the stands: vehicles may cut across the grass. (may they, the stands to keep away from)"""
        key = (round(self.pos[0] / 20), round(self.pos[1] / 20))
        if getattr(self, "ground_known", (None,))[0] != (key, self.airport):
            near = [s.pos for s in self.airport.stands if geo.dist(s.pos, self.pos) < 550]
            self.ground_known = ((key, self.airport), (all(geo.dist(p, self.pos) > 110 for p in near), near))
        return self.ground_known[1]

    def send(self, u, goal, hdg, label, done=None, lead=9.0, vmax=None, strict=True, give=None):
        """Drive a unit to a pose by road. give: by how many degrees it may face another way there, rather than turn a circle first."""
        if u.asks and "send" in u.asks and (done is u.asks["held"] or geo.dist(goal, u.asks["send"][0]) < 1.0):          # it waits before a runway: still for the same
            new = u.asks["send"] if done is u.asks["held"] else (goal, hdg, label, done, lead, vmax, strict, give)
            if not u.moving and self.clock < u.asks["at"] + 10.0:
                u.asks["send"] = new
                return
            goal, hdg, label, done, lead, vmax, strict, give = new
        self.recall(u, bool(u.along) and geo.dist(goal, u.along) < 1)
        u.follow = u.evade = u.after_evade = None
        if u.fixed and geo.dist(goal, u.fixed) > 1:
            u.fixed = None
        if give is None and u.goal and geo.dist(u.goal, goal) < 0.5:       # on its way there already: as it was asked for then
            give, hdg = u.give, u.want if u.give else hdg
        u.give, u.want = give or 0.0, hdg
        if self.config["instant"]:          # no driving: there at once
            u.put(goal, hdg)
            u.goal_hdg, u.lead, u.label, u.done = hdg, lead, label, done
            self.finish(u)
            return
        if u.hidden or self.plans <= 0:     # still in the garage, or enough for this frame: it knows where to go, the way there comes when it is its turn
            u.drive([u.pos, goal], label, done, vmax)
            u.goal_hdg, u.lead, u.later = hdg, lead, (goal, hdg, lead, strict)
            return
        self.plans -= 1
        obs = self.obstacles(u)
        obs.nose, (obs.open, obs.stands) = u.spec["len"] * 0.42, self.open_ground()
        # its own goal area and wherever it stands now must not count as blocked by a neighbour's disc
        near = [(d, min(geo.dist(d, goal), geo.dist(d, u.pos)) - 0.5) for d in obs.discs]
        obs.discs = [(d[0], d[1], min(d[2], r)) for d, r in near if r > 1.0]        # smaller then, not gone: still no way straight through it
        avoid = None
        if self.ac and self.ac["ground"] and self.gs > 1:
            nose = self.w(60, 0)
            avoid = lambda q: 4.0 if geo.dist(q, nose) < 70 or self.in_front(self.l(q), 400) else 0.0    # don't cut across in front of a moving aircraft
        elif self.ac and self.ac["ground"] and self.l(goal)[0] < self.craft.nose:
            avoid = lambda q: 2.5 if self.in_front(self.l(q), 400) else 0.0      # stopped: still come from behind or the side, unless the place is in front
        front = self.front_zone(u.pos, goal)
        if front:
            obs.hot = front
        tip, wide = self.craft.nose, self.craft.span / 2 + 300
        if self.ac and self.ac["ground"] and max(self.l(goal)[0], self.l(u.pos)[0]) < tip:        # both behind the nose: no loop round ahead of it, not even far off to the side
            plain = avoid
            obs.shy = lambda q: 1.2 if tip < self.l(q)[0] < tip + 500 and abs(self.l(q)[1]) < wide else 0.0
            avoid = lambda q: max(plain(q) if plain else 0.0, obs.shy(q))
        if self.ac and self.ac["ground"] and self.ac["engines"] and self.gs <= 1:      # stopped, engines running: never through the blast or past an intake
            first = avoid
            avoid = lambda q: (first(q) if first else 0.0) + (3.0 if self.engine_zone(self.l(q), True) else 0.0)
            if not self.engine_zone(self.l(goal), True):
                blast = lambda q: self.engine_zone(self.l(q), True, 5.0) and geo.dist(q, u.pos) > 15 and geo.dist(q, goal) > 8       # it may stand there now
                obs.hot, obs.softer = (lambda q: front(q) or blast(q)) if front else blast, [front] if front else []      # no way round both: the blast before the nose
        rwy = self.mission and self.mission.get("rollout") and self.mission.get("runway")
        if rwy:                             # the aircraft rolls on it: not even along its edge, if there is another way
            calm = avoid
            avoid = lambda q: (calm(q) if calm else 0.0) + (10.0 if rwy.under(q, 12) else 0.0)
        zones = [z for z in (f.evac.zone(u.pos, goal) for f in (self, *self.fellows) if f.evac.on) if z]
        crowd = zones[0] if len(zones) == 1 else (lambda q: any(z(q) for z in zones)) if zones else None
        if crowd:                           # not over the slides or through the people; the front of the aircraft matters more if both is impossible
            other = obs.hot
            obs.hot, obs.softer = (lambda q: other(q) or crowd(q)) if other else crowd, [other] * bool(other) + obs.softer
        # the runway counts as an ordinary road only when that is where the aircraft is standing
        onto = 1.3 if self.ac and self.ac["ground"] and self.stopped and self.airport.on_runway(self.pos, 8) else None
        pts, over = self.way(u, goal, hdg, obs, lead=lead, avoid=avoid, strict=strict, runway=onto, give=u.give, back=self.may_reverse(u))
        if over:
            self.hold_short(u, pts, over, label, vmax, {"send": (goal, hdg, label, done, lead, vmax, strict, give), "leaving": bool(u.leaving)})
            u.pull = [obs.back, 0.0, 0.0] if obs.back else None
            return
        u.drive(pts, label, done, vmax)
        u.goal_hdg = obs.heading if u.give else hdg
        u.lead = lead
        u.pull = [obs.back, 0.0, 0.0] if obs.back else None

    def may_reverse(self, u):
        """Only who stands: not in the middle of a drive, and not once more where there was no room."""
        return u.kind != "stairs" and u.v < 0.3 and self.clock > u.forward and u.born + 4 < self.clock

    # ------------------------------------------------ tick
    def tick(self, ac, dt):
        """ac: lat lon hdg gs(kt) ground(bool) engines(bool) brake(bool)"""
        dt = max(0.0, min(0.6, dt))
        self.clock += dt
        self.plans, self.dodges = 1, 1
        self.ac = ac
        self.craft.moved, self.craft.edits = self.config["spots"].get(self.type_name(), {}), self.doors.table()
        self.locate(ac, dt)
        if self.airport:
            self.frame = self.airport.frame
        elif not self.afloat and not self.fires.flying() and not self.escort.flying and not self.launch.flying and not self.falling.flying and not self.missiles.flying and not self.floating.flying:
            self.frame = None
        elif not self.frame or math.hypot(*self.pos) > 50000:
            self.frame = geo.Frame(ac["lat"], ac["lon"])
        if self.frame:
            self.pos = self.frame.xy(ac["lat"], ac["lon"])
        if dt > 0:                          # pushed back: nobody follows that track, a new one begins afterwards
            rate = geo.turn(self.hdg, ac["hdg"]) / dt
            self.yaw += (max(-15, min(15, rate)) - self.yaw) * min(1.0, dt * 2)
        self.hdg = ac["hdg"]
        self.wind_to = (ac["wind"][0] + 180) % 360 if ac.get("wind") else self.wind_to
        if ac["ground"] and self.airport:
            if self.tug.backing:
                self.tug.broken = True
            elif self.tug.broken and self.gs > 0.5:
                self.trail.path, self.tug.broken = None, False
            if self.trail.path is None or self.gs > 0.5 and not self.tug.backing:
                self.trail.add(self.pos, self.hdg)
        self.still = self.still + dt if self.stopped else 0.0
        self.watch_ground(dt)
        self.watch_berth(dt)
        self.watch_touch()
        if self.was_air and ac["ground"]:
            self.landed()
        self.was_air = not ac["ground"]
        if self.still > 2 and self.clock > self.settled and ac.get("height") is not None and not self.medical and not self.evac.on:
            self.settled = self.clock + 2.0
            self.settle(ac)
        for t, fn in [x for x in self.later if x[0] <= self.clock]:
            self.later.remove((t, fn))
            fn()
        self.run_standby()
        self.run_mission()
        if self.clock - self.ordered > 1.0:
            self.ordered = self.clock
            self.order_convoy()
            self.run_asks()
        for u in list(self.units):
            if u.hidden and self.clock >= u.born and not any(geo.dist(x.pos, u.pos) < 9 for x in self.units if not x.hidden):
                u.hidden = False
            if u.later and u.path and not u.hidden and self.plans > 0:
                goal, hdg, lead, strict = u.later
                self.send(u, goal, hdg, u.label, u.done, lead, u.vmax, strict, u.give)
            if not u.hidden and not (u.later and u.path) and not self.tug.has(u):
                self.move(u, dt)
        self.tug.tick(dt)
        self.run_hoses(dt)
        self.lines.tick(dt)
        self.run_salute(dt)
        self.wet.tick(dt)
        self.run_medical(dt)
        self.run_things(dt)
        self.cabin.tick(dt)
        self.run_over(dt)
        self.fires.tick(dt)
        self.evac.tick(dt)
        self.rescue.tick(dt)
        self.escort.tick(dt)
        self.strangers.tick(dt)
        self.tarmac.tick(dt)
        self.works.tick(dt)
        self.placed.tick(dt)
        self.bags.tick(dt)
        self.closed.tick(dt)
        self.laser.tick(dt)
        self.launch.tick(dt)
        self.falling.tick(dt)
        self.missiles.tick(dt)
        self.crossing.tick(dt)
        self.floating.tick(dt)
        self.darkness.tick(dt)
        self.far.tick(dt)
        self.beached.tick(dt)
        self.tugfire.tick(dt)
        self.news.tick(dt)
        self.survey.tick(dt)
        self.jetway.tick()
        self.sweep_rwy.tick(dt)
        self.chatter.tick(dt)
        self.let_pass()
        response.tick(self,dt)
        for p in list(self.people):
            if getattr(p,"access",None):
                p.access.tick(dt)
            else:
                p.tick(dt)
                response.apply(p)
        self.people = [p for p in self.people if not p.obj.dead]
        self.extra = [o for o in self.extra if not o.dead]
        self.units = [u for u in self.units if not u.obj.dead]
        if self.mission and self.mission["phase"] == "leaving" and not self.units:
            self.mission = None
            self.note("All vehicles are back at base")
        elif self.mission and not self.units and self.mission["phase"] in ("onscene", "ready", "following"):
            self.mission = None

    def let_pass(self):
        """Crews on foot wait for a vehicle that drives past, instead of walking into its side. Who is in its way already walks on."""
        driving = [u for u in self.units if u.v > 1.0 and not u.hidden]
        for x in self.units:
            for p in x.crew:
                p.hold = False
                if not driving or not p.way or p.wait > 0:
                    continue
                at = p.obj.pos
                to = geo.lerp(at, p.way[0][:2], min(1.0, 1.2 / max(0.1, geo.dist(at, p.way[0][:2]))))
                for u in driving:
                    (f, r), (f2, r2), half = geo.to_local(u.pos, u.hdg, at), geo.to_local(u.pos, u.hdg, to), u.spec["len"] / 2
                    if -half - 0.5 < f2 < half + 1.0 + 2.2 * u.v and abs(r2) < 1.9 and not (abs(r) < 1.4 and f > half):
                        p.hold = True

    # ------------------------------------------------ driving
    def move(self, u, dt):
        o, was = u.obj, u.obj.pos
        if u.kind=="bus" and any(p.phase=="bus" and p.bus is u and getattr(p,"board_time",None) is not None
                                 and not p.obj.dead for p in self.evac.folk):
            u.v=o.speed=0.
            return
        if (self.gs > 0.8 or self.tug.starting) and self.ac["ground"] and u.creep is None and self.keep_clear(u, dt):
            return
        if u.creep is not None:
            left, sp = u.creep
            d = min(abs(left), sp * dt)
            o.pos = geo.step(o.pos, o.hdg, math.copysign(d, left))
            o.speed = math.copysign(sp, left)
            left -= math.copysign(d, left)
            u.creep = (left, sp)
            if abs(left) < 0.005:
                u.creep, o.speed = None, 0.0
                self.finish(u)
            return
        if u.path is None:
            o.speed = u.spin = 0.0
            return
        if u.pull and self.back_out(u, dt):
            return
        if u.back and self.make_room(u, dt):
            return
        if u.follow:
            self.track(u)
        if self.stopped and self.clock > getattr(u, "looked_front", -9.0) + 1.0 and self.plans > 0:
            u.looked_front = self.clock
            self.replan(u)
            if u.path is None:
                return
        a = 2.4
        left = max(0.0, u.limit - u.s)
        i = min(u.path.index(u.s), len(u.caps) - 1)
        want = min(u.vmax, u.caps[i], math.sqrt(2 * a * left))
        goal_d = u.path.length - u.s
        if not u.follow:
            want = min(want, 2.2 + goal_d * 0.35)       # easy does it on the last metres
            if self.ac["ground"]:                       # and anywhere close to the aircraft
                d = geo.dist(u.pos, self.pos) - self.craft.length / 2
                want = min(want, max(5.0, 7.0 + (d - 12) * 0.4))
        stop = self.ahead(u)
        # A nearby service vehicle actually intersecting the next part of our
        # route takes priority. Never send commands to another provider.
        crossing=False
        if self.service_status and self.service_sightings and not u.leaving and u.kind!="tug":
            d=response.in_way(self,u,left)
            if d is None:
                u.kept=0.
            else:
                if u.v<.5:
                    u.kept+=dt
                if u.kept>response.STILL and not u.follow and u.goal and u.kept_at!=u.goal:       # it is parked there: one try at a way around it
                    u.kept_at=u.goal
                    self.send(u,u.goal,u.goal_hdg,u.label,u.done,u.lead,u.vmax)
                    return
                # No way around: it does not wait for the whole service, somebody needs help.
                want=min(want,math.sqrt(2*a*max(0.,d-u.spec["len"]/2-2)) if u.kept<=response.PATIENCE else 2.5)
                crossing=d<=u.spec["len"]/2+2.5 and u.kept<=response.PATIENCE
        # One visible agent per actual hold. Leave a moving or occupied agent alone.
        if (crossing or stop is not None and stop<=7.5) and u.v<3:
            agent=min((p for x in self.units if x.kind=="ops" and not x.hidden for p in x.crew
                       if not p.prop and not p.way and p.wait<=0 and not p.obj.dead
                       and getattr(p,"driver",u) is u and p.obj.title=="MX Ops Agent"
                       and geo.dist(p.obj.pos,u.pos)<13),
                      key=lambda p:(not hasattr(p,"driver"),geo.dist(p.obj.pos,u.pos)),default=None)
            if agent:
                if not hasattr(agent,"signal_face"):
                    agent.signal_face=agent.face
                agent.driver=u
                agent.ack=self.clock+1.3
                agent.signalling=self.clock+max(.12,dt*1.5)
        if stop is not None:
            u.blocked += dt
            if u.blocked > 3 and not u.follow and u.goal and u.retry != u.goal and (any(x is not u and not x.hidden and x.stands and geo.dist(x.pos, u.pos) < 16 for x in self.units)
                                                                                        or self.stuck(u) and u.behind.path and u.path.length - u.s >= u.behind.path.length - u.behind.s):
                self.send(u, u.goal, u.goal_hdg, u.label, u.done, u.lead, u.vmax)        # parked in the way: one try at a way around it
                u.retry = u.goal
                return
            want = min(want, math.sqrt(2 * a * max(0.0, stop - 7.0)))
        else:
            u.blocked = 0.0
        if abs(geo.turn(o.hdg, u.path.pose(u.s, u.spec["len"] * 0.5)[1])) > 14:     # still turning into its way: slowly
            want = min(want, 2.4)
        if u.v < want:
            u.v = min(want, u.v + (4.5 if getattr(u, "brisk", False) else 2.2) * dt)
        else:
            u.v = max(want, u.v - 4.5 * dt)
        if u.v > 0 and self.clock > u.through and self.bump(u, u.v * dt):       # not into each other
            u.v, u.jam = 0.0, u.jam + dt
            queue = u.waits or any(x is not u and not x.hidden and x.waits and geo.dist(x.pos, u.pos) < (u.spec["len"] + x.spec["len"]) / 2 + 12 for x in self.units)
            if u.jam > (5 + 3 * (o.id % 3)) * (1 if self.stuck(u) else 4) and not queue and not self.back_off(u):          # hopelessly stuck, nose to nose: one after the other gets through. Never in a queue waiting for the aircraft
                u.jam, u.through, u.force = 0.0, self.clock + 9.0, self.clock + 9.0
        elif u.v > 1:
            u.jam = 0.0
        u.s = min(u.limit, u.s + u.v * dt) if u.limit > u.s else u.s
        p, h = u.path.pose(u.s, u.spec["len"] * 0.5)
        want = self.lane(u)
        most = (0.8 if self.clock < u.force + 3 else 0.45) * u.v * dt
        slide = max(-most, min(most, want - u.side))
        if slide:                               # not back into the lane while somebody is still beside it
            to = geo.step(p, h + 90, u.side + slide)
            if any(x is not u and not x.hidden and geo.dist(to, x.pos) < min(4.4, geo.dist(o.pos, x.pos)) for x in self.units):
                slide = 0.0
        u.side += slide
        o.pos = geo.step(p, h + 90, u.side)
        rest, last = u.path.length - u.s, h if u.told_hdg is None else u.told_hdg
        if u.follow or rest > 2.5:
            h = u.path.pose(u.s + u.v * 0.3, u.spec["len"] * 0.5)[1]        # the wheels are turned a moment before the bend
            h += math.degrees(math.atan2(slide, u.v * dt)) if u.v > 0.5 and dt > 0 else 0
        else:
            h = last
        self.steer(u, h, dt, u.v)
        if dt > 0:
            o.speed = ((o.pos[0] - was[0]) * math.sin(math.radians(o.hdg)) + (o.pos[1] - was[1]) * math.cos(math.radians(o.hdg))) / dt
        if u.follow:
            if left < 0.3:
                u.v = 0.0
        elif rest < 0.06:
            u.v = o.speed = 0.0
            if abs(geo.turn(o.hdg, last)) < 0.4:
                o.pos, o.hdg = u.path.pts[-1], last % 360
                u.path, u.side, u.spin = None, 0.0, 0.0
                self.finish(u)
            else:
                self.steer(u, last, dt, 1.5)        # hardly ever more than a few degrees

    def bump(self, u, d):
        """Would the next step bring it closer to somebody it nearly touches already?"""
        near = [x for x in self.everybody() if x is not u and not x.hidden and x.creep is None and abs(x.pos[0] - u.pos[0]) < 4.2 and abs(x.pos[1] - u.pos[1]) < 4.2]
        if not near:
            return False
        ahead = u.path.at(min(u.path.length, u.s + max(d, 0.3)))
        go = (ahead[0] - u.path.at(u.s)[0], ahead[1] - u.path.at(u.s)[1])
        hit = next((x for x in near if geo.dist(x.pos, u.pos) < 3.6 and (x.pos[0] - u.pos[0]) * go[0] + (x.pos[1] - u.pos[1]) * go[1] > 0), None)
        u.behind = hit or u.behind
        return hit is not None

    def stuck(self, u):
        """Is it held up by somebody parked, or by one who in turn waits for it? Then somebody has to squeeze past. In an ordinary queue nobody pushes."""
        x = u.behind
        for _ in range(8):
            if x is None or x.obj.dead:
                return False
            if x is u or x.stands:
                return True
            x = x.behind
        return True

    def back_off(self, u):
        """Several wait for each other: one of them reverses a few metres along the way it came, and the others go first. False when nobody has the room."""
        ring, x = [], u
        while x is not None and x not in ring:
            ring.append(x)
            x = x.behind
        if x is not u or len(ring) < 2:
            return False
        if any(x.back for x in ring):
            return True
        if any(not x.path or x.follow for x in ring):
            return False
        for a in sorted(ring, key=lambda x: x.s - x.path.length):           # the one with the longest way left makes room
            others = [x for x in self.units if x is not a and not x.hidden]
            ways = [x.path.at(x.s + d) for x in ring if x is not a for d in range(0, 26, 2) if x.s + d <= x.path.length]
            at = lambda d: geo.step(a.path.at(a.s - d), a.path.pose(a.s - d, 1.0)[1] + 90, a.side)
            for room in (6, 9, 12, 16):
                if a.s < room + 1 or any(geo.dist(at(room), x.pos) < 5.5 for x in others):
                    break
                if all(geo.dist(at(room), p) > 5.0 for p in ways):
                    a.back = [float(room), [x for x in ring if x is not a], self.clock + 25]
                    a.v = a.jam = a.blocked = 0.0
                    return True
        return False

    def back_out(self, u, dt):
        """Out of its place backwards, then off it goes. True while that is going on."""
        way, done, waited = u.pull
        o, whole = u.obj, (len(way) - 1) * 0.25
        if done >= whole:
            u.pull[2] = waited = waited + dt
            u.v = o.speed = u.spin = 0.0
            if waited > 0.7:                    # into first gear
                u.pull = None
            return waited <= 0.7
        rear, half = lambda s: geo.step(*way[min(len(way) - 1, int(s * 4))], -u.spec["len"] / 2), u.spec["len"] / 2
        now, then = rear(done), [rear(done + s) for s in (1.0, 2.5)]
        if self.clock > u.through and any(min(geo.dist(q, x.pos), *(geo.dist(q, e) for e in x.body)) < min(3.6, geo.dist(now, x.pos)) for q in then for x in self.units if x is not u and not x.hidden and geo.dist(x.pos, u.pos) < 24) \
                or any(geo.dist(p, q) < 2.6 for p in self.on_foot(u.pos, half + 8) for q in then):
            u.v, o.speed, u.pull[2] = 0.0, 0.0, waited + dt
            if waited > 9:                      # they stay there: forwards, then
                u.forward, u.pull = self.clock + 40, None
                if u.follow:
                    self.start_follow(u, u.follow["k"])
                elif u.goal:
                    self.send(u, u.goal, u.goal_hdg, u.label, u.done, u.lead, u.vmax)
                elif u.leaving:
                    self.leave(u, u.label, u.leaving == "away")
            return True
        u.v = min(2.4, u.v + 1.2 * dt, math.sqrt(2 * 1.5 * (whole - done)) + 0.2)
        done = u.pull[1] = min(whole, done + u.v * dt)
        i = min(len(way) - 2, int(done * 4))
        (p, h), (q, k), t = way[i], way[i + 1], done * 4 - i
        o.pos, o.hdg, o.speed = geo.lerp(p, q, t), (h + geo.turn(h, k) * t) % 360, -u.v
        if done >= whole:
            u.pull[2] = 0.0
        return True

    def make_room(self, u, dt):
        """Reverse, then wait for the others to go by. True while that is going on."""
        left, others, until = u.back
        o = u.obj
        u.v = o.speed = 0.0
        d = min(left, 1.8 * dt)
        p, h = u.path.pose(max(0.0, u.s - d), u.spec["len"] * 0.5)
        p = geo.step(p, h + 90, u.side)
        if left > 0.01 and not any(x is not u and not x.hidden and geo.dist(p, x.pos) < min(4.2, geo.dist(o.pos, x.pos)) for x in self.units):
            u.s, o.pos, u.back[0] = max(0.0, u.s - d), p, left - d
            self.steer(u, h, dt, 1.8)
            o.speed = -1.8
            return True
        u.back[0] = 0.0
        if self.clock < until and any(x.path and not x.obj.dead and geo.dist(x.pos, u.pos) < 16 for x in others):
            return True
        u.back = u.retry = u.behind = None
        return False

    def steer(self, u, want, dt, v):
        """Turn towards a heading: no faster than the wheels allow at this speed, and never with a jerk."""
        o = u.obj
        off = geo.turn(o.hdg, want)
        most = math.degrees(v / (u.spec["len"] * 0.5)) + 5.0
        rate = max(-most, min(most, off / 0.3))
        u.spin += max(-150 * dt, min(150 * dt, rate - u.spin))
        d = u.spin * dt
        o.hdg = (o.hdg + (off if d * off > 0 and abs(d) > abs(off) else d)) % 360

    def on_track(self, u):
        return bool(u.follow and self.along(u) >= u.follow["t0"])

    def lane(self, u):
        """Keep right on the taxiways; pull right off them for an aircraft coming the other way."""
        if self.clock < u.force + 3 and u.path.length - u.s > 5:          # squeezing past somebody: beside them, not through them
            near = [(geo.dist(x.pos, u.pos), geo.to_local(u.pos, u.hdg, x.pos)) for x in self.units if x is not u and not x.hidden and geo.dist(x.pos, u.pos) < 20]
            near = [q for d, q in sorted(near) if q[0] > -5 and abs(q[1] + u.side) < 5]
            for side in sorted((near[0][1] + u.side + 3.8, near[0][1] + u.side - 3.8), key=lambda s: abs(s - 0.8)) if near else ():
                if abs(side) < 6 and (not self.ac["ground"] or self.craft.clearance(self.l(geo.step(u.pos, u.hdg + 90, side - u.side))) > 3.5):
                    return side
        if self.on_track(u) or u.path.length - u.s < 24:
            return 0.0
        if self.ac["ground"] and self.gs > 0.8:
            f, r = self.l(u.pos)
            half = self.craft.span / 2
            if self.craft.tail - 8 < f < 240 and abs(r) < half + 9:
                facing = math.cos(math.radians(u.hdg - self.hdg))       # -1 head-on, +1 same way
                if abs(facing) > 0.6:
                    own = r * (1 if facing > 0 else -1) - u.side        # where the path itself lies, to the vehicle's right
                    return (half + 9) - own if own > -3 else -(half + 9) - own
            if self.craft.clearance((f, r)) < 25:
                return 0.0
        elif self.ac["ground"] and self.craft.clearance(self.l(u.pos)) < 25:
            return 0.0
        if any(x is not u and not x.moving and not x.hidden and geo.dist(x.pos, u.pos) < 18 for x in self.units):
            return 0.0                          # past parked vehicles exactly as planned
        return 2.2 if u.s > 12 or u.side else 0.0

    def finish(self, u):
        u.task, d, u.done, u.allowed = "idle", u.done, None, False
        if d:
            d()

    def sweep(self, until):
        """Where the aircraft will be over the next seconds: holding its turn, and straightening out."""
        out = []
        if self.tug.on:
            return self.tug.sweep(until)
        if 2 < self.gs < 25 and self.airport:       # and along the taxiway it is on
            if not self.onward or self.clock > self.onward[0] + 1.0:
                self.onward = (self.clock, Route(self.taxi_ahead(300), 5.0))
            way, tm = self.onward[1], 0.0
            while tm <= until and self.gs * tm < way.length - 6:
                q = way.at(self.gs * tm)
                out.append((tm, q, geo.heading(q, way.at(self.gs * tm + 5))))
                tm += 1.0
        for yaw in ((self.yaw, 0.0) if abs(self.yaw) > 0.7 else (0.0,)):
            p, h, tm = self.pos, self.hdg, 0.0
            while tm <= until:
                out.append((tm, p, h))
                h += yaw
                p = geo.step(p, h, self.gs)
                tm += 1.0
        return out

    def swept(self, way, p, after=0.0):
        """Smallest distance between a point and the aircraft from a moment on."""
        c, near = self.craft, 1e18
        reach, far = c.length + c.span, c.farthest()
        for tm, q, h in way:
            d = geo.dist(p, q) if tm >= after else 1e18
            if d < reach and d - far < near:                # from further away it cannot be nearer than what was found already
                near = min(near, c.clearance(geo.to_local(q, h, p)))
        return near if near < 1e18 else 99.0

    def keep_clear(self, u, dt):
        """Get out of the aircraft's way: a short bend forwards or backwards. True while that is going on."""
        o = u.obj
        if u.evade and self.clock > u.looked + 1.5:         # still a good idea?
            u.looked = self.clock
            p, h, half = u.pos, u.hdg, u.spec["len"] / 2
            if min(self.swept(self.sweep(14.0), geo.step(p, h, e)) for e in (-half, 0, half)) > 9.0:       # out of the way already
                u.evade, u.v, o.speed = None, 0.0, 0.0
                self.after(1.0, lambda: self.resume(u))
                return True
            sign, curve, left = u.evade
            for _ in range(int(left / 2.5)):
                h += math.degrees(curve) * 2.5 * sign
                p = geo.step(p, h, 2.5 * sign)
            if min(self.swept(self.sweep(14.0), geo.step(p, h, e), left / 6.0) for e in (-half, half)) < 3.0:
                u.evade = None
                u.looked = -1.0
        if u.evade is None:
            if self.clock < getattr(u, "looked", -1.0) + 0.4 or geo.dist(u.pos, self.pos) > 260:
                return False
            u.looked = self.clock
            half = u.spec["len"] / 2
            ends = [u.pos, geo.step(u.pos, u.hdg, half), geo.step(u.pos, u.hdg, -half)]
            way = self.sweep(5.0 if u.v > 2 else 14.0)
            if min(self.swept(way, p) for p in ends) > 9.0:
                return False
            if self.dodges <= 0:                            # one in one picture is enough: the next ones in the next picture, or everything would stand still for half a second
                u.looked = self.clock - 0.4
                return False
            self.dodges -= 1
            way = self.sweep(16.0)
            best = None
            for sign in (1, -1):
                for curve in (0.0, 1 / 18, -1 / 18, 1 / 9, -1 / 9):
                    p, h, low = u.pos, u.hdg, 99.0
                    for n in range(1, 22):
                        p = geo.step(p, h, 1.25 * sign)
                        h += math.degrees(curve) * 2.5 * sign
                        p = geo.step(p, h, 1.25 * sign)
                        tm = 1.0 + n * 2.5 / 6.0
                        now = [c for c in way if abs(c[0] - tm) <= 1.0]
                        low = min(low, self.swept(now, p))
                        if best and 48.0 + min(low, 4.0) * 6 + max(0.0, min(low, 8.0) - 4.0) * 3 - n * 0.25 <= best[0]:          # further on this way it can only get worse
                            break
                        if any(geo.dist(p, x.pos) < min(6.5, geo.dist(u.pos, x.pos)) for x in self.units if x is not u and not x.hidden):
                            break
                        rest = min(self.swept(way, geo.step(p, h, s), tm) for s in (-half, half))
                        score = min(rest, 12.0) * 4 + min(low, 4.0) * 6 + max(0.0, min(low, 8.0) - 4.0) * 3 - n * 0.25 - (8 if self.airport.on_runway(p, 10) else 0)
                        if best is None or score > best[0]:
                            best = (score, [sign, curve, n * 2.5])
            if best is None:
                return False
            u.after_evade = u.after_evade or (("follow", u.follow["k"]) if u.follow else
                                              ("go", u.goal, getattr(u, "goal_hdg", u.hdg), u.label, u.done) if u.path and u.goal else ("stay", u.label))
            u.evade, u.path, u.follow, u.v, u.side, u.spin, u.pull = best[1], None, None, 0.0, 0.0, 0.0, None
            u.label = "Letting the aircraft pass"
            self.recall(u)
        sign, curve, left = u.evade
        to = geo.step(u.pos, u.hdg, sign)
        if self.clock > u.through and any(geo.dist(to, x.pos) < min(4.5, geo.dist(u.pos, x.pos)) for x in self.units if x is not u and not x.hidden) and self.craft.clearance(self.l(u.pos)) > 6:
            u.v = o.speed = 0.0                 # somebody came along: wait for them, unless the aircraft is close
            u.jam += dt
            if u.jam > 6:
                u.jam, u.through = 0.0, self.clock + 9.0
            u.looked = min(u.looked, self.clock - 1.2)
            return True
        u.v = min(6.5, u.v + 5.0 * dt, math.sqrt(2 * 4.0 * left) + 0.3)
        d = min(left, u.v * dt)
        o.hdg = (o.hdg + math.degrees(curve) * d * sign) % 360
        o.pos, o.speed = geo.step(o.pos, o.hdg, d * sign), u.v * sign
        u.evade[2] -= d
        if u.evade[2] < 0.05:
            u.evade, u.v, o.speed = None, 0.0, 0.0
            self.after(2.0, lambda: self.resume(u))
        return True

    def resume(self, u):
        """Back to what it was doing, once the aircraft has gone by."""
        job = u.after_evade
        if not job or u.obj.dead or u.evade or u.path:
            return
        f, r = self.l(u.pos)
        if self.gs > 0.8 and f > self.craft.tail - 25 and math.hypot(f, r) < 200:
            self.after(1.0, lambda: self.resume(u))
            return
        u.after_evade = None
        if u.leaving:
            self.leave(u, job[1] if job[0] == "stay" else "Returning to base", u.leaving == "away")
        elif job[0] == "follow" and self.mission and self.mission["phase"] == "following":
            self.start_follow(u, job[1])
        elif job[0] == "go":
            self.send(u, job[1], job[2], job[3], job[4])
        elif job[0] == "stay":
            u.label = job[1]

    @staticmethod
    def queues(x, u):
        """Does x wait for the aircraft or for people, or behind somebody who does? Not if they only wait for each other in a ring: that would never end (2026-12-27)."""
        seen = {id(u)}
        while x is not None and x.waits == "queue":
            if id(x) in seen:
                return False
            seen.add(id(x))
            x = x.behind
        return bool(x is not None and x.waits and id(x) not in seen)

    def ahead(self, u):
        """Metres to something in the way, or None."""
        if u.blocked > (5 + 2 * (u.obj.id % 4)) * (1 if self.stuck(u) else 4) and not u.waits:     # each waits a different time, so one of two goes first; never in a queue for the aircraft
            if not self.back_off(u):
                u.force = self.clock + 5.0
            u.blocked = 0.0
        u.waits = u.behind = None
        look = 9 + u.v * u.v / 4.5
        others = [x for x in self.everybody() if x is not u and not x.hidden and geo.dist(x.pos, u.pos) < look + 14]
        far = 30 + self.gs * 9              # metres ahead of a moving aircraft that have to stay free: about nine seconds
        plane = self.ac["ground"] and geo.dist(u.pos, self.pos) < look + 70 + far and self.gs > 0.8
        inside = plane and self.in_front(self.l(u.pos), far)
        crowd = self.on_foot(u.pos, look + 14)
        walking = [p.obj.pos for x in self.units for p in x.crew if p.way and not p.hold and not p.prop and p.wait <= 0 and abs(p.obj.pos[0] - u.pos[0]) < look + 9 and abs(p.obj.pos[1] - u.pos[1]) < look + 9]      # crews on foot: who is ahead of it already does not wait for it
        if not others and not plane and not crowd and not walking:
            return None
        d = 3.0
        while d < look:
            if u.s + d > u.path.length + 2:
                break
            p = mid = u.path.at(u.s + d)
            if abs(u.side) > 0.1:
                p = geo.step(p, geo.heading(u.path.at(u.s + d - 1), u.path.at(u.s + d + 1)) + 90, u.side)
            if any(geo.dist(q, p) < 1.9 for q in walking):
                u.waits = "people"
                return d
            if any(geo.dist(q, p) < 2.6 or p is not mid and geo.seg_point(q, p, mid)[0] < 2.6 for q in crowd):       # people first, also where it swings back to its road
                u.waits = "people"
                if u.blocked > 8:
                    self.evac.aside(u)
                if u.blocked > 5 and u.goal and not u.follow and self.clock > getattr(u, "around_them", -99.0) + 15 and self.plans > 0:       # they stay there: another way
                    u.around_them = self.clock
                    self.after(0.0, lambda: u.path and not u.obj.dead and self.send(u, u.goal, u.goal_hdg, u.label, u.done, u.lead, u.vmax))
                return d
            for x in others:
                if u.follow and x.follow and x in self.units and self.along(x) > self.along(u):
                    if geo.dist(x.pos, p) < 3.4:        # the convoy queues, it never pushes through
                        u.behind = x
                        return d
                    continue
                if self.clock > u.force and (geo.dist(x.pos, p) < (3.4 if x.moving else 2.8) or x.moving and geo.seg_point(p, *x.body)[0] < 2.5):         # a moving one: all of its length
                    u.waits, u.behind = "queue" if self.queues(x, u) else None, x          # behind one that waits for the aircraft
                    return d
            if plane and (self.craft.clearance(self.l(p)) < 9 and self.craft.clearance(self.l(u.pos)) > 4 or not inside and self.in_front(self.l(p), far)):
                u.waits = "plane"
                return d
            d += 2.5
        return None

    def track(self, u):
        """Convoy: extend the path with the aircraft's fresh track and hold the right distance behind it."""
        t, f = self.trail.path, u.follow
        if f["trail"] is not t:
            self.start_follow(u, f["k"])
            return
        n = len(t.pts)
        if n > f["n"]:
            u.path.extend(t.pts[f["n"]:])
            f["n"] = n
            if len(u.path.pts) - len(u.caps) > 0:
                tail = len(u.caps)
                start = max(0, tail - 14)
                part = Route.__new__(Route)
                part.pts, part.s = u.path.pts[start:], u.path.s[start:]
                u.caps = u.caps[:start] + caps(part)
        u.limit = min(u.path.length, f["s0"] + (t.length - self.gap(f["k"])) - f["t0"])
        near = geo.dist(u.pos, self.pos) < 160
        u.vmax = max(6.0, self.gs + 5) if near else u.spec["vmax"]

    def along(self, u):
        """How far along the aircraft's track a convoy member is (negative while still on its way there)."""
        return u.s - u.follow["s0"] + u.follow["t0"]

    def order_convoy(self):
        """Places go to whoever is furthest along, so nobody has to overtake; stragglers look for a shorter way."""
        team = sorted((u for u in self.units if u.follow), key=self.along, reverse=True)
        for k, u in enumerate(team):
            u.follow["k"] = k
        late = [u for u in team if u.limit - u.s > 260 and self.clock - u.follow["at"] > 12]
        if late:
            u = max(late, key=lambda u: self.clock - u.follow["at"])
            old, over, told = (u.path, u.s, u.limit, u.caps, u.follow, u.v, u.side), self.over_runway(u), u.told
            u.told = self.clock                 # not a word about a way it may not take after all
            self.start_follow(u, u.follow["k"])
            if not u.follow or (u.follow["s0"] > 0.85 * (old[2] - old[1]) or not over and self.over_runway(u)):      # no better, or only over another runway: stay on the old path
                u.asks, u.pull, u.task, u.done = None, None, "follow", None
                u.path, u.s, u.limit, u.caps, u.follow, u.v, u.side = old
            u.follow["at"], u.told = self.clock, told

    def gap(self, k):
        """Metres behind the aircraft's middle for number k of the convoy: what the pilot chose, but never in the jet blast."""
        blast = max((self.blast(True) - f for f, _, _ in self.craft.engines), default=0.0) + 5 if self.ac and self.ac["engines"] else 0.0
        return max(-self.craft.tail + self.config["gap"], blast) + 16.5 * k

    def start_follow(self, u, k):
        self.recall(u)
        u.follow = u.after_evade = None
        t = self.trail.path
        if not t:
            return
        t0 = max(0.0, t.length - self.gap(k))
        j = max(1, min(t.index(t0), len(t.pts) - 1))
        goal, hdg, pull = t.pts[j], geo.heading(t.pts[j - 1], t.pts[j]), None
        if self.config["instant"] and u.hidden:         # appears in its place in the convoy, and drives from there
            u.put(t.at(t.length - self.gap(k)), hdg)
        on = min((geo.dist(u.pos, p), i) for i, p in enumerate(t.pts))
        if on[0] < 6 and on[1] <= j and abs(geo.turn(u.hdg, geo.heading(t.pts[max(0, on[1] - 1)], t.pts[max(1, on[1])]))) < 50:
            pts = [u.pos] + t.pts[on[1] + 1: j + 1]          # already on the track: just carry on along it
            if len(pts) < 2:
                pts = [u.pos, geo.step(u.pos, u.hdg, 0.5)]
        else:
            obs = self.obstacles(u)
            obs.nose, obs.hot = u.spec["len"] * 0.42, self.front_zone(u.pos)
            parked, obs.discs = obs.discs, []
            avoid = None
            if self.gs > 1:                     # not along the way the aircraft is about to take
                way = [q for q in Route(self.taxi_ahead(400), 25.0).pts if self.l(q)[0] > 0]
                if way:
                    x0, x1 = min(a[0] for a in way) - 30, max(a[0] for a in way) + 30
                    y0, y1 = min(a[1] for a in way) - 30, max(a[1] for a in way) + 30
                    avoid = lambda q: 3.0 if x0 < q[0] < x1 and y0 < q[1] < y1 and any(abs(q[0] - a[0]) < 30 and abs(q[1] - a[1]) < 30 for a in way) else 0.0
            self.plans -= 1
            onto = 1.4 if self.airport.on_runway(goal, 8) else None         # the runway is only a way to go if the aircraft is on it
            pts, over = self.way(u, goal, hdg, obs, lead=6.0, avoid=avoid, runway=onto, back=self.may_reverse(u))
            if over:
                self.hold_short(u, pts, over, "Following the aircraft", None, {"follow": k})
                u.pull = [obs.back, 0.0, 0.0] if obs.back else None
                return
            if obs.back:
                obs.discs = [d for d in parked if geo.dist(d, u.pos) > 1]
                pull = [obs.back, 0.0, 0.0] if room_behind(obs.back, obs) else None
                if pull is None:
                    pts, over = self.way(u, goal, hdg, obs, lead=6.0, avoid=avoid, runway=onto)
                    if over:
                        return self.hold_short(u, pts, over, "Following the aircraft", None, {"follow": k})
        u.drive(pts, "Following the aircraft")
        u.allowed = False
        u.pull = pull
        u.follow = {"k": k, "trail": t, "n": len(t.pts), "t0": t.s[j], "s0": u.path.length, "at": self.clock}
        u.path.extend(t.pts[j + 1:])
        u.caps = caps(u.path)
        u.task = "follow"

    # ------------------------------------------------ missions
    def dispatch(self, req, event=None, mine=False):
        """event: the number of the event they come for; they leave when it is over. mine: the pilot's own call from the panel,
        which replaces what an earlier event asked for on arrival, unless that event is still going on: then both come, and the panel says so."""
        if self.afloat:                         # nobody can drive there
            return self.rescue.call({}, event)
        if not self.ac or not self.airport:
            self.note("No airport with taxiways in range yet", "warn")
            return False
        where = req.get("where", "now")
        want, asked, room = {}, {}, MOST
        for k, v in (req.get("units") or {}).items():
            if k in KINDS and k not in ("stairs", "tug"):
                asked[k] = max(0, min(room, int(v)))
                room -= asked[k]
        want = self.fit(asked)
        if not any(want.values()) and not self.around and not (event and self.exposed()):
            self.note("Choose at least one vehicle", "warn")
            return False
        if mine and self.standby:
            ev = (self.standby_event or (None, False))[0]
            if ev is not None and ev == self.event:
                extra = {k: n for k, n in self.real(self.standby).items() if n > want.get(k, 0)}
                if extra:
                    want.update(extra)
                    self.note("Also coming, asked for by the event: " + ", ".join(f"{n} {KINDS[k]['name'].lower()}" for k, n in extra.items()))
            self.standby = None
        m = {"where": where, "phase": "armed", "want": want, "icao": self.airport.icao, "label": "", "event": event, "mine": mine, "since": self.clock, "asked": asked if self.fellows or self.part < 1 else None,
             "stop": req["stop"] if isinstance(req.get("stop"), bool) else None}
        was = self.mission
        if where == "now" and was and was.get("rollout") and self.ac["ground"]:         # called while it still rolls out: nobody drives onto the runway in front of it
            m.update(rollout=True, landed=True, runway=was["runway"], stop=mine or was.get("stop"))
        if where == "runway":
            r = self.airport.runway(req.get("runway")) or self.airport.landing_runway(self.pos, self.hdg)
            if not r:
                self.note("Choose the landing runway", "warn")
                return False
            m["runway"], m["label"] = r, f"Runway {r.name}"
            s = self.airport.stand(req.get("stand"))
            if s:                               # known as well: the way there, and who waits there
                m["stand"], m["split"] = s, bool(req.get("split"))
        elif where == "gate":
            s = self.airport.stand(req.get("stand")) or self.at_stand()
            if not s:
                self.note("Choose your arrival stand", "warn")
                return False
            m["stand"], m["label"] = s, s.name
        if where != "now" or not self.around:
            self.stop_water()                   # a new place: everybody moves. Only adding vehicles here: the water stays on
        self.mission = m
        return True

    def more(self, req):
        """A few more of some kinds, to where the others are: those stay as they are. Nobody there yet: a normal order."""
        add = {k: max(0, min(MOST, int(n))) for k, n in (req.get("units") or {}).items() if k in KINDS and k not in ("stairs", "tug")}
        add = {k: n for k, n in add.items() if n}
        m, team = self.mission, [u for u in self.around if u.kind not in ("stairs", "tug")]
        if not add:
            return False
        if self.afloat or not self.ac or not self.airport or not m or m["phase"] == "leaving" or not team and m["phase"] != "armed":
            return self.dispatch({**req, "units": add}, mine=True)
        if m["phase"] == "armed":               # they all wait until the aircraft is in range
            for k, n in add.items():
                m["want"][k] = m["want"].get(k, 0) + n
            m["want"] = self.fit(m["want"])
            return True
        have = {k: sum(u.kind == k for u in team) for k in set(self.real(add)) | set(add)}
        want = {k: have.get(k, 0) + n for k, n in self.real(add).items()}
        if m.get("asked"):
            m["asked"].update({k: max(n, m["asked"].get(k, 0)) for k, n in want.items()})
        new = self.ensure_units(want, not self.ac["ground"], m.get("event") or 0)
        for u in new:
            u.event = None                      # the pilot's own: they stay when an event is over
        if not new:
            return False
        if m["where"] == "runway" and not m.get("landed") and not self.parked_at:
            for u in new:
                u.post = "gate" if m.get("split") and not (u.spec.get("fire") or u.kind in ("ops", "command")) else None
            self.join(new, [u for u in new if not u.post], lambda n: self.hold_spots(m["runway"], n), f"To holding point, runway {m['runway'].name}", "At holding point")
            if any(u.post for u in new):
                self.join(new, [u for u in new if u.post], lambda n: self.stand_spots(m["stand"], n), f"To {m['stand'].name}", f"Waiting at {m['stand'].name}")
        elif m["where"] == "gate" and not self.parked_at and m["phase"] in ("deploying", "ready") and not (self.stopped and geo.dist(self.pos, m["stand"].pos) < 20):
            self.join(new, new, lambda n: self.stand_spots(m["stand"], n), f"To {m['stand'].name}", f"Waiting at {m['stand'].name}")
        else:
            self.station(new)
        if m["phase"] == "ready":
            m["phase"] = "deploying"
        return True

    def join(self, new, team, spots, label, ready):
        """They take the free places beside the others who wait there already."""
        there = [self.place_of(u) for u in self.around if u not in new]
        free = [q for q in spots(len(there) + len(team) + 1) if all(geo.dist(q[0], p) > 6 for p in there)]
        for u, (p, h) in zip(team, free):
            self.place(u, p, h, label, not self.ac["ground"], ready)

    def fit(self, asked):
        """What there is room for of what was asked for: fewer of each kind, but as long as possible some of every kind."""
        want, room = dict(asked), self.most(MOST)
        while sum(want.values()) > room:
            k = max(want, key=lambda k: (want[k], ORDER.index(k)))
            want[k] -= 1
        return want

    def remember(self):
        """Who is here now, before some of them go to another aircraft: to come back to that later."""
        m = self.mission
        if m and m.get("asked") is None and m["phase"] not in ("armed", "leaving", "salute"):
            m["asked"] = {}
            for u in self.around:
                if u.kind not in ("stairs", "tug"):
                    m["asked"][u.kind] = m["asked"].get(u.kind, 0) + 1

    def shared(self, part):
        """Another aircraft is looked after too, or one of them is finished: less for this one, or more again."""
        was, self.part = self.part, part
        m = self.mission
        if part < was:
            self.remember()
            busy = self.teams() | set(self.hoses.values()) | {u for u in self.units if self.evac.on and self.evac.fixed(u)} | {u for u, g in self.evac.loads.items() if g["n"]}
            free = [u for u in self.around if u not in busy and u.kind not in ("stairs", "tug")]
            over = sum(u.kind not in ("stairs", "tug") for u in self.fleet) - self.most(MOST)
            go = []
            while over > 0 and free:            # of whom there are most, the last to come
                kinds = [u.kind for u in free]
                k = max(set(kinds), key=lambda k: (kinds.count(k), ORDER.index(k)))
                go.append([u for u in free if u.kind == k][-1])
                free.remove(go[-1])
                over -= 1
            if go:
                self.note(f"{len(go)} vehicles leave for another aircraft" if len(go) > 1 else "A vehicle leaves for another aircraft")
                keep = m and dict(m)
                self.send_home(go)
                if keep:
                    self.mission = keep
        elif part > was and m and m.get("asked") and m["phase"] in ("following", "deploying", "ready", "onscene") and self.ac:
            new = self.ensure_units(self.fit(m["asked"]), not self.ac["ground"], m.get("event"), take=False)
            if new:
                self.note(f"{len(new)} more vehicles are free now, they come along" if len(new) > 1 else "One more vehicle is free now, it comes along")
                if m["where"] == "runway" and not m.get("landed") and not self.parked_at:
                    self.to_runway(m["runway"])
                elif m["where"] == "gate" and not self.parked_at and m["phase"] in ("deploying", "ready"):
                    self.to_stand(m["stand"])
                else:
                    self.station(new)

    def in_range(self):
        return self.ac["ground"] or math.hypot(*self.pos) < 17000

    def focus(self):
        """Roughly where the action will be."""
        m = self.mission
        if m["where"] == "runway":
            r = m["runway"]
            return geo.step(r.threshold, r.heading, r.length * 0.6)
        return m["stand"].pos if m["where"] == "gate" else self.pos

    def real(self, want):
        """The same help with the vehicles that there are."""
        out = {}
        for k, n in want.items():
            if self.wild and k in AT_AIRPORTS:
                continue
            k = SWAP.get(k, k) if k in self.missing or self.wild else k
            out[k] = min(self.most(MOST), out.get(k, 0) + n)
        return out

    def exposed(self):
        """Away from the stand or with the engines running: a fire truck and airport ops have to be there, whoever else comes."""
        return bool(self.ac and self.airport and (not self.ac["ground"] or self.ac["engines"] or not self.at_stand()))

    def with_least(self, want, here):
        want, kinds = dict(want), {u.kind for u in here}
        if not any(want.get(k) or k in kinds for k in ("crash", "engine")):
            want["engine" if "crash" in self.missing or self.wild else "crash"] = 1
        ops = SWAP["ops"] if "ops" in self.missing else "ops"
        if not want.get(ops) and ops not in kinds and not self.wild:
            want[ops] = 1
        return want

    def spare(self, kind, burns=False):
        """Vehicles of that kind that this aircraft can do without, for another one close by: with nothing to do here, or on their way home. Two fire trucks stay for each thing that burns, and
        nobody leaves during an evacuation. burns: the other one is on fire. That comes before an evacuation (user, 2026-12-26), so fire trucks leave one that does not burn itself."""
        burns = burns and bool(KINDS[kind].get("fire"))
        if self.evac.on and not self.evac.packing and not burns or self.salute:
            return []
        busy = self.teams() | set(self.hoses.values())
        free = [u for u in self.units if u.kind == kind and u.leaving in (None, "home") and not (u.hidden or u.obj.dead or u.scene or u.follow or u.jet or u.evade or u.creep or u.post or u.aboard or u.riders or u in busy or u.home)
                and not self.lines.busy(u) and not self.moves.needed(u, "line", None, self.evac.loads.get(u) if self.evac.on else None)]
        gone, here = [u for u in free if u.leaving], [u for u in free if not u.leaving]
        fire = bool(KINDS[kind].get("fire"))
        keep = 2 * sum(f.out is None for f in self.fires.all.values()) if fire else 0
        keep = max(keep, 1) if not burns and (fire or kind in ("ops", SWAP["ops"])) and self.around and self.exposed() else keep
        there = sum((bool(u.spec.get("fire")) if fire else u.kind == kind) and not u.hidden and geo.dist(u.pos, self.pos) < 150 for u in self.around)          # not those who are still on their way
        return gone + here[:max(0, there - keep)]

    def borrow(self, kind, at, take=True):
        """One that stands close by, at another aircraft that does not need it, instead of a new one from far away (user, 2026-12-26: a fire truck came from 1 km away although one stood next to
        him). Taken over with everything, or None."""
        burns = any(f.out is None for f in self.fires.all.values())
        best = min(((geo.dist(u.pos, at), k, f, u) for k, f in enumerate(self.fellows) for u in f.spare(kind, burns) if take or u.leaving), key=lambda q: q[:2], default=None)
        if not best or best[0] > 0.7 * geo.dist(self.base(at)[0], at):
            return None
        _, _, f, u = best
        if not u.leaving:
            f.remember()
        f.unhook(u)
        f.recall(u)
        f.units.remove(u)
        u.path = u.done = u.follow = u.later = u.leaving = u.fixed = u.after_evade = u.order = u.goal = u.along = u.pull = u.back = None
        u.v = u.obj.speed = 0.0
        self.units.append(u)
        self.note(f"{u.name} comes over from {getattr(f, 'name', None) or 'your aircraft'}")
        return u

    def ensure_units(self, want, instantly, event=0, least=True, scene=None, take=True):
        """Create missing vehicles at their base. Existing ones are kept and re-used, also those on their way home. Returns who is new.
        event: 0 = the event going on, if any; None = the pilot's own call. scene: they work there, not at the aircraft.
        take: those who only stand at another aircraft may be fetched from there too, not only those who go home from it."""
        want, most = self.real(want), self.most(MOST)
        mine = [u for u in self.fleet if (u.scene is scene if scene else not u.scene)]
        if least and self.exposed():
            asked, want = sum(want.values()), self.with_least(want, mine)
            most += sum(want.values()) - asked          # who has to be there comes on top
            if self.mission:
                self.mission["least"] = True
        if event is None:                   # the pilot's own now
            self.survey.called -= set(mine)
            for u in mine:
                u.event = None
        else:
            event = event or self.event
            for u in mine:
                if u.event is not None and event:
                    u.event = event         # the next event takes over who is still there
        new, base, fresh = [], None, 0
        for kind in ORDER:
            have = [u for u in mine if u.kind == kind]
            back = [u for u in self.units if u.kind == kind and u.leaving == "home" and not u.aboard and not u.riders and not u.obj.dead and u.creep is None and not (kind == "stairs" and u.obj.state)]
            for _ in range(len(have), want.get(kind, 0)):
                if kind != "stairs" and sum(x.kind not in ("stairs", "tug") and x.leaving != "home" and not x.obj.dead for x in self.units) >= most:
                    self.note(f"{self.most(MOST)} vehicles are here, no more can come" + (": the others are at another aircraft" if self.part < 1 else ""), "warn")
                    break
                if back:
                    u = min(back, key=lambda u: geo.dist(u.pos, self.pos))
                    back.remove(u)
                    u.path = u.done = u.follow = u.later = u.leaving = None
                    u.v, u.label = 0.0, "Called back"
                elif (u := getattr(self, "main", self).placed.take(kind, scene["at"] if scene else self.focus() if self.mission else self.pos)):          # one that the pilot has parked somewhere himself
                    taken = {x.num or 1 for x in self.units if x.kind == kind and not x.obj.dead}
                    u.num = next(n for n in range(1, 99) if n not in taken)
                    u.num = u.num if u.num > 1 or want.get(kind, 0) > 1 else 0
                    u.name, u.label, u.since = f"{u.spec['name']} {u.num}" if u.num else u.spec["name"], "Setting off", self.clock
                    self.units.append(u)
                elif self.fellows and kind != "stairs" and not instantly and (u := self.borrow(kind, scene["at"] if scene else self.focus() if self.mission else self.pos, take)):
                    taken = {x.num or 1 for x in self.units if x.kind == kind and x is not u and not x.obj.dead}
                    u.num = next(n for n in range(1, 99) if n not in taken)
                    u.num = u.num if u.num > 1 or want.get(kind, 0) > 1 else 0
                    u.name, u.label = f"{u.spec['name']} {u.num}" if u.num else u.spec["name"], "Coming over from the next aircraft"
                else:
                    spot = self.kit_spot() if kind == "stairs" else None        # stands beside the aircraft already
                    if base is None and not spot:
                        base = self.base(self.focus() if self.mission and not scene else self.pos)
                    taken = {u.num or 1 for u in self.units if u.kind == kind and not u.obj.dead}
                    num = next(n for n in range(1, 99) if n not in taken)
                    u = Unit(kind, num if num > 1 or want.get(kind, 0) > 1 else 0, *(spot or base), self.model(kind, num))
                    u.home, u.since = spot, self.clock
                    if not instantly:                   # out of the garage one after the other
                        u.born, u.hidden = self.clock + (0.0 if spot or self.config["instant"] else 3.0 * fresh), True
                        fresh += not spot
                    self.units.append(u)
                u.event, u.scene, u.post = event, scene, None
                new.append(u)
                have.append(u)
        return new

    def model(self, kind, num=1):
        """What a vehicle of that kind looks like here."""
        title = NATIVE[kind] if kind in self.native else KINDS[kind]["title"]
        if kind in self.native:
            return title
        ac = self.ac or {}
        return regions.title(kind, title, self.config["region"], self.airport.icao if self.airport else "", ac.get("lat"), ac.get("lon"), self.config["livery"], num)

    def kit_spot(self):
        """Where the stairs stand when the aircraft is at a gate: with the other equipment, 25 to 60 metres from the door."""
        st, c, ap = self.at_stand(), self.craft, self.airport
        if not st or not self.stopped:
            return None
        f, r = (self.jobs[-1]["door"] if self.jobs else c.rear_door())[:2]
        s, w = (-1 if r < 0 else 1), c.width / 2
        foot = s * (w + 15)
        keep = [self.w(f - 9.5, foot + 5 * s), self.w(f, s * (w + 11)), self.w(f + 6.5, foot + 5 * s)]          # the vehicle that comes, and the way to the door
        others = [x for x in ap.stands if x is not st and geo.dist(x.pos, self.pos) < 130]
        roads = [(a, b) for a, b, kind, *_ in ap.lines if kind != 3 and geo.seg_point(self.pos, a, b)[0] < c.length + 40]
        used = [u.goal if u.moving and u.goal else u.pos for u in self.units if not u.hidden]
        best = None
        for lon in range(int(c.tail - 14), int(c.nose - 8), 4):
            for lat in range(int(w + 9), int(max(w + 24, c.span / 2 + 14)), 4):
                for side in (-1, 1):
                    q = (lon, side * lat)
                    d = geo.dist(q, (f, r))
                    if not 24 <= d <= 60 or c.clearance(q) < 5 or self.engine_zone(q):
                        continue
                    p = self.w(*q)
                    if any(geo.dist(p, k) < 12 for k in keep) or any(geo.dist(p, k) < 9 for k in used) or any(geo.dist(p, x.pos) < max(13.0, x.radius * 0.8) for x in others) \
                            or any(geo.seg_point(p, a, b)[0] < 8 for a, b in roads) or ap.on_runway(p, 40):
                        continue
                    cost = abs(d - 32) + (14 if side != s else 0) + (6 if lon < c.tail else 0) + (12 if lon > c.wing_te - 3 and r * f < 0 else 0)
                    if best is None or cost < best[0]:
                        best = (cost, p, (self.hdg - 90 * side) % 360)
        return best[1:] if best else None

    # ------------------------------------------------ runways: nobody drives onto one while the aircraft is somewhere else (user, 2026-12-27)
    def keeps_off(self, u):
        ap = self.airport
        return bool(ap and ap.runways and not self.wild and not self.afloat and not (self.ac and self.ac["ground"] and self.on_rwy()) and not ap.on_runway(u.pos))

    def way(self, u, goal, hdg, obs, **how):
        """The way there, round the runways if there is one. (points, None), or (points, (runway, metres until there)): there is no other way, and nobody has allowed it."""
        ap = self.airport
        if not self.keeps_off(u):
            return plan(ap, u.pos, u.hdg, goal, hdg, obs, **how), None
        hot, softer = obs.hot, list(obs.softer)
        obs.lanes = [r for r in ap.strips() if min(geo.seg_point(q, r.threshold, geo.step(r.threshold, r.heading, r.length))[0] for q in (u.pos, goal)) < 700]
        pts = plan(ap, u.pos, u.hdg, goal, hdg, obs, shut=ap.lanes(), **how)
        if not ap.crossed(pts):
            return pts, None
        obs.lanes, obs.hot, obs.softer = [], hot, softer
        pts = plan(ap, u.pos, u.hdg, goal, hdg, obs, **how)
        return pts, None if u.allowed else ap.crossed(pts)

    def hold_short(self, u, pts, over, label, vmax, then):
        """As far as the runway, and there it waits for the pilot's word. then: how it goes on, see allow()."""
        r, far = over
        name = self.airport.strip_name(r)
        far -= 25.0 + u.spec["len"] / 2 + 14.0 * sum(1 for x in self.units if x is not u and x.asks and "tug" not in x.asks and x.asks["runway"] == name)
        cut, s = [pts[0]], 0.0
        for q in geo.resample(pts, 2.0)[1:]:
            s += geo.dist(cut[-1], q)
            if s > far:
                break
            cut.append(q)
        if len(cut) < 2:
            cut = [u.pos, geo.step(u.pos, u.hdg, 0.5)]

        def held():
            u.label = f"Holding short of {name}"
        u.drive(cut, label, held, vmax)
        u.goal_hdg, u.lead = geo.heading(cut[-2], cut[-1]), 0.5
        u.asks = {"runway": name, "held": held, "at": self.clock, **then}
        if self.clock > u.told + 90.0:
            self.note(f"{u.name} can only get there over runway {name}. Allow it, or it waits", "warn")
        u.told = self.clock

    def allow(self, id_=None, kind=None):
        """The pilot lets them onto the runway: one of them, those of a kind, or all who ask."""
        l = [u for u in self.units if u.asks and (id_ is None or u.obj.id == id_) and (kind is None or u.kind == kind)]
        for u in l:
            a, u.asks, u.allowed = u.asks, None, True
            if "tug" in a:                      # it is moving the aircraft
                u.allowed = False
                self.tug.cleared.add(a["runway"])
            elif "follow" in a:
                self.start_follow(u, a["follow"])
            else:
                self.send(u, *a["send"])
                if a["leaving"]:
                    u.goal = None
        return bool(l)

    def run_asks(self):
        """Once a second: the aircraft is on the runway itself now, so they may come; and whoever wanted to follow it looks whether there is another way by now."""
        if not any(u.asks for u in self.units):
            return
        if self.ac["ground"] and self.on_rwy():
            for u in [u for u in self.units if u.asks and "tug" not in u.asks]:
                self.allow(u.obj.id)
        for u in self.units:
            if u.asks and "follow" in u.asks and self.clock > u.asks["at"] + 10.0 and self.plans > 0:
                self.start_follow(u, u.asks["follow"])

    def base(self, p, far=None):
        """Where vehicles come from and go back to: far enough away, and not in front of the cockpit windows. far: this one is never far, such as a tug, which waits on the apron (user, 2026-12-26)."""
        hidden, near, far = None, bool(far), far or self.config["away"]
        parked = list(strangers.real(self)) if near else []
        close = min(350, far * 0.7)
        if self.ac["ground"]:
            def hidden(q):
                d, a = geo.dist(q, self.pos), abs(geo.turn(self.hdg, geo.heading(self.pos, q)))
                return (2000 if d < close or any(geo.dist(q, r) < half + 8.0 for r, half in parked) else 0) + 900 * max(0.0, 1 - d / 1800) * (1.0 if a < 75 else 0.5 if a < 115 else 0.1)
        return self.airport.depot(p, hidden, far)

    def run_mission(self):
        m = self.mission
        if not m:
            return
        if m["phase"] == "armed":
            if not self.in_range():
                return
            there = [u for u in self.around if not u.scene and not u.leaving]
            new = self.ensure_units(m["want"], not self.ac["ground"], m.get("event"))
            m["phase"] = "deploying"
            if m["where"] == "now" and there and self.ac["ground"]:      # more of a kind: only the new ones take their places, the others stay
                if new:
                    self.station(new)
                else:
                    if not m.get("rollout"):
                        m["phase"] = "onscene" if self.stopped else "following"
                    self.note("They are all there already")
                return
            if m["where"] == "runway":
                if m.get("split"):              # ambulances and police wait at the gate
                    for u in self.by_need():
                        u.post = None if u.spec.get("fire") or u.kind in ("ops", "command") else "gate"
                    self.to_stand(m["stand"], [u for u in self.by_need() if u.post])
                self.to_runway(m["runway"], [u for u in self.by_need() if not u.post])
            elif m["where"] == "gate":
                self.to_stand(m["stand"])
            elif self.gs > 1.2 or self.still < 1:
                r = self.on_rwy()
                if r:                           # rolling on a runway: beside it first
                    r = self.airport.landing_runway(self.pos, self.hdg) or r
                    m.update(rollout=True, landed=True, runway=r, stop=True if m.get("mine") else m.get("stop"))
                    self.to_runway(r)
                    self.after(1.5, self.chase)
                else:
                    self.follow_all()
            else:
                self.form_up()
            return
        if m["phase"] in ("deploying", "following", "ready", "onscene") and not m.get("least") and self.exposed() and self.around:
            new = self.ensure_units({}, False, m.get("event"))
            if new:
                self.note("A fire truck comes along" if self.wild else "A fire truck and airport ops come along while the engines run")
                self.station(new)
        if m["phase"] == "deploying" and not any(u.moving for u in self.around):
            m["phase"] = "ready"
        if (m["where"] == "gate" and m["phase"] in ("deploying", "ready") or m["phase"] == "following" and any(u.post for u in self.around)) and self.still > 6 and geo.dist(self.pos, m["stand"].pos) < 30 \
                and (self.ac["brake"] or not self.ac["engines"]):
            self.note("Aircraft on stand, crews moving in")
            self.form_up()
        if m["phase"] == "following" and not self.tug.on and self.config["autoform"] and self.still > 5 and (self.ac["brake"] or not self.ac["engines"]):
            self.note("Aircraft stopped with the parking brake set, crews moving in")
            self.form_up()
        if m["phase"] in ("following", "deploying", "ready") and m.get("landed") and self.still > 4 and self.on_rwy() and self.really_stopped(m):
            self.note("Aircraft stopped on the runway, crews entering")
            m["rollout"] = False
            self.form_up()
        running = bool(self.ac["engines"])
        if m["phase"] == "onscene" and m.get("engines") is not None and running and not m["engines"]:
            self.clear_engines()
        if m.get("engines") and not running:          # engines off now: the engineers waiting by their truck walk up
            for u in self.around:
                if u.jet:
                    self.deploy_crew(u)
                if u.kind in WALKERS and not u.moving:
                    for i, x in enumerate(p for p in u.crew if not p.prop and not p.obj.dead):
                        x.go([self.near_hull(x.obj.pos, -1 if i == 0 else 1)])
        m["engines"] = running
        free = self.front_open()
        if m["phase"] == "onscene" and m.get("open") and not free:         # brake released, or an engine started: the front has to be clear
            self.clear_front()
        m["open"] = free
        if m["phase"] == "onscene" and self.parked_at and geo.dist(self.pos, self.parked_at) > 4 and self.gs > 0.8 and not self.tug.on:
            self.note("Aircraft moving again, following")
            self.stop_water()
            self.follow_all()

    def landed(self):
        m = self.mission
        if m and m["where"] == "runway" and m["phase"] in ("deploying", "ready"):
            m["rollout"] = m["landed"] = True
            self.note("Touchdown, crews wait beside the runway")
            self.after(4, self.chase)

    def on_rwy(self):
        """The runway that the aircraft is on, or its tail still."""
        return self.airport and (self.airport.on_runway(self.pos, 8) or self.airport.on_runway(self.w(self.craft.tail, 0)))

    def stops(self, m):
        """Does the pilot plan to stop on the runway? The tick in the panel is for this landing, the settings page has what it begins with."""
        return self.config["runway_entry"] if m.get("stop") is None else m["stop"]

    def plan_stop(self, on):
        if self.mission and self.mission.get("runway"):
            self.mission["stop"] = bool(on)

    def really_stopped(self, m):
        """Standing on the runway after landing: do they come onto it? As planned: at once. Not planned: a short stop before turning off is none yet.
        A fire or an evacuation does not wait."""
        if self.stops(m) or self.evac.on or any(f.out is None and not f.at for f in self.fires.all.values()):
            return True
        return self.still > (5 if self.ac["brake"] or not self.ac["engines"] else 20)

    def chase(self):
        """After landing they wait beside the runway until the aircraft has left it, and follow then. If it stops on the runway, run_mission sends them."""
        m = self.mission
        if not m or not m.get("rollout"):
            return
        if not self.ac["ground"] or m["phase"] not in ("armed", "deploying", "ready"):         # in the air again, or they have something else to do
            m["rollout"] = False
            return
        if self.gs > 22 or m["phase"] == "armed" or self.on_rwy():
            self.after(1.5, self.chase)
            return
        m["rollout"], m["off"], m["off_at"] = False, self.clock, self.pos
        self.follow_all()

    def ask_on_arrival(self, units, event=None, all_runway=False):
        """Send help now, or keep it ready for the landing."""
        if self.ac and self.ac["ground"] and self.airport:
            self.standby = None
            return self.dispatch({"where": "now", "units": units}, event)
        self.standby, self.standby_event = dict(units), (event, all_runway)
        self.note("Services will meet you after landing")
        return True

    def run_standby(self):
        if self.afloat:
            if self.standby and self.stopped:
                self.standby = None
                self.rescue.call({}, (self.standby_event or (None, False))[0])
            return
        if not self.standby or not self.airport:
            return
        if self.mission and (self.mission["phase"] not in ("armed", "leaving") or self.mission.get("mine")):
            self.standby = None                 # something else was arranged in the meantime: the pilot's own call wins
            return
        if self.ac["ground"]:
            if self.gs < 20:
                units, self.standby = self.standby, None
                at = self.wait_at if self.wait_at.get("icao") == self.airport.icao else {}
                self.dispatch({"where": "now", "units": units, "stop": at.get("stop")}, self.standby_event[0])
                self.wait_at.pop("stop", None)          # that was for this landing
                if self.mission:
                    self.mission["landed"] = True
        elif self.ac.get("agl", 9999) < 4000 and math.hypot(*self.pos) < 16000:
            at = self.wait_at if self.wait_at.get("icao") == self.airport.icao else {}       # diverted: that answer was for another airport
            chosen, stand = self.airport.runway(at.get("runway")) if at.get("runway") else None, self.airport.stand(at.get("stand")) if at.get("stand") else None
            agl = self.ac.get("agl", 9999)
            if self.config["instant"] and agl > 1500:
                return                          # they appear in place: only once the landing is sure, at about 1500 ft
            r = self.airport.landing_runway(self.pos, self.hdg)
            # without a chosen runway, on final and lined up closely enough to tell parallel runways apart; still minutes to drive there
            lined = r and agl < 3000 and abs(geo.turn(self.hdg, r.heading)) < 12 and abs(r.local(self.pos)[1]) < 400
            if not (chosen or stand or lined):
                return
            units, self.standby = self.standby, None
            event, everybody = self.standby_event or (None, False)
            if stand and not chosen:
                self.dispatch({"where": "gate", "stand": stand.name, "units": units}, event)
            else:
                self.dispatch({"where": "runway", "runway": (chosen or r).name, "stand": stand.name if stand else None, "split": not everybody, "units": units, "stop": at.get("stop")}, event)
            self.wait_at.pop("stop", None)              # that was for this landing

    def follow_all(self):
        if not self.trail.path or not self.ac["ground"]:
            self.note("The aircraft has to be on the ground", "warn")
            return
        self.mission = self.mission or {"where": "now", "want": {}, "label": ""}
        self.mission["phase"] = "following"
        self.parked_at = None
        self.end_medical("The aircraft moved")
        self.moves.loose()                      # a place around the aircraft: it comes along when that moves on
        team = [u for u in self.around if u.kind != "stairs" and not u.post]
        behind = self.w(-60, 0)
        team.sort(key=lambda u: (ORDER.index(u.kind) // 3, geo.dist(u.pos, behind)))
        for k, u in enumerate(team):
            u.target = None
            self.after(0.8 * k, lambda u=u, k=k: self.join_convoy(u, k, self.clock))

    def join_convoy(self, u, k, since):
        """Pull out once the aircraft has gone by: never from a spot it is about to pass."""
        if u.obj.dead or u.leaving or not self.mission or self.mission["phase"] != "following" or u.follow:
            return
        if u.evade:
            self.after(0.7, lambda: self.join_convoy(u, k, since))
            return
        f, r = self.l(u.pos)
        ahead = f > self.craft.tail - 25
        if ahead and not u.hidden and (math.hypot(f, r) < 220 or self.airport.on_runway(self.pos, 45)) and self.gs > 0.5 and self.clock - since < 150:
            u.label = "Letting the aircraft pass"
            self.after(0.7, lambda: self.join_convoy(u, k, since))
            return
        t, m = self.trail.path, self.mission
        r = m.get("landed") and not m.get("came") and t and m.get("runway")
        if not r or r.under(u.pos, 8):
            self.start_follow(u, k)
            return
        wait = 0.7
        if not r.under(t.at(max(0.0, t.length - self.gap(k))), 8):          # its place behind the aircraft is off the runway: is the way there, too?
            old = {q: getattr(u, q) for q in ("path", "s", "limit", "caps", "follow", "v", "side", "done", "goal", "task", "vmax", "blocked", "creep", "later", "back", "pull")}
            self.start_follow(u, k)
            across = r.local(u.pos)[1] * r.local(self.pos)[1] < 0         # it waits on the other side: there is no way round
            clear = self.clock - m.get("off", self.clock) > (45 if across else 150) or geo.dist(self.pos, m.get("off_at", self.pos)) > 350       # it is not in the way any more
            if u.follow is None or clear or not self.over_runway(u):
                return                          # yes; or across it, now that the aircraft is well clear
            for q, v in old.items():
                setattr(u, q, v)
            wait = 4.0
        u.label = "Waiting beside the runway"
        self.after(wait, lambda: self.join_convoy(u, k, since))

    def over_runway(self, u):
        """Does the way to its place in the convoy lead over the runway that the aircraft landed on?"""
        m = self.mission or {}
        r = m.get("landed") and not m.get("came") and m.get("runway")
        return bool(r and u.follow and u.path and any(r.under(q) for q in geo.resample([u.path.at(max(0.0, u.s))] + [p for p, s in zip(u.path.pts, u.path.s) if u.s < s <= u.follow["s0"]], 8.0)))

    # --- holding points
    def to_runway(self, rwy, team=None):
        team = self.by_need() if team is None else team
        spots = self.hold_spots(rwy, len(team) + 1)
        air = not self.ac["ground"]
        for u, (p, h) in zip(team, spots):
            self.place(u, p, h, f"To holding point, runway {rwy.name}", air, "At holding point")

    def by_need(self):
        return sorted((u for u in self.around if u.kind != "stairs"), key=lambda u: ORDER.index(u.kind))

    def place(self, u, p, h, label, instantly, ready):
        """Put a unit at a waiting spot: driving if someone could be looking, directly if the aircraft is still in the air."""
        def there():
            u.label = ready
        if instantly:
            self.recall(u)
            u.put(p, h)
            there()
        else:
            self.send(u, p, h, label, there)

    def hold_spots(self, rwy, n):
        """Beside the holding points along the landing roll, off the taxiway so the exits stay open."""
        ap = self.airport

        def apart(p, h, q, g, room):
            """Do two big trucks standing there, one facing h and the other g, leave `room` metres between their middle lines?"""
            a, b = geo.step(p, h, 4.6), geo.step(p, h + 180, 4.6)
            c, d = geo.step(q, g, 4.6), geo.step(q, g + 180, 4.6)
            return min(geo.seg_point(x, *s)[0] for x, s in ((a, (c, d)), (b, (c, d)), (p, (c, d)), (c, (a, b)), (d, (a, b)), (q, (a, b)))) > room
        holds = ap.runway_holds(rwy)
        good = [x for x in holds if x[0] > rwy.length * 0.3] or holds
        goal = (self.mission or {}).get("stand")
        gates = [goal.pos] if goal else [s.pos for s in ap.stands if s.type in (8, 9, 10)] or [s.pos for s in ap.stands]
        home = 1 if 2 * sum(rwy.local(p)[1] > 0 for p in gates) > len(gates) else -1          # where the stands are: it leaves the runway on that side, and nobody has to cross
        if self.ac["ground"] and not goal and self.around:          # called now: on the side that they come from, nobody crosses in front of it
            home = 1 if rwy.local(self.around[0].pos)[1] > 0 else -1
        if sum(x[1] == home for x in good) > 1:
            good = [x for x in good if x[1] == home]
        if not good:        # small field without marked holding points: 60 m off the runway edge
            good = [(rwy.length * f, s, None, (rwy.heading + 90 * s) % 360) for f in (0.5, 0.8) for s in (1, -1)]
        picks = []
        for frac in (0.55, 0.85, 0.7, 0.4, 0.95):       # spread out: middle and far end first
            c = [x for x in good if x not in picks]
            if c:
                picks.append(min(c, key=lambda x: abs(x[0] - rwy.length * frac) + (0 if not picks or x[1] == picks[0][1] else 250)))
        wing = max(17.0, self.craft.span / 2) + 6
        out = []
        for a, side, i, away in picks:
            at = ap.nodes[i] if i is not None else geo.to_world(rwy.threshold, rwy.heading, a, side * (rwy.width / 2 + 60))
            face = (away + 180) % 360
            options = []
            for s in (1, -1):
                for k in range(3):
                    p = geo.to_world(at, away, 8 + 9.0 * k, s * wing)
                    others = [d for d, j in ap.near(p, 45, False) if geo.dist(ap.nodes[j], at) > 30]
                    options.append((s, p, min(others, default=45)))
            s = max((1, -1), key=lambda s: min(o[2] for o in options if o[0] == s))
            for _, p, _ in [o for o in options if o[0] == s]:
                if not ap.on_runway(p, 35) and all(apart(p, face - 35 * s, q, g, 3.9) for q, g in out):
                    out.append((p, (face - 35 * s) % 360))
        first = [out[i] for g in range(3) for i in range(g, len(out), 3)]      # one per holding point, then the second...
        rows = [(geo.step(geo.step(p, h + 180, 13.0 * back), h + 90, 5.5 * side), h) for back in range(1, 9) for side in (0, 1, -1, 2, -2) for p, h in first]
        for tight in (False, True):                 # a large team: rows behind the first ones
            for p, h in rows:
                if len(first) < n and all(apart(p, h, q, g, 3.3 if tight else 4.4) for q, g in first) and not ap.on_runway(p, 25):
                    first.append((p, h))
        return first[:n]

    # --- stand
    def to_stand(self, s, team=None):
        """Wait beside the stand, clear of the aircraft's way in: ahead of where its wings will be, and beyond the tips."""
        team = self.by_need() if team is None else team
        if geo.dist(self.pos, s.pos) < 20 and self.stopped:         # it is there already
            self.form_up()
            return
        for u, (p, h) in zip(team, self.stand_spots(s, len(team))):
            self.place(u, p, h, f"To {s.name}", not self.ac["ground"], f"Waiting at {s.name}")

    def stand_spots(self, s, n):
        """At least n places beside a stand."""
        c = self.craft
        half, side = c.span / 2, c.width / 2 + 7
        local = [(c.wing_le + 2, half + 7, 270), (c.wing_le - 10, half + 8, 290),
                 (c.wing_le + 2, -(half + 7), 90), (c.wing_le - 10, -(half + 8), 70), (c.wing_le - 22, half + 9, 290), (c.wing_le - 22, -(half + 9), 70),
                 (c.wing_le - 34, half + 10, 290), (c.wing_le - 34, -(half + 10), 70), (c.wing_le - 46, half + 11, 290), (c.wing_le - 46, -(half + 11), 70)]
        others = [x.pos for x in self.airport.stands if x is not s and geo.dist(x.pos, s.pos) < 120]
        spots = []
        for f, r, h in local:
            p = geo.to_world(s.pos, s.heading, f, r)
            if f < c.nose - 3 and all(geo.dist(p, q) > 9 for q in others) and all(geo.dist(p, q) > 7.5 for q, _ in spots):
                spots.append((p, (s.heading + h) % 360))
        if len(spots) < n:
            spots += self.more_spots(s, [p for p, _ in spots], n - len(spots))
        return spots

    def more_spots(self, s, used, n):
        """Parking places for a large team: the nearest free ground beside and behind the stand, off the taxiways and the neighbours' stands."""
        c, ap = self.craft, self.airport
        others = [x for x in ap.stands if x is not s and geo.dist(x.pos, s.pos) < 260]
        roads = [(a, b) for a, b, kind, *_ in ap.lines if kind != 3 and geo.seg_point(s.pos, a, b)[0] < 240]
        rows = []
        for f in range(int(c.wing_te - 2), int(c.tail - 170), -9):
            for r in range(int(c.span / 2 + 8), int(c.span / 2 + 130), 14):
                rows += [(math.hypot(f, r), f, r), (math.hypot(f, r), f, -r)]
        out = []
        for tight in (False, True):                 # the second time close to the neighbours and the taxiways is good enough
            for _, f, r in sorted(rows):
                if len(out) >= n:
                    return out
                p = geo.to_world(s.pos, s.heading, f, r)
                if any(geo.dist(p, q) < 8.8 for q in used) or ap.on_runway(p, 30) or any(geo.dist(p, x.pos) < (9.0 if tight else x.radius * 0.8 + 4) for x in others) \
                        or any(geo.seg_point(p, a, b)[0] < (4.0 if tight else 11.0) for a, b in roads):
                    continue
                used.append(p)
                out.append((p, (s.heading - math.copysign(90, r)) % 360))
        while len(out) < n:
            out.append((geo.to_world(s.pos, s.heading, c.tail - 180 - 9 * len(out), c.span / 2 + 12), s.heading))
        return out

    # --- around the stopped aircraft
    def places(self, kind, s):
        """Places on one side of the aircraft (s: -1 left, 1 right), the best first: (forward, right, heading relative to the aircraft)."""
        c = self.craft
        n, t, te, half, w = c.nose, c.tail, c.wing_te, c.span / 2, c.width / 2
        door = c.rear_door()[0]
        k = max(0.5, min(1.3, c.length / 40))
        ahead = n + max(20.0, 22 * k)           # in front: with room to spare, and only while the front is open
        aim = lambda f, r, tf: (f, r, math.degrees(math.atan2(-r, tf - f)))
        own = {"crash": [aim(ahead, 14 * k, n - 6), aim(te - 13 * k, half * 0.62 + 6, te), aim(t - 15 * k, 13, t + 4)],
               "ambulance": [(door - 4, w + 20, 160), (door + 6, w + 24, 160), (ahead, 24, 210)],
               "police": [(ahead + 10, 6, 90), (te - 5, half + 14, 0), (t - 27 * k, 9, 90)],
               "command": [(ahead, 22 * k + 4, 250), (te - 22, half + 8, 300), (t - 20, 22, 330)],
               "engineer": [(n - 4 * k, 12 * k + 4, 250), (te - 14, half * 0.7 + 8, 320), (ahead, 13 * k, 240)],
               "ops": [(ahead + 4, 13, 215), (te - 12, half + 10, 315), (t - 22, 20, 340)]}
        own["engine"] = own["crash"]
        own["tv"] = [(te - 10, half + 26, 0), (t - 24, half * 0.6 + 24, 0), (ahead + 8, 26 * k, 90)]
        own["hazmat"] = [(te - 16, half * 0.75 + 10, 318), (ahead + 4, 20 * k, 240), (t - 24, 16, 345)]
        out = own.get(kind, [(door - 12, w + 32, 0), (t - 30, 20, 0)]) + [(te - 8, half + 8, 300), (t - 16, 22, 330), (t - 26, 8, 0), (t - 26, 17, 0), (te - 22, half + 16, 300), (t - 40, 10, 0), (t - 40, 20, 0)]
        if self.at_stand():                     # the terminal is ahead of the nose, the jetway ahead of the left wing
            out = [x for x in out if x[0] < te - 2]
        return [(f, r * s, h * s) for f, r, h in out]

    def blast(self, running):
        if self.craft.length < 14:              # a propeller
            return 24 if running else 6
        k = max(0.6, min(1.4, self.craft.length / 40))
        return 45 + 25 * k if running else 10 + 5 * k

    def engine_zone(self, q, running=None, more=0.0):
        """Is the point (forward, right) too close to an engine: the intake ahead of it, the jet blast behind it?
        Engines running: the full danger areas. Stopped: a smaller distance still, they may be winding down and hot."""
        c = self.craft
        if not c.engines:
            return False
        running = self.ac.get("engines") if running is None and self.ac else running
        k = max(0.6, min(1.4, c.length / 40))
        intake, blast = (6 + 3 * k if running else 4 + k) * (0.75 if c.length < 14 else 1.0), self.blast(running)
        f, r = q
        for ef, er, _ in c.engines:
            if geo.dist((f, r), (ef, er)) < intake and f > ef - 2:                     # in front of and beside the intake
                return True
            if 0 < ef - f < blast + more and abs(r - er) < 4 + more + (ef - f) * 0.12:               # behind: a cone that widens
                return True
        return False

    def free(self, p, used, room=8.6):
        f, r = self.l(p)                       # the vehicle and its crew around it, not only its middle
        near = [(f + df, r + dr) for df, dr in ((0, 0), (6, 0), (-6, 0), (0, 5), (0, -5))]
        return self.craft.clearance((f, r)) > MARGIN + 0.6 and not any(self.engine_zone(q) for q in near) and all(k.clearance(geo.to_local(o, h, p)) >= 7 for o, h, k in self.neighbours()) and all(geo.dist(p, q) > room for q in used) \
            and all(geo.dist(p, q) > r + 4.5 for q, r in self.keep_off() + self.evac.paths())

    def clear_engines(self):
        """The engines started while vehicles stood near them: those in the way move to another place."""
        self.stand_back()
        busy = {u for u in self.hoses.values()} | self.teams()
        for u in self.around:
            if u in busy or u.moving or not self.engine_zone(self.l(u.pos)):
                continue
            if self.move_aside(u, "Away from the engines"):
                self.note(f"{u.name}: away from the engines")
            for x in u.crew:                    # its crew walk back to it first
                if not x.prop and not x.obj.dead and self.engine_zone(self.l(x.obj.pos)):
                    x.go([geo.to_world(u.pos, u.hdg, 0, 2.4)])

    def clear_front(self):
        """The brake was released or an engine started: whoever is in front of the aircraft, or where its wing would pass, goes to a side."""
        told, team = False, self.teams()
        for u in self.around:
            q = self.l(u.goal if u.moving and u.goal else u.pos)
            if u in team or u.kind == "stairs" or not self.in_way(q) or u.fixed and not self.blocks(q):
                continue
            t = next((t for t, x in self.hoses.items() if x is u), None)
            s = t and (self.hose_spot(u, t) or self.hose_spot(u, t, True))
            if s and geo.dist(s[0], u.pos) > 4:
                self.to_target(u, t, s)
            elif not t:
                self.move_aside(u, "Out of the way, to the side")
            told = told or u.moving
        if told:
            self.note("The aircraft may move: nobody stays in front of it")

    def place_of(self, x):
        return x.goal if x.moving and x.goal else x.pos

    def approach(self, u):
        """How far to the right (or left: negative) of the aircraft it comes in: where its way there first gets close."""
        near = self.craft.length / 2 + 45
        if geo.dist(u.pos, self.pos) < near + 60:
            return self.l(u.pos)[1]
        key = (round(u.pos[0] / 20), round(u.pos[1] / 20), round(self.pos[0] / 5), round(self.pos[1] / 5), round(self.hdg / 5), self.front_open())
        if self.came.get("key") != key:
            obs, to = self.obstacles(None), self.w(self.craft.tail - 30, 0)
            obs.discs, obs.hot = [], self.front_zone(u.pos)
            pts = geo.resample(plan(self.airport, u.pos, u.hdg, to, self.hdg, obs, avoid=lambda q: 2.5 if self.in_front(self.l(q), 400) else 0.0), 5.0)
            at = next((p for p in pts if geo.dist(p, self.pos) < near), to)
            self.came = {"key": key, "at": at, "right": self.l(at)[1]}
        return self.came["right"]

    def share_sides(self, team):
        """Left or right of the aircraft for everybody: as many on one side as on the other, the fire trucks among themselves too,
        and each one on the side it comes from as far as that goes. {unit: -1 or 1}"""
        here = [x for x in self.units if x not in team and not x.leaving and not x.scene and x.kind != "stairs"]
        lat = {u: self.approach(u) - (4 if u.kind == "ambulance" else 0) for u in team}         # the ambulance rather on the left, where the passengers' doors are
        out = {}

        def share(group, left, right):
            order, whole = sorted(group, key=lat.get), left + right + len(group)
            lo, hi = (max(0, min(len(group), x - left)) for x in (whole // 2, (whole + 1) // 2))
            for i, u in enumerate(order):
                out[u] = -1 if i < (hi if hi > lo and lat[order[lo]] < 0 else lo) else 1
        side = lambda x: self.l(self.place_of(x))[1] >= 0
        fire = [x for x in here if x.spec.get("fire")]
        share([u for u in team if u.spec.get("fire")], sum(not side(x) for x in fire), sum(map(side, fire)))
        share([u for u in team if not u.spec.get("fire")], sum(not side(x) for x in here) + sum(v < 0 for v in out.values()), sum(map(side, here)) + sum(v > 0 for v in out.values()))
        return out

    def spot_for(self, u, s, used, front):
        """A free place for it on side s, else on the other one. front: it may take one ahead of the nose."""
        far = self.news.spot(u) if u.kind == "tv" and not self.wild else None
        if far:
            return far
        closed = not self.front_open()
        for side in (s, -s):
            for f, r, h in self.places(u.kind, side):
                p = self.w(f, r)
                if (front or f <= self.craft.nose - 2) and not (closed and self.in_way((f, r))) and self.free(p, used):
                    return p, (self.hdg + h) % 360
            spot = self.ring_spot(used, side, 114 if u.spec.get("fire") and self.ac["engines"] else 90)
            if spot:
                return spot
        return None

    def move_aside(self, u, label, keep=()):
        """To another free place around the aircraft, on the side where it is; `keep`: points somebody else needs."""
        used = [self.place_of(x) for x in self.units if x is not u] + list(keep)
        spot = self.spot_for(u, 1 if self.l(u.pos)[1] >= 0 else -1, used, self.front_open() and self.l(u.pos)[0] > self.craft.nose - 2)
        if spot:
            self.send(u, spot[0], spot[1], label, lambda: self.on_scene(u), give=180.0)
        return spot

    def ring_spot(self, used, s, first=90):
        """The nearest free place on rings around the aircraft, on side s, beside it first (90 degrees from the nose) and then further behind."""
        for ring in range(0, 62, 6):
            for a in range(first, 178, 12):
                d = self.craft.length / 2 + 14 + ring
                f, r = math.cos(math.radians(a)) * d, s * math.sin(math.radians(a)) * d
                q = self.w(f, r)
                if not self.in_way((f, r)) and self.free(q, used):
                    return q, geo.heading(q, self.pos)
        return None

    def behind(self, q, target):
        """Engines running: is the point (forward, right) a good side to spray the target from? Behind the wing, so that no intake gets the water.
        Only the nose gear and the engines themselves cannot be reached from there."""
        return target == "gear_n" or target.startswith("eng") or q[0] < self.craft.wing_te - 2

    def spray_risk(self, q, target):
        """How much of the water from the point (forward, right) to the target, and of the spray that flies on behind it, gets into an engine that
        it is not meant for. 0: well clear of all of them."""
        c, risk = self.craft, 0.0
        to = c.targets()[target][1:3]
        end, k = geo.lerp(q, to, 1 + 5.0 / max(1.0, geo.dist(q, to))), max(0.6, min(1.4, c.length / 40))
        for i, ((_, r, _), pod) in enumerate(zip(c.engines, c.hull[3:])):
            if target != f"eng_{i + 1}":
                risk += max(0.0, 4.5 + 2 * k - geo.seg_point((max(p[0] for p in pod), r), q, end)[0]) * 8
                risk += 60 * any(geo.seg_cross(q, to, pod[j - 1], pod[j]) for j in range(len(pod)))
        return risk

    def stand_back(self):
        """The engines started while trucks spray: those close by, or not behind the aircraft, go on from a better place, and their crews get back in."""
        for t, u in list(self.hoses.items()):
            _, tf, tr, _ = self.craft.targets()[t]
            at = u.goal if u.moving and u.goal else u.pos
            q = self.l(at)
            if geo.dist(at, self.w(tf, tr)) < FAR - 8 or self.engine_zone(q, True) or not self.behind(q, t) or self.spray_risk(q, t) > 30:
                s = self.hose_spot(u, t) or self.hose_spot(u, t, True)
                if s and geo.dist(s[0], at) > 4:
                    self.note(f"{u.name}: " + ("further away" if self.behind(q, t) else "behind the aircraft") + ", the engines are running")
                    self.to_target(u, t, s)
                    continue
            for x in [x for x in u.crew if not x.prop and x not in self.lines.men() and self.engine_zone(self.l(x.way[-1][:2] if x.way else x.obj.pos), True)]:           # those with a hose bring it back first
                u.crew.remove(x)
                x.go([u.cab_point(geo.to_local(u.pos, u.hdg, x.obj.pos)[1], 0.22)], lambda x=x,u=u: access.enter(u,x,lambda:setattr(x.obj,"dead",True)))

    def station(self, new):
        """Vehicles that joined later take their places."""
        new = [u for u in new if u.kind != "stairs" and not u.scene]
        if not new or not self.mission:
            return
        if self.mission.get("rollout") and self.mission["phase"] in ("armed", "deploying", "ready"):
            return                              # they come with the others, once the aircraft has left the runway or stopped on it
        if self.mission["phase"] == "following" or not self.stopped:
            self.mission["phase"] = "following"
            k = sum(1 for u in self.units if u.follow)
            for i, u in enumerate(new):
                self.after(0.8 * i, lambda u=u, i=i: self.join_convoy(u, k + i, self.clock))
        else:
            self.form_up(only=new)

    def form_up(self, only=None):
        """Around the stopped aircraft: half of them left, half right, beside and behind it. In front of the nose only while the brake is set and
        the engines are off, and only those who come from ahead."""
        if not self.stopped:
            self.note("The aircraft has to be stopped", "warn")
            return
        self.mission = self.mission or {"where": "now", "want": {}, "label": ""}
        self.mission.update(phase="onscene", rollout=False, came=True)
        self.parked_at = self.pos
        busy = {u for u in self.hoses.values()} | self.teams()
        team = [u for u in self.by_need() if u not in busy and (not u.fixed if only is None else u in only)]
        used = [self.place_of(u) for u in (busy | {u for u in self.around if u.fixed} if only is None else [x for x in self.units if x not in team])] + [u.goal or u.pos for u in self.units if u.scene]
        sides = self.share_sides(team)
        goals = {}
        for u in team:
            u.post = None
            # still in the garage: its way there is not known yet and may well come round from behind, so not in front either
            spot = self.spot_for(u, sides[u], used, self.front_open() and not u.hidden and self.l(u.pos)[0] > self.craft.nose - 2)
            if spot is None:
                continue
            used.append(spot[0])
            goals[u] = spot[0]
            self.send(u, spot[0], spot[1], "Taking position", lambda u=u: self.on_scene(u), give=180.0)
        # one after the other, and nobody has to pass those who are there already: first those who have to go round to the other side, then who has furthest to go
        came = self.came.get("at") or self.w(self.craft.tail - 40, 0)
        late = [u for u in goals if u.hidden and u.born > self.clock - 0.5]
        for t, u in zip(sorted(u.born for u in late), sorted(late, key=lambda u: (self.approach(u) * sides[u] > 0, -geo.dist(came, goals[u])))):
            u.born = t

    def on_scene(self, u):
        u.label = "In position"
        self.deploy_crew(u)

    def deploy_crew(self, u):
        if u.kind == "tv":
            return self.news.deploy(u)
        if not self.config["crew"] or u.crew or u.kind not in WALKERS and sum(not p.prop for x in self.units for p in x.crew) >= 14:
            return
        who = {"crash": ("MX Firefighter",) * 2, "engine": ("MX Firefighter",) * 2, "police": ("MX Policeman",), "ambulance": ("MX Paramedic",),
               "command": ("MX Incident Commander",), **({"ops": ("MX Ops Agent",)} if u.scene and self.strangers.close(u.scene["at"], 12.0) else {}), "engineer": ("MX Engineer", "MX Engineer 2"), "hazmat": ("MX Hazmat Specialist",) * 2}.get(u.kind)
        if not who:
            return
        if self.survey.on and u in self.survey.vans:            # fewer than two are wanted
            who = who[:max(1, self.survey.quota(u))]
        self.get_out(u)
        ln = u.spec["len"] / 2
        pair = len(who) == 2 and u.obj.id % 2 and not u.scene       # they stand together and have a word, or each of them on his side
        for i, title in enumerate(who):
            side = -1 if i == 0 and len(who)>1 else 1
            door, other = (u.cab_point(s) for s in (side, -side))
            same = self.engine_zone(self.l(door)) and not self.engine_zone(self.l(other))          # both get out on the side away from an engine
            if same:
                side, door = -side, other
            spot = geo.to_world(u.pos, u.hdg, ln + (2.4, 3.1)[i], (-2.3, -0.9)[i]) if pair else geo.to_world(u.pos, u.hdg, ln + 2.5 + i, side * 2.4)
            if u.kind in WALKERS and not (self.ac and self.ac["engines"]):     # they walk up to the aircraft once its engines are off
                spot = self.near_hull(door, side)
            for q in (spot, geo.to_world(u.pos, u.hdg, -(ln + 2.5), side * 2.4), door):        # ahead of the vehicle, else behind it, else at its door
                if self.craft.clearance(self.l(q)) >= 2 and not self.engine_zone(self.l(q)) and not self.strangers.close(q, 1.2):
                    spot = q
                    break
            else:
                spot = door
            p = Person(self.somebody(title), door, u.hdg, speed=1.5)
            p.wait = (1.5 if "cab" in u.spec else 1.0) + 0.5 * i + 1.2 * same
            access.exit_vehicle(u,p,side)
            p.go(self.survey.past(door, [*self.lines.around(u, door, spot), spot]))
            look = geo.heading(spot, self.pos if not u.scene else u.scene["at"])         # at what goes on there, half turned to the other one
            p.face = (look + (geo.turn(look, u.hdg + (110 if i == 0 else -70)) * 0.45 if pair else self.rng.uniform(-28, 28))) % 360
            u.crew.append(p)
            self.people.append(p)
        self.equip(u)

    def equip(self, u):
        """What they put down next to them."""
        ln = u.spec["len"] / 2
        if u.kind in ("crash", "ambulance"):
            self.put(u, "MX Extinguisher" if u.kind == "crash" else "MX Medical Bag", ln + 2.2, -3.1, 20)
        if u.spec.get("fire"):
            self.put(u, "MX Work Light", ln + 1.0, 4.2, 0)

    def get_out(self, u, rear=True):
        """The cab doors open, a moment later its crew stand outside, and the doors close again; then the shutters or the rear doors open."""
        u.flag(CAB)
        self.after(1.5 if "cab" in u.spec else 1.0, lambda: u.crew and u.flag(OUTSIDE))
        self.after(4.0, lambda: not access.active(u) and u.flag(CAB, False))
        if rear and u.kind in ("engine", "hazmat", "engineer", "ambulance", "tv"):
            self.after(2.5, lambda: u.crew and not u.moving and u.flag(REAR))

    def rear_open(self, u):
        """It has stopped, and its people are outside already."""
        u.flag(OUTSIDE)
        if u.kind in ("engine", "hazmat", "engineer", "ambulance", "tv"):
            u.flag(REAR)

    def near_hull(self, p, side):
        """From p towards the aircraft, until three metres are left."""
        c = self.craft
        want = max(c.tail + 3, min(c.nose - 1.5, self.l(p)[0] + 1.6 * side))
        best, gap = p, c.clearance(self.l(p))
        for aim in sorted({want, c.nose - 1.5, c.nose - 5, c.rear_door()[0], c.tail + 6, c.wing_te - 2}, key=lambda f: abs(f - want)):
            to, end = geo.heading(p, self.w(max(c.tail + 3, min(c.nose - 1.5, aim)), 0)), p
            for d in range(1, 40):              # straight towards the fuselage, never past an engine
                q = geo.step(p, to, d)
                if c.clearance(self.l(q)) < 3 or self.engine_zone(self.l(q)):
                    break
                end = q
            if c.clearance(self.l(end)) < gap - 0.5:
                best, gap = end, c.clearance(self.l(end))
            if gap < 4:
                break
        return best

    def put(self, u, title, fwd, right, turn):
        p = geo.to_world(u.pos, u.hdg, fwd, right)
        if self.craft.clearance(self.l(p)) < 2 or any(geo.dist(p, x.goal if x.moving and x.goal else x.pos) < 5 for x in self.units if x is not u):
            return
        thing = Person(title, p, (u.hdg + turn) % 360)
        thing.prop = True
        u.crew.append(thing)
        self.people.append(thing)

    def recall(self, u, along=False):
        """Its crew are in, and what they had put down too. along: they walk to where it goes now."""
        for p in u.crew:
            p.obj.dead = p.obj.dead or p.prop or not along
        u.crew, u.order = [p for p in u.crew if not p.obj.dead], None
        u.along = u.along if along else None
        self.lines.drop(u)
        if u.jet:
            u.jet.dead = True
            u.jet = None
        for a in access.active(u):
            a.p.access=None
            a.p.obj.on=None
            a.p.obj.h=0.
        u.crossings=[]
        u.flags = u.rear_side = 0
        u.aim()

    def dismiss(self):
        """Everyone drives back to base and disappears there."""
        self.stop_water()
        self.end_medical()
        self.rescue.home()
        self.standby = None
        if not self.units:
            self.mission = None
            return
        self.mission = {"where": "now", "phase": "leaving", "want": {}, "label": ""}
        self.send_home(self.fleet)

    def send_home(self, team):
        """One after the other, the nearest first."""
        base = self.base(self.pos) if self.airport else (self.pos, 0.0)
        for k, u in enumerate(sorted(team, key=lambda u: geo.dist(u.pos, base[0]))):
            u.leaving = u.leaving or "home"         # from now on nobody counts on it

            def go(u=u):
                if u.leaving:                       # not called back in the meantime
                    self.leave(u, "Returning to base", u.leaving == "away", base)
            self.unhook(u)
            if u.kind == "stairs" and (u.obj.state > 0 or u.creep):
                self.undock(u, go)
            elif u.hidden or self.config["instant"]:
                go()
            else:
                self.after(1.6 * k, go)
        if self.mission and not self.fleet:
            self.mission = {"where": "now", "phase": "leaving", "want": {}, "label": ""}

    def unhook(self, u):
        """Out of whatever it was doing for the aircraft."""
        for t, x in list(self.hoses.items()):
            if x is u:
                self.stop_water(t)
        if self.salute and u in self.salute["team"]:
            self.end_salute()
            self.note("The salute needs both trucks: it was stopped", "warn")
        u.follow = u.target = u.done = None

    def dismiss_kind(self, kind, count=None):
        """All vehicles of one kind go home, or only so many of them: first those with nothing to do, the farthest one first. The others stay."""
        m, team = self.mission, [u for u in self.fleet if u.kind == kind and not self.survey.going(u)]
        if m and m["phase"] == "armed" and m["want"].get(kind):
            m["want"][kind] = 0 if count is None else max(0, m["want"][kind] - count)
            if not m["want"][kind]:
                del m["want"][kind]
            if not any(m["want"].values()):
                self.mission = None
        if count is None:
            return any([self.dismiss_one(u.obj.id) for u in team])
        s, door = self.survey, {u for q in self.jobs for u in q["team"]}
        looks = [*s.vans, *s.cars] if s.on else []
        load = self.evac.loads if self.evac.on else {}
        team.sort(key=lambda u: (u in door, u in self.hoses.values() or self.lines.busy(u) or u in looks or u in load, -looks.index(u) if u in looks else 0, -geo.dist(u.pos, self.pos)))
        gone = 0
        for u in team[:max(0, count)]:
            if not self.dismiss_one(u.obj.id):          # needed at a door, and so are all that follow
                break
            gone += 1
        return gone > 0

    def dismiss_one(self, oid):
        """Only this vehicle goes home; the others stay."""
        u = next((u for u in self.units if u.obj.id == oid and not u.leaving), None)
        if not u:
            return False
        if self.survey.called_away(u):          # who looks at the aircraft gets in again first, if they came for that
            return True
        if u in self.teams():
            self.note(f"{u.name} is needed for the passengers. Stop that first, in the PAX tab", "warn")
            return False
        if self.mission and (self.mission.get("asked") or {}).get(u.kind):
            self.mission["asked"][u.kind] -= 1
        self.send_home([u])
        return True

    def order_one(self, oid, do, at=None):
        """From the map: what one vehicle does, see moves.py."""
        return self.moves.order(oid, do, at)

    # ------------------------------------------------ when an event is over
    def event_over(self, n, cancelled=False):
        """Its vehicles leave by themselves, a little later."""
        if n is None or n in self.ended:
            return
        self.ended[n] = (self.clock, cancelled)
        self.fires.over(n, cancelled)
        self.evac.over(n)
        self.rescue.event_over(n, cancelled)
        self.escort.event_over(n, cancelled)
        if self.standby and self.standby_event and self.standby_event[0] == n and cancelled:
            self.standby = None
        if any(u.event == n for u in self.fleet):
            self.note("The event is over: the services leave in a moment")

    def keep(self):
        """"Keep them here": they are the pilot's own from now on."""
        for u in self.units:
            if u.event in self.ended:
                u.event = None
        if self.mission and self.mission.get("event") in self.ended:
            self.mission["event"] = None
        self.over = {}

    def run_over(self, dt):
        if not self.ended:
            return
        for n in {u.event for u in self.fleet} & set(self.ended):
            team = [u for u in self.fleet if u.event == n]
            at, cancelled = self.ended[n]
            left = self.over.get(n)
            if min(u.since for u in team) > at:             # it was over before they came: they still have a look first
                left = 180.0 if left is None or not self.stopped or any(u.moving for u in team) else left - dt
            else:
                left = (8.0 if cancelled else 20.0) if left is None else left - dt
            if self.teams() & set(team):       # nobody is left on the stairs
                left = max(left, 20.0)
            self.over[n] = left
            if left <= 0:
                del self.over[n]
                self.note("The services are leaving")
                if self.mission:
                    self.mission["asked"] = None
                self.send_home(team)

    # ------------------------------------------------ help for something that is not the aircraft
    def pick_spot(self, kind):
        """Where a story happens that is not about the aircraft: (x, y), or None. kind: grass, nextstand, taxiway, terminal, runway, behind."""
        ap, c, rng = self.airport, self.craft, self.rng
        if not ap or not self.ac or not self.ac["ground"]:
            return None
        st, half = self.at_stand(), c.span / 2
        roads = [(a, b, w) for a, b, k, w, _ in ap.lines if geo.seg_point(self.pos, a, b)[0] < 420]
        near = [s for s in ap.stands if geo.dist(self.pos, s.pos) < 500]

        def off(p):                         # metres from the nearest taxiway, road or stand
            return min([geo.seg_point(p, a, b)[0] - w / 2 for a, b, w in roads] + [geo.dist(p, s.pos) - s.radius for s in near] + [99.0])

        def fits(p):
            f, r = self.l(p)
            return c.clearance((f, r)) > 22 and (st or f < 0 or abs(r) > half + 12)
        pool = []
        if kind == "grass":
            for lo, hi, room in ((80, 200, 20), (200, 330, 20), (60, 330, 9)):            # far from any pavement: most likely really grass
                for a in range(0, 360, 10):
                    if st and abs(geo.turn(a, 0)) < 95:       # the terminal is there
                        continue
                    for d in range(lo, hi, 15):
                        p = self.w(math.cos(math.radians(a)) * d, math.sin(math.radians(a)) * d)
                        if fits(p) and not ap.on_runway(p, 25):
                            gap = off(p)
                            if room < gap < 55:
                                pool.append((d * 0.1 + abs(gap - 28) * 0.5 + rng.uniform(0, 8), p))
                if pool:
                    break
        elif kind == "nextstand":
            pool = [(geo.dist(s.pos, self.pos) + rng.uniform(0, 25), s.pos) for s in near if s.type not in (12, 13) and 28 < geo.dist(s.pos, self.pos) < 170 and fits(s.pos)]
        elif kind == "taxiway":
            pool = [(abs(d - 160) + rng.uniform(0, 60), ap.nodes[i]) for d, i in ap.near(self.pos, 320) if d > 80 and fits(ap.nodes[i]) and not ap.on_runway(ap.nodes[i], 45)
                    and any(k != 3 for _, _, k, _ in ap.adj[i])]
            if not st:                      # on the way: where the aircraft is going
                way = Route(self.taxi_ahead(260), 5.0)
                if way.length > 170:
                    pool = [(0, way.at(min(way.length - 10, 200)))]
        elif kind == "runway":
            r = ap.on_runway(self.pos, 60) or min(ap.runways, key=lambda r: abs(r.local(self.pos)[1]) + max(0.0, -r.local(self.pos)[0], r.local(self.pos)[0] - r.length), default=None)
            if r:
                along = max(150.0, min(r.length - 150, r.local(self.pos)[0] + (450 if abs(geo.turn(self.hdg, r.heading)) < 90 else -450)))
                pool = [(0, geo.step(r.threshold, r.heading, along))]
        elif kind == "terminal" and st:
            pool = [(rng.random(), p) for p in (self.w(c.nose - 6, half + 14), self.w(c.nose - 6, -(half + 14)))]
        elif kind == "behind":
            pool = [(0, self.w(c.tail - 70, 0))]
        there = strangers.real(self)            # nothing happens where a real aircraft stands
        pool = [q for q in pool if all(geo.dist(q[1], x) > half + 25 for x, half in there)] if there else pool
        if not pool and kind not in ("runway", "grass"):
            return self.pick_spot("grass")
        return min(pool)[1] if pool else None

    def attend(self, at, what, units, event=None, fire=False, key="spot"):
        """Vehicles for a place away from the aircraft. Nobody comes to the pilot's own one for that (user, 2026-12-27: another one had skidded off, and a fire truck and airport ops stood at his)."""
        if not self.airport or not self.ac or not self.ac["ground"]:
            return False
        at = (float(at[0]), float(at[1]))
        scene = next((u.scene for u in self.fleet if u.scene and geo.dist(u.scene["at"], at) < 5), None) or {"at": at, "what": what, "fire": fire, "key": key}
        for u in self.ensure_units(units, False, event, False, scene):
            used = [x.goal if x.moving and x.goal else x.pos for x in self.units if x is not u and not x.hidden] + [x.goal for x in self.fleet if x.scene is scene and x is not u and x.goal]
            p = self.round_spot(at, 17 if fire and u.spec.get("fire") else 15 if fire else 11, used)
            if p:
                self.send(u, p, geo.heading(p, at), "On the way: " + what, lambda u=u: self.at_scene(u), lead=6, give=50.0)
                u.goal = p
        if not self.mission or self.mission["phase"] == "leaving":
            self.mission = {"where": "spot", "phase": "ready", "want": {}, "label": what, "event": event, "least": False}
        return True

    def round_spot(self, at, ring, used):
        """A place to stop beside it, on the side where the vehicles come from."""
        best, shut = None, self.front_zone(at, at) if self.ac["ground"] else None         # not in front of the aircraft, unless it happens there
        near = [s for s in self.airport.stands if s.type not in (12, 13) and geo.dist(at, s.pos) < 100]
        for d in (ring, ring + 5, ring + 11, ring + 18, *((ring + 25, ring + 32) if self.strangers.close(at, 5.0) else ())):
            for a in range(0, 360, 15):
                p = geo.step(at, a, d)
                if self.craft.clearance(self.l(p)) < 7 or self.engine_zone(self.l(p)) or shut and shut(p) or self.strangers.close(p, 7.0) or any(geo.dist(p, q) < 8.5 for q in used):
                    continue
                road = self.airport.near(p, 120)
                stand = min((geo.dist(p, s.pos) - s.radius for s in near), default=9.0)
                cost = (road[0][0] if road else 150) + (d - ring) * 1.5 + max(0.0, 4 - stand) * 0.6
                if best is None or cost < best[0]:
                    best = (cost, p)
        return best and best[1]

    def at_scene(self, u):
        s = u.scene
        if not s or u.leaving:
            return
        u.label = "At the scene: " + s["what"]
        if s["fire"] and u.spec.get("fire"):
            fire = self.fires.all.get(s.get("key", "spot"))
            foam, wanted = bool(fire and fire.kind == "flames"), lambda: u.scene is s and not u.leaving
            u.label = ("Foam on: " if foam else "Water on: ") + s["what"]
            i = [x for x in self.fleet if x.scene is s and x.spec.get("fire")].index(u)
            self.jet(u, geo.step(s["at"], 120 * i, 1.6 if i else 0.0), 0.3, wanted, foam)
            self.deploy_crew(u)
            self.after(1.8, lambda: wanted() and not u.moving and self.lines.start(u, None, s["at"], 0.3, fire.size if fire else 3.0, foam, lambda: wanted() and bool(u.jet)))
        self.deploy_crew(u)
        if not s["fire"]:
            lookover.begin(self, u)

    def end_salute(self):
        if self.salute:
            self.wet.off(self.salute["jets"])
        self.salute = None

    def clear(self):
        """Remove everything at once."""
        self.wiped = True
        if self.others:
            self.others.clear()
        for o in self.things_out():
            o.dead = True
        for o in self.extra:
            o.dead = True
        self.fires.put_out()
        self.wet.clear()
        self.lines.drop()
        self.evac.clear()
        self.rescue.clear()
        self.escort.clear()
        self.strangers.clear()
        self.tarmac.clear_all()
        self.works.clear_all()
        self.placed.remove()
        self.bags.clear_all()
        self.closed.clear_all()
        self.laser.clear_all()
        self.launch.clear_all()
        self.falling.clear_all()
        self.missiles.clear_all()
        self.crossing.clear_all()
        self.floating.clear_all()
        self.darkness.clear_all()
        self.far.clear_all()
        self.beached.clear_all()
        self.tugfire.clear()
        self.cabin.clear()
        self.news.reset()
        self.survey.reset()
        self.jetway.reset()
        self.tug.reset()
        self.guides.clear()
        self.service_sightings.clear()
        self.steps_seen.clear()
        self.service_status.clear()
        self.service_still.clear()
        self.sweep_rwy.reset()
        self.chatter.reset()
        self.units, self.people, self.extra, self.onward, self.things = [], [], [], None, []
        self.later, self.hoses, self.salute, self.jobs, self.queue, self.mission, self.parked_at, self.over = [], {}, None, [], [], None, None, {}
        self.standby = None

    # ------------------------------------------------ water
    def fire_units(self):
        return [u for u in self.around if u.spec.get("fire")]

    def sounds(self):
        """[(key, sound, kind, position, speed (east, north), pitch)] of everything that can be heard; behind that, for some, how loud it is (1: as usual)."""
        out = []
        american = bool(self.airport and self.airport.icao[:1] in "KCPM" and len(self.airport.icao) == 4)
        calling = self.config["siren"] > 0 and self.mission and self.mission["phase"] != "leaving"
        for u in self.units:
            if u.hidden:
                continue
            n = u.obj.id
            own = 1 + ((n * 37) % 11 - 5) / 220         # no two vehicles sound exactly alike
            a = math.radians(u.hdg)
            v = (math.sin(a) * u.obj.speed, math.cos(a) * u.obj.speed)
            if calling and u.moving and u.v > 3 and u.leaving != "home" and u.kind != "stairs" and not u.label.startswith(("To the salute", "Letting")) \
                    and geo.dist(u.pos, self.pos) > 70 and u.kind in SIRENS:
                name, pitch = SIRENS[u.kind][american]
                out.append((f"s{n}", name, "siren", u.pos, v, pitch * own))
            kind, pitch = MOTORS.get(u.kind, ("truck", 1.0))
            rev = 0.88 + 0.3 * min(1.0, abs(u.obj.speed) / 15)
            out.append((f"e{n}", "truck", kind, u.pos, v, pitch * own * rev))
        for o in self.extra:
            if o.title.startswith("MX Water") and not o.dead:
                out.append((f"w{o.id}", "water", "water", o.pos, (0.0, 0.0), 1 + ((o.id * 37) % 11 - 5) / 120))
        out += self.fires.sounds() + self.evac.sounds() + self.rescue.sounds() + self.chatter.sounds()
        return out + (self.others.sounds() if self.others else [])

    def ear(self):
        """(metres east, north, above the ground under the aircraft, heading, whether that is the camera): from where things are heard."""
        at, ac = self.ears and self.ears.now(), self.ac
        if at and self.frame and ac.get("height") is not None:
            p = self.frame.xy(at[0], at[1])
            if geo.dist(p, self.pos) < 4000:
                return (*p, at[2] - (ac["alt"] * 0.3048 - ac["height"]), at[3], True)
        return (*self.pos, 0.0, self.hdg, False)

    def stop_water(self, target=None):
        for t, u in list(self.hoses.items()):
            if target is None or t == target:
                del self.hoses[t]
                u.target = None
                if u.jet:
                    u.jet.dead = True
                    u.jet = None
                u.aim()
                u.label = "In position" if not u.moving else u.label
        for x in list(self.lines.all):
            if x.key and target in (None, x.key):
                self.lines.leave(x.key)
        if target is None:
            self.end_salute()

    def hose(self, target, on=True):
        if not on:
            self.stop_water(target)
            return True
        if target not in self.craft.targets():
            return False
        if not self.stopped:
            self.note("Stop the aircraft first, then aim the hoses", "warn")
            return False
        if self.salute:
            self.stop_water()
        if target in self.hoses:
            return True
        burns = self.fires.below() if target == "hold" else self.fires.all.get(target)
        burns = burns if burns and burns.out is None else None
        if burns and self.lines.team(target) and all(u in self.hoses.values() or self.lines.busy(u) for u in self.fire_units()):          # they are at it on foot
            return True
        team = self.fire_units()
        if not team:
            if not self.airport:
                return False
            self.mission = self.mission or {"where": "now", "want": {}, "label": "", "phase": "onscene"}
            new = self.ensure_units({"crash": 1}, False)
            team = self.fire_units()
            self.parked_at = self.pos
            self.note("Sending a fire truck")
            self.after(0.1, lambda: self.station([u for u in new if u not in self.hoses.values()]))
        idle = [u for u in team if u not in self.hoses.values()]
        idle = [u for u in idle if not self.lines.busy(u)] or idle
        if not idle and burns and self.lines.fight(burns):                      # nobody free: firefighters go there on foot
            return True
        if not idle:                            # nor on foot: the one that has sprayed longest moves over
            old, u = next(iter(self.hoses.items()))
            self.stop_water(old)
            idle = [u]
        best = None
        for u in idle:
            s = self.hose_spot(u, target)
            if s:
                c = geo.dist(u.pos, s[0]) + (0 if u.kind == "crash" else 25)
                if best is None or c < best[0]:
                    best = (c, u, s)
        if not best:                            # a fire is always put out: whoever stands in the way makes room
            u = min(idle, key=lambda u: (u.kind != "crash", geo.dist(u.pos, self.pos)))
            s = self.hose_spot(u, target, True) or self.hose_spot(u, target, True, hard=True)        # from the side of a wheel, or from ahead, only as the very last way
            if not s:
                self.note("No safe place to spray that from", "warn")
                return False
            best = (0, u, s)
        _, u, s = best
        if self.ac["engines"] and geo.dist(s[0], self.w(*self.craft.targets()[target][1:3])) < FAR - 8:       # only close places are free
            s = self.hose_spot(u, target, True) or s
        self.hoses[target] = u
        self.to_target(u, target, s)
        if self.mission["phase"] not in ("onscene",):
            self.mission["phase"] = "onscene"
            self.parked_at = self.pos
        return True

    def to_target(self, u, target, spot):
        """Drive to where it sprays from; vehicles standing there make room."""
        p, h = spot
        u.target = target
        away = [x for x in self.units if x is not u and x not in self.hoses.values() and geo.dist(x.goal if x.moving and x.goal else x.pos, p) < 9]
        for x in away:
            self.move_aside(x, "Making room", [p])
        limit = self.clock + 15

        def go():
            if self.hoses.get(target) is not u or u.obj.dead or u.target != target:
                return
            if self.clock < limit and any(not x.obj.dead and geo.dist(x.pos, p) < 14 for x in away):      # let them out first
                self.after(0.5, go)
                return
            self.arrive(u, p, h, f"Moving to {the(self.craft.targets()[target][0])}", lambda: self.spray(u, target), lead=7, missed=lambda: self.respot(u, target, p), give=45.0)
        go()

    def respot(self, u, target, tried, tries=2):
        """It could not reach its place, or stands there the wrong way round: another one from where it is now, else it sprays from here. A fire is always put out."""
        if self.hoses.get(target) is not u or u.obj.dead:
            return
        s = self.hose_spot(u, target, True)
        if s and geo.dist(s[0], tried) > 3 and geo.dist(s[0], u.pos) > 6:
            self.arrive(u, s[0], s[1], f"Moving to {the(self.craft.targets()[target][0])}", lambda: self.spray(u, target, tries), lead=7, give=45.0)
        else:
            self.spray(u, target, 0)

    def hose_spot(self, u, target, make_room=False, hard=False):
        """Where a truck can hit the target without spraying over the fuselage, blocking others or standing in the jet blast.
        Engines running: from further away and from behind the wing (see behind). make_room: places taken by vehicles that can move count as free.
        Ahead of the nose only while the front is open, and when it is out of the garage and ahead already. hard: nothing else was found."""
        c = self.craft
        _, tf, tr, th = c.targets()[target]
        side = 1 if tr > 0 else -1
        stay = set(self.hoses.values()) | self.teams()
        used = [x.goal if x.moving and x.goal else x.pos for x in self.units if x is not u and (x in stay or not make_room)]
        gate, running = self.at_stand(), self.ac["engines"]
        free = self.front_open()
        front = free and (hard or not u.hidden and self.l(u.pos)[0] > c.nose - 2)
        nose, apu, middle = target == "gear_n", target == "apu", abs(tr) < 1.0             # middle: from either side
        want = FAR if running else 24
        keep = [x for x in self.fires.discs() + self.evac.discs() if geo.dist(x[0], self.w(tf, tr)) > 1.0]
        belly = target.startswith("body") or target == "gear_c"            # under the fuselage, between the other legs
        brake = target.startswith("brake") or nose or belly
        legs = [q[1:] for k, q in c.legs.items() if k != target] if brake else []
        # at a stand, nothing goes ahead of the wing, where the terminal is; the nose gear is reached from its right, away from the jetway
        ahead = tf + 1.0 if nose else c.wing_te - 3
        # the water passes under the nose, but never through the wing; an engine in the fin is above the fuselage
        hull = c.hull[1] if nose else [] if belly or middle and target.startswith("eng") else c.hull[0]
        best, hold = None, []
        for d in (20, 24, 28, 17, 33, 38, 43, 47):
            for a in range(0, 360, 12):
                f, r = tf + math.cos(math.radians(a)) * d, tr + math.sin(math.radians(a)) * d
                off = min(abs(geo.turn(a, 0)), abs(geo.turn(a, 180)))       # angle away from straight ahead / behind
                if r * side < 1.0 and not middle or c.clearance((f, r)) < MARGIN + 1.7 or (gate and (f > ahead or nose and r < 1.0)) or (f > c.nose - 2 and not front):
                    continue
                if brake and off > 48 and not (nose and (gate or running)) and not hard:             # brakes and tyres: never from the side
                    continue
                if target.startswith("eng") and off > 80 or running and not hard and not self.behind((f, r), target):
                    continue
                if apu and 164 < a < 196:                                   # not right behind its exhaust
                    continue
                if self.engine_zone((f, r), running) or running and any(-70 < f - e[0] < -4 and abs(r - e[1]) < 5 + (e[0] - f) * 0.08 or 0 < f - e[0] < 16 and abs(r - e[1]) < 7 for e in c.engines):
                    continue
                if any(geo.seg_cross((f, r), (tf, tr), hull[i - 1], hull[i]) for i in range(len(hull))):
                    continue
                if any(geo.seg_point(q, (f, r), (tf, tr))[0] < 1.0 for q in legs):          # not through another leg
                    continue
                p = self.w(f, r)
                if any(geo.dist(p, q) < 9 for q in used) or any(geo.dist(p, q) < r + 5 for q, r in keep):
                    continue
                cost = geo.dist(u.pos, p) * 0.35 + abs(d - want) * 1.2 + (10 if apu and f > tf else 0) + (0 if brake else abs(off - 40) * 0.25) + ((40 if f < tf and not gate and not running else 0) if nose else 8 if f > tf and brake else 0) + (12 if not free and self.in_way((f, r)) else 0)
                if geo.dist(u.pos, p) < 10 and abs(geo.turn(u.hdg, geo.heading(p, self.w(tf, tr)))) > 60:        # no room to turn round there
                    cost += 45
                if target.startswith("eng") and not gate:               # from ahead of it, on its outer side: the engine swallows the water, and the smoke blows away from the truck
                    cost += 30 if f < tf + 6 else abs(off - 38) * 0.4
                if running:
                    cost += self.spray_risk((f, r), target) + 60 * (not self.behind((f, r), target)) + 25 * self.engine_zone((f, r), True, 5.0)       # room for its crew as well
                if best is None or cost < best[0]:
                    best = (cost, p, geo.heading(p, self.w(tf, tr)))
                if target == "hold":
                    hold.append((cost, p, geo.heading(p, self.w(tf, tr))))
        for q in sorted(hold)[:14]:             # it is not the cannon that sprays there: the hoses have to reach
            if self.lines.look(u, target, self.w(tf, tr), th, 1.0, q[1:]):
                return q[1], q[2]
        return (best[1], best[2]) if best else None

    def muzzle(self, u, aim):
        """World position of the nozzle when pointing at a world point, plus the yaw of the cannon from the truck's nose."""
        pivot = geo.step(u.pos, u.hdg, u.spec["pivot"])
        yaw = max(-66, min(66, geo.turn(u.hdg, geo.heading(pivot, aim))))
        return geo.step(pivot, u.hdg + yaw, u.spec["muzzle"][0]), u.hdg + yaw, yaw

    def spray(self, u, target, tries=3):
        if self.hoses.get(target) is not u or u.obj.dead:
            return
        name, tf, tr, th = self.craft.targets()[target]
        if target == "hold":                    # nobody aims a cannon into it: its people go there with hoses, see hazards.into_hold
            u.label = "Hoses into the cargo hold"
            self.deploy_crew(u)
            return
        if target.startswith("eng") and self.l(u.pos)[0] > tf + 5:              # into the intake
            tf = self.craft.intake(int(target[4:])) - 0.4
        foam, aim, still = self.fires.foams(target), self.w(tf, tr), lambda: self.hoses.get(target) is u
        if tries and abs(geo.turn(u.hdg, geo.heading(geo.step(u.pos, u.hdg, u.spec["pivot"]), aim))) > 66:       # the cannon does not turn that far
            self.respot(u, target, u.pos, tries - 1)
            return
        self.jet(u, aim, th, still, foam, target if foam else None)
        u.label = f"{'Foam' if foam else 'Water'} on {the(name)}"
        self.deploy_crew(u)                     # with the engines running they stay out of their reach, see lines.look
        self.after(1.8, lambda: still() and not u.moving and self.lines.start(u, target, aim, th, self.craft.fire_size(target), foam, lambda: still() and bool(u.jet)))

    def jet(self, u, aim, th, still, foam=False, sweeps=None):
        """Water or foam from the truck to a point at height th, as long as it is still wanted when the cannon has turned. sweeps: the target that the
        foam has to cover, see run_hoses."""
        m, h, yaw = self.muzzle(u, aim)
        u.aim(1.0 + max(0, min(100, round(50 + yaw / 67 * 50))))
        d = geo.dist(m, aim)
        rise = math.atan2(th - u.spec["muzzle"][1], d)
        reach = min(self.water["jets"], key=lambda r: abs(r - d / math.cos(rise)))
        j = Obj(f"MX Water {'Foam' if foam else 'Jet'} {reach}", m, h % 360, u.spec["muzzle"][1])
        j.pitch = -math.degrees(rise)
        j.base = (h % 360, j.pitch)
        j.sweep = (sweeps, aim, d) if sweeps else None

        def water():
            if still() and not u.obj.dead and not u.moving:
                u.jet = j
                self.extra.append(j)
        self.after(1.6, water)                  # the cannon turns first

    def run_hoses(self, dt):
        for u in self.units:
            if u.flags & OUTSIDE and all(p.prop for p in u.crew) and not self.busy(u):         # everybody got back in
                u.flags = 0
                u.show()
            if u.jet and hasattr(u.jet, "base"):        # a hand on the nozzle is never perfectly still
                t = self.clock + u.obj.id
                h, pitch = u.jet.base
                if getattr(u.jet, "sweep", None):           # foam: from where the fuel runs out down to the ground, and across the puddle
                    key, aim, d = u.jet.sweep
                    side, up = self.fires.cover(key, t)
                    pivot = geo.step(u.pos, u.hdg, u.spec["pivot"])
                    yaw = max(-66.0, min(66.0, geo.turn(u.hdg, geo.heading(pivot, aim)) + math.degrees(math.atan2(side, d))))
                    h, pitch = u.hdg + yaw, -math.degrees(math.atan2(up - u.spec["muzzle"][1], d))
                    u.jet.pos = geo.step(pivot, h, u.spec["muzzle"][0])
                    u.aim(1.0 + max(0, min(100, round(50 + yaw / 67 * 50))))
                u.jet.hdg = (h + 0.7 * math.sin(t * 0.9) + 0.3 * math.sin(t * 2.3)) % 360
                u.jet.pitch = pitch + 0.25 * math.sin(t * 1.3)

    # ------------------------------------------------ water salute
    def taxi_ahead(self, want):
        """The way the aircraft is most likely to taxi: to the chosen stand, else straight on. Points from the aircraft forward."""
        ap = self.airport
        m = self.mission
        given = self.hint.get("route") or []
        if len(given) > 1:                      # GateFinder's route, from where the aircraft is on it
            way = Route(given, 5.0)
            d, i = min((geo.dist(self.pos, q), i) for i, q in enumerate(way.pts))
            if d < 60 and way.length - way.s[i] > 120:
                return [self.pos] + [q for q in way.pts[i + 1:] if geo.dist(q, self.pos) > 12]
        ahead = [(d + abs(self.l(ap.nodes[i])[1]) * 3, i) for d, i in ap.near(self.w(25, 0), 60)
                 if self.l(ap.nodes[i])[0] > 5 and any(k in airport.AIRCRAFT for _, _, k, _ in ap.adj[i])]
        ahead = [q for q in ahead if ap.taxiing(q[1])] or ahead
        if not ahead:
            return [self.pos, self.w(want + 80, 0)]
        start = min(ahead)[1]
        if m and m.get("stand"):
            goals = ap.access(m["stand"].pos)
            r = ap.route([(0, start)], goals, lambda p: self.craft.clearance(self.l(p)) < 1, only=airport.AIRCRAFT) if goals else None
            if r and len(r) > 3:
                return [self.pos] + [ap.nodes[i] for i in r]
        pts, h, cur, seen = [self.pos, ap.nodes[start]], self.hdg, start, {start}
        total = geo.dist(*pts)
        while total < want + 120:
            nxt = [(abs(geo.turn(h, geo.heading(ap.nodes[cur], ap.nodes[v]))), v, d) for v, d, kind, _ in ap.adj[cur] if v not in seen and kind in airport.AIRCRAFT and kind != airport.PARKING]
            nxt = [x for x in nxt if x[0] < 75]
            if not nxt:
                break
            _, v, d = min(nxt)
            h = geo.heading(ap.nodes[cur], ap.nodes[v])
            pts.append(ap.nodes[v]); seen.add(v)
            cur, total = v, total + d
        return pts

    def salute_site(self, route, distances, lat):
        """First straight stretch with open sides: (point, heading, the two truck places)."""
        for d in distances:
            if d < 47 or d + 47 > route.length:
                continue
            h = geo.heading(route.at(d - 20), route.at(d + 20))
            if abs(geo.turn(geo.heading(route.at(d - 45), route.at(d - 15)), geo.heading(route.at(d + 15), route.at(d + 45)))) > 6:
                continue
            c = route.at(d)
            sides = [geo.to_world(c, h, 0, s * lat) for s in (-1, 1)]
            if self.airport.on_runway(c, 40) or any(self.airport.on_runway(p, 20) for p in sides):
                continue
            if any(geo.dist(p, s.pos) < 14 for p in sides for s in self.airport.stands):
                continue
            return c, h, sides
        return None

    def through(self, i, reach=140.0):
        """The taxiway running through a network node, as points with the node in the middle, and the node's distance along it."""
        ap, arms = self.airport, []
        nxt = sorted((v for v, _, kind, _ in ap.adj[i] if kind in airport.AIRCRAFT and kind != 2), key=lambda v: v)
        best = None
        for a in nxt:
            for b in nxt:
                if a < b:
                    bend = abs(abs(geo.turn(geo.heading(ap.nodes[a], ap.nodes[i]), geo.heading(ap.nodes[i], ap.nodes[b]))))
                    if best is None or bend < best[0]:
                        best = (bend, a, b)
        if not best or best[0] > 25:
            return None
        for first in best[1:]:
            pts, cur, prev, total = [], first, i, geo.dist(ap.nodes[i], ap.nodes[first])
            while True:
                pts.append(ap.nodes[cur])
                if total > reach:
                    break
                h = geo.heading(ap.nodes[prev], ap.nodes[cur])
                go = [(abs(geo.turn(h, geo.heading(ap.nodes[cur], ap.nodes[v]))), v, d) for v, d, kind, _ in ap.adj[cur] if v != prev and kind != 2 and kind in airport.AIRCRAFT]
                go = [x for x in go if x[0] < 40]
                if not go:
                    break
                _, v, d = min(go)
                prev, cur, total = cur, v, total + d
            arms.append(pts)
        back = arms[0][::-1]
        return back + [ap.nodes[i]] + arms[1], Route(back + [ap.nodes[i]]).length

    def site_near(self, p, lat, reach=220.0):
        """Best stretch of taxiway around a point picked on the map."""
        for d, i in self.airport.near(p, reach)[:60]:
            w = self.through(i)
            s = w and self.salute_site(Route(w[0], 2.0), [w[1]], lat)
            if s:
                return s
        return None

    def salute_place(self, where, at, lat):
        ap, m = self.airport, self.mission or {}
        if at:
            return self.site_near((float(at[0]), float(at[1])), lat)
        stand = m.get("stand") or self.hint.get("stand")
        if where == "gate":
            if not stand:
                self.note("Choose your stand first (Dispatch, Gate)", "warn")
                return None
            start = ap.access(self.pos) if self.ac["ground"] else [(0, x[2]) for r in ap.runways for x in ap.runway_holds(r)]
            r = (ap.route(start, ap.access(stand.pos), only=airport.AIRCRAFT) or ap.route(start, ap.access(stand.pos))) if start else None
            if not r:
                return None
            way = Route([ap.nodes[i] for i in r][::-1], 2.0)                    # from the stand backwards
            return self.salute_site(way, range(90, 900, 10), lat)
        if where == "runway":
            r = m.get("runway") or ap.runway(self.hint.get("runway")) or ap.landing_runway(self.pos, self.hdg) or ap.on_runway(self.pos, 250)
            if not r:
                self.note("Choose the runway first (Dispatch, Runway)", "warn")
                return None
            holds = ap.runway_holds(r)
            for x in sorted(holds, key=lambda x: abs(x[0] - r.length * 0.7)):
                s = self.site_near(geo.step(ap.nodes[x[2]], x[3], 130), lat, 120)
                if s:
                    return s
            return None
        # taxiing: far enough ahead that the trucks are in place before the aircraft gets there (about 45 s of taxiing)
        soon = int(min(500, self.gs * 45)) // 10 * 10 if self.ac["ground"] else 0
        route = Route(self.taxi_ahead(1000 if where == "far" or soon > 250 else 420 + soon), 2.0)
        if where == "far":
            return self.salute_site(route, range(max(450, soon), 1000, 10), lat)
        if soon > 160:
            s = self.salute_site(route, range(soon, soon + 420, 10), lat)
            if s:
                return s                        # else closer: moved further on by run_salute if the trucks are late
        return self.salute_site(route, list(range(170, 420, 10)) + list(range(160, 90, -10)), lat)

    def start_salute(self, where="ahead", at=None, hand=False):
        """hand: placed on the map, and the water comes and goes with a button (user, 2026-12-29), see salute_water(). where: ahead, far, runway (after leaving it), gate (before the stand); or at, a point from the map."""
        if not self.dry():
            return False
        if not self.ac or not self.airport:
            self.note("No airport with taxiways in range yet", "warn")
            return False
        if self.wild:
            self.note("A water salute needs a taxiway", "warn")
            return False
        air = not self.ac["ground"]
        if air and not at and where in ("ahead", "far"):
            self.note("In flight, choose After the runway, Before my stand, or a place on the map", "warn")
            return False
        half = self.craft.span / 2
        reach = min((r for r in self.water["salutes"] if r >= 2 * (half + 19)), default=self.water["salutes"][-1])
        spot = hand and at and self.site_near((float(at[0]), float(at[1])), reach / 2 + 1.5, 70.0) or self.salute_place(where, at, reach / 2 + 1.5)
        if not spot:
            self.note("No straight and open stretch of taxiway there for a salute", "warn")
            return False
        self.stop_water()
        # only for the salute: just the two fire trucks, no airport ops, and they leave once the aircraft is through
        self.mission = self.mission or {"where": "now", "want": {}, "label": "", "phase": "salute", "least": True, "salute_only": True}
        team = self.fire_units()
        if len(team) < 2:
            need = {"crash": sum(u.kind == "crash" for u in team), "engine": sum(u.kind == "engine" for u in team)}
            need["crash"] += 2 - len(team)
            self.ensure_units(need, air, least=False)
            team = self.fire_units()
        c, h, sides = spot
        a, b = sorted(team, key=lambda u: geo.dist(u.pos, c))[:2]
        if geo.dist(a.pos, sides[0]) + geo.dist(b.pos, sides[1]) > geo.dist(a.pos, sides[1]) + geo.dist(b.pos, sides[0]):
            a, b = b, a
        self.salute = {"at": c, "hdg": h, "reach": reach, "jets": [], "team": [a, b], "on": False, "ready": 0, "way": 0, "hand": bool(hand)}
        s = self.salute
        if self.mission["phase"] != "armed":
            self.mission["phase"] = "salute"

        def there():
            s["ready"] += 1
        # new trucks, still at the station, and the arch well ahead: they are there already, as when asked from the air
        put = air or all(u.hidden for u in (a, b)) and geo.dist(self.pos, c) > 300
        for u, p in zip((a, b), sides):
            face = geo.heading(p, c)
            if put:
                u.put(p, face)
                u.label = "Ready for the salute"
                there()
            else:
                self.arrive(u, p, face, "To the salute position", there, lead=9)
        self.note("The salute trucks are " + ("in place" if put else "on their way") + ": start the spray on the map" if hand else "Salute ready on your way in" if air else "Salute: taxi slowly under the arch once both trucks are in place")
        return True

    def arch(self):
        """Water on, from both trucks."""
        s = self.salute
        s["on"] = True
        for u in s["team"]:
            u.label = "Water salute"
            m, h, yaw = self.muzzle(u, s["at"])
            j = Obj(f"MX Water Arch {s['reach']}", m, h % 360, u.spec["muzzle"][1])
            s["jets"].append(j)
            self.extra.append(j)

    def salute_water(self, on):
        """The button of a salute that was placed by hand."""
        s = self.salute
        if not s or not s["hand"] or bool(on) == s["on"]:
            return
        if on and s["ready"] < 2:
            self.note("The trucks are not in place yet", "warn")
        elif on:
            self.arch()
        else:
            self.wet.off(s["jets"])                 # what is in the air still comes down
            s["on"], s["jets"] = False, []
            for u in s["team"]:
                u.label = "Ready for the salute"

    def run_salute(self, dt):
        s = self.salute
        if not s:
            return
        if s["hand"]:                               # nothing by itself: the pilot has the button
            if all([self.wet.on(j, dt) for j in s["jets"]]) and s["on"]:
                self.wet.rain(s["at"], s["hdg"], s["reach"])
            return
        along, off = geo.to_local(s["at"], s["hdg"], self.pos)      # metres still to go to the arch, from either side
        if not self.ac["ground"]:
            return
        if not s["on"]:
            s["way"] = 1 if along > 0 else -1
        along *= s["way"]
        if s["ready"] < 2 and not s["on"] and self.gs > 2 and along < 70 + 15 * self.gs and abs(off) < 60:
            # the trucks will not be in place in time: they would end up beside or under the aircraft. Further ahead instead
            spot = None if s.get("moved") else self.salute_site(Route(self.taxi_ahead(1000), 2.0), range(int(max(250, self.gs * 40)) // 10 * 10, 1000, 10), s["reach"] / 2 + 1.5)
            if not spot:
                team = s["team"]
                self.end_salute()
                for u in team:
                    u.label = "Salute called off"
                self.note("The trucks could not get there in time: ask again when you are slower or stopped", "warn")
                return
            c, h, sides = spot
            a, b = s["team"]
            if geo.dist(a.pos, sides[0]) + geo.dist(b.pos, sides[1]) > geo.dist(a.pos, sides[1]) + geo.dist(b.pos, sides[0]):
                a, b = b, a
            s.update(at=c, hdg=h, team=[a, b], ready=0, moved=True, way=0)

            def there():
                s["ready"] += 1
            for u, p in zip((a, b), sides):
                self.arrive(u, p, geo.heading(p, c), "To the salute position", there, lead=9)
            self.note("Salute moved further ahead, so the trucks are in place in time")
            return
        if s["ready"] >= 2 and not s["on"] and along < 210 and abs(off) < 60:
            self.arch()
        if all([self.wet.on(j, dt) for j in s["jets"]]) and s["on"]:          # it has come down by now
            self.wet.rain(s["at"], s["hdg"], s["reach"])
        if s["on"] and along < -(-self.craft.tail + 45):
            team = s["team"]
            self.stop_water()
            for u in team:
                u.label = "Salute done"
            self.note("Salute complete")
            if self.mission and self.mission.get("salute_only"):
                self.after(4.0, lambda: self.mission and self.mission.get("salute_only") and self.dismiss())     # a moment to clear the aircraft, then home
            elif self.mission:
                self.mission["phase"] = "ready"

    # ------------------------------------------------ sick passengers
    def stairs_for(self, sill):
        """(state, top height, top distance) of the stairs for a door sill."""
        return min(self.stairs_rows, key=lambda r: abs(r[1] - sill))        # one of the states whose steps are known

    def type_name(self):
        """What corrections are remembered for."""
        return self.craft.key or self.craft.title or "?"

    def tune(self):
        return self.config["stairs"].get(self.type_name(), {"h": 0.0, "d": 0.0, "f": 0.0})

    def slide_spots(self):
        return self.config["slides"].get(self.type_name(), {})

    def nudge(self, table, name, by):
        """Adds to a remembered correction (f: forward, r: outwards, h: up); by None: back to nothing. Returns by how much it has really changed."""
        rows = self.config[table].setdefault(self.type_name(), {})
        was = rows.get(name, {"f": 0.0, "r": 0.0, "h": 0.0})
        now = {k: 0.0 if by is None else round(max(-8.0, min(8.0, was[k] + float(by.get(k) or 0.0))), 2) for k in was}
        rows[name] = now
        if not any(now.values()):
            del rows[name]
        if not rows:
            del self.config[table][self.type_name()]
        self.save()
        return {k: now[k] - was[k] for k in now}

    def set_spot(self, key, by):
        """Moves a fire on the aircraft; the one on the other side goes along. Remembered for this type."""
        if key not in self.craft.targets() or key.startswith(("gnd", "hold")):
            return
        k, s = pair(key)
        if key.startswith("eng_"):
            i, n = int(key[4:]), len(self.craft.engines)
            k, s = f"eng_{min(i, n + 1 - i)}", 1
        self.nudge("spots", k, by)
        self.craft.moved = self.config["spots"].get(self.type_name(), {})

    def drawn(self):
        """For the drawing on the settings page: what burns or leaks where, before the pilot moved it. One row for both sides:
        [what set_spot is told, what it is remembered as, name, metres behind the nose, metres outwards]."""
        c, rows, n = self.craft, {}, len(self.craft.engines)
        for key, (name, f, r, _) in c.targets().items():
            if key.startswith(("gnd", "hold")):
                continue
            df, dr, _ = c.shift(key)
            f, r = f - df, r - dr
            k = f"eng_{min(int(key[4:]), n + 1 - int(key[4:]))}" if key.startswith("eng_") else pair(key)[0]
            if k not in rows or r > rows[k][4]:
                rows[k] = [key, k, name, round(c.nose - f, 2), round(abs(r), 2)]
        eng = sorted((x for x in rows.values() if x[1].startswith("eng_") and x[4] > 0.5), key=lambda x: x[4])
        word = {"wing": "Wings", "gear_n": "Nose gear", "brake": "Main gear", "leak": "Under the wings"}
        for k, x in rows.items():
            x[2] = word.get(k, x[2])
        for x, name in zip(eng, ("Engines",) if len(eng) == 1 else ("Inner engines", "Outer engines")):
            x[2] = name
        return list(rows.values())

    def remembered(self):
        """[(aircraft type, what was moved there)] for the settings page."""
        words = (("doors", "doors"), ("slides", "slides"), ("stairs", "stairs"), ("spots", "fires and leaks"))
        out = {}
        for table, word in words:
            for kind, rows in self.config[table].items():
                if any(rows.values()):
                    out.setdefault(kind, []).append(word)
        return sorted(out.items())

    def forget_places(self, kind):
        """What was moved on one type of aircraft goes back to where it was."""
        if kind == self.type_name():
            if self.evac.on and self.config["doors"].get(kind):
                self.note("Pack the slides up first, then change the doors", "warn")
                return
            self.doors.order({"do": "back"})
            for door in list(self.slide_spots()):
                self.evac.move(door=door, **self.nudge("slides", door, None))
            t = self.tune()
            self.set_tune(**{k: -t[k] for k in "hdf"})
            self.craft.moved = {}
        for table in ("doors", "slides", "stairs", "spots"):
            self.config[table].pop(kind, None)
        self.save()

    def set_slide(self, door, by):
        """Moves the slides, all of them or those at one pair of doors. Remembered for this type."""
        if door != "all" and door not in self.evac.names():
            return
        self.evac.move(door=door, **self.nudge("slides", door, by))

    def exits(self):
        """Ways off the aircraft that can be used here: rear, rear_r, front_l, front_r (all with stairs) and jetway."""
        return [k for k, why in self.ways_off().items() if why is None] or ["rear"]

    def ways_off(self):
        """Every way off this aircraft: {rear, rear_r, front_l, front_r, jetway: None, or in a few words why nobody can use it here and now}."""
        if not self.ac or not self.airport:
            return {"rear": None}
        c, st = self.craft, self.at_stand()
        running = bool(self.ac["engines"] and c.engines)
        jetway = bool(st and getattr(st, "jetway", False) and self.stopped)

        def why(f, r, sill, side):
            if self.too_high(sill):
                return "too high for the stairs"
            if side is None:
                return None
            if any(self.engine_zone((f, side * (abs(r) + d))) for d in (1, 5, 9, 13, 17)):
                return "too close to a running engine" if running else "too close to an engine"
            if running:                             # the vehicle beside the stairs has to stand clear of the engines too, and not ahead of the nose
                foot = side * (abs(r) + (1.5 + sill if sill < 2.1 else 4.52 + self.stairs_for(sill)[2]))
                if not self.beside(f, foot, side, 1.1, []):
                    return "no room beside it while the engines run"
            return None
        f, r, sill, _ = c.rear_door()               # as far from the engines as it gets, unless they are at the tail
        tail = running and all(q[0] < c.wing_te for q in c.engines)
        out = {"rear": why(f, r, sill, (1 if r > 0 else -1) if tail else None)}
        d = c.rear_right() if c.key != "AT7" and "stairs" not in self.missing else None
        if d and d[2] >= 2.1:
            out["rear_r"] = why(*d[:3], 1 if tail else None)
        for name, side in (("front_l", -1), ("front_r", 1)):
            f, r, sill, _ = c.front_door(side)
            low = sill < 2.1
            if c.edits and not doorset.ways(c, side):           # the pilot removed them all there
                continue
            if jetway and side < 0 or f <= c.rear_door()[0] + 2 or c.key == "AT7" or low and side > 0 or not low and "stairs" in self.missing:
                continue
            out[name] = why(f, r, sill, side)
        if jetway:
            out["jetway"] = self.jetway.closed()
        return out

    def beside(self, f, foot, s, longer, used):
        """Where the vehicle stops at stairs whose foot is at (f, foot), on side s: (which way the people turn there, how far ahead of the stairs, which way
        it faces, how much further out than usual), or None. Aft of them, or ahead if a wing or an engine is in the way."""
        ways = [(-1, -9.5, 125, 0.0), (1, 7.0, 55, 0.0), (-1, -14.0, 125, 0.0), (-1, -6.5, 125, 4.0), (-1, -6.5, 125, 8.0)]          # the last two: a wing close behind the door
        if self.ac["engines"]:                      # further out, away from the intakes
            ways = [(-1, -6.5, 125, 4.0), (-1, -6.5, 125, 8.0), *ways]
        for lean, ahead, turn, out in ways:
            p = self.van_place(f, foot, s, longer, ahead, turn, out)
            ends = [geo.step(p[::-1], s * turn, k)[::-1] for k in (-3.7 - longer, 0.0, 3.7 + longer)]
            if self.craft.clearance(p) > MARGIN + 1.5 + longer / 2 and not any(self.engine_zone(q) for q in (ends if self.ac["engines"] else [p])) and (self.front_open() or p[0] < self.craft.nose - 2) and all(geo.dist(self.w(*p), x) > 8 for x in used):
                return lean, ahead, turn, out
        return None

    @staticmethod
    def van_place(f, foot, s, longer, ahead, turn, out=0.0):
        return f + ahead + longer * math.cos(math.radians(turn)), foot + s * (4.5 + out + longer * (2 + math.sin(math.radians(turn))))          # a long one needs more room to turn there

    def too_high(self, sill):
        """An aircraft that leans or lies on its nose has doors that no stairs reach."""
        return self.craft.down is not None and sill > self.stairs_rows[-1][1] + 0.3

    def pick_exit(self, who, exit_):
        """What was asked for, if it is possible; otherwise at random for the police, and the rear door for everybody else."""
        can = [x for x in self.exits() if x not in self.taken_exits()]
        if not can:
            return None
        if exit_ in can:
            return exit_
        if who != "board":                      # nobody is led through thick smoke, as long as there is another way
            can = [x for x in can if not self.fires.smoky(self.craft.way_out(x)[0])] or can
        front = [x for x in can if not x.startswith("rear") and not (x != "jetway" and self.ac["engines"] and "rear" in can)]          # beside running engines only when the pilot says so
        return self.rng.choice(front or can) if who in ("police", *INSIDE) and front or "rear" not in can else "rear"

    def taken_exits(self):
        """Doors where a crew is at work, or where stairs are still being packed up."""
        out, team = {m["exit"] for m in self.jobs}, self.teams()
        for u in self.units:
            if u.kind == "stairs" and (u.obj.state > 0 or u.creep) and u not in team and not u.obj.dead:
                f, r = self.l(u.pos)
                for x in ("rear", "rear_r", "front_l", "front_r"):
                    d = self.craft.way_out(x)
                    if abs(d[0] - f) < 7 and d[1] * r > 0:
                        out.add(x)
        return out

    def open_doors(self):
        """Every door that is open: {name: (ahead, right, height of its sill, is it a cargo door)}. As the simulator says, and those that were used
        without it saying so: where a crew went in, the exits with slides, and cargo doors that the pilot added."""
        c, out = self.craft, {}
        base, holds = c.datum(), doorset.holds(c)
        for f, r, up, cargo in (self.ac or {}).get("doors") or ():
            h, name = up + base, f"door {f:.0f} {r > 0:d}"
            sill = max(0.6, min(c.sill + 0.6, h)) if cargo else h if abs(h - c.sill) < 1.0 else c.sill
            r = math.copysign(min(abs(r), c.width / 2 + 0.2), r)
            if cargo:
                c.told.add((f, r))
                i = next((i for i, q in enumerate(c.holds) if math.dist(q[:2], (f, r)) < 1.5), None)
                if i is not None and c.edits:               # where the pilot put it, if it is still wanted
                    q = next((q for q in holds if q[0] == f"cargo {i + 1}"), None)
                    if not q:
                        continue
                    _, f, r, sill, _ = q
            elif c.edits:
                q = doorset.kept(c, [(f, r, sill, 0.0)])
                if not q:
                    continue
                f, r, sill, _ = q[0]
            out[name] = (f, r, sill, bool(cargo))
        if self.stopped and not self.ac["engines"]:
            for q in holds:
                if q[4] and not any(abs(q[1] - x[0]) < 3.0 and q[2] * x[1] > 0 and x[3] for x in out.values()) and doorset.opened(c, q):
                    out[q[0]] = (*q[1:4], True)
        more = [("used" + str(m["id"]), *m["door"]) for m in self.jobs if m["step"] == 6 and m["exit"] not in ("jetway", "")]
        if self.evac.on:
            more += [(x.name, x.f, x.side * x.out, x.sill) for x in self.evac.exits if x.state > 5 or not x.model]
        for name, f, r, sill in more:
            if not any(abs(f - q[0]) < 1.6 and q[1] * r > 0 for q in out.values()):
                out[name] = (f, r, sill, False)
        return out

    def board_start(self, item=None):
        """Firefighters go on board with extinguishers. item: what they bring out, see items.py. None: not now, ask again. False: it cannot be done here."""
        if any(m["who"] == "board" for m in self.jobs) or not self.stopped or not self.airport or self.evac.on or self.evac.wait or not self.pick_exit("board", None):
            return None
        return self.medical_start(0, "walk", "board", item=item)

    def medical_start(self, count=1, how="walk", who="medic", exit_=None, cuffs=False, serious=None, item=None):
        """A crew for the passengers. Several can be at work, each at a door of its own; when all doors are taken, the next one waits for its turn.
        serious: whether a doctor comes with the paramedics; None: not known, now and then one does."""
        if not self.dry():
            return False
        if self.evac.on and how != "ground":
            self.note("The slides are out: pack them up first", "warn")
            return False
        who = who if who in ESCORT else "medic"
        title, crew, kind, vehicle, away = ESCORT[who]
        inside = who in INSIDE
        how = how if who == "medic" else "walk"
        if how == "ground":
            return self.injured_start()
        if not self.stopped:
            self.note("Stop the aircraft and set the parking brake first; the engines can keep running", "warn")
            return False
        if not self.airport:
            return False
        if how=="wheelchair":
            if "jetway" not in self.exits():
                self.note("Wheelchair pickup requires a connected jetway with a level apron exit","warn")
                return False
            exit_="jetway"
        way = self.pick_exit(who, exit_)
        if how=="wheelchair" and way!="jetway":
            self.note("The jetway is occupied. Wait for it to clear before requesting a wheelchair","warn")
            return False
        next_ = who == "board" and any(m["who"] == "board" for m in self.jobs)            # one thing after the other
        if not way or next_:
            if len(self.queue) < 4:
                self.queue.append((count, how, who, exit_, cuffs, serious, item))
                self.note(f"{crew}: one item after the other" if next_ else f"{crew}: every door they could use is taken, they come as soon as one is free")
            return True
        self.mission = self.mission or {"where": "now", "want": {}, "label": "", "phase": "onscene"}
        self.mission["phase"], self.parked_at = "onscene", self.pos
        taken = self.teams()
        free = [u for u in self.around if u not in taken and u not in self.hoses.values()]         # the others have their hands full
        if who == "board" and not any(u.kind == kind for u in free) and any(u.kind == "crash" for u in free):
            kind = "crash"
        have = sum(u.kind == kind for u in self.around) + (not any(u.kind == kind for u in free))
        f, r, sill, _ = self.craft.way_out(way)
        s, jetway = (1 if r > 0 else -1), way == "jetway"           # s: which side of the aircraft
        low = sill < 2.1 or jetway              # commuter types: a step down, or stairs of their own
        if not low and self.too_high(sill):
            self.note("The aircraft is " + self.craft.down[3] + ": no stairs reach that door", "warn")
            return False
        if not low and "stairs" in self.missing:
            self.note("There are no stairs for this aircraft yet. " + self.lacking, "warn")
            return False
        t = self.tune()
        name = {"rear": "rear left door" if s < 0 else "rear door", "rear_r": "rear right door", "front_l": "front left door", "front_r": "front right door", "jetway": "jetway"}[way]
        self.job_no += 1
        m = Job({"id": self.job_no, "who": who, "stage": f"Stairs and {vehicle} on the way", "step": 0, "count": 0 if inside else max(1, min(4, int(count))), "left": 0, "how": how, "cuffs": bool(cuffs) and who == "police", "exit": way, "side": s, "name": name,
                        "team": [], "stairs": None, "amb": None, "people": [], "door": (f + t["f"], r, sill), "hold": False, "item": item if who == "board" else None})
        if who == "medic":                      # never fewer than two of them; a doctor is the third one, if it is serious
            m["assistance"]=how if how in ("limp","assisted","guarded") else "guarded" if how=="walk" and serious else None
            m["with_doctor"] = bool(serious) if serious is not None else count >= 3 or self.rng.random() < (0.75 if how == "stretcher" else 0.35)
        pair = who == "police" and m["count"] > 2
        if pair:
            # Reserve two empty cars even when another job already has a patrol.
            available = [u for u in free if u.kind == kind and not u.riders and not u.aboard]
            have = sum(u.kind == kind for u in self.around) + max(0,2-len(available))
        self.jobs.append(m)
        steps = [u for u in self.around if u.kind == "stairs"]
        new = self.ensure_units({kind: have, **({} if low else {"stairs": len(steps) + all(u in taken for u in steps)})}, False)
        st = None if low else next((u for u in self.around if u.kind == "stairs" and u not in taken), None)
        am = min((u for u in self.around if u.kind == kind and u not in taken), key=lambda u: (u in self.hoses.values(), geo.dist(u.pos, self.pos)), default=None)
        if pair:
            cars = sorted((u for u in self.around if u.kind == kind and u not in taken
                           and not u.riders and not u.aboard and u not in self.hoses.values()),
                          key=lambda u: geo.dist(u.pos,self.pos))
            if len(cars)<2:
                self.jobs.remove(m)
                self.station(new)
                self.note("Two available police cars are needed for this group","warn")
                return False
            am,m["second"] = cars[:2]
        if not am or not (st or low):                                   # there are so many vehicles that no more can come
            self.jobs.remove(m)
            self.station(new)
            return False
        longer = max(0.0, am.spec["len"] - KINDS["ambulance"]["len"]) / 2          # its rear stands where that of an ambulance would
        m.update(left=m["count"], stairs=st, amb=am, team=[u for u in (st, am) if u])
        state, _, reach = self.stairs_for(sill + t["h"])
        m["state"] = state
        m["origin"] = r + s * (0.12 + reach + t["d"])                  # where the stairs truck ends up, right of centre
        m["foot"] = r + s * (6.5 if jetway else 1.5 + sill) if low else m["origin"] + 4.4 * s
        if low:
            m["step"], m["stage"] = 3, f"{vehicle.capitalize()} on the way"
        out = (self.hdg - 90 * s) % 360                                 # the stairs face the aircraft
        # the ambulance stops aft of the stairs' foot, its rear doors towards it, facing away; at a front door ahead of it if a wing or an engine is in the way
        q = [u.goal if u.moving and u.goal else u.pos for u in self.units if u is not am and not u.hidden]
        m["lean"], ahead, turn, further = way != "rear" and (self.beside(f, m["foot"], s, longer, q) or self.beside(f, m["foot"], s, longer, [])) or (-1, -9.5, 125, 0.0)
        spot = self.van_place(f, m["foot"], s, longer, ahead, turn, further)
        m["spot"] = self.w(*spot), (self.hdg + s * turn) % 360
        if pair:
            other = m["second"]
            foot = self.w(f,m["foot"])
            used = [m["spot"][0],foot] + [u.goal if u.moving and u.goal else u.pos
                for u in self.units if u not in (am,other,st) and not u.hidden]
            # Face away from the foot of the stairs, leaving an unobstructed
            # approach to either rear door without crossing the first car.
            places = (self.w(f+df,m["foot"]+s*dr) for dr in (10,14,18,24,30)
                      for df in (0,-6,6,-12,12,-18,18))
            place = next((pt for pt in places if self.free(pt,used)
                          and geo.seg_point(used[0],foot,pt)[0]>4.5),None)
            if place is None:
                self.jobs.remove(m)
                self.station(new)
                self.note("No clear space for the second police car","warn")
                return False
            m["team"].append(other)
            m["second_spot"] = place,geo.heading(foot,place)
            self.send(other,*m["second_spot"],"Second police car at the "+name,
                      lambda: self.med_arrived(m,"second"),lead=8)
        self.send(am, self.w(*spot), (self.hdg + s * turn) % 360, "To the " + name, lambda: self.med_arrived(m, "amb"), lead=8)
        if st:
            self.send(st, self.w(m["door"][0], m["origin"] + 5.0 * s), out, "To the " + name, lambda: self.med_arrived(m, "stairs"), lead=12, strict=False)
        other = next((u for u in self.around if u.kind == kind and u is not am and u not in taken), None) if not pair and not way.startswith("rear") and who == "police" else None
        for df, dr in ((0, 8), (-8, 6), (8, 6), (0, 16)) if other else ():       # a second police car close by
            p = (spot[0] + df, spot[1] + s * dr)
            if self.free(self.w(*p), [u.goal if u.moving and u.goal else u.pos for u in self.units if u is not other and not u.hidden]):
                m["team"].append(other)
                self.send(other, self.w(*p), (self.hdg + s * turn) % 360, "To the " + name, lambda: self.on_scene(other))
                break
        self.station([u for u in new if u not in m["team"]])
        if who == "board":
            self.fires.for_crew()
        if how!="wheelchair":
            self.cabin.open(m)
        return True

    def injured_start(self):
        """Somebody lies beside the aircraft: a paramedic looks after them first, then the stretcher takes them to the ambulance."""
        if not self.stopped:
            self.note("Stop the aircraft and set the parking brake first", "warn")
            return False
        if not self.airport:
            return False
        c = self.craft
        door = c.rear_door()[0]
        spots = [(f, side * r) for r in (c.width / 2 + 5, c.width / 2 + 9, c.span / 2 + 4) for f in (door - 3, c.wing_te - 4, door - 9) for side in (-1, 1)]
        taken = [u.goal if u.moving and u.goal else u.pos for u in self.units if not u.hidden]
        good = [p for p in spots if c.clearance(p) > 2.2 and all(geo.dist(self.w(*p), q) > 8 for q in taken) and all(geo.dist(p, m["door"][:2]) > 6 for m in self.jobs)]
        f, r = good[0] if good else spots[-2]
        side = -1 if r < 0 else 1
        self.mission = self.mission or {"where": "now", "want": {}, "label": "", "phase": "onscene"}
        self.mission["phase"], self.parked_at = "onscene", self.pos
        busy, here = self.teams(), [u for u in self.around if u.kind == "ambulance"]
        new = self.ensure_units({"ambulance": len(here) + all(u in busy for u in here)}, False)
        at = self.w(f, r)
        am = min((u for u in self.around if u.kind == "ambulance" and u not in busy), key=lambda u: geo.dist(u.pos, at), default=None)
        if not am:
            return False
        out = self.hdg + 90 * side                  # away from the aircraft
        patient = Person("MX Injured", at, (out + 90 + self.rng.uniform(-20, 20)) % 360, stand=self.rng.choice((0.0, 2.0)))
        self.job_no += 1
        m = Job({"id": self.job_no, "who": "medic", "stage": "Ambulance on the way", "step": 3, "count": 1, "left": 1, "how": "ground", "team": [am], "stairs": None, "amb": am, "exit": "", "side": side, "name": "rear door",
                        "people": [patient], "patient": patient, "door": (f, r, 0.0), "hold": False})
        self.jobs.append(m)
        self.people.append(patient)
        m["spot"] = self.w(f - 5, r + 8 * side), (self.hdg + 145 * side) % 360
        self.send(am, self.w(f - 5, r + 8 * side), (self.hdg + 145 * side + 360) % 360, "To the injured person", lambda: self.med_arrived(m, "amb"), lead=8)
        self.station([u for u in new if u is not am])
        return True

    def injured_treat(self, m):
        m["step"], m["stage"] = 4, "The paramedic is with the injured person"
        am, at, h = m["amb"], m["patient"].obj.pos, m["patient"].obj.hdg
        back = am.loading_point(am.pos, am.hdg)
        side = 90 if abs(geo.turn(h + 90, geo.heading(at, back))) < 90 else -90         # the one nearer to the ambulance
        chest = geo.step(at, h, -0.35)
        spot = geo.step(chest, h + side, .76)
        m["back"], m["wait"] = back, geo.step(geo.step(at, h, -1.9), h + side, 0.6)
        p = Clinician("MX Paramedic", back, am.hdg, speed=1.9)
        d = Clinician(self.somebody("MX Doctor"), geo.step(back, am.hdg + 90, 0.8), am.hdg, speed=1.6)            # stands on the other side
        around = geo.step(geo.step(at, h, 1.6), h - side, 0.4)
        d.go([geo.step(geo.step(at, h, 1.6), h + side, 1.2), around, geo.step(geo.step(at, h, 0.2), h - side, 1.2)], d.examine)
        d.face, m["doctor"], m["around"] = geo.heading(geo.step(at, h - side, 1.2), chest) % 360, d, around
        m["people"] += [p, d]
        self.people += [p, d]
        self.rear_out(m, am, p, d)

        def kneel():
            if m not in self.jobs:
                return
            p.face = geo.heading(spot, chest)
            p.examine()
            m["kit"]=self.effect("MX Medical Bag",geo.to_world(spot,p.face,.26,-.46),p.face,0.,0.)
            self.extra.append(m["kit"])
            m["kit_time"]=self.clock
            m["medic"], m["stage"] = p, "Looking after the injured person"
            treatment=self.rng.uniform(35,60)
            m["pack_at"]=self.clock+treatment-2.8
            self.after(treatment, lambda: m in self.jobs and self.injured_fetch(m))
        p.go([spot], kneel)

    def rear_out(self, m, u, *people):
        """They come out of the rear of the ambulance, or out of the doors of the police car, once those are open."""
        u.flag(CAB if m["who"] in ("police", "fire") else REAR)
        if m["who"] == "police":
            u.rear_side = 0
            # Pickup opens only the assigned rear door once the passenger arrives.
        for i, p in enumerate(people):
            p.wait = (1.5 if "cab" in u.spec else 1.3) + (1.95 if m["who"]=="police" else .3) * i
            if not isinstance(p,Stretcher):
                if m["who"]=="fire":
                    # The route to the aircraft starts beside the nearer cab door.
                    p.obj.pos=people[0].obj.pos
                    access.exit_vehicle(u,p)
                else:
                    access.exit_vehicle(u,p,1 if i%2==0 else -1,u.kind in ("ambulance","engineer"))
        self.after(1.5 if "cab" in u.spec else 1.3, lambda: m in self.jobs and u in m["team"] and u.flag(OUTSIDE))

    def injured_fetch(self, m):
        """The stretcher crew comes; the paramedic makes room and walks back with them, like the doctor."""
        m["step"], m["stage"] = 6, "The stretcher is coming"
        p, at, back = m.pop("medic"), m["patient"].obj.pos, m["back"]
        crew = Stretcher(back, m["amb"].hdg, speed=1.2)
        m["people"].append(crew)
        self.people.append(crew)
        p.speed = 1.2


        def lift():
            if m not in self.jobs:
                return
            m["stage"] = "Securing the patient on the stretcher"
            m["patient"].obj.dead = True
            m["people"].remove(m["patient"])
            crew.load = 2
            crew.field_action=50.
            m["securing"]=(self.clock,crew,p,m["doctor"],depart)

        def depart():
            m["stage"] = "To the ambulance"
            crew.go([back], lambda: self.med_loaded(m, crew, False))
            self.after(2, lambda: m in self.jobs and p.go([back], lambda: self.med_loaded(m, p, False)))
            d = m["doctor"]
            d.speed = 1.2
            self.after(3.5, lambda: m in self.jobs and d.go([m["around"], back], lambda: self.med_loaded(m, d, False)))
        kit=m.pop("kit",None)
        if kit:
            kit.dead=True
        medical_moves.ground(self,m,p,crew,lift)

    def med_arrived(self, m, who):
        if m not in self.jobs:
            return
        m[who + "_in"] = True
        if who == "second":
            m["second"].label = "Waiting for the remaining passengers"
            return
        if who == "stairs" and not self.measure_stairs(m):
            self.jobs.remove(m)
            self.end_job(m, "The ground is too far below that door here for stairs")
            return
        if who == "stairs":
            m["step"], m["stage"] = 1, "Raising the stairs"
            m["stairs"].label = "Raising"
            if self.config["instant"]:
                m["stairs"].obj.state = m["state"]
                m["stairs"].put(self.w(m["door"][0], m["origin"]), self.hdg - 90 * m["side"])
                self.med_docked(m)
        else:
            m["amb"].label = "With the injured person" if m["how"] == "ground" else "Waiting by the " + ("stairs" if m["stairs"] else m["name"])

    def measure_stairs(self, m):
        """They stand in front of the door: how high is it really above the ground here? False: too high for them."""
        (f, r, sill), s, o = m["door"], m["side"], m["stairs"].obj
        level = self.over_sea(f, r, sill)
        if level is None or o.ground is None:
            return True
        high = (level - o.ground) / 3.28084
        if abs(high - sill) < 0.12:
            return True
        if not 1.4 < high < self.stairs_rows[-1][1] + 0.45:
            return False
        t = self.tune()
        state, _, reach = self.stairs_for(high + t["h"])
        origin = r + s * (0.12 + reach + t["d"])
        m["nearer"], m["foot"] = (m["origin"] - origin) * s, m["foot"] + origin - m["origin"]
        m["door"], m["state"], m["origin"], m["high"] = (f, r, high), state, origin, high
        return True

    def run_medical(self, dt):
        for m in list(self.jobs):
            medical_moves.tick(self,m)
            if m in self.jobs:
                self.run_job(m, dt)
        if self.queue and self.clock > self.look_queue:
            self.look_queue = self.clock + 1.0
            if not self.stopped or self.evac.on or not self.airport:
                self.queue = []
            for q in self.queue:
                if self.pick_exit(q[2], q[3]) and not (q[2] == "board" and any(m["who"] == "board" for m in self.jobs)):
                    self.queue.remove(q)
                    self.medical_start(*q)
                    break

    def door_is_open(self, m):
        """Of several aircraft it is known which doors are open, of others only whether the one that was asked about is."""
        if any(abs(f - m["door"][0]) < 2.5 and r * m["side"] > 0 for f, r, *_ in self.ac.get("doors") or ()):
            return True
        return bool(self.ac.get("door")) and m is next(x for x in self.jobs if x["step"] == 5)

    def run_job(self, m, dt):
        if m.get("exchange"):
            source,receiver,prop,start,pos=m["exchange"]
            t=min(1.,(self.clock-start)/2.6)
            source.field_action=4+.4*t
            receiver.field_action=4+.4*(1-t)
            prop.alt=None
            prop.pos=geo.lerp(pos,geo.lerp(source.obj.pos,receiver.obj.pos,.70),medical_moves.ease(t))
            deck=source.obj.h+(receiver.obj.h-source.obj.h)*medical_moves.ease(t)
            prop.h=deck+.36*medical_moves.ease(3*t)
        if m.get("second") and any(u.obj.dead for u in (m["amb"],m["second"])):
            self.end_medical("Police car unavailable",m["id"])
            return
        pickup = m.get("pickup")
        if pickup:
            self.police_pickup(m,dt)
            if m not in self.jobs or m.get("pickup") is not pickup:
                return
        st = m["stairs"]
        o = st.obj if st else None
        signs = (m["step"], m["stage"], pickup and pickup.stage, *(round(v) for u in (m["amb"], st, m.get("second")) if u for v in (*u.pos, u.obj.state)), *(round(v) for p in m["people"] for v in p.obj.pos))
        if signs != m.get("signs"):
            m["signs"], m["since"] = signs, self.clock
        elif self.clock - m["since"] > STUCK:
            m["since"] = self.clock
            self.unstick(m)
            return
        if pickup:
            return
        if m["step"] == 1:
            o.state = min(m["state"], o.state + 22 * dt)
            if o.state >= m["state"]:
                m["step"], m["stage"] = 2, "Docking the stairs"
                st.creep, st.done = (5.0 + m.get("nearer", 0.0), 0.6), lambda: self.med_docked(m)
        elif m["step"] == 3 and m.get("amb_in") and m["how"] == "ground":
            self.injured_treat(m)
        elif m["step"] == 3 and m.get("amb_in") and (not m.get("second") or m.get("second_in")):
            m["step"], m["stage"] = 4, ESCORT[m["who"]][1] + (" going up" if m["exit"] != "jetway" else " going to the jetway")
            if m["how"]=="wheelchair":
                self.recall(m["amb"])
                medical_moves.chair(self,m)
            else:
                self.med_crew(m)
        elif m["step"] == 5 and (m["hold"] == "go" or self.clock > m["door_by"] or self.door_is_open(m)):
            m["step"] = 6
            self.med_board(m)

    def unstick(self, m):
        """Nothing has moved for a long time: whatever they wait for, they carry on without it."""
        am, st = m["amb"], m["stairs"]
        if m.get("pickup"):                     # on the way to the police car: this one gets in at once, the others follow as usual
            m["pickup"].skip()
            return
        if m["step"] < 3 and st:
            st.obj.state = m["state"]
            st.put(self.w(m["door"][0], m["origin"]), self.hdg - 90 * m["side"])
            self.med_docked(m)
        elif m["step"] == 3:
            if m.get("second") and not m.get("second_in"):
                m["second"].put(*m["second_spot"])
                self.med_arrived(m,"second")
            am.put(*m["spot"])
            self.med_arrived(m, "amb")
        elif m["step"] == 4 and m["how"] != "ground":
            self.med_at_door(m)
        elif m["step"] >= 4:                    # whoever is still out there is taken along
            m["left"] = 1
            for p in list(m["people"]):
                p.done = None
                if m in self.jobs and p in m["people"]:
                    self.med_loaded(m, p, m["how"] == "stretcher" and p is not m.get("doctor"))

    def med_board(self, m):
        """Like GSX: the crew step in through the door, and come back out with the passengers a little later."""
        if m["how"] == "stretcher":
            self.med_carry(m)
            return
        f, r, sill = m["door"]
        crew, s = list(m["people"]), m["side"]
        out, deep = (*self.w(f, r + 0.2 * s), sill), [(*self.w(f, r - 1.0 * s), sill)]
        inner = {id(p): (*self.w(f - 0.7 - 0.9 * i, r - 2.3 * s), sill) for i, p in enumerate(crew)}        # each their own place in the cabin
        scene = m.get("scene")
        if scene:                               # seen in there, too: from the aisle on
            inner = {id(p): scene.spot(0) for p in crew}
        if m["exit"] == "jetway":               # up the steps of the jetway: from outside nobody is seen in there
            out = (*self.w(f - 3.0, m["foot"]), 0.0)
            deep, inner = [out], {id(p): out for p in crew}
        m["stage"], m["inside"] = ESCORT[m["who"]][1] + " going on board", 0
        spots = {id(p): (*p.obj.pos, p.obj.h) for p in crew}

        def gone(p):
            if m not in self.jobs:
                return
            if scene:
                scene.enter(p)
            else:
                p.obj.dead = True               # in the cabin: out of sight
            m["inside"] += 1
            if m["inside"] == len(crew):
                m["stage"] = "In the cabin with the passenger" + ("s" if m["count"] > 1 else "") if m["count"] else "In the cabin with the extinguishers" if m["who"] == "board" else "In the cockpit, having a look"
                long = self.rng.uniform(15, 30) if m["count"] else self.rng.uniform(40, 65)
                if m["who"] == "board":
                    self.after(long * 0.6, lambda: m in self.jobs and self.fires.fought())
                self.after(long, back)
                if scene:
                    scene.work(long)

        def back():
            if m not in self.jobs:
                return
            if scene and (scene.securing or (m["cuffs"] and crew[0].way)):
                self.after(.25,back)
                return
            if scene and m.get("item") and m["item"][1] in (3,4,6) and scene.item and not m.get("passed"):
                m["passed"]=True
                source,receiver=crew[0],m["last"]
                source.go([scene.spot(1.75)])
                receiver.go([scene.spot(.55)])
                source.face,receiver.face=(scene.into+180)%360,scene.into
                m["stage"]="Passing the item at the cabin door"
                def handover():
                    if m not in self.jobs:
                        return
                    if source.way or receiver.way:
                        self.after(.2,handover)
                        return
                    m["exchange"]=(source,receiver,scene.item,self.clock,scene.item.pos)
                    self.after(2.6,back)
                self.after(.4,handover)
                return
            m.pop("exchange",None)
            m["stage"], m["out"] = "Coming out", 0
            if m.get("item"):                   # the one who comes out first has it in the hand
                m["stage"] = "Bringing out " + items.one(m["item"][0])
                m["last"].load = m["item"][1]
                m["last"].obj.state += 10 * m["item"][1]
                if scene:
                    scene.take()

            def comes(p):
                if m in self.jobs:
                    self.reappear(p, inner[id(p)] if m["exit"] != "jetway" else out, [deep[0], out, spots[id(p)]], outside, s)
            for i, p in enumerate(reversed(crew)):
                self.after(1.8 * i, lambda p=p: m in self.jobs and (scene.out(p, lambda: comes(p)) if scene else comes(p)))

        def outside():
            m["out"] += 1
            if m["out"] == len(crew) and m in self.jobs:
                m["stage"] = "Bringing the passengers down" if m["count"] else "Bringing out " + items.one(m["item"][0]) if m.get("item") else "Going back to their " + ESCORT[m["who"]][3]
                self.med_next(m)
        for i, p in enumerate(crew):
            self.after(1.6 * i, lambda p=p: m in self.jobs and p.go([out] + deep + [inner[id(p)]], lambda: gone(p)))

    def med_carry(self, m):
        """Into the cabin, the doctor first; the stretcher comes back out with a passenger, and as often as there are more. The doctor stays in there until the last one."""
        s, d, p = m["side"], m.get("doctor"), m["people"][0]
        doors, scene = self.med_inside(m), m.get("scene")
        m["stage"] = "The doctor and the paramedic are going on board"

        def gone(q):
            if m not in self.jobs:
                return
            if scene:
                scene.enter(q)
            else:
                q.obj.dead = True               # in the cabin: out of sight
            if q is p:
                m["stage"] = "In the cabin with the passenger" + ("s" if m["left"] > 1 else "")
                self.after(self.rng.uniform(15, 30), out)

        def out():
            if m not in self.jobs:
                return
            m["stage"] = "Bringing the passengers down" if m["count"] > 1 else "Bringing the passenger down"
            p.load = 2

            def comes(q, on):
                way = lambda: m in self.jobs and q in m["people"] and self.reappear(q, doors[-1], doors[-2::-1] + self.stair_way(m)[1:], lambda: self.med_loaded(m, q, on), s)
                if m in self.jobs and q in m["people"]:
                    scene.out(q, way) if scene else way()
            if scene:
                scene.take()
            comes(p, True)
            if m["left"] == 1 and d in m["people"]:         # close behind the last one
                self.after(4.5, lambda: comes(d, False))
        m["into"] = lambda: p.go([m.pop("foot_first"), *doors] if "foot_first" in m else doors, lambda: gone(p))
        if d in m["people"]:
            d.go(doors, lambda: gone(d))
        self.after(2.5, lambda: m in self.jobs and m["into"]())

    def med_inside(self, m):
        """The last steps, from the platform to where nobody is seen any more."""
        f, r, sill = m["door"]
        s = m["side"]
        if m["exit"] == "jetway":               # up its steps
            return [(*self.w(f - 3.0, m["foot"]), 0.0)]
        return [(*self.w(f, r + 0.2 * s), sill), (*self.w(f, r - min(2.4, abs(r)) * s), sill)]

    def reappear(self, p, at, way, done, side):
        """Somebody comes out again: from this place, or from where they are seen in the cabin."""
        o = p.obj
        p.face, p.stand = None, 0.0
        if not o.dead:
            if isinstance(p, Stretcher):
                p.turn_round()
            p.go([at, *way], done)
            return
        p.obj = Obj(o.title, at[:2], (self.hdg + 90 * side) % 360, at[2], o.state)
        self.people.append(p)
        p.go(way, done)

    def med_docked(self, m):
        if m in self.jobs:
            m["step"], m["stage"] = 3, "Stairs in place, waiting for the " + ESCORT[m["who"]][3]
            m["stairs"].label = "At the " + m["name"]

    def stair_way(self, m, below=99.0):
        """Waypoints from inside the cabin door down the steps to the vehicle's rear doors; only those up to `below` metres ahead of the stairs' origin."""
        f, r, sill = m["door"]
        am, s = m["amb"], m["side"]
        at, hdg = (am.goal, am.goal_hdg) if am.moving and am.goal else (am.pos, am.hdg)          # on its way to another place: they meet it there
        back = [(*am.loading_point(at, hdg), 0.0)]
        if m["who"] == "fire":                  # round its corner to the door of the crew's cabin
            foot = self.w(f, m["foot"])
            by = min((1, -1), key=lambda k: geo.dist(geo.to_world(at, hdg, 0.0, 2.1 * k), foot))
            back = [(*geo.to_world(at, hdg, z, am.spec.get("cab_side", 2.0) * by), 0.0)
                    for z in (-am.spec["len"]/2, am.spec.get("cab", am.spec["len"] * 0.2))]
        inside = (*self.w(f, r - 1.0 * s), sill)
        if m["exit"] == "jetway":
            return [(*self.w(f - 3.0, m["foot"]), 0.0), (*self.w(f - 3.6, m["foot"] + 1.5 * s), 0.0), *back]
        if not m["stairs"]:
            return [inside, (*self.w(f, r + 0.2 * s), sill), (*self.w(f, m["foot"]), 0.0), *back]
        _, _, reach = row = next(x for x in self.stairs_rows if x[0] == m["state"])
        line = stair_line(self.stairs_treads[row[0]], reach, m["how"] == "stretcher")
        pts = [(*self.w(f, m["origin"] - s * z), h) for z, h in reversed(line) if z <= below]
        axis = geo.step((0., 0.), self.hdg - 90 * s, 1.)
        pts = list(motion.stair_path(pts, self.stairs_treads[row[0]], self.w(f, m["origin"]), axis))
        return ([inside] if below > 90 else []) + pts + [(*self.w(f + 1.5 * m["lean"], m["foot"] + 2.2 * s), 0.0), *back]

    def platform(self, m, back, side):
        """A place to stand on the platform: metres from the door, and to the side of the way."""
        row = next(x for x in self.stairs_rows if x[0] == m["state"])
        z = row[2] - back
        h = [t[1] for t in self.stairs_treads[row[0]] if t[0] <= z][-1]
        return z, (*self.w(m["door"][0] + side, m["origin"] - m["side"] * z), h)

    def med_crew(self, m):
        """The crew walk from their vehicle up to the platform and wait there, beside the way: two of them, and a doctor if it is serious."""
        title = ESCORT[m["who"]][0]
        ramp = bool(m["stairs"])

        def climb(p, back, side):
            if ramp:
                z, spot = self.platform(m, back, side)
                way = self.stair_way(m, z - 0.35)[::-1][1:] + [spot]
            elif m["how"] == "stretcher":
                way = self.stair_way(m)[::-1][1:-1]
            else:
                ahead, wide = (1.5 * side, -0.3) if back < 2 else (-0.8 * m["lean"], 1.4)           # the third one further out: nobody has to pass the others
                way = [(*self.w(m["door"][0] + ahead - (4.0 if m["exit"] == "jetway" else 0.0), m["foot"] + wide * m["side"]), 0.0)]      # small aircraft have no platform: they wait at the foot, on both sides
            m["people"].append(p)
            return way
        van = m["amb"]
        if m.get("second"):
            m["second"].flag(OUTSIDE)
        self.recall(van)                        # the medic who waited beside it goes along
        start = self.stair_way(m)[-1]
        if m["how"] == "stretcher":
            p = Stretcher(start, van.hdg)
            way = climb(p, 1.35, -0.2)
            if not ramp and m["exit"] != "jetway" and m.get("with_doctor"):
                a, foot = way[-3] if len(way) > 2 else start, way[-2]          # no platform at the door: only the doctor waits up there, the stretcher a little before the foot of the steps
                way = [*way[:-2], (*geo.lerp(foot, a, min(0.8, 1.8 / max(0.1, geo.dist(foot[:2], a[:2])))), 0.0)]
                m["foot_first"] = foot
            self.after(5.0 if m.get("with_doctor") else 1.0, lambda: m in self.jobs and p.go(way, lambda: self.med_at_door(m)))
            if m.get("with_doctor"):
                d = m["doctor"] = Person(self.somebody("MX Doctor"), (*geo.step(start[:2], van.hdg + 90, 0.9), 0.0), van.hdg, speed=1.35)      # goes ahead
                d.go(climb(d, 0.5, 0.55))
                d.face = (self.hdg - 90 * m["side"]) % 360
        else:
            p = Person(self.somebody(title), start, van.hdg, speed=1.4)
            p.go(climb(p, 0.75, 0.5))
            more = [(title, 1.9, -0.5)] + [("MX Doctor", 2.0, 0.55)] * bool(m.get("with_doctor"))          # one leads the way down, the others come last
            for i, (who, back, side) in enumerate(more):
                q = Person(self.somebody(who), (*geo.step(start[:2], van.hdg + 90, 1.3 + 1.1 * i), 0.0), van.hdg, speed=1.4)
                way = climb(q, back, side)
                done = (lambda: self.med_at_door(m)) if i == len(more) - 1 else None            # the door opens once everybody is up there
                self.after(3 * (i + 1), lambda q=q, way=way, done=done: m in self.jobs and q.go(way, done))             # not side by side on the steps
                m["third" if i else "last"] = q
        self.rear_out(m, van, *m["people"])
        self.people += m["people"]

    def med_at_door(self, m):
        if m not in self.jobs:
            return
        if m["exit"] == "jetway":               # that door is open already
            m["step"] = 6
            self.med_board(m)
            return
        m["step"], m["stage"], m["door_by"] = 5, "Open the " + m["name"], self.clock + DOOR_WAIT

    def med_next(self, m):
        """One passenger comes down; the next follows a few seconds later."""
        if m not in self.jobs or m["step"] != 6:
            return
        way = self.stair_way(m)
        crew = m["people"][0]
        if m.get("item") and self.bring_out(m):
            return
        if not m["count"]:                      # firefighters: the one nearer to the steps first
            down = lambda p, w: p.go(w, lambda: self.med_loaded(m, p, False))
            down(m["last"], self.stair_way(m, self.platform(m, 1.9, 0)[0] - 0.4) if m["stairs"] else way[2:])
            self.after(3.0, lambda: m in self.jobs and down(crew, way[1:] if m["stairs"] else way[2:]))
            return
        t, p = m.get("scene") and m["scene"].guest() or (self.pick_guest(m), None)
        late, theirs = 0.0, way[1:]             # seconds longer until this one is at the door, so that nobody walks into them
        if p:                                   # who has been waiting in the aisle
            theirs = [m["scene"].spot(0), *way]
            late = (geo.dist(p.obj.pos, theirs[0][:2]) + geo.dist(theirs[0][:2], way[0][:2])) / p.speed
        else:
            p = Person(t["title"], way[0], (self.hdg + 90 * m["side"]) % 360, speed=1.0, frames=t["walk"], idle=t.get("idle"))
            late = p.wait = cabin.THROUGH if m.get("scene") and m["exit"] == "jetway" else 0.0
        p.kind = t
        if m["cuffs"] and t.get("secure"):
            apron_pickup.bind(p)
        if m["exit"] != "jetway" and t.get("bent"):
            # Measure travel through the door independently of the aircraft heading.
            p.door = (self.w(*m["door"][:2]), geo.step((0., 0.), self.hdg + 90*m["side"], 1.))
        p.twin = t.get("sits")
        self.people.append(p)
        m["people"].append(p)
        if getattr(p,"cuffs",None) or m.get("second") or (m["who"]=="police" and t.get("board")):
            self.police_descent(m,p,theirs,late)
            return
        style=m.get("assistance")
        paired=False
        if style:
            p.aid=style
            p.speed=.83 if style=="limp" else 1. if not m.get("stairs") else .93
            if style=="assisted" and m["count"]==1:
                paired=medical_moves.walking(self,m,p,theirs,m["last"])
            if not paired and style=="assisted":
                p.aid="guarded"
        if not paired:
            p.go(theirs, lambda: self.med_loaded(m, p, False))
        sent = m["count"] - m["left"] + 1
        if m.get("last") and sent == 1 and not paired:         # the second officer goes ahead, the first one follows the last passenger
            q = m["last"]
            q.speed = 1.0
            q.go(self.stair_way(m, self.platform(m, 1.9, 0)[0] - 0.4) if m["stairs"] else way[2:], lambda: self.med_loaded(m, q, False))
        m["left"] -= 1
        third = m.get("third")
        if m["left"] > 0:
            self.after(7.0, lambda: self.med_next(m))
        else:
            crew.speed = (.70 if style=="limp" else p.speed) if style else 1.0
            if third:
                third.speed = crew.speed
                self.after(6.2 + late, lambda: m in self.jobs and third.go(self.stair_way(m, self.platform(m, 2.0, 0)[0] - 0.4) if m["stairs"] else way[3:] or way[2:], lambda: self.med_loaded(m, third, False)))
            self.after((8.8 if third else 5.0) + late, lambda: m in self.jobs and crew.go(way[1:] if m["stairs"] else way[2:], lambda: self.med_loaded(m, crew, False)))
        m["stage"] = f"Passenger {sent} of {m['count']} coming " + ("out" if m["exit"] == "jetway" else "down")

    def police_descent(self,m,p,way,late):
        # The lead officer waits clear of the last tread. Each passenger
        # reaches level ground before switching to the paired escort.
        lead,tail = m["last"],m["people"][0]
        landing = way[-2][:2]
        index = m["count"]-m["left"]
        car = m["second"] if index>=2 else m["amb"]
        heading = geo.heading(landing,car.pos)
        meet = geo.step(landing,heading+90,1.08)
        if index==2:
            lead.speed = 1.12
            lead.go([*self.stair_way(m)[1:-1],meet])
            p.wait += 2.4
        elif index==0:
            lead.speed = 1.12
            route = self.stair_way(m,self.platform(m,1.9,0)[0]-.4)[:-1] if m["stairs"] else []
            lead.go([*route,meet])
        m["left"] -= 1
        m["stage"] = f"Passenger {index+1} of {m['count']} under escort to police car {1+index//2}"
        def ready():
            if m not in self.jobs:
                return
            if lead.way or car.moving:
                self.after(.25,ready)
                return
            p.keep_seat = True
            m["pickup"] = apron_pickup.Pickup(p,lead,car,more=m["left"]>0 and index%2==0)
            m["meet"] = meet
        p.go(way[:-1],ready)
        if not m["left"] and not m.get("second"):
            tail.speed = 1.
            route = self.stair_way(m)
            self.after(2.4+late,lambda: m in self.jobs and tail.go(
                route[1:] if m["stairs"] else route[2:],lambda: self.med_loaded(m,tail,False)))

    def police_pickup(self,m,dt):
        x = m["pickup"]
        if x.car.obj.dead or (x.m.obj.dead and x.stage!="shut"):
            self.end_medical("Escort interrupted",m["id"])
            return
        done = x.tick(dt,False)
        if x.stage=="opening":
            m["stage"] = "Opening the rear door"
        elif x.stage=="boarding":
            m["stage"] = "Getting into the police car"
        if not done:
            return
        del m["pickup"]
        m["people"].remove(x.p)  # Pickup has already seated this passenger
        if x.more:
            x.m.face = None
            x.m.go([x.at(-2.2,2.2),*reversed(x.path[:-1]),m["meet"]])
            self.med_next(m)
        elif m["left"]:
            # The first officer has returned to the full car. The officer
            # on the platform takes over for the remaining passengers.
            m["people"].remove(x.m)
            m["last"] = m["people"][0]
            x.car.label = "Two passengers aboard"
            self.med_next(m)
        else:
            self.med_loaded(m,x.m,False)

    def pick_guest(self, m):
        """One of the passengers for this crew: rather those who can be seen again in the vehicle, and nobody twice."""
        choice = self.cuffed if m.get("cuffs") and self.cuffed else self.gsx or self.cast.folk
        choice = [t for t in choice if not (t.get("staff") or t.get("trolley"))
                  and (m["who"] != "police" or "walks" not in t or t.get("stoop"))] or self.cast.folk
        if m.get("cuffs") or m.get("second"):
            choice = [g["motion"] for g in self.gsx if g.get("motion",{}).get("secure")] or self.cast.folk
        elif m["who"]=="police":
            choice=[g["motion"] for g in self.gsx if g.get("motion",{}).get("board")] or self.cast.folk
        if m.get("assistance"):
            moves=[k for k in retarget.choose(choice) if m["assistance"] in k]
            choice=moves or self.cast.folk
        if m.get("stairs") and not m.get("cuffs") and not m.get("second"):
            choice = retarget.choose(choice)
        choice = [t for t in choice if t.get("sits") and (m["who"] != "police" or t["sits"][4] <= CAR[1])] or [t for t in choice if t.get("sits")] or choice
        used = m.setdefault("guests", [])
        choice = [t for t in choice if t["title"] not in used] or choice
        t = choice[self.rng.randrange(len(choice))]
        used.append(t["title"])
        return t

    def item_spot(self, m):
        """(ahead, right) of a place on the ground beside the stairs, further out, where nothing stands in the way; and the foot of the stairs."""
        s, lean, f = m["side"], m["lean"], m["door"][0]
        foot = (f - 3.6, m["foot"] + 1.5 * s) if m["exit"] == "jetway" else (f + 1.5 * lean, m["foot"] + 2.2 * s)
        flames = self.fires.discs()

        def free(q):
            p = self.w(*q)
            return self.lines.room(q) > 1.5 and not (self.ac["engines"] and self.engine_zone(q)) and all(geo.dist(p, x) > r + 1 for x, r in flames) \
                and not any(abs(a) < u.spec["len"] / 2 + 1.6 and abs(b) < 2.8 for u in self.units if not u.hidden for a, b in [geo.to_local(self.place_of(u), u.goal_hdg if u.moving and u.goal else u.hdg, p)])
        for ahead, out in ((3.5, 2.5), (5.0, 1.5), (2.0, 4.5), (5.0, 4.5), (0.0, 5.0), (7.0, 3.0), (-3.0, 5.0), (-5.0, 7.0), (3.0, 8.0)):
            q = foot[0] - lean * ahead, foot[1] + s * out
            if all(free(x) for x in (q, geo.lerp(foot, q, 0.6), (q[0] - 2.2, q[1]), (q[0] + 2.2, q[1]), (q[0], q[1] + 1.2 * s))):
                return q, foot
        return None

    def bring_out(self, m):
        """Firefighters bring something out that burnt or got too hot. One puts it on the ground, away from the aircraft, the other one cools it down; they
        watch it for a moment and go back to their truck. False: there is no room for it, they take it along at once."""
        place = self.item_spot(m)
        first, second, way, (name, k) = m["last"], m["people"][0], self.stair_way(m), m["item"]
        if not place or first is second:
            return False
        spot, foot = place
        s, wet = m["side"], k == 1              # a phone in a bucket of water needs no extinguisher
        away = (self.hdg + 90 * s) % 360
        at = geo.step(self.w(*spot), away, 0.6)
        turn = 65 if m["lean"] * s > 0 else -65                 # the other one stands on the side that is away from their truck
        beside = geo.step(at, away + 180 + turn, 2.3)
        home = [self.w(*foot), way[-1]]
        mine = lambda: m in self.jobs
        there = set()
        t = {"of": m, "by": first, "thing": None, "smoke": self.effect("MX Smoke Wisp", first.obj.pos, first.obj.hdg + 180, first.obj.h + 0.6, 0.0), "level": 30.0 if wet else 75.0, "cool": wet, "truck": m["amb"], "until": self.clock + 420.0}
        self.things.append(t)

        def ready(who):
            there.add(who)
            if len(there) < 2 or not mine():
                return
            second.face = geo.heading(second.obj.pos, at)
            m["stage"] = f"Cooling the {name} down" if not wet else f"Keeping an eye on the {name}"
            if not wet:
                self.after(1.2, lambda: mine() and spray())
            self.after(9.0 if wet else 7.5, lambda: mine() and watch())

        def spray():
            o = second.obj
            second.stand = 3.0
            p = geo.to_world(o.pos, o.hdg, *CAN_TIP[:2])
            j = self.effect("MX Smoke Powder", p, geo.heading(p, at), CAN_TIP[2], 99.0)
            j.pitch = -math.degrees(math.atan2(CAN_TIP[2] - 0.2, geo.dist(p, at)))
            self.after(0.5, lambda: mine() and self.extra.append(j))
            t["cool"] = True
            def pulse(on):
                if not mine() or second.obj.dead:
                    j.dead=True
                    return
                j.state,second.stand=(99.,3.) if on else (0.,0.)
            self.after(1.9,lambda:pulse(False))
            self.after(2.6,lambda:pulse(True))
            self.after(4.5, lambda: (setattr(j, "dead", True), setattr(second, "stand", 0.0)))

        def watch():
            m["stage"] = f"Keeping an eye on the {name}"
            self.after(5.0, lambda: mine() and back())

        def back():
            m["stage"] = "Going back to their " + ESCORT[m["who"]][3]
            for i, p in enumerate((first, second)):
                p.face, p.stand = None, 0.0
                self.after(1.6 * i, lambda p=p: mine() and p in m["people"] and p.go(home, lambda: self.med_loaded(m, p, False)))

        def put():
            thing = self.effect("MX Cabin Item", at, away + self.rng.uniform(-40, 40), 0.0, float(k))
            self.extra.append(thing)
            wisp = t["smoke"]
            self.after(1.2, lambda: setattr(wisp, "dead", True))
            t.update(thing=thing, smoke=self.effect("MX Smoke Grey 70", at, self.wind_to, 0.3), level=14.0 if wet else 28.0 if k in (5, 7, 8) else 42.0)          # small things smoke less
            first.load, first.face = 9, away    # both hands empty
            self.after(0.8, lambda: mine() and first.go([geo.step(self.w(*spot), away + 180 - turn, 1.3)], lambda: setattr(first, "face", geo.heading(first.obj.pos, at) % 360)))
            m["stage"] = f"The {name} is out"
            ready("first")

        def arrived():
            if mine():
                first.face = away
                t["lower"]=self.clock
                self.after(1.3, lambda: mine() and put())
        down = self.stair_way(m, self.platform(m, 1.9, 0)[0] - 0.4) if m["stairs"] else way[2:]
        first.go([*down[:-1], self.w(*spot)], arrived)
        self.after(3.0, lambda: mine() and second.go([*(way[1:-1] if m["stairs"] else way[2:-1]), beside], lambda: ready("second")))
        return True

    def run_things(self, dt):
        """What firefighters carry leaves a little smoke behind them. Beside the aircraft it goes on for a while. The truck that waits there takes it along;
        nothing stays there when the aircraft moves."""
        for t in list(self.things):
            o, by = t["smoke"], t["by"]
            held = not t["thing"]
            if not self.stopped or t["truck"].obj.dead or t["truck"].leaving or self.clock > t["until"] or held and (by.obj.dead or t["of"] not in self.jobs):
                o.dead = True
                if t["thing"]:
                    t["thing"].dead = True
                self.things.remove(t)
                continue
            if held:
                fall=min(1.,(self.clock-t["lower"])/1.3) if "lower" in t else 0.
                if "lower" in t:
                    by.field_action=10*by.load+5+.4*fall
                elif by.way and by.obj.h<.08 and by.load in range(1,9):
                    by.field_action=10*by.load+4+.4*(by.gait.phase%1)
                o.pos, o.h = geo.to_world(by.obj.pos, by.obj.hdg, .05+.33*fall, .28*(1-fall)), by.obj.h+.6-.33*fall
                lean = (by.obj.hdg + 180) % 360 if by.way else self.wind_to
                o.hdg = (o.hdg + max(-150 * dt, min(150 * dt, geo.turn(o.hdg, lean)))) % 360
            else:
                o.hdg = self.wind_to
                t["level"] = max(0.0, t["level"] - dt * (1.5 if t["cool"] else 0.1))
            on = t["level"] > 2
            o.state = round(min(t["level"], o.state + 30 * dt + 0.5) * 2) / 2
            if on and o not in self.extra:
                self.extra.append(o)
            o.dead = o.dead or not on

    def med_loaded(self, m, p, stretcher, complete=False):
        if m not in self.jobs or p not in m["people"]:
            return
        if not complete and not isinstance(p,Stretcher) and not p.obj.dead and (m["who"]!="police" or not p.frames):
            van=m["amb"]
            access.enter(van,p,lambda:self.med_loaded(m,p,stretcher,True),van.kind in ("ambulance","engineer"))
            return
        if isinstance(p,Stretcher) and p.load==2 and not complete and not p.obj.dead:
            p.face=m["amb"].hdg
            m.setdefault("loading",{}).setdefault(p,(self.clock,stretcher))
            m["stage"]="Loading the stretcher into the ambulance"
            return
        if stretcher:
            p.face=None
            m["left"] -= 1
            p.load = 0
            m["amb"].take_in(not m["amb"].lying)            # one lies on the stretcher, the others sit beside them
            if m["left"] > 0:
                m["stage"] = f"Going back for passenger {m['count'] - m['left'] + 1} of {m['count']}"
                p.go(self.stair_way(m)[::-1][1:-1], lambda: m in self.jobs and m["into"]())
                return
        p.obj.dead = True
        m["people"].remove(p)
        lies = p.load == 2 and m["who"] != "board"              # there it is something that they carry
        if lies or not p.obj.title.startswith(CREWS):
            m["amb"].take_in(lies, p.twin)
        if not m["people"]:
            m["step"], m["stage"] = 7, "Leaving"
            am, st = m["amb"], m["stairs"]
            home = m["who"] in INSIDE           # a fire truck stays with the aircraft
            am.leaving = None if home else "away"
            for bit in (CAB, REAR, OUTSIDE):    # everybody is in, the doors close
                am.flag(bit, False)
            self.after(3, lambda: self.leave(am, ESCORT[m["who"]][4], True) if not home else am.leaving or self.busy(am) or not self.stopped or not self.mission or (self.leave(am, "Returning to base") if self.survey.only_for_this(am) else self.form_up(only=[am])))
            if m.get("second"):
                second = m["second"]
                second.leaving = "away"
                self.after(7,lambda: self.leave(second,ESCORT["police"][4],True))
            if st:
                self.after(5, lambda: self.busy(st) or st.leaving or self.undock(st, lambda: self.busy(st) or self.leave(st, "Returning to base")))
            self.jobs.remove(m)
            if home:
                m["stage"] = "Done"
                self.note((f"The firefighters brought {items.one(m['item'][0])} out" if m.get("item") else f"The {ESCORT[m['who']][1].lower()} are back outside") + ("" if m["exit"] == "jetway" else ". You can close the " + m["name"]))
                return
            self.handover_details = (m["count"], m["who"])
            self.handed = True
            self.note("The injured person is on the way to hospital" if m["how"] == "ground" else "Passengers with the firefighters" if m["who"] == "fire" else "Passengers handed over" + ("" if m["exit"] == "jetway" else ". You can close the " + m["name"]))

    def set_instant(self, on):
        """Switched on: whoever is on the way is there at once."""
        self.config["instant"] = on
        for u in list(self.units) if on else ():
            if u.leaving and u.kind == "stairs" and (u.obj.state or u.creep):
                self.undock(u, lambda u=u: self.leave(u, u.label, u.leaving == "away"))
            elif u.leaving:
                self.leave(u, u.label, u.leaving == "away")
            elif u.path and u.goal and not u.follow:
                self.send(u, u.goal, getattr(u, "goal_hdg", u.hdg), u.label, u.done)

    def busy(self, u):
        """Already called to the next patient?"""
        return u in self.teams()

    def undock(self, st, then):
        """Back away from the door, lower the stairs, then carry on."""
        if st.obj.dead:
            return
        if self.evac.holds(st):                 # people leave over them: once those are out
            self.after(3.0, lambda: self.undock(st, then))
            return
        st.label = "Backing away"
        st.path = None
        if self.config["instant"]:
            st.creep, st.done, st.obj.state = None, None, 0.0
            then()
            return

        def lower():
            st.label = "Lowering"
            if st.obj.state > 0:
                st.obj.state = max(0.0, st.obj.state - 2.2)
                self.after(0.1, lower)
            else:
                then()
        st.creep, st.done = (-7.0, 0.8), lower

    def leave(self, u, label, away=False, base=None):
        """Home, and gone. away: to the hospital or the police station, it cannot be called back."""
        if u.obj.dead or not self.airport:
            return
        if u is self.tug.u:
            self.tug.away()
            return
        self.unhook(u)
        u.leaving = "away" if away else "home"

        def gone():
            if u.leaving:
                u.obj.dead = True
        if u.hidden or self.config["instant"]:
            self.recall(u)
            gone()
            return
        crew=[p for p in u.crew if not p.prop and not p.obj.dead]
        if crew and u.kind in access.CABS and not u.moving and self.stopped:
            # A normal dismissal waits for the team. Emergency repositioning,
            # removal and instant mode retain the direct recall path.
            key=u.order=object()
            self.moves.get_in(u)
            crew=self.moves.men(u)
            until=self.clock+35.
            def ready():
                if u.obj.dead or not u.leaving or u.order is not key:
                    return
                if self.clock<until and self.stopped and any(not p.obj.dead for p in crew):
                    self.after(.25,ready)
                    return
                self.recall(u)
                self.after(.9,lambda: u.leaving and not u.obj.dead and not u.moving and self.leave(u,label,away,base))
            self.after(.25,ready)
            return
        if u.home and geo.dist(u.home[0], self.pos) < 160 and self.craft.clearance(self.l(u.home[0])) > 4:       # back beside the stand, it stays there for a while

            def parked():
                u.label = "Parked beside the stand"
                self.after(120, gone)
            self.send(u, *u.home, "Back to its place", parked, lead=5)
        else:
            base = base or self.base(self.pos)
            self.send(u, base[0], geo.heading(u.pos, base[0]), label, gone, lead=0.5, give=180.0)
        u.goal = None

    def end_medical(self, why=None, id_=None):
        """One of them stops (id_), or everybody at the doors."""
        for m in [m for m in self.jobs if id_ in (None, m["id"])]:
            self.jobs.remove(m)
            self.end_job(m, why)
        if id_ is None:
            self.queue = []

    def end_job(self, m, why):
        if m.get("kit"):
            m["kit"].dead=True
        if m.get("pickup"):
            m["pickup"].cancel()
        for p in m["people"]:
            p.obj.dead = True
        if m["who"] == "board":
            self.fires.crew_gone()
        if m.get("second"):
            for car in (m["amb"],m["second"]):
                car.rear_side = 0
                car.flag(CAB|REAR|OUTSIDE,False)
                if car.riders and not car.obj.dead and not car.leaving:
                    self.leave(car,ESCORT["police"][4],True)
        if m["amb"] and not m["amb"].crew:
            for bit in (CAB, REAR, OUTSIDE):
                m["amb"].flag(bit, False)
        st = m["stairs"]
        if not st:
            if why:
                self.note(f"{why}: " + ("the ambulance stays near the aircraft" if m["how"] == "ground" else "passenger disembarkation cancelled" if m["count"] else f"the {ESCORT[m['who']][1].lower()} turn back"), "warn")
            return
        st.done = None
        if why:
            self.note(f"{why}: " + ("passenger disembarkation cancelled" if m["count"] else f"the {ESCORT[m['who']][1].lower()} turn back"), "warn")
            if st.obj.state > 0 or st.creep:
                self.undock(st, lambda: self.leave(st, "Returning to base"))
            else:
                self.leave(st, "Returning to base")

    def set_tune(self, h=None, d=None, f=None):
        """Nudge the stairs; remembered for this aircraft type. Applies at once if they are docked."""
        k = self.craft.key or self.craft.title or "?"
        t = dict(self.tune())
        for name, v in (("h", h), ("d", d), ("f", f)):
            if v is not None:
                t[name] = round(max(-2.5, min(2.5, t[name] + float(v))), 2)
        self.config["stairs"][k] = t
        self.save()
        for m in self.jobs:
            if not m["stairs"] or not 3 <= m["step"] <= 6:
                continue
            s = m["side"]
            fw, r, sill = self.craft.way_out(m["exit"])[:3]
            sill = m.get("high", sill)
            state, _, reach = self.stairs_for(sill + t["h"])
            m["door"], m["state"] = (fw + t["f"], r, sill), state
            m["origin"] = r + s * (0.12 + reach + t["d"])
            m["foot"] = m["origin"] + 4.4 * s
            o = m["stairs"].obj
            o.state, o.pos = state, self.w(m["door"][0], m["origin"])

    # ------------------------------------------------ for the panel
    def door_names(self):
        """Of the slides; worked out again only for another aircraft."""
        c = self.craft
        sign = (id(c), c.title, len(c.doors), len(c.right_doors), len(c.sure_doors), repr(c.edits))
        if self.named[0] != sign:
            self.named = (sign, self.evac.names() if c.length else [])
        return self.named[1]

    def snapshot(self):
        m = self.mission
        s = self.at_stand() if self.ac and self.ac["ground"] else None
        crews, team = [{"id": q["id"], "stage": q["stage"], "step": q["step"], "left": q["left"], "count": q["count"], "how": q["how"], "who": q["who"], "name": q["name"], "exit": q["exit"], "door": q["step"] == 5} for q in self.jobs], self.teams()
        return {
            "aircraft": None if not self.ac else {
                "x": round(self.pos[0], 1), "y": round(self.pos[1], 1), "hdg": round(self.hdg, 1), "gs": round(self.ac["gs"], 1),
                "ground": self.ac["ground"], "engines": self.ac["engines"], "brake": self.ac["brake"], "stopped": self.stopped,
                "stand": s.name if s else None, "type": self.craft.key or self.craft.title, "n_engines": len(self.craft.engines),
                "measured": self.craft.source, "profile": self.craft.profile, "small": self.evac.seats() < SMALL},
            "airport": None if not self.airport else {"icao": self.airport.icao, "name": self.airport.name, "source": self.airport.source}, "wild": self.wild, "rescue": self.rescue.snapshot() if self.ac and (self.rescue.may or self.rescue.on) else None,
            "mission": None if not m else {"where": m["where"], "phase": m["phase"], "label": m.get("label", ""), "says": m.get("says", ""), "stop": self.stops(m) if m["where"] == "runway" else None, "want": m["want"] if m["phase"] == "armed" else None},
            "units": [{"id": u.obj.id, "kind": u.kind, "name": u.name, "no": u.num or 1, "label": "Getting ready" if u.hidden else activity.doing(self, u) or u.label, "where": activity.where(self, u, team), "x": round(u.pos[0], 1), "y": round(u.pos[1], 1),
                       "hdg": round(u.hdg), "v": round(u.obj.speed, 1), "left": round(u.path.length - u.s) if u.path and not u.follow else 0,
                       "asks": u.asks["runway"] if u.asks else None, "failed": u.obj.failed, "leaving": bool(u.leaving) or self.survey.going(u), "to": [round(x) for x in u.goal] if u.moving and u.goal and not u.follow else None, "busy": u in team, "work": u in team or bool(u.jet) or u in self.hoses.values()} for u in self.units],
            "scene": next(({"at": [round(x) for x in u.scene["at"]], "what": u.scene["what"]} for u in self.fleet if u.scene and u.kind != "tug"), None), "tug": self.tug.snapshot(), "escort": self.escort.snapshot() if self.ac else None, "strangers": self.strangers.snapshot() + self.crossing.snapshot() + self.beached.snapshot(), "closed": self.closed.snapshot(), "walker": self.tarmac.snapshot(), "works": self.works.snapshot(), "launch": self.launch.snapshot(), "jetway": self.jetway.snapshot(),
            "going": round(min(self.over.values())) if self.over and any(u.event in self.over for u in self.fleet) else None,
            "exits": self.exits() if self.stopped else [], "shut": {k: why for k, why in self.ways_off().items() if why} if self.stopped else {}, "least": self.exposed(), "wait_at": self.wait_at if self.standby else None,
            "people": sum(not p.prop for p in self.people),
            "hoses": {**{x.key: bool(x.jet) for x in sorted(self.lines.all, key=lambda x: bool(x.jet)) if x.key and x.stage != "back"}, **{t: bool(u.jet) or t == "hold" and any(x.jet for x in self.lines.team(t)) for t, u in self.hoses.items()}}, "fires": self.fires.snapshot(), "hold": self.fires.hold_now(), "evac": self.evac.snapshot(), "plain": None if self.evac.on else plainway.ways(self), "seats": self.evac.seats(),
            "salute_hand": bool(self.salute and self.salute["hand"]), "placed": self.placed.snapshot(), "dark": bool(self.ac and self.ac.get("night")), "salute_at": None if not self.salute else [round(x) for x in self.salute["at"]],
            "standby": self.standby, "hint": {"stand": self.hint["stand"].name if self.hint.get("stand") else None, "runway": self.hint.get("runway")},
            "salute": None if not self.salute else ("on" if self.salute["on"] else "ready" if self.salute["ready"] >= 2 else "moving"),
            "medical": next((q for q in crews if q["door"]), crews[0] if crews else None), "jobs": crews, "survey": self.survey.snapshot(), "queue": [q[2] for q in self.queue],
            "stairs": self.tune(), "spots": self.config["spots"].get(self.type_name(), {}), "slides": self.slide_spots(), "exits_all": self.door_names(), "smoky": self.evac.smoky(), "doors": self.doors.snapshot(), "gsx": len(self.gsx), "cuffs": len(self.cuffed), "water": self.afloat, "notices": self.notices[-4:],
            "config": {k: self.config[k] for k in ("livery", "region", "crew", "wing_walkers", "autoform", "gap", "away", "siren", "volume", "runway_entry", "instant", "flames", "air", "rescue", "news", "buses", "jets", "smoke_glow", "strangers", "surprise", "selfstart", "sights", "conflicts", "notams", "talk")},
        }
