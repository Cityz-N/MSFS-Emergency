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
import weather
import geo
from engine import NATIVE
from aircraft import base_folder, profile_stamp
from diversions import R_ALL, R_LENGTH, Book
from vehicles import simulators

log = logging.getLogger("sim")
HERE = Path(__file__).resolve().parent
UNUSED = 0xFFFFFFFF
RECV = {1: "exception", 2: "open", 3: "quit", 6: "file", 8: "data", 9: "around", 12: "assigned", 15: "system", 18: "airports", 28: "facility", 29: "facility_end"}
D_USER, D_TITLE, D_POINTS, D_MOVE, D_STATE, D_FRAME, D_GROUND, D_FACILITY, D_DOORS, D_GOAL = range(1, 11)
D_JETWAY, D_RAMP, D_PODS, D_WALK, D_TCAS, D_TOW, D_AROUND, D_OTHER, D_SPAN = 40, 41, 42, 43, 44, 45, 46, 47, 48
D_OPEN = 60             # and one more for each of the doors: how far it is to be open                                                     # 11 is D_LENGTH of diversions.py
R_USER, R_TITLE, R_POINTS, R_LOADED, R_AIRPORTS, R_DOORS, R_CHECK, R_PODS, R_ALIVE, R_FLIGHT = range(1, 11)
R_AROUND, R_OTHER = 11, 100         # 11 aircraft, 12 helicopters; 100 to 129: those that were picked, three numbers for each
E_FLIGHT = 10            # our number for the simulator's message that another flight was loaded
R_CREATE, R_GROUND, R_REMOVE, R_FACILITY, R_JETWAY = 10000, 2000000, 4000000, 6000000, 6900000
JETWAY = 18             # the kind of row that says which parking has one
USER = ["PLANE LATITUDE|degrees", "PLANE LONGITUDE|degrees", "PLANE HEADING DEGREES TRUE|degrees", "GROUND VELOCITY|knots",
        "SIM ON GROUND|bool", "BRAKE PARKING POSITION|bool", "GENERAL ENG COMBUSTION:1|bool", "GENERAL ENG COMBUSTION:2|bool",
        "GENERAL ENG COMBUSTION:3|bool", "GENERAL ENG COMBUSTION:4|bool", "ABSOLUTE TIME|seconds", "WING SPAN|meters", "GROUND ALTITUDE|feet",
        "PLANE ALT ABOVE GROUND|feet", "VERTICAL SPEED|feet per minute", "CAMERA STATE|enum",
        "TIME OF DAY|enum", "AMBIENT TEMPERATURE|celsius", "AMBIENT PRECIP STATE|mask", "SURFACE CONDITION|enum", "AMBIENT WIND VELOCITY|knots", "AMBIENT VISIBILITY|meters", "AMBIENT WIND DIRECTION|degrees",
        "PLANE ALTITUDE|feet", "PLANE PITCH DEGREES|degrees", "PLANE BANK DEGREES|degrees", "SURFACE TYPE|enum", "SIMULATION TIME|seconds", "ZULU TIME|seconds",
        "IS GEAR RETRACTABLE|bool", "GEAR CENTER POSITION|percent over 100", "GEAR LEFT POSITION|percent over 100", "GEAR RIGHT POSITION|percent over 100"]
MENUS = (11, 12, 13, 14, 15, 21, 32)        # CAMERA STATE: waiting, world map, hangar, menu. 32 is the main menu of MSFS 2024 (seen there, not documented)
MOVE = ["PLANE LATITUDE|degrees", "PLANE LONGITUDE|degrees", "PLANE ALTITUDE|feet", "PLANE PITCH DEGREES|degrees",
        "PLANE BANK DEGREES|degrees", "PLANE HEADING DEGREES TRUE|degrees", "VELOCITY BODY Z|feet per second"]
NPOINTS = 16
OTHER = ["PLANE LATITUDE|degrees", "PLANE LONGITUDE|degrees", "PLANE HEADING DEGREES TRUE|degrees", "GROUND VELOCITY|knots", "SIM ON GROUND|bool", "PLANE ALT ABOVE GROUND|feet",
         "VERTICAL SPEED|feet per minute", "PLANE ALTITUDE|feet", "GROUND ALTITUDE|feet", "PLANE PITCH DEGREES|degrees", "PLANE BANK DEGREES|degrees",
         "GENERAL ENG COMBUSTION:1|bool", "GENERAL ENG COMBUSTION:2|bool", "GENERAL ENG COMBUSTION:3|bool", "GENERAL ENG COMBUSTION:4|bool"]        # of another aircraft, as asked for in every frame
WORDS = ("TITLE", "ATC MODEL", "ATC ID")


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


FIXED = ("MX Water", "MX Flames", "MX Smoke", "MX Steam", "MX Slide", "MX Raft", "MX Foam", "MX Fuel", "MX Behind", "MX Hose", "MX Wet", "MX Damp")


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


class SimLink(threading.Thread):
    def __init__(self, engine, lock, commands, book=None):
        super().__init__(daemon=True, name="sim")
        self.e, self.lock, self.commands = engine, lock, commands
        engine.live = True
        self.connected, self.stopping = False, False
        self.roots = {y: r for y, r in reversed(simulators())}          # 2020 or 2024 -> packages folder
        self.year, self.root = None, next((self.roots[y] for y in sorted(self.roots)), None)
        self.found_sim = lambda: None   # called when it is known which simulator this is
        self.lnm = airports.lnm_path()
        self.book = None if self.lnm else Book(book)                    # airports to divert to; Little Navmap knows them all
        self.h = None
        self.want_icao = None           # chosen in the panel
        self.dest = None                # (icao, lat, lon) from GateFinder
        self.hook = lambda ac, dt: None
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
        self.define(D_STATE, ["WAGON FRONT LINK ORIENTATION|number"])
        self.define(D_RAMP, [f"BOARDINGRAMP {a} {b}|{u}" for b in ("TARGET", "CURRENT") for a, u in (("ORIENTATION", "percent"), ("ELEVATION", "meters"))])
        self.define(D_FRAME, ["VELOCITY BODY Y|meters per second"])
        self.define(D_WALK, [*MOVE, "VELOCITY BODY Y|meters per second"])        # people on foot: place and step in one message
        self.define(D_GROUND, ["GROUND ALTITUDE|feet"])
        self.define(D_TCAS, ["TRANSPONDER STATE:1|number"])
        self.define(D_TOW, ["VELOCITY BODY X|feet per second", "VELOCITY BODY Z|feet per second", "ROTATION VELOCITY BODY Y|radians per second"])       # the pilot's own aircraft on the tug
        self.call("SubscribeToSystemEvent", E_FLIGHT, b"FlightLoaded")
        for i, n in enumerate(("FREEZE_LATITUDE_LONGITUDE_SET", "FREEZE_ALTITUDE_SET", "FREEZE_ATTITUDE_SET"), 1):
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
        if self.book:
            self.book.open(self)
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
        elif kind == "around":
            oid, body, n = struct.unpack_from("<I", b, 16)[0], b[40:], 256 * len(WORDS)
            if self.e.others and len(body) >= n + 8 * (2 + len(OTHER)):
                title, model, name = (body[i:i + 256].split(b"\0")[0].decode("utf-8", "replace") for i in range(0, n, 256))
                own, span, *v = struct.unpack_from(f"<{2 + len(OTHER)}d", body, n)
                if not own and title and (abs(v[0]) > 0.02 or abs(v[1]) > 0.02):
                    with self.lock:
                        self.e.others.seen(oid, {**other(v), "title": title, "model": model, "name": name, "span": span if 4 < span < 100 else 0})
        elif kind == "assigned":
            req, oid = struct.unpack_from("<II", b, 12)
            self.assigned(req - R_CREATE, oid)
        elif kind == "exception":
            code, sid, idx = struct.unpack_from("<III", b, 12)
            what = self.packets.get(sid, "?")
            msg = f"exception {code} ({what})"
            if msg not in self.diag["errors"] and not str(what).startswith(("length request ", "second removal", "variable TRANSPONDER")):
                self.diag["errors"] = (self.diag["errors"] + [msg])[-20:]
                log.warning(msg)
            if isinstance(what, tuple):
                r = self.live.get(what[1])
                if r and r["sim"] is None:
                    r["obj"].failed = True
                    kind = next((k for k, t in NATIVE.items() if t == r["obj"].title), None)
                    if kind:                        # not in this simulator after all: another vehicle comes the next time
                        self.e.native, self.e.missing = self.e.native - {kind}, self.e.missing | {kind}
                    if not r["obj"].ahead:
                        self.e.note(f"The sim could not create {r['obj'].title}. Restart the simulator if the vehicles were only just installed.", "warn")
            elif str(what).startswith("length request "):
                self.book.failed(int(what.split()[2]))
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
        elif kind == "facility":
            f = struct.unpack_from("<7I", b, 12)
            if f[0] >= R_LENGTH:
                if self.book:
                    self.book.facility(f[0], f[3], b[40:])
            elif f[0] >= R_JETWAY:
                if f[3] == JETWAY and len(b) >= 52:
                    self.jetways.append(struct.unpack_from("<iii", b, 40))
            elif self.fac and f[0] == self.fac["req"] and f[3] in FACILITY:
                name, fmt, fields = FACILITY[f[3]]
                if len(b) - 40 < struct.calcsize(fmt):
                    self.facility_failed(f"{name}: {len(b) - 40} bytes instead of {struct.calcsize(fmt)}")
                else:
                    self.fac["rows"].setdefault(f[3], []).append(dict(zip(fields, struct.unpack_from(fmt, b, 40))))
        elif kind == "facility_end":
            req = struct.unpack_from("<I", b, 12)[0]
            if req >= R_LENGTH:
                if self.book:
                    self.book.finished(req)
            elif req >= R_JETWAY:
                self.dock(self.jet_for)
            elif self.fac and req == self.fac["req"]:
                fac, self.fac = self.fac, None
                self.build(fac["icao"], fac["rows"])
        elif kind == "open":
            self.year = 2024 if struct.unpack_from("<I", b, 268)[0] >= 12 else 2020
            self.root = self.roots.get(self.year, self.root)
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
            for d, k in airports.lnm_nearest(self.lnm, lat, lon) if self.lnm else []:
                out[k] = d * 1000
            self.others = time.time(), {k: d for k, d in out.items() if d < 12000}
        return self.others[1]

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
                    ap = airports.from_facility(icao, rows[0][0], rows.get(14, []), rows.get(15, []), rows[16], names, rows.get(1, []))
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
            self.book.tick(lat, lon)
        with self.lock:
            while self.commands:
                self.commands.popleft()()
            med = next((m for m in self.e.jobs if m["step"] == 5), None) or next((m for m in self.e.jobs if m["step"] < 5), None)         # who waits at a door comes first
            if med:
                i = self.door_at(med["exit"])
                if i != self.door_index:
                    self.door_index, self.door_open = i, False
            asking = bool(med and med["step"] == 5 and self.door_index is not None or "cabin" in self.e.fires.all)
            if asking != self.asking:               # once a second, or not at all
                self.asking, self.door_open, self.doors = asking, False, []
                self.call("RequestDataOnSimObject", R_DOORS, D_DOORS, 0, 4 if asking else 0, 0, 0, 0, 0)
            ac = {"lat": lat, "lon": lon, "hdg": hdg, "gs": gs, "ground": bool(ground), "brake": bool(brake),
                         "engines": any((e1, e2, e3, e4)), "running": (bool(e1), bool(e2), bool(e3), bool(e4)), "door": bool(self.door_open), "doors": self.doors, "agl": agl, "vs": vs, "cam": int(cam), "wind": (wind_from, wind),
                         "height": (alt - gnd) * 0.3048, "alt": alt, "pitch": -pitch, "bank": bank, "gear": tuple(legs) if folds else None, "water": int(under) == 2 and (bool(ground) or agl < 16 and gs < 4 and abs(vs) < 120)}        # it may float without counting as on the ground
            ac["sea"], ac["zulu"] = int(under) == 2, zulu
            ac["weather"] = weather.words(temp, wind, vis, rain=bool(int(precip) & 4), snow=bool(int(precip) & 8) or bool(ground) and int(surface) == 3, icy=bool(ground) and int(surface) == 2)
            ac["nowhere"], ac["night"] = self.nowhere, self.night
            self.e.tick(ac, dt)
            self.hook(ac, dt)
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
                    self.call("AIRemoveObject", r["sim"], R_REMOVE + oid)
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
            self.call("AIRemoveObject", self.again.pop(0)[1], R_REMOVE)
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
                self.call("AIRemoveObject", r["sim"], R_REMOVE + oid)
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
            row = (lat, lon, (o.alt if o.alt is not None else r["alt"] + o.h * 3.28084) - (60.0 if o.under else 0.0), o.pitch, o.bank, hdg % 360, speed * 3.28084)
            if o.frame is not None and not o.on:    # people: thirty times a second is as often as their steps change
                step, moved = float(int(o.frame)), row != r["last"]
                if now - r["t"] > 1.0 or now - r["t"] > (0.028 if moved else 0.06) and (moved or step != r["frame"]):
                    self.put(D_WALK, r["sim"], *row, step)
                    r["last"], r["t"], r["frame"] = row, now, step
            elif row != r["last"] or now - r["t"] > 1.0:
                self.put(*((D_WALK, r["sim"], *row, float(o.frame)) if o.frame is not None else (D_MOVE, r["sim"], *row)))
                r["last"], r["t"] = row, now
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

    def assigned(self, oid, sim):
        if oid in self.gone:
            self.gone.remove(oid)
            self.call("AIRemoveObject", sim, R_REMOVE + oid)
            return
        r = self.live.get(oid)
        if not r:
            return
        r["sim"] = r["obj"].sim_id = sim
        self.call("AIReleaseControl", sim, R_REMOVE + oid)
        for e in (1, 2, 3):
            self.event(sim, e, 1)
        self.put(D_TCAS, sim, 0.0)          # no transponder: a vehicle has none, and an aircraft's TCAS has nothing to show (build/tcas_check.py)
        o = r["obj"]                        # how high the ground is there, when it changes: often for what drives, seldom for what stands still
        period, every = (2, 4) if o.frame is not None else (4, 0) if o.title.startswith(FIXED) else (2, 1)
        if not o.on:
            self.call("RequestDataOnSimObject", R_GROUND + oid, D_GROUND, sim, period, 1, 0, every, 0)

    # ------------------------------------------------ other aircraft
    def look_round(self):
        """Who else is here: only while somebody wants to know."""
        every, now = self.e.others.wanted(), time.time()
        if every is None or now - self.asked_round < every:
            return
        self.asked_round = now
        for k, sort in ((0, 2), (1, 3)):
            self.call("RequestDataOnSimObjectType", R_AROUND + k, D_AROUND, 9260, sort)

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

    def open_door(self):
        """Best effort: many add-on aircraft only open doors from their own tablet."""
        if self.door_index is None:
            return False
        if self.open_goal != self.door_index:
            self.call("ClearDataDefinition", D_GOAL)
            self.define(D_GOAL, [f"INTERACTIVE POINT GOAL:{self.door_index}|percent over 100"])
            self.open_goal = self.door_index
        self.put(D_GOAL, 0, 1.0)
        return True
