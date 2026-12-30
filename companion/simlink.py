"""Copies the engine's objects into Microsoft Flight Simulator through SimConnect, once per drawn frame."""
from __future__ import annotations

import collections
import ctypes as C
import logging
import math
import re
import struct
import threading
import time
from ctypes import wintypes as W
from pathlib import Path

import airport as airports
import airways
import plainway
import missiles
import weather
import geo
import retarget
from engine import NATIVE
from aircraft import base_folder, profile_stamp
from diversions import R_ALL, R_LENGTH, Book
from vehicles import simulators

log = logging.getLogger("sim")
HERE = Path(__file__).resolve().parent
UNUSED = 0xFFFFFFFF
RECV = {1: "exception", 2: "open", 3: "quit", 6: "file", 8: "data", 9: "around", 12: "assigned", 15: "system", 18: "airports", 21: "waypoints", 28: "facility", 29: "facility_end", 31: "jetways"}
VEILED = 1500.0            # feet below its place: an aircraft of the simulator for which ours stands
D_USER, D_TITLE, D_POINTS, D_MOVE, D_STATE, D_FRAME, D_GROUND, D_FACILITY, D_DOORS, D_GOAL = range(1, 11)
D_JETWAY, D_RAMP, D_PODS, D_WALK, D_TCAS, D_TOW, D_AROUND, D_OTHER, D_SPAN, D_LAYOUT, D_STEER, D_PLACE, D_REST, D_NEAR, D_GSX_OPEN, D_GSX_CHOICE, D_GSX_REMOTE = 40, 41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56
# The menu of GSX while it pushes (read on 2026-12-26): "Interrupt pushback?" / Pause pushback / Stop here and complete pushback procedure / Abort pushback / Cameras. How it goes on after a pause has not been seen yet
# and with "manual stop": "Interrupt pushback?" / Yes / No
GSX_LINES = {"pause": r"^(pause pushback|yes$)", "end": r"^(stop here|yes$)", "go": r"^(resume|continue|restart)\b|^no$"}
D_OPEN = 60             # and one more for each of the doors: how far it is to be open                                                     # 11 is D_LENGTH of diversions.py
R_USER, R_TITLE, R_POINTS, R_LOADED, R_AIRPORTS, R_DOORS, R_CHECK, R_PODS, R_ALIVE, R_FLIGHT = range(1, 11)
R_PLACE = 200           # and up: where an aircraft of ours really is
# GSX Pro manual p. 106. These are service observations only.
D_SERVICES,R_SERVICES=57,14
SERVICES=("DEBOARDING","BOARDING","REFUELING","CATERING","DEICING","DEPARTURE")
R_NEAR = 13             # the vehicles around the nose wheel, see tugfire.py
R_REST = 300            # and up: how high one of ours is when it stands on its wheels
R_AROUND, R_OTHER = 11, 100         # 11 aircraft, 12 helicopters; 100 to 129: those that were picked, three numbers for each
E_FLIGHT = 10            # our number for the simulator's message that another flight was loaded
R_CREATE, R_GROUND, R_REMOVE, R_FACILITY, R_LAYOUT, R_JETWAY = 10000, 2000000, 4000000, 6000000, 6800000, 6900000
JETWAY = 18             # the kind of row that says which parking has one
USER = ["PLANE LATITUDE|degrees", "PLANE LONGITUDE|degrees", "PLANE HEADING DEGREES TRUE|degrees", "GROUND VELOCITY|knots",
        "SIM ON GROUND|bool", "BRAKE PARKING POSITION|bool", "GENERAL ENG COMBUSTION:1|bool", "GENERAL ENG COMBUSTION:2|bool",
        "GENERAL ENG COMBUSTION:3|bool", "GENERAL ENG COMBUSTION:4|bool", "ABSOLUTE TIME|seconds", "WING SPAN|meters", "GROUND ALTITUDE|feet",
        "PLANE ALT ABOVE GROUND|feet", "VERTICAL SPEED|feet per minute", "CAMERA STATE|enum",
        "TIME OF DAY|enum", "AMBIENT TEMPERATURE|celsius", "AMBIENT PRECIP STATE|mask", "SURFACE CONDITION|enum", "AMBIENT WIND VELOCITY|knots", "AMBIENT VISIBILITY|meters", "AMBIENT WIND DIRECTION|degrees",
        "PLANE ALTITUDE|feet", "PLANE PITCH DEGREES|degrees", "PLANE BANK DEGREES|degrees", "SURFACE TYPE|enum", "SIMULATION TIME|seconds", "ZULU TIME|seconds",
        "IS GEAR RETRACTABLE|bool", "GEAR CENTER POSITION|percent over 100", "GEAR LEFT POSITION|percent over 100", "GEAR RIGHT POSITION|percent over 100"]
ALOFT = ("GEAR_UP", "NAV_LIGHTS_ON", "STROBES_ON", "BEACON_LIGHTS_ON")            # told to an aircraft of ours that flies
ROLLS = ("ENGINE_AUTO_START", "NAV_LIGHTS_ON", "BEACON_LIGHTS_ON", "TAXI_LIGHTS_ON")              # and to one that taxis
QUIET = "ENGINE_AUTO_SHUTDOWN"                                           # once people walk around it
MENUS = (11, 12, 13, 14, 15, 21, 32)        # CAMERA STATE: waiting, world map, hangar, menu. 32 is the main menu of MSFS 2024 (seen there, not documented)
MOVE = ["PLANE LATITUDE|degrees", "PLANE LONGITUDE|degrees", "PLANE ALTITUDE|feet", "PLANE PITCH DEGREES|degrees",
        "PLANE BANK DEGREES|degrees", "PLANE HEADING DEGREES TRUE|degrees", "VELOCITY BODY Z|feet per second"]
STEER = ["PLANE PITCH DEGREES|degrees", "PLANE BANK DEGREES|degrees", "PLANE HEADING DEGREES TRUE|degrees", "VELOCITY BODY X|feet per second", "VELOCITY BODY Y|feet per second", "VELOCITY BODY Z|feet per second"]
SOFT = {1, 3, 5, 6, 7, 11, 12, 21}          # kinds of ground: grass, forest, dirt and sand
ASTRAY = 40.0           # metres: an aircraft of ours that is further from its place for a second does not do what it is told
NPOINTS = 16
OTHER = ["PLANE LATITUDE|degrees", "PLANE LONGITUDE|degrees", "PLANE HEADING DEGREES TRUE|degrees", "GROUND VELOCITY|knots", "SIM ON GROUND|bool", "PLANE ALT ABOVE GROUND|feet",
         "VERTICAL SPEED|feet per minute", "PLANE ALTITUDE|feet", "GROUND ALTITUDE|feet", "PLANE PITCH DEGREES|degrees", "PLANE BANK DEGREES|degrees",
         "GENERAL ENG COMBUSTION:1|bool", "GENERAL ENG COMBUSTION:2|bool", "GENERAL ENG COMBUSTION:3|bool", "GENERAL ENG COMBUSTION:4|bool"]        # of another aircraft, as asked for in every frame
WORDS = ("TITLE", "ATC MODEL", "ATC ID")


def own_axes(v, hdg, up, right):
    """A speed (east, north, up) as an aircraft counts it: to its right, to its top, ahead. up: how high its nose is, right: how far its right wing is down."""
    h, p, b = (math.radians(x) for x in (hdg, up, right))
    ahead = math.sin(h) * math.cos(p), math.cos(h) * math.cos(p), math.sin(p)
    side, top = (math.cos(h), -math.sin(h), 0.0), (-math.sin(h) * math.sin(p), -math.cos(h) * math.sin(p), math.cos(p))
    wing = [s * math.cos(b) - t * math.sin(b) for s, t in zip(side, top)]
    roof = [t * math.cos(b) + s * math.sin(b) for s, t in zip(side, top)]
    return tuple(sum(a * c for a, c in zip(v, axis)) for axis in (wing, roof, ahead))


def other(v):
    """Those numbers with their names, see others.py."""
    lat, lon, hdg, gs, ground, agl, vs, alt, gnd, pitch, bank, *run = v
    return {"lat": lat, "lon": lon, "hdg": hdg, "gs": gs, "ground": bool(ground), "agl": agl, "vs": vs, "alt": alt, "height": (alt - gnd) * 0.3048, "pitch": -pitch, "bank": bank, "running": tuple(bool(x) for x in run)}


FACILITY = {
    0: ("AIRPORT", "<ddd", ["LATITUDE", "LONGITUDE", "ALTITUDE"]),
    1: ("RUNWAY", "<ddfffiiii", ["LATITUDE", "LONGITUDE", "HEADING", "LENGTH", "WIDTH", "PRIMARY_NUMBER", "PRIMARY_DESIGNATOR",
                                 "SECONDARY_NUMBER", "SECONDARY_DESIGNATOR"]),
    14: ("TAXI_POINT", "<iff", ["TYPE", "BIAS_X", "BIAS_Z"]),
    15: ("TAXI_PARKING", "<iiiIffff", ["TYPE", "NAME", "SUFFIX", "NUMBER", "HEADING", "RADIUS", "BIAS_X", "BIAS_Z"]),
    16: ("TAXI_PATH", "<ifiiI", ["TYPE", "WIDTH", "START", "END", "NAME_INDEX"]),
    17: ("TAXI_NAME", "<32s", ["NAME"]),
}


FIXED = ("MX Water", "MX Flames", "MX Smoke", "MX Steam", "MX Slide", "MX Raft", "MX Foam", "MX Fuel", "MX Behind", "MX Hose", "MX Wet", "MX Damp", "MX Launch", "MX Laser Person", "MX Meteor Flash")


class INITPOS(C.Structure):
    _fields_ = [(n, C.c_double) for n in ("lat", "lon", "alt", "pitch", "bank", "hdg")] + [("ground", W.DWORD), ("speed", W.DWORD)]


class PROCESS(C.Structure):
    _fields_ = [("size", W.DWORD), ("usage", W.DWORD), ("pid", W.DWORD), ("heap", C.c_size_t), ("module", W.DWORD), ("threads", W.DWORD),
                ("parent", W.DWORD), ("priority", W.LONG), ("flags", W.DWORD), ("exe", W.WCHAR * 260)]


def sim_runs():
    """Is there a simulator to connect to? Every SimConnect_Open without one loses four Windows handles inside SimConnect.dll."""
    k = C.WinDLL("kernel32")
    k.CreateToolhelp32Snapshot.restype = W.HANDLE
    snap = k.CreateToolhelp32Snapshot(2, 0)
    if snap in (None, W.HANDLE(-1).value):
        return True                     # cannot tell: try
    try:
        e = PROCESS()
        e.size = C.sizeof(e)
        more = k.Process32FirstW(W.HANDLE(snap), C.byref(e))
        while more:
            if e.exe.lower().startswith("flightsimulator"):         # FlightSimulator.exe, FlightSimulator2024.exe
                return True
            more = k.Process32NextW(W.HANDLE(snap), C.byref(e))
        return False
    finally:
        k.CloseHandle(W.HANDLE(snap))


def find_airplane(root, loaded):
    """Folder of the loaded aircraft from the path the sim reports (SimObjects\\Airplanes\\Name\\aircraft.cfg)."""
    if not root or not loaded:
        return None
    parts = re.split(r"[\\/]", loaded)
    low = [p.lower() for p in parts]
    if "airplanes" not in low:
        return None
    name = parts[low.index("airplanes") + 1]
    for base in (root / "Community", root / "Community2024", *sorted(root.glob("Official*/*"))):
        if base.is_dir():
            for pkg in base.iterdir():
                d = pkg / "SimObjects" / "Airplanes" / name
                if d.is_dir():
                    return d
    return None


def aircraft_folders(root, loaded):
    """The loaded aircraft's folder, and the one it builds on when it is only a livery."""
    out, path = [], loaded
    for _ in range(3):
        d = find_airplane(root, path)
        if not d or d in out:
            m = re.search(r"(?i)airplanes[\\/]([^\\/]+)", path or "")
            if m and not out:                   # streamed by MSFS 2024: no files, but the name finds its GSX profile
                out.append(Path("SimObjects") / "Airplanes" / m.group(1))
            break
        out.append(d)
        name = base_folder(d)
        if not name:
            break
        path = "SimObjects\\Airplanes\\" + name + "\\aircraft.cfg"
    return out


def gsx_line(lines, want):
    """Which line of GSX's menu does that, counted from 0, or None."""
    if not lines or "pushback" not in lines[0].lower():            # some other question of GSX
        return None
    return next((i for i, x in enumerate(lines[1:]) if re.match("(?i)" + GSX_LINES[want], x.strip())), None)


class SimLink(threading.Thread):
    def __init__(self, engine, lock, commands, book=None):
        super().__init__(daemon=True, name="sim")
        self.e, self.lock, self.commands = engine, lock, commands
        engine.live = True
        engine.jetway.toggle = lambda: self.event(0, 4, 0)            # the pilot's own aircraft
        self.asked_jet = 0.0
        self.connected, self.stopping = False, False
        self.roots = {y: r for y, r in reversed(simulators())}          # 2020 or 2024 -> packages folder
        self.year, self.root = None, next((self.roots[y] for y in sorted(self.roots)), None)
        self.found_sim = lambda: None   # called when it is known which simulator this is
        self.lnm = self.maps = airports.lnm_path()
        self.airways = airways.Airways()
        self.book = None if self.lnm else Book(book)                    # airports to divert to; Little Navmap knows them all
        self.h = None
        self.want_icao = None           # chosen in the panel
        self.looked_ahead = 0.0, None   # see lined_up
        self.dest = None                # (icao, lat, lon) from GateFinder
        self.hook = lambda ac, dt: None
        self.hangar = None                          # makes the aircraft in MSFS 2024, see hangar.py
        self.far, self.layouts = None, {}           # an airport that is still far away: the question, and the answers {code: Airport, or None}
        self.asked_round, self.slots = 0.0, {}
        if engine.others:
            engine.others.driver = self
        self.diag = {"errors": [], "ground": None, "state": None}

    # ------------------------------------------------ plumbing
    def load(self):
        for p in (HERE / "SimConnect.dll", Path(r"C:\MSFS SDK\SimConnect SDK\lib\SimConnect.dll"), Path(r"C:\MSFS 2024 SDK\SimConnect SDK\lib\SimConnect.dll")):
            if p.exists():
                self.dll = C.WinDLL(str(p))
                break
        else:
            raise FileNotFoundError("SimConnect.dll")
        self.dll.SimConnect_AICreateSimulatedObject.argtypes = [W.HANDLE, C.c_char_p, INITPOS, W.DWORD]
        self.dll.SimConnect_AICreateNonATCAircraft.argtypes = [W.HANDLE, C.c_char_p, C.c_char_p, INITPOS, W.DWORD]
        self.dll.SimConnect_AddToDataDefinition.argtypes = [W.HANDLE, W.DWORD, C.c_char_p, C.c_char_p, W.DWORD, C.c_float, W.DWORD]

    def call(self, fn, *args):
        r = getattr(self.dll, "SimConnect_" + fn)(self.h, *args)
        if r < 0 and fn != "GetNextDispatch":
            log.debug("%s failed: %08x", fn, r & 0xFFFFFFFF)
        return r

    def sent(self, what):
        n = W.DWORD()
        self.call("GetLastSentPacketID", C.byref(n))
        self.packets[n.value] = what
        if len(self.packets) > 4000:
            for k in list(self.packets)[:1000]:
                del self.packets[k]

    def define(self, did, items, kind=4):
        for it in items:
            name, _, unit = it.partition("|")
            self.call("AddToDataDefinition", did, name.encode(), unit.encode() if unit else None, kind, 0.0, UNUSED)
            self.sent(f"variable {name}")

    def put(self, did, oid, *values):
        buf = struct.pack(f"<{len(values)}d", *values)
        self.call("SetDataOnSimObject", did, oid, 0, 0, len(buf), buf)

    def event(self, oid, eid, data):
        self.call("TransmitClientEvent", oid, eid, data, 1, 0x10)

    # ------------------------------------------------ session
    def run(self):
        try:
            self.load()
        except OSError as ex:
            self.e.note("SimConnect.dll was not found next to the companion", "warn")
            log.error("%s", ex)
            return
        while not self.stopping:
            h = W.HANDLE()
            if sim_runs() and self.dll.SimConnect_Open(C.byref(h), b"MSFS Emergency", None, 0, None, 0) >= 0 and h.value:
                self.h = h
                try:
                    self.session()
                except Exception:       # keep the companion alive; a new session starts clean
                    log.exception("session ended")
                    self.diag["errors"].append("session error, see the log")
                self.connected, self.year = False, None
                if self.book:
                    self.book.save()
                with self.lock:
                    self.e.clear()
                    self.e.ac = self.e.airport = None
                self.dll.SimConnect_Close(self.h)
                self.h = None
            for _ in range(30):
                if self.stopping:
                    return
                time.sleep(0.1)

    def session(self):
        self.packets, self.live, self.seq = {}, {}, 0       # live: obj id -> record
        self.gone = collections.deque()
        self.last_time, self.glow, self.night = None, 0.0, False
        self.title, self.loaded, self.points, self.span, self.pods, self.motors = None, None, [], 0, [], (0, None, ())
        self.again, self.where = [], None       # objects to take away a second time (when, number), and the last position in flight
        self.framed = time.time()           # when the simulator last said where the aircraft is
        self.flown, self.away = (None, 0.0), None       # the flight's own clock and since when it stands there; in a menu: where it stood
        self.described = self.renewed = self.watcher = None         # renewed: the aircraft whose GSX profile was saved meanwhile
        self.folders, self.stamp = [], []
        self.fac, self.fac_seq, self.pending, self.bad, self.building = None, 0, None, set(), None
        self.jetways, self.jet_for, self.jet_seq = [], None, 0
        self.far, self.far_seq, self.layouts = None, 0, {}
        self.planes = 0
        self.asked_ac = 0.0
        self.fresh()
        self.open_goal, self.door_index = None, None
        self.asking, self.door_open, self.doors, self.point_ups = False, False, [], []          # how far the doors are open is only asked for while somebody needs to know
        self.define(D_USER, USER)
        self.asked_round, self.slots = 0.0, {}              # when we last asked who is around; those that were picked: number -> place in the list of requests
        self.define(D_AROUND, WORDS, 9)
        self.define(D_AROUND, ["IS USER SIM|bool", "WING SPAN|meters", *OTHER])
        self.define(D_OTHER, OTHER)
        for i in range(NPOINTS):
            self.define(D_OPEN + i, [f"INTERACTIVE POINT GOAL:{i}|percent over 100"])
        self.define(D_TITLE, ["TITLE", "ATC MODEL"], 9)
        self.define(D_POINTS, [f"INTERACTIVE POINT {f}:{i}|{u}" for i in range(NPOINTS)
                               for f, u in (("POSZ", "meters"), ("POSX", "meters"), ("POSY", "meters"), ("TYPE", "enum"))])
        self.define(D_PODS, [f"STRUCT ENGINE POSITION:{i}|feet" for i in range(1, 5)], 16)       # for aircraft without files; not every version answers
        self.define(D_PODS, ["NUMBER OF ENGINES|number", "ENGINE TYPE|enum"])
        self.define(D_DOORS, [f"INTERACTIVE POINT OPEN:{i}|percent over 100" for i in range(NPOINTS)])
        self.define(D_MOVE, MOVE)
        self.define(D_STEER, STEER)
        self.define(D_PLACE, ["PLANE LATITUDE|degrees", "PLANE LONGITUDE|degrees", "PLANE ALTITUDE|feet", "ABSOLUTE TIME|seconds"])
        self.define(D_REST, ["STATIC CG TO GROUND|feet"])
        self.define(D_NEAR, ["TITLE"], 9)
        self.define(D_NEAR, ["PLANE LATITUDE|degrees", "PLANE LONGITUDE|degrees", "PLANE HEADING DEGREES TRUE|degrees"])
        self.asked_services=0.
        self.define(D_SERVICES,[f"L:FSDT_GSX_{s}_STATE|number" for s in SERVICES])
        self.asked_tug, self.gsx = 0.0, None                    # GSX: what is being done, and since when
        for k, v in ((D_GSX_OPEN, "MENU_OPEN"), (D_GSX_CHOICE, "MENU_CHOICE"), (D_GSX_REMOTE, "SET_REMOTECONTROL")):
            self.define(k, [f"L:FSDT_GSX_{v}|number"])
        self.define(D_STATE, ["WAGON FRONT LINK ORIENTATION|number"])
        self.define(D_RAMP, [f"BOARDINGRAMP {a} {b}|{u}" for b in ("TARGET", "CURRENT") for a, u in (("ORIENTATION", "percent"), ("ELEVATION", "meters"))])
        self.define(D_FRAME, ["VELOCITY BODY Y|meters per second"])
        self.define(D_WALK, [*MOVE, "VELOCITY BODY Y|meters per second"])        # people on foot: place and step in one message
        self.define(D_GROUND, ["GROUND ALTITUDE|feet"])
        self.define(D_TCAS, ["TRANSPONDER STATE:1|number"])
        self.define(D_TOW, ["VELOCITY BODY X|feet per second", "VELOCITY BODY Z|feet per second", "ROTATION VELOCITY BODY Y|radians per second"])       # the pilot's own aircraft on the tug
        self.call("SubscribeToSystemEvent", E_FLIGHT, b"FlightLoaded")
        for i, n in enumerate(("FREEZE_LATITUDE_LONGITUDE_SET", "FREEZE_ALTITUDE_SET", "FREEZE_ATTITUDE_SET", "TOGGLE_JETWAY", *ALOFT, *ROLLS, QUIET), 1):
            self.call("MapClientEventToSimEvent", i, n.encode())
        names = ["OPEN AIRPORT", *FACILITY[0][2]]
        for k in (1, 14, 15, 16, 17):
            names += ["OPEN " + FACILITY[k][0], *FACILITY[k][2], "CLOSE " + FACILITY[k][0]]
        for n in names + ["CLOSE AIRPORT"]:
            self.call("AddToFacilityDefinition", D_FACILITY, n.encode())
            self.sent("facility field " + n)
        for n in ("OPEN AIRPORT", "OPEN JETWAY", "PARKING_GATE", "PARKING_SUFFIX", "PARKING_SPOT", "CLOSE JETWAY", "CLOSE AIRPORT"):
            self.call("AddToFacilityDefinition", D_JETWAY, n.encode())
            self.sent("jetway field " + n)
        for n in ("OPEN AIRPORT", *FACILITY[0][2], *(x for k in (1, 15) for x in ("OPEN " + FACILITY[k][0], *FACILITY[k][2], "CLOSE " + FACILITY[k][0])), "CLOSE AIRPORT"):
            self.call("AddToFacilityDefinition", D_LAYOUT, n.encode())
            self.sent("layout field " + n)
        if self.book:
            self.book.open(self)
            self.airways.open(self)                         # who has Little Navmap does not need them
        self.call("RequestDataOnSimObject", R_USER, D_USER, 0, 2, 0, 0, 0, 0)       # every drawn frame
        self.ask_aircraft()
        data, size = C.c_void_p(), W.DWORD()
        self.quit = False
        while not self.stopping and not self.quit:
            got = False
            while self.call("GetNextDispatch", C.byref(data), C.byref(size)) >= 0 and data.value:
                got = True
                self.receive(C.string_at(data.value, size.value))
                if self.quit:
                    break
            if not got:
                self.quiet()
                time.sleep(0.002)
        with self.lock:
            if self.e.others:
                self.e.others.reset()
            self.e.clear()
            self.sync()

    def ask_aircraft(self):
        self.asked_ac = time.time()
        self.call("RequestDataOnSimObject", R_TITLE, D_TITLE, 0, 1, 0, 0, 0, 0)
        self.call("RequestDataOnSimObject", R_POINTS, D_POINTS, 0, 1, 0, 0, 0, 0)
        self.call("RequestDataOnSimObject", R_PODS, D_PODS, 0, 1, 0, 0, 0, 0)
        self.call("RequestSystemState", R_LOADED, b"AircraftLoaded")

    def receive(self, b):
        kind = RECV.get(struct.unpack_from("<I", b, 8)[0])
        if kind == "data":
            req, oid = struct.unpack_from("<II", b, 12)
            body = b[40:]
            if req == R_USER:
                self.frame(struct.unpack_from(f"<{len(USER)}d", body))
            elif req==R_SERVICES and len(body)>=48:
                # Missing GSX variables are zero. Do not retain completed services.
                with self.lock:
                    self.e.service_status={s:self.e.clock for s,state in zip(SERVICES,struct.unpack_from("<6d",body)) if state in (4.,5.)}
            elif req == R_TITLE:
                t, m = (body[i:i + 256].split(b"\0")[0].decode("utf-8", "replace") for i in (0, 256))
                if (t, m) != self.title:
                    self.title = (t, m)
                    self.describe()
            elif req == R_POINTS:
                v = struct.unpack_from(f"<{4 * NPOINTS}d", body)
                self.points = [(v[i], v[i + 1], v[i + 2], int(v[i + 3])) for i in range(0, len(v), 4)]
                self.points = [p for p in self.points if abs(p[0]) + abs(p[1]) > 0.1]
                self.point_rows = [(v[4 * i], v[4 * i + 1], int(v[4 * i + 3])) for i in range(NPOINTS)]
                self.point_ups = [v[4 * i + 2] for i in range(NPOINTS)]
                self.describe()
            elif req == R_PODS:
                v = struct.unpack_from("<12d", body) if len(body) >= 96 else ()
                n, kind = struct.unpack_from("<2d", body, len(body) // 8 * 8 - 16) if len(body) // 8 in (2, 14) else (0, None)
                rows = [(v[i + 2] * 0.3048, v[i] * 0.3048, v[i + 1] * 0.3048) for i in range(0, len(v), 3)]
                self.pods = [q for q in rows if abs(q[1]) > 0.3048]
                n, kind = (int(n), int(kind)) if 0 < n < 5 and 0 <= kind < 6 else (0, None)
                self.motors = (n, kind, tuple(tuple(round(x, 2) for x in q) for q in rows[:n] if any(q)))
                self.describe()
            elif R_PLACE <= req < R_PLACE + 50:
                r = next((r for r in self.live.values() if r["sim"] == oid), None)
                if r:
                    r["place"] = struct.unpack_from("<4d", body)
            elif R_REST <= req < R_REST + 50:
                r, high = next((r for r in self.live.values() if r["sim"] == oid), None), struct.unpack_from("<d", body)[0] * 0.3048
                if r and 0.4 < high < 9.0:
                    r["obj"].rest = high
                log.info("%s stands %.2f m high", r["obj"].title if r else "?", high)
            elif req == R_ALIVE:
                self.frame(struct.unpack_from(f"<{len(USER)}d", body))
            elif req == R_DOORS:
                v = struct.unpack_from(f"<{NPOINTS}d", body)
                self.door_open = self.door_index is not None and v[self.door_index] > 0.6
                self.doors = [(f, r, up, t == 1) for (f, r, t), up, o in zip(getattr(self, "point_rows", []), self.point_ups, v) if o > 0.25 and t in (0, 1, 2) and abs(r) > 0.4]
            elif req >= R_GROUND and req < R_REMOVE:
                r = self.live.get(req - R_GROUND)
                if r:
                    r["ground"] = r["obj"].ground = struct.unpack_from("<d", body)[0]
                    self.diag["ground"] = round(r["ground"], 2)
            elif R_OTHER <= req < R_OTHER + 30:
                no = next((n for n, k in self.slots.items() if k == (req - R_OTHER) // 3), None)
                if no is None or oid != no or not self.e.others:
                    return
                with self.lock:
                    if (req - R_OTHER) % 3 == 0:
                        self.e.others.moved(no, other(struct.unpack_from(f"<{len(OTHER)}d", body)))
                    elif (req - R_OTHER) % 3 == 1:
                        v = struct.unpack_from(f"<{4 * NPOINTS}d", body)
                        self.e.others.shape(no, [(v[i], v[i + 1], v[i + 2], int(v[i + 3])) for i in range(0, len(v), 4)])
            elif req == R_CHECK:
                self.diag["state"] = round(struct.unpack_from("<d", body)[0], 2)
        elif kind == "around" and struct.unpack_from("<I", b, 12)[0] == R_NEAR:
            oid, body = struct.unpack_from("<I", b, 16)[0], b[40:]
            if len(body) >= 280 and self.e.frame and not any(r["sim"] == oid for r in self.live.values()):
                lat, lon, hdg = struct.unpack_from("<3d", body, 256)
                with self.lock:
                    import response
                    title=body[:256].split(b"\0")[0].decode("utf-8","replace")
                    pos=self.e.frame.xy(lat,lon)
                    self.e.tugfire.seen(oid,title,pos,hdg)
                    plainway.seen(self.e,oid,title,pos,hdg)
                    response.observe(self.e,oid,title,pos)
        elif kind == "around":
            oid, body, n = struct.unpack_from("<I", b, 16)[0], b[40:], 256 * len(WORDS)
            if self.e.others and len(body) >= n + 8 * (2 + len(OTHER)):
                title, model, name = (body[i:i + 256].split(b"\0")[0].decode("utf-8", "replace") for i in range(0, n, 256))
                own, span, *v = struct.unpack_from(f"<{2 + len(OTHER)}d", body, n)
                if not own and title and not any(r["sim"] == oid for r in self.live.values() if r["obj"].plane) and (abs(v[0]) > 0.02 or abs(v[1]) > 0.02):
                    with self.lock:
                        self.e.others.seen(oid, {**other(v), "title": title, "model": model, "name": name, "span": span if 4 < span < 100 else 0})
        elif kind == "assigned":
            req, oid = struct.unpack_from("<II", b, 12)
            self.assigned(req - R_CREATE, oid)
        elif kind == "exception":
            code, sid, idx = struct.unpack_from("<III", b, 12)
            what = self.packets.get(sid, "?")
            msg = f"exception {code} ({what})"
            if msg not in self.diag["errors"] and not str(what).startswith(("length request ", "second removal", "variable TRANSPONDER", "jetway state", "layout request ")):
                self.diag["errors"] = (self.diag["errors"] + [msg])[-20:]
                log.warning(msg)
            if isinstance(what, tuple):
                r = self.live.get(what[1])
                if r and r["sim"] is None:
                    if retarget.retry(self.e, r["obj"]):
                        self.live.pop(what[1], None)
                        log.warning("Local GSX motion variant unavailable, using %s", r["obj"].title)
                        return
                    r["obj"].failed = True
                    kind = next((k for k, t in NATIVE.items() if t == r["obj"].title), None)
                    if kind:                        # not in this simulator after all: another vehicle comes the next time
                        self.e.native, self.e.missing = self.e.native - {kind}, self.e.missing | {kind}
                    if r["obj"].plane:
                        log.warning("this simulator does not have the aircraft %s", r["obj"].title)
                        self.no_plane(r["obj"])
                    elif not r["obj"].ahead and not getattr(r["obj"], "spare", False):
                        self.e.note(f"The sim could not create {r['obj'].title}. Restart the simulator if the vehicles were only just installed.", "warn")
            elif str(what).startswith("length request "):
                self.book.failed(int(what.split()[2]))
            elif str(what).startswith("layout request "):
                self.laid_out(what.split()[2])
            elif str(what).startswith("facility "):
                self.facility_failed(msg)
        elif kind == "system":
            s = b[24:].split(b"\0")[0].decode("utf-8", "replace")
            if struct.unpack_from("<I", b, 12)[0] == R_LOADED and s != self.loaded:
                self.loaded = s
                self.describe()
        elif kind == "file":
            s = b[24:284].split(b"\0")[0].decode("utf-8", "replace")
            if struct.unpack_from("<I", b, 16)[0] == E_FLIGHT:
                log.info("flight loaded: %s", s.replace("/", "\\").split("\\")[-1])
                if self.away is not None or self.live and (time.time() - self.framed > 1 or "mainmenu" in s.lower()):
                    self.leave()
                self.fresh()
        elif kind == "waypoints":
            req, n = struct.unpack_from("<II", b, 12)
            ln = (len(b) - 28) // n if n else 0
            if req == airways.R_NEAR and ln >= 25:
                word = lambda q: q.split(b"\0")[0].decode("ascii", "ignore")
                self.airways.listed([(word(q[:6]), word(q[6:9]), *struct.unpack_from("<dd", q, 9)) for q in (b[28 + i * ln:28 + (i + 1) * ln] for i in range(n))])
        elif kind == "airports":
            req, n = struct.unpack_from("<II", b, 12)
            rows = {}
            ln = (len(b) - 28) // n if n else 0
            for i in range(n):
                q = b[28 + i * ln:28 + (i + 1) * ln]
                if ln >= 33:
                    lat, lon = struct.unpack_from("<dd", q, 9)
                    rows[q[:6].split(b"\0")[0].decode("ascii", "ignore")] = (q[6:9].split(b"\0")[0].decode("ascii", "ignore"), lat, lon)
            last = struct.unpack_from("<I", b, 20)[0] + 1 >= struct.unpack_from("<I", b, 24)[0]
            if req == R_ALL:
                if self.book:
                    self.book.listed(rows, last)
                return
            self.found.update(rows)
            if last:
                self.near, self.listed = self.found, self.asked_near
        elif kind == "jetways":                 # 160 bytes each: airport(8) stand, place, direction, status(48) door ...
            self.e.jetway.told([(struct.unpack_from("<i", b, i + 8)[0], struct.unpack_from("<i", b, i + 48)[0]) for i in range(28, len(b) - 159, 160)])
        elif kind == "facility":
            f = struct.unpack_from("<7I", b, 12)
            if f[0] >= airways.R_FIX:
                self.airways.facility(f[0], f[3], b[40:])
            elif f[0] >= R_LENGTH:
                if self.book:
                    self.book.facility(f[0], f[3], b[40:])
            elif f[0] >= R_JETWAY:
                if f[3] == JETWAY and len(b) >= 52:
                    self.jetways.append(struct.unpack_from("<iii", b, 40))
            elif f[0] >= R_LAYOUT:
                if self.far and f[0] == self.far["req"] and f[3] in FACILITY:
                    self.row(self.far, f[3], b)
            elif self.fac and f[0] == self.fac["req"] and f[3] in FACILITY:
                if not self.row(self.fac, f[3], b):
                    name, fmt, _ = FACILITY[f[3]]
                    self.facility_failed(f"{name}: {len(b) - 40} bytes instead of {struct.calcsize(fmt)}")
        elif kind == "facility_end":
            req = struct.unpack_from("<I", b, 12)[0]
            if req >= airways.R_FIX:
                self.airways.finished(req)
            elif req >= R_LENGTH:
                if self.book:
                    self.book.finished(req)
            elif req >= R_JETWAY:
                self.dock(self.jet_for)
            elif req >= R_LAYOUT:
                if self.far and req == self.far["req"]:
                    self.laid_out(self.far["icao"], self.far["rows"])
            elif self.fac and req == self.fac["req"]:
                fac, self.fac = self.fac, None
                self.build(fac["icao"], fac["rows"])
        elif kind == "open":
            self.year = 2024 if struct.unpack_from("<I", b, 268)[0] >= 12 else 2020
            self.root = self.roots.get(self.year, self.root)
            self.lnm = airports.lnm_path(self.year) or None          # never the taxiways of the other simulator; where airports are (self.maps) is the same in both
            self.connected = True
            log.info("connected to %s (MSFS %d)", b[12:268].split(b"\0")[0].decode("utf-8", "replace"), self.year)
            with self.lock:
                self.found_sim()
        elif kind == "quit":
            self.quit = True

    # ------------------------------------------------ aircraft and airport
    def describe(self):
        if not self.title or not self.title[0]:
            return
        what = (self.title, self.loaded, round(self.span or 0, 1), [tuple(round(x, 2) for x in p) for p in self.points], self.motors)
        if what == self.described:              # asked again every now and then; only read the files when something changed
            if not (self.watcher and self.watcher.is_alive()):      # not on this thread: it takes 15 ms
                self.watcher = threading.Thread(target=self.watch_profile, args=(what, list(self.folders), self.stamp), daemon=True)
                self.watcher.start()
            return
        with self.lock:
            if self.e.medical or self.e.hoses:
                return
        folders = aircraft_folders(self.root, self.loaded)
        again = self.renewed == what
        self.folders, self.stamp, self.renewed = folders, profile_stamp(folders), None
        with self.lock:
            self.described = what
            self.e.craft.load(self.title[0], self.title[1], self.span, folders, self.points, self.pods, self.motors)
        self.door_index = self.door_at(None)
        if again and self.e.craft.profile:
            self.e.note("The GSX profile was read again: doors and engines are up to date")
        log.info("aircraft %s: %s, engines %s", self.title, self.e.craft.summary(), [[round(x, 1) for x in p] for p in self.pods])

    def door_at(self, exit_):
        """The number of the door that is used now, or None if this aircraft does not say where its doors are."""
        c = self.e.craft
        f, r, *_ = c.way_out(exit_ or "rear")
        rows = [(abs(a - f) + abs(x - r), i) for i, (a, x, t) in enumerate(getattr(self, "point_rows", [])) if t in (0, 2) and x * r > 0 and abs(x) > 0.3]
        return min(rows)[1] if rows and min(rows)[0] < 2.5 else None

    def watch_profile(self, what, folders, stamp):
        """A profile saved in GSX while the aircraft is loaded: read it the next time the aircraft is asked for."""
        if profile_stamp(folders) != stamp and self.described == what:
            self.described, self.renewed = None, what

    def fresh(self):
        """Another flight, or another place: what was known of the airports around the last one counts no more."""
        self.near, self.found, self.asked_near, self.listed = {}, {}, 0.0, 0.0      # listed: when the list was asked for that has arrived
        self.began, self.nowhere = time.time(), False       # nowhere: there is no airport here, see Engine.locate
        self.tried, self.tried_at = set(), (0.0, 0.0, 0.0)  # airports close by that the aircraft is not at, and where and when that was seen
        self.felt, self.others = (None, 0.0, False), (0.0, {})

    def here(self, lat, lon):
        """Is the aircraft at the airport that is loaded? Looked up every two seconds."""
        ap, now = self.e.airport, time.time()
        if self.felt[0] is not ap or now > self.felt[1]:
            self.felt = ap, now + 2.0, bool(ap) and self.e.on_field(ap, lat, lon)
        return self.felt[2]

    def around(self, lat, lon):
        """Airports within 12 km from other sources, {code: metres}, for when the simulator's list of those nearby has none: it only holds what is loaded so far."""
        if time.time() - self.others[0] > 15:
            f, out = airports.geo.Frame(lat, lon), {}
            for k, v in list(self.book.all.items()) if self.book else []:
                if abs(v[1] - lat) < 0.12:
                    out[k] = airports.math.hypot(*f.xy(v[1], v[2]))
            for d, k in airports.lnm_nearest(self.maps, lat, lon) if self.maps else []:
                out[k] = d * 1000
            self.others = time.time(), {k: d for k, d in out.items() if d < 12000}
        return self.others[1]

    def lined_up(self, f):
        """The airport whose runway the aircraft is lined up with on its way down, or None. It may be far from the nearest one: on the way to Paris the program held on to a small field below, and the
        aircraft on the runway appeared at 5 nm only (user, 2026-12-27). The runways of the few that lie ahead are asked for, one after the other."""
        ac, now = self.e.ac or {}, time.time()
        if now - self.looked_ahead[0] < 3.0:
            return self.looked_ahead[1]
        found = None
        if ac.get("agl", 1e9) < 5500 and ac.get("vs", 0) < 300 and ac.get("gs", 0) > 50:
            geo, ahead = airports.geo, []
            for k, v in self.near.items():
                a, x = geo.to_local((0.0, 0.0), ac["hdg"], f.xy(v[1], v[2]))
                if 1500.0 < a < 30000.0 and abs(x) < 4500.0 and k not in self.bad:
                    ahead.append((a, k))
            best = None
            for a, k in sorted(ahead)[:8]:
                if k not in self.layouts:
                    if not self.far:
                        self.ask_layout(k)
                    continue
                ap = self.layouts[k]
                for r in ap.runways if ap else ():
                    p = ap.frame.xy(ac["lat"], ac["lon"])
                    s, x = r.local(p)
                    if abs(geo.turn(ac["hdg"], r.heading)) < 25 and -15 * 1852 < s < 0 and abs(x) < 350 - s * 0.05 and r.length > 600:
                        if best is None or abs(x) - 0.2 * r.length < best[0]:
                            best = abs(x) - 0.2 * r.length, k
            found = best and best[1]
        self.looked_ahead = now, found
        return found

    def pick_airport(self, lat, lon, ground):
        """Keep the airport the aircraft is at (or heading to) loaded."""
        now, e = time.time(), self.e
        if now - self.asked_near > 15:
            self.asked_near, self.found = now, {}
            self.call("RequestFacilitiesList_EX1", 0, R_AIRPORTS)
        if self.fac and now - self.fac["t"] > 10:
            self.facility_failed("no answer")
        if e.units or e.rescue.on or e.evac.on and e.airport or e.others and e.others.busy():
            self.nowhere = ground and bool(e.airport) and not e.wild and not self.here(lat, lon)        # it came down somewhere else: those who wait set out
            return
        if self.fac or self.building:
            return
        f = airports.geo.Frame(lat, lon)
        cur = None if e.wild else e.airport         # open country: an airport that is found late still takes its place
        if ground and cur and self.want_icao == cur.icao and airports.math.hypot(*f.xy(cur.frame.lat, cur.frame.lon)) > 12000:
            self.want_icao = None           # typed in for another flight
        goal = self.want_icao if not e.wild else None
        goal = goal or not ground and self.lined_up(f) or None
        if not goal and not ground and self.dest and self.dest[0] not in self.bad and airports.math.hypot(*f.xy(self.dest[1], self.dest[2])) < 70000:
            goal = self.dest[0]             # on the way in: the airport we are going to, not one we fly over
        if goal:
            if cur and cur.icao == goal or goal in self.bad:
                return
            return self.request(goal, self.near.get(goal, ("",))[0] if self.near else "")
        if cur and (self.here(lat, lon) if ground else airports.math.hypot(*f.xy(cur.frame.lat, cur.frame.lon)) < 20000 and now % 60 > 2):
            self.nowhere = False
            return
        if self.tried and (not ground or now - self.tried_at[2] > 30 and airports.math.hypot(*f.xy(*self.tried_at[:2])) > 250):
            self.tried = set()
        if ground and cur:
            self.not_at(cur.icao, lat, lon)         # close by, but not here: maybe the next one
        far = 28000 if not ground else 7000 if self.tried else 12000
        no = self.bad | self.tried
        c = sorted((d, k) for k, v in self.near.items() if k not in no for d in [airports.math.hypot(*f.xy(v[1], v[2]))] if d < far)
        c = c or sorted((d, k) for k, d in self.around(lat, lon).items() if k not in no and d < far)
        self.nowhere = ground and not c and now - self.began > (25 if self.listed >= self.began else 60)            # the list of airports takes a moment
        if c and (not cur or cur.icao != c[0][1]):
            self.request(c[0][1], self.near.get(c[0][1], ("",))[0])

    def not_at(self, icao, lat, lon):
        if not self.tried:
            self.tried_at = lat, lon, time.time()
        self.tried.add(icao)

    def request(self, icao, region):
        self.fac_seq += 1
        self.fac = {"req": R_FACILITY + self.fac_seq, "icao": icao, "rows": {}, "t": time.time()}
        self.call("RequestFacilityData", D_FACILITY, self.fac["req"], icao.encode(), region.encode())
        self.sent("facility request " + icao)

    def layout(self, icao, wait=2.0):
        """The runways and stands of an airport anywhere, as they are in this simulator (0.02 to 0.2 s, seen in MSFS 2020). None: it does not know it, or does
        not answer now. Not for the simulator's own thread, which has to bring the answer."""
        if not self.connected:
            return None
        if icao not in self.layouts:
            self.commands.append(lambda: self.ask_layout(icao))
        end = time.monotonic() + wait
        while icao not in self.layouts and time.monotonic() < end:
            time.sleep(0.02)
        return self.layouts.get(icao)

    def ask_layout(self, icao):
        if icao in self.layouts or self.far and self.far["icao"] == icao and time.time() - self.far["t"] < 10:
            return
        self.far_seq = (self.far_seq + 1) % 90000
        self.far = {"req": R_LAYOUT + self.far_seq, "icao": icao, "rows": {}, "t": time.time()}
        self.call("RequestFacilityData", D_LAYOUT, self.far["req"], icao.encode(), b"")
        self.sent("layout request " + icao)

    def laid_out(self, icao, rows=None):
        """The answer, or None if there is no such airport."""
        self.far = None
        while len(self.layouts) > 7:
            self.layouts.pop(next(iter(self.layouts)))
        self.layouts[icao] = airports.layout(icao, rows[0][0], rows.get(15, []), rows.get(1, [])) if rows and rows.get(0) else None

    def row(self, fac, kind, b):
        """One line of an airport's data. False: not as long as it should be."""
        _, fmt, fields = FACILITY[kind]
        if len(b) - 40 < struct.calcsize(fmt):
            return False
        fac["rows"].setdefault(kind, []).append(dict(zip(fields, struct.unpack_from(fmt, b, 40))))
        return True

    def ask_jetways(self, ap):
        """Which stands of the airport have a jetway. Without an answer: none, and stairs are used."""
        self.jetways, self.jet_for, self.jet_seq = [], ap, (self.jet_seq + 1) % 90000
        self.call("RequestFacilityData", D_JETWAY, R_JETWAY + self.jet_seq, ap.icao.encode(), b"")
        self.sent("jetway request " + ap.icao)

    def dock(self, ap):
        if not ap:
            return
        by = {}
        for s in ap.stands:
            by.setdefault(s.key, []).append(s)
        n = 0
        for name, suffix, number in self.jetways:       # as seen at LFPG: PARKING_GATE is the letter, PARKING_SPOT the number
            for s in by.get((name, number, suffix), ()):
                n, s.jetway = n + (not s.jetway), True
        self.jet_for = None
        log.info("%s: %d jetways, %d stands with one", ap.icao, len(self.jetways), n)

    def facility_failed(self, why):
        fac, self.fac = self.fac, None
        log.warning("facility data: %s", why)
        self.diag["errors"] = (self.diag["errors"] + [f"facility data: {why}"])[-20:]
        if fac:
            self.build(fac["icao"], None)

    def build(self, icao, rows):
        """Off the frame loop: a big airport takes half a second."""
        self.building = icao

        def work():
            ap = None
            try:
                if rows and rows.get(0) and rows.get(16):
                    names = [r["NAME"].split(b"\0")[0].decode("latin-1") for r in rows.get(17, [])]
                    try:
                        lnm = airports.from_lnm(self.lnm, icao) if self.lnm else None
                    except Exception as ex:                 # it is being rebuilt, or from another version
                        lnm = None
                        log.info("Little Navmap cannot be asked: %r", ex)
                    ap = airports.from_facility(icao, rows[0][0], rows.get(14, []), rows.get(15, []), rows[16], names, rows.get(1, []), lnm)
                if ap is None and self.lnm:
                    ap = airports.from_lnm(self.lnm, icao)
            except Exception:
                log.exception("airport %s", icao)
            with self.lock:
                if ap and self.e.wild and self.where and not self.e.on_field(ap, *self.where):
                    self.not_at(icao, *self.where)          # open country stays
                elif ap and not self.e.units:
                    self.e.airport, self.e.trail.path = ap, None
                    if ap.source == "simulator":
                        self.commands.append(lambda: self.ask_jetways(ap))
                    log.info("airport %s from %s: %d nodes, %d stands, %d holds, %d runway ends", icao, ap.source, len(ap.nodes), len(ap.stands), len(ap.holds), len(ap.runways))
                    kinds = {}
                    for q in ap.lines:
                        kinds[q[2]] = kinds.get(q[2], 0) + 1
                    log.info("its lines by kind: %s. %s", dict(sorted(kinds.items())), ap.sorted)
                elif not ap:
                    self.bad.add(icao)
                    if icao == self.want_icao:
                        self.e.note(f"No taxiways found for {icao}", "warn")
            self.building = None
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------ every frame
    def frame(self, v):
        lat, lon, hdg, gs, ground, brake, e1, e2, e3, e4, now, span, gnd, agl, vs, cam, tod, temp, precip, surface, wind, vis, wind_from, alt, pitch, bank, under, flown, zulu, folds, *legs = v
        self.framed = time.time()
        self.glow = {1: 0.0, 3: 1.0}.get(int(tod), 0.4) * self.e.config.get("water_glow", 100)      # the water's own weak light: by night only
        self.night = int(tod) == 3
        dt = 0.0 if self.last_time is None else now - self.last_time        # simulated time: stands still when paused
        self.last_time = now
        if not 0 <= dt < 10:                        # somebody changed the clock in the simulator: that is not flying time
            dt = 0.0
        if abs(lat) < 0.02 and min(abs(lon), abs(lon - 90)) < 0.02:         # the main menu parks the aircraft at 0,0 (2020) or 0,90 (2024)
            self.leave()                    # MSFS 2024 keeps what was put into its world: take it out again
            return
        if flown != self.flown[0]:
            self.flown = flown, time.time()
            if self.away is not None:       # out of the menu
                log.info("the flight goes on" if flown > self.away else "another flight")
                if flown < self.away:
                    self.leave()
                self.away = None
        elif self.away is None and int(cam) in MENUS and time.time() - self.flown[1] > 1.0:
            self.put_away(flown, int(cam))
        if self.away is not None:
            return
        if self.where and max(abs(lat - self.where[0]), abs(lon - self.where[1]) * 0.6) > 0.05:       # 5 km from one frame to the next: another flight
            self.leave()
            self.fresh()
        self.where = (lat, lon)
        if span and abs(span - self.span) > 0.2:
            self.span = span
            self.describe()
        if time.time() - self.asked_ac > 20:
            self.ask_aircraft()
        self.pick_airport(lat, lon, bool(ground))
        if self.book:
            area = None if ground else missiles.area({"lat": lat, "lon": lon})
            self.book.look(area, (lat, lon))
            self.book.tick(lat, lon)
            self.airways.tick(lat, lon, area)
        with self.lock:
            while self.commands:
                self.commands.popleft()()
            med = next((m for m in self.e.jobs if m["step"] == 5), None) or next((m for m in self.e.jobs if m["step"] < 5), None)         # who waits at a door comes first
            if med:
                i = self.door_at(med["exit"])
                if i != self.door_index:
                    self.door_index, self.door_open = i, False
            asking = bool(med and med["step"] == 5 and self.door_index is not None or self.e.fires.on_board())
            if asking != self.asking:               # once a second, or not at all
                self.asking, self.door_open, self.doors = asking, False, []
                self.call("RequestDataOnSimObject", R_DOORS, D_DOORS, 0, 4 if asking else 0, 0, 0, 0, 0)
            ac = {"lat": lat, "lon": lon, "hdg": hdg, "gs": gs, "ground": bool(ground), "brake": bool(brake),
                         "engines": any((e1, e2, e3, e4)), "running": (bool(e1), bool(e2), bool(e3), bool(e4)), "door": bool(self.door_open), "doors": self.doors, "agl": agl, "vs": vs, "cam": int(cam), "wind": (wind_from, wind),
                         "height": (alt - gnd) * 0.3048, "alt": alt, "pitch": -pitch, "bank": bank, "gear": tuple(legs) if folds else None, "water": int(under) == 2 and (bool(ground) or agl < 16 and gs < 4 and abs(vs) < 120)}        # it may float without counting as on the ground
            ac["sea"], ac["zulu"], ac["days"], ac["soft"] = int(under) == 2, zulu, now / 86400, int(under) in SOFT
            ac["weather"] = weather.words(temp, wind, vis, rain=bool(int(precip) & 4), snow=bool(int(precip) & 8) or bool(ground) and int(surface) == 3, icy=bool(ground) and int(surface) == 2) | ({"wet"} if ground and int(surface) == 1 else set())
            ac["air"] = {"temp": temp, "wind": wind, "dir": wind_from, "vis": vis}
            ac["nowhere"], ac["night"] = self.nowhere, self.night
            self.e.tick(ac, dt)
            self.hook(ac, dt)
            stand, now = self.e.jetway.here(), time.time()
            if stand and self.e.airport.source == "simulator" and now - self.asked_jet > (1.0 if self.e.jetway.now() in ("docking", "leaving") or self.e.jetway.told_at is not None else 4.0):
                self.asked_jet = now
                self.call("RequestJetwayData", self.e.airport.icao.encode(), 1, (C.c_int * 1)(stand.id))
                self.sent("jetway state")
            if self.e.others:
                self.look_round()
                self.e.others.tick(dt)
            self.user_ground = gnd
            self.sync()
            tow = self.e.tug.push() if dt > 0 else None          # nothing while the simulator is paused
            if tow:
                self.put(D_TOW, 0, tow[1] * 3.28084, tow[0] * 3.28084, math.radians(tow[2]))

    def put_away(self, flown, cam):
        """After a flight MSFS 2024 leaves the aircraft where it was, also in its main menu, and only stops the flight's clock. The same may be true
        for a pause: so everything goes out of the simulator and is silent, but comes back where it was if this flight goes on."""
        with self.lock:
            log.info("in a menu (camera %d, the flight stands at %.0f s): %d objects put away", cam, flown, len(self.live))
            self.away = flown
            for oid, r in self.live.items():
                if r["sim"] is None:
                    self.gone.append(oid)
                else:
                    self.take_away(r["sim"], R_REMOVE + oid)
                    self.again.append((time.time() + 4, r["sim"]))
                    r["obj"].sim_id = None
            self.live = {}

    def leave(self):
        """The flight is over: nothing of ours stays behind in the main menu, nor in the next flight."""
        with self.lock:
            e = self.e
            if e.units or e.objects() or self.live or e.airport:
                if self.live:
                    log.info("flight ended, %d objects removed", len(self.live))
                    self.again += [(time.time() + 4, r["sim"]) for r in self.live.values() if r["sim"] is not None]      # a simulator that is busy loading may miss it
                if e.others:
                    e.others.reset()
                e.clear()
                self.sync()
                e.ac = e.airport = e.frame = None
                e.trail.path, e.was_air = None, None
                self.described = self.where = self.away = None
                self.fresh()

    def quiet(self):
        """No frame for a while: a loading screen, a pause, or no aircraft any more. Ask once in a while; the menu is told by its answer (see frame).
        No answer for long: the flight is gone."""
        now = time.time()
        if self.again and self.again[0][0] < now:
            self.take_away(self.again.pop(0)[1], R_REMOVE)
            self.sent("second removal")
        if self.live and now - self.framed > 60:
            self.leave()
        if now - self.framed > 5 and now - self.asked_ac > 5:
            self.asked_ac = now
            self.call("RequestDataOnSimObject", R_ALIVE, D_USER, 0, 1, 0, 0, 0, 0)

    def sync(self):
        objs = {o.id: o for o in self.e.objects()}
        for oid in [k for k in self.live if k not in objs]:
            r = self.live.pop(oid)
            if r["sim"] is not None:
                self.take_away(r["sim"], R_REMOVE + oid)
            else:
                self.gone.append(oid)           # created but not yet numbered: remove it when its number arrives
        air, flat = self.e.frame, self.e.afloat          # flat: the water around the aircraft is as high as under it
        if not air:
            return
        waiting = sum(1 for r in self.live.values() if r["sim"] is None and not r["obj"].failed)
        now = time.time()
        for oid, o in objs.items():
            r = self.live.get(oid)
            hdg, speed = (o.hdg + 180, -o.speed) if o.flip else (o.hdg, o.speed)
            lat, lon = air.ll(*(geo.step(o.pos, hdg, o.ahead) if o.ahead else o.pos))
            if r is None:
                if waiting >= 4:
                    continue
                waiting += 1
                self.live[oid] = {"obj": o, "sim": None, "ground": None, "alt": None, "last": None, "state": None, "frame": None, "t": now}
                if o.plane:
                    self.sent_plane(oid, o, INITPOS(lat, lon, self.user_ground, 0, 0, hdg % 360, 1, 0) if o.alt is None else INITPOS(lat, lon, o.alt, o.pitch, o.bank, hdg % 360, 0, int(o.speed * 1.94384)))
                    continue
                p = INITPOS(lat, lon, self.user_ground, 0, 0, hdg % 360, 1, 0)
                self.call("AICreateSimulatedObject", o.title.encode(), p, R_CREATE + oid)
                self.sent(("create", oid))
                continue
            if r["sim"] is None or o.failed:
                continue
            g = r["ground"] if r["ground"] and not flat else self.user_ground
            if o.on:                                # in a vehicle: exactly as high as that one
                r["alt"] = (self.live.get(o.on.id) or r)["alt"] or g
            elif o.fly:                             # over hills: slowly up and down, never lower than the ground, and the one that circles never lower than the aircraft wants it
                g = max(self.user_ground, g + (40 - o.h) * 3.28084) if o.fly == "round" else g
                r["alt"] = g if r["alt"] is None else r["alt"] + (g - r["alt"]) * min(1.0, 0.03 if g > r["alt"] else 0.015)
            else:
                r["alt"] = g if r["alt"] is None or abs(r["alt"] - g) > 3 else r["alt"] + (g - r["alt"]) * 0.25     # soften mesh steps
            if o.vel and r.get("place"):
                self.steer(r, o, air)
                continue
            if o.plane and not o.vel and not r.get("held"):
                r["held"] = True
                for e in (1, 2):
                    self.event(r["sim"], e, 1)
            row = (lat, lon, (o.alt if o.alt is not None else r["alt"] + (o.h + o.lift) * 3.28084) - (60.0 if o.under else 0.0) - (VEILED if o.veil else 0.0), o.pitch, o.bank, hdg % 360, speed * 3.28084)
            if o.frame is not None and not o.on:    # people: thirty times a second is as often as their steps change
                step, moved = float(o.frame), row != r["last"]
                if getattr(o, "motion_fallback", None):
                    step = retarget.fallback_frame(o.motion_fallback, step)
                if now - r["t"] > 1.0 or now - r["t"] > (0.028 if moved else 0.06) and (moved or step != r["frame"]):
                    self.put(D_WALK, r["sim"], *row, step)
                    r["last"], r["t"], r["frame"] = row, now, step
            elif row != r["last"] or now - r["t"] > 1.0:
                self.put(*((D_WALK, r["sim"], *row, float(o.frame)) if o.frame is not None else (D_MOVE, r["sim"], *row)))
                r["last"], r["t"] = row, now
            if o.plane:
                if o.quiet != r.get("quiet", False):
                    r["quiet"] = o.quiet
                    self.event(r["sim"], 5 + len(ALOFT) + (len(ROLLS) if o.quiet else 0), 0)
                continue
            state = self.glow if " Water " in o.title else o.state
            if " Water Arch " in o.title:           # since when it runs, and its light in steps from 0 to 6: see build/salute.py
                state = round(min(100.0, self.glow) * 0.06) * 40 + round(o.state, 2)
            if o.title.startswith(("MX Flames ", "MX Behind Flames")):    # their own light has to be much stronger by day
                state = o.state + (100.0 if self.night else 0.0)
            if o.title == NATIVE["stairs"]:         # its own steps: the angle first, then the height, not all at once
                was = r["state"] or 0.0
                if r["state"] is None or was != state:
                    step = 40.0 * min(0.2, now - r.get("ramp", now))
                    r["ramp"] = now
                    r["state"] = at = max(state, was - step) if state < was else min(state, was + step)
                    row = (min(at, 100.0), 3.329 + max(0.0, at - 100) / 100 * 2.623)
                    self.put(D_RAMP, r["sim"], *row, *row)
                else:
                    r["ramp"] = now
            elif r["state"] != state:
                self.put(D_STATE, r["sim"], float(state))
                r["state"] = state
                if o.state and self.diag["state"] is None:
                    self.call("RequestDataOnSimObject", R_CHECK, D_STATE, r["sim"], 4, 1, 0, 0, 3)

    def steer(self, r, o, air):
        """An aircraft of ours that flies: how fast it is along its own three axes, which is what the simulator listens to (it takes no notice of a speed over the
        ground), and a little more or less until it is where it belongs. The wind carries it along as well: that is learned. What is put in its place in every
        picture instead trembles: by metres along its way, and up and down when it climbs steeply."""
        lat, lon, high, t = r["place"]
        now, was = self.last_time, r.get("steered")
        r["steered"] = now
        dt = 0.0 if was is None else max(0.0, min(0.1, now - was))
        late = max(-0.2, min(0.2, now - t))
        go, goal = (*o.vel, o.climb), (*o.pos, o.alt * 0.3048)
        real = [a + v * late for a, v in zip((*air.xy(lat, lon), high * 0.3048), go)]          # where it is now
        d = [a - b for a, b in zip(goal, real)]
        off, close = math.sqrt(sum(x * x for x in d)), geo.dist(o.pos, self.e.pos) < 400.0        # far out it may take its time to learn the wind
        r["far"] = off
        r["astray"] = r.get("astray", 0.0) + dt if off > (ASTRAY if close else 6 * ASTRAY) else 0.0
        if r["astray"] > 0.7 or off > 400.0 or self.too_near(real) and not self.too_near(goal):
            # it does not obey: put in its place in every picture from now on. That trembles, but it is safe
            log.warning("an aircraft of ours is %.0f m from its place, and is held there from now on", off)
            r["held"], self.e.unruly, o.vel = True, True, None
            for e in (1, 2):
                self.event(r["sim"], e, 1)
            lat, lon = air.ll(*o.pos)
            self.put(D_MOVE, r["sim"], lat, lon, o.alt, o.pitch, o.bank, o.hdg % 360, o.speed * 3.28084)
            return
        k = 1.0 - math.exp(-dt / 0.35)                  # the two places do not come from quite the same moment: what jumps to and fro is not followed
        r["off"] = d = [a + (b - a) * k for a, b in zip(r.get("off") or d, d)]
        r["extra"] = more = [max(-90.0, min(90.0, m + 0.3 * b * dt)) for m, b in zip(r.get("extra") or (0.0, 0.0, 0.0), d)]
        v = [a + m + max(-30.0, min(30.0, 0.9 * b)) for a, m, b in zip(go, more, d)]
        self.put(D_STEER, r["sim"], o.pitch, o.bank, o.hdg % 360, *(x * 3.28084 for x in own_axes(v, o.hdg, -o.pitch, -o.bank)))

    def too_near(self, at):
        """Is that place (east, north, metres above the sea) on the pilot's aircraft, or nearly?"""
        e, c = self.e, self.e.craft
        f, r = geo.to_local(e.pos, e.hdg, at[:2])
        up = at[2] - (e.ac.get("alt") or e.ac.get("agl", 0.0)) * 0.3048
        half = c.span / 2 if abs(f) < 0.3 * c.length else 0.2 * c.span          # the wings, or the fuselage with the tailplane
        return abs(up) < 13.0 and abs(r) < half + 14.0 and c.nose - c.length - 22.0 < f < c.nose + 22.0

    def take_away(self, sim, req):
        if self.hangar and sim in self.hangar.mine:
            self.hangar.remove(sim)
        else:
            self.call("AIRemoveObject", sim, req)

    def sent_plane(self, oid, o, p):
        if self.hangar and self.year == 2024:
            return self.hangar.make(oid, o.plane, p)
        self.call("AICreateNonATCAircraft", o.title.encode(), b"ESCORT", p, R_CREATE + oid)
        self.sent(("create", oid))

    def no_plane(self, o):
        """The simulator cannot make this one."""
        if o.plane == "jet":
            self.e.escort.failed()
        else:
            o.failed = True

    def assigned(self, oid, sim):
        if oid in self.gone:
            self.gone.remove(oid)
            self.take_away(sim, R_REMOVE + oid)
            return
        r = self.live.get(oid)
        if not r:
            return
        r["sim"] = r["obj"].sim_id = sim
        self.call("AIReleaseControl", sim, R_REMOVE + oid)
        for e in (1, 2, 3):
            self.event(sim, e, 1)
        self.put(D_TCAS, sim, 0.0)          # no transponder: a vehicle has none, and an aircraft's TCAS has nothing to show (build/tcas_check.py)
        if r["obj"].plane and r["obj"].alt is None:             # one that rolls: put in its place like a vehicle, with its engines running
            for e in range(5 + len(ALOFT), 5 + len(ALOFT) + len(ROLLS)):
                self.event(sim, e, 1)
            self.planes = (self.planes + 1) % 50
            self.call("RequestDataOnSimObject", R_REST + self.planes, D_REST, sim, 1, 0, 0, 0, 0)
            self.call("RequestDataOnSimObject", R_GROUND + oid, D_GROUND, sim, 2, 1, 0, 1, 0)
            return
        if r["obj"].plane:
            if r["obj"].vel:
                self.event(sim, 2, 0)
                self.event(sim, 1, 0)           # the simulator moves it, as fast as we say: put in place picture by picture it would tremble by metres
                self.planes = (self.planes + 1) % 50
                self.call("RequestDataOnSimObject", R_PLACE + self.planes, D_PLACE, sim, 2, 0, 0, 0, 0)
            for e in range(5, 5 + len(ALOFT)):
                self.event(sim, e, 1)
            return
        if r["obj"].alt is not None:        # smoke in the air
            return
        o = r["obj"]                        # how high the ground is there, when it changes: often for what drives, seldom for what stands still
        period, every = (2, 4) if o.frame is not None else (4, 0) if o.title.startswith(FIXED) else (2, 1)
        if not o.on:
            self.call("RequestDataOnSimObject", R_GROUND + oid, D_GROUND, sim, period, 1, 0, every, 0)

    # ------------------------------------------------ other aircraft
    def tell_gsx(self, now):
        """GSX pauses its pushback, goes on, or ends it (engine.gsx_wish), by its documented remote control (GSX/SDK/Samples/GSX_Remote): open its menu, read it from its file, choose the line. Nothing is chosen that is
        not exactly one of those, and nothing if the menu is an old one: then GSX does not run."""
        e = self.e
        if e.gsx_wish and self.gsx is None:
            self.gsx, e.gsx_wish = ("open", now, e.gsx_wish), None
            self.put(D_GSX_REMOTE, 0, 1.0)
            self.put(D_GSX_OPEN, 0, 1.0)
        elif self.gsx and self.gsx[0] == "open" and now - self.gsx[1] > 1.2:
            lines, want = [], self.gsx[2]
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Fsdreamteam") as k:
                    f = Path(winreg.QueryValueEx(k, "root")[0]) / "MSFS/fsdreamteam-gsx-pro/html_ui/InGamePanels/FSDT_GSX_Panel/menu"
                if f.stat().st_mtime > self.gsx[1] - 1.0:
                    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError as ex:
                log.info("the menu of GSX cannot be read: %s", ex)
            n = gsx_line(lines, want)
            log.info("GSX is to %s its pushback. Its menu: %s -> %s", want, lines, "nothing fits" if n is None else lines[n + 1])
            if n is not None:
                e.gsx_paused = want == "pause"
            if lines:
                self.put(D_GSX_CHOICE, 0, float(-1 if n is None else n))
            self.gsx = ("close", now, want)
        elif self.gsx and self.gsx[0] == "close" and now - self.gsx[1] > 1.0:
            self.put(D_GSX_REMOTE, 0, 0.0)              # its own menu is back
            self.gsx = None

    def look_round(self):
        """Who else is here: only while somebody wants to know."""
        every, now = self.e.others.wanted(), time.time()
        self.tell_gsx(now)
        if self.e.ac and self.e.ac["ground"] and now-self.asked_services>1.0:
            self.asked_services=now
            self.call("RequestDataOnSimObject",R_SERVICES,D_SERVICES,0,1,0,0,0,0)
        parked = self.e.stopped and self.e.airport and self.e.ac and self.e.ac["ground"]           # are there stairs at a door? See plainway.py
        if (self.e.tugfire.asks or self.e.tug.step or parked or self.e.service_status and self.e.units) and now - self.asked_tug > (0.4 if self.e.tugfire.asks else 1.0 if self.e.tug.step or self.e.service_status and self.e.units else 4.0):                 # which tug is there, and where is it by now?
            self.asked_tug = now
            for sort in (1, 5):
                self.call("RequestDataOnSimObjectType", R_NEAR, D_NEAR, 90, sort)
        if every is None or now - self.asked_round < every:
            return
        self.asked_round = now
        for k, sort in ((0, 2), (1, 3)):
            self.call("RequestDataOnSimObjectType", R_AROUND + k, D_AROUND, 18520, sort)

    def watch(self, no, on):
        """One that was picked: where it is in every frame, and once where its doors are."""
        if on:
            k = self.slots[no] = next(i for i in range(10) if i not in self.slots.values())
            self.call("RequestDataOnSimObject", R_OTHER + 3 * k, D_OTHER, no, 2, 0, 0, 0, 0)
            self.sent("aircraft picked")
            self.call("RequestDataOnSimObject", R_OTHER + 3 * k + 1, D_POINTS, no, 1, 0, 0, 0, 0)
        elif no in self.slots:
            k = self.slots.pop(no)
            self.call("RequestDataOnSimObject", R_OTHER + 3 * k, D_OTHER, no, 0, 0, 0, 0, 0)
            self.sent("aircraft let go")

    def door_of(self, no, i, open_):
        self.put(D_OPEN + i, no, 1.0 if open_ else 0.0)
        self.sent("door of another aircraft")

    def open_door(self, cargo=False):
        """Best effort: many add-on aircraft only open doors from their own tablet. cargo: the first cargo door instead of the one for a crew."""
        i = next((i for i, (_, x, t) in enumerate(getattr(self, "point_rows", [])) if t == 1 and abs(x) > 0.4), None) if cargo else self.door_index
        if i is None:
            return False
        if self.open_goal != i:
            self.call("ClearDataDefinition", D_GOAL)
            self.define(D_GOAL, [f"INTERACTIVE POINT GOAL:{i}|percent over 100"])
            self.open_goal = i
        self.put(D_GOAL, 0, 1.0)
        return True
