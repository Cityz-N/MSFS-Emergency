"""The size and shape of the user's aircraft: doors, engines, wheels, wings. All metres from the aircraft's
reference point, as (forward, right). Best source wins: the aircraft's GSX profile (the user's own, then the one
shipped with the aircraft), its cfg files, the simulator's door variables, then typical figures for its type."""
from __future__ import annotations

import math
import os
import re
from pathlib import Path

import doorset
import geo

FT = 0.3048

# length, wingspan, main-deck sill height, engine height, [engine (fwd of mid-fuselage as a share of length, right)], rear-mounted
TYPES = {
    "A318": (31.4, 34.1, 3.4, 1.9, [(0.10, 5.75)]), "A319": (33.8, 35.8, 3.4, 1.9, [(0.10, 5.75)]),
    "A320": (37.6, 35.8, 3.4, 1.9, [(0.09, 5.75)]), "A20N": (37.6, 35.8, 3.4, 1.9, [(0.09, 5.75)]),
    "A321": (44.5, 35.8, 3.4, 1.9, [(0.08, 5.75)]), "A310": (46.7, 43.9, 4.5, 2.3, [(0.08, 7.9)]),
    "A300": (54.1, 44.8, 4.5, 2.3, [(0.08, 7.9)]), "A330": (63.7, 60.3, 4.8, 2.6, [(0.08, 9.4)]),
    "A340": (63.7, 60.3, 4.7, 2.6, [(0.08, 9.4), (0.0, 19.2)]), "A350": (66.8, 64.8, 4.9, 2.7, [(0.08, 10.5)]),
    "A380": (72.7, 79.8, 5.1, 3.2, [(0.09, 14.9), (0.0, 25.7)]), "A220": (38.7, 35.1, 2.9, 1.8, [(0.08, 5.5)]),
    "B737": (39.5, 35.8, 2.85, 1.5, [(0.10, 4.83)]), "B736": (31.2, 34.3, 2.85, 1.5, [(0.10, 4.83)]),
    "B738": (39.5, 35.8, 2.85, 1.5, [(0.10, 4.83)]), "B739": (42.1, 35.8, 2.85, 1.5, [(0.10, 4.83)]),
    "B747": (70.7, 64.4, 4.9, 2.6, [(0.09, 11.7), (0.0, 20.8)]), "B748": (76.3, 68.4, 4.9, 2.6, [(0.09, 11.7), (0.0, 20.8)]),
    "B757": (47.3, 38.1, 3.9, 2.0, [(0.09, 6.5)]), "B767": (54.9, 47.6, 4.2, 2.4, [(0.09, 7.9)]),
    "B777": (73.9, 64.8, 4.9, 2.8, [(0.09, 9.6)]), "B787": (62.8, 60.1, 4.6, 2.5, [(0.09, 9.7)]),
    "MD11": (61.2, 51.7, 4.8, 2.6, [(0.09, 8.2)]), "MD80": (45.1, 32.8, 2.45, 3.6, [(-0.27, 2.7)]),
    "CRJ": (36.4, 24.9, 1.9, 3.0, [(-0.28, 2.6)]), "E190": (36.2, 28.7, 2.7, 1.5, [(0.10, 4.5)]),
    "E170": (29.9, 26.0, 2.7, 1.5, [(0.10, 4.5)]), "AT7": (27.2, 27.1, 1.25, 2.6, [(0.06, 4.05)]),
    "DH8": (32.8, 28.4, 1.2, 3.0, [(0.10, 4.4)]), "BAE146": (28.6, 26.3, 1.9, 2.4, [(0.07, 4.2), (0.0, 7.0)]),
}
# fuselage width, and how far the nose sticks out ahead of the nose wheel
BODY = {"A310": (5.64, 6.7), "A300": (5.64, 6.7), "A330": (5.64, 6.7), "A340": (5.64, 6.7), "A350": (5.96, 4.9), "A380": (7.14, 5.0),
        "A220": (3.5, 3.4), "B737": (3.76, 4.0), "B736": (3.76, 4.0), "B738": (3.76, 4.0), "B739": (3.76, 4.0), "B747": (6.5, 7.8),
        "B748": (6.5, 7.8), "B757": (3.76, 5.2), "B767": (5.03, 5.2), "B777": (6.2, 5.9), "B787": (5.77, 5.6), "MD11": (6.02, 7.6),
        "MD80": (3.35, 5.0), "CRJ": (2.7, 3.3), "E190": (3.0, 3.9), "E170": (3.0, 3.9), "AT7": (2.87, 1.6), "DH8": (2.7, 2.4), "BAE146": (3.56, 4.0)}
# variants longer or shorter than the figure for their type
LENGTHS = [(r"A345|A340-?5", 67.9), (r"A346|A340-?6", 75.4), (r"A342|A340-?2", 59.4), (r"A332|A338|A330-?[28]", 58.8), (r"A35K|A350-?10", 73.8),
           (r"B77L|B772|B77F|777-?2|777F", 63.7), (r"B788|787-?8", 56.7), (r"B78X|787-?10", 68.3), (r"B753|757-?3", 54.4), (r"B762|767-?2", 48.5),
           (r"B764|767-?4", 61.4), (r"AT4\d|ATR ?42", 22.7), (r"BCS1|A220-?1|CS100", 35.0), (r"CRJ-?2|CRJ2", 26.8), (r"E195|E290|E295", 41.5), (r"E75|E175", 31.7)]
PATTERNS = [
    (r"A318", "A318"), (r"A319", "A319"), (r"A20N|A320|320 ?NEO", "A320"), (r"A21N|A321", "A321"), (r"A31\d", "A310"),
    (r"A30[06]", "A300"), (r"A33\d|A330", "A330"), (r"A34\d|A340", "A340"), (r"A35\d|A350|A35K", "A350"), (r"A38\d|A380", "A380"),
    (r"A22\d|BCS[13]|CS[13]00", "A220"), (r"737-?6|B736", "B736"), (r"737-?9|B739|B39M|MAX ?9", "B739"), (r"737|B73\d|B3\dM|MAX ?8", "B738"),
    (r"747-?8|B748|748[IF]", "B748"), (r"74\d|B74\d|747", "B747"), (r"75\d|B75\d|757", "B757"), (r"76\d|B76\d|767", "B767"),
    (r"77\d|B77\w|777", "B777"), (r"78\d|B78\w|787", "B787"), (r"MD-?11|DC-?10", "MD11"), (r"MD-?8\d|MD-?90|B712|717|DC-?9", "MD80"),
    (r"CRJ|CL60|CL65", "CRJ"), (r"E19\d|E29\d|ERJ-?19|E-?JET", "E190"), (r"E17\d|E75|ERJ-?17", "E170"),
    (r"ATR|AT4\d|AT7\d", "AT7"), (r"DH8|DASH ?8|Q400", "DH8"), (r"BAE ?146|RJ85|RJ1H|B46\d|AVRO", "BAE146"),
]


# More legs than nose, left and right: (id, name, metres ahead of the middle of the main gear, right of the centre line). Measured from drawings, to about 0.3 m
WINGS_AND_BODY = {"B747": (1.5, 5.5, -1.55, 1.92), "B748": (1.5, 5.6, -1.55, 1.92), "A380": (1.7, 6.2, -1.7, 2.65)}
CENTRE = {"A340": -0.9, "MD11": -0.8}
NO_CENTRE = re.compile(r"(?i)DC-?10-?1\d|A342|A340-?2")          # DC-10-10; the others of its family have one


# Where the doors and the main wheels are, in metres behind the nose wheel, for every length a type comes in: (main wheels, doors from front to
# back). With it the doors alone tell where the nose is, when MSFS 2024 streams an aircraft and shows nothing of it but its doors
LAYOUTS = {
    "A318": [(10.2, (0.0, 17.7))], "A319": [(11.0, (0.0, 20.1))], "A320": [(12.6, (-0.2, 24.4))], "A321": [(16.9, (-0.1, 31.1))],
    "A330": [(22.2, (-0.9, 7.7, 26.0, 39.1)), (25.4, (-1.1, 10.8, 29.1, 44.1))], "A340": [(25.6, (-0.9, 11.3, 29.0, 43.8)), (32.9, (-0.7, 17.6, 41.2, 55.3))],
    "A350": [(28.7, (2.0, 14.0, 33.8, 47.7)), (32.5, (2.0, 18.5, 37.7, 55.2))], "A380": [(29.9, (0.8, 11.0, 27.2, 40.0, 48.5))],
    "A300": [(18.6, (-0.9, 6.5, 23.7, 34.9))], "A310": [(15.2, (-0.7, 11.0, 27.5))], "A220": [(12.9, (1.9, 23.0)), (15.1, (1.9, 26.1))],
    "B736": [(11.2, (0.7, 19.7))], "B738": [(15.6, (0.7, 27.8)), (12.6, (0.7, 22.2))], "B739": [(17.2, (0.7, 30.4))],
    "B747": [(24.1, (1.7, 10.9, 23.1, 33.2, 47.1))], "B748": [(29.7, (1.8, 14.5, 25.9, 37.3, 51.3))], "B757": [(18.3, (-0.9, 8.3, 32.3)), (22.4, (-0.9, 8.2, 39.4))],
    "B767": [(22.8, (1.1, 38.0)), (19.7, (1.1, 31.5)), (26.2, (1.2, 44.3))], "B777": [(31.2, (0.8, 10.8, 26.5, 40.5, 53.7)), (25.9, (0.8, 11.3, 30.8, 43.8))],
    "B787": [(25.8, (0.9, 12.9, 29.8, 44.3)), (22.8, (0.8, 9.8, 26.7, 38.1)), (28.9, (0.9, 16.0, 32.9, 49.7))],
}


# Metres from the end of the tail cone, where the APU blows out, to the very end of the aircraft: on many types the tips of the tailplane reach further back
CONE = {"A330": 1.1, "A340": 1.4, "A350": 1.3, "A380": 1.8, "A300": 0.8, "A310": 1.3, "B736": 1.4, "B738": 1.4, "B739": 1.4, "B747": 2.0, "B748": 2.0, "B757": 0.4,
        "B767": 1.3, "B777": 0.8, "B787": 0.9}


# How far the outlet of the APU is above the height that the cabin floor has there, in metres: from sections through the models of these aircraft. Not here: a share of the width
APU_UP = {"B787": 1.4, "B777": 1.1, "B757": 1.15, "B737": 1.5, "B736": 1.5, "B738": 1.5, "B739": 1.5, "B747": 2.8, "B748": 2.8, "A330": 2.6, "A340": 2.2, "A380": 2.9}


HIGH_WING = {"AT7": 2.1, "DH8": 2.3, "BAE146": 2.1}           # the wing is on top of the cabin: metres above its floor


def pair(key):
    """(what a place on the aircraft shares its correction with, 1 or -1: which way is outwards). What the pilot moves on one side moves on the other."""
    if key.endswith(("_l", "_r")):
        return key[:-2], 1 if key.endswith("_r") else -1
    return key, 1


# From the centre line to a main leg, in metres, and (length, nose wheel to main wheels) of the types that are not in LAYOUTS
TRACK = {"A318": 3.8, "A319": 3.8, "A320": 3.8, "A20N": 3.8, "A321": 3.8, "A220": 3.37, "A300": 4.8, "A310": 4.8, "A330": 5.34, "A340": 5.34, "A350": 5.3, "B736": 2.86, "B737": 2.86,
         "B738": 2.86, "B739": 2.86, "B747": 5.5, "B748": 5.6, "B757": 3.66, "B767": 4.65, "B777": 5.49, "B787": 4.9, "MD11": 5.28, "MD80": 2.54, "CRJ": 2.05, "E190": 2.97, "E170": 2.6,
         "AT7": 2.05, "DH8": 4.4, "BAE146": 2.36}
BASES = {"MD11": (61.2, 24.6), "MD80": (45.1, 22.1), "CRJ": (36.4, 17.3), "E190": (36.2, 13.8), "E170": (29.9, 10.6), "AT7": (27.2, 10.8), "DH8": (32.8, 13.9), "BAE146": (28.6, 11.2)}
FREIGHTER = re.compile(r"(?i)freight|cargo|\d{3}-?\d*(?:ER)?S?F\b|MD-?11F|BCF|BDSF|P2F|-F\b|B77F|B74F")


def layout_of(key, length):
    """The row of LAYOUTS for an aircraft of this length, or None. The last door is about four fifths of the way back on all of them."""
    over = BODY.get(key, (0, 5.1))[1]
    return min(LAYOUTS.get(key, ()), key=lambda q: abs((q[1][-1] + over) / 0.79 - length), default=None)


def wheelbase(key, length):
    """Metres from the nose wheel to the middle of the main wheels."""
    row, base = layout_of(key, length), BASES.get(key)
    return row[0] if row else base[1] * length / base[0] if base else length * 0.40


def by_doors(key, doors):
    """(forward position of the nose wheel, of the main wheels) from the doors that are known, or None."""
    best = None
    for wheels, layout in LAYOUTS.get(key, ()):
        for d in doors:
            for q in layout:
                off = [min(abs(x + y - d - q) for y in layout) for x in doors]
                hits = [o for o in off if o < 0.9]
                if best is None or (len(hits), -sum(hits) / len(hits)) > best[0]:
                    pairs = [min((abs(x + y - d - q), x + y) for y in layout)[1] for x, o in zip(doors, off) if o < 0.9]
                    nose = sum(pairs) / len(pairs)
                    best = ((len(hits), -sum(hits) / len(hits)), nose, nose - wheels)
    return best[1:] if best and best[0][0] >= min(2, len(doors)) and best[0][0] > 0 else None


def likely_span(key, span):
    """The wingspan the simulator told, or None if it cannot be right: the models of other traffic often tell half of it."""
    return None if not span or span <= 4 or key and span < 0.7 * TYPES[key][1] else span


def type_key(*names):
    text = " ".join(n for n in names if n).upper()
    return next((k for p, k in PATTERNS if re.search(r"(?<![\dA-Z])(?:" + p + ")", text)), None)


def _numbers(v):
    out = []
    for x in v.split(";")[0].split(","):
        try:
            out.append(float(x.strip().strip('"')))
        except ValueError:
            break
    return out


def read_cfg(path: Path):
    """{section: {key: value}} ; tolerant of comments and odd encodings. Encrypted files give {}."""
    try:
        text = path.read_bytes()
    except OSError:
        return {}
    if text.count(b"\0") > 10:
        return {}
    out, sec = {}, ""
    for line in text.decode("utf-8", "replace").splitlines():
        line = line.split("//")[0].strip()
        if line.startswith("[") and "]" in line:
            sec = line[1:line.index("]")].strip().lower()
        elif "=" in line and not line.startswith(";"):
            k, v = line.split("=", 1)
            out.setdefault(sec, {})[k.strip().lower()] = v.strip()
    return out


def all_keys(cfg, prefix):
    """prefix.N entries from any section, in order."""
    rows = []
    for sec in cfg.values():
        for k, v in sec.items():
            m = re.fullmatch(re.escape(prefix) + r"\.(\d+)", k)
            if m:
                rows.append((int(m.group(1)), _numbers(v)))
    return [v for _, v in sorted(rows, key=lambda r: r[0])]


def part(d, name):
    """A cfg file of an aircraft: next to the others (2020), in common/config or in one of its presets (2024)."""
    for p in (d / name, d / "common" / "config" / name):
        if p.is_file():
            return p
    return next(iter(sorted(d.glob("presets/*/*/config/" + name))), d / name)


def base_folder(d):
    """The aircraft a livery folder builds on (base_container in its aircraft.cfg), or None."""
    for sec in read_cfg(part(d, "aircraft.cfg")).values():
        v = sec.get("base_container", "").split(";")[0].strip().strip('"').strip()
        if v:
            return re.split(r"[\\/]", v.rstrip("\\/"))[-1]
    return None


def gsx_files(names, dirs):
    """GSX profiles for this aircraft, best first: the user's own, then one shipped with the aircraft."""
    home = Path(os.environ.get("APPDATA", "")) / "virtuali" / "Airplanes"
    own, out = [], []
    try:
        for deep in ("*/gsx.cfg", "*/*/gsx.cfg", "*/*/*/gsx.cfg"):
            own += [([x.lower() for x in f.relative_to(home).parts[:-1]], f) for f in sorted(home.glob(deep))]
    except OSError:
        pass
    for n in names:
        n = (n or "").lower()
        out += [f for p, f in own if n and p[0] == n]           # Airplanes/<aircraft>/..., the usual place
        out += [f for p, f in own if n and n in p[1:]]          # Airplanes/<collection>/<choice>/<aircraft>, as downloads are packed
    return out + [d / "gsx.cfg" for d in dirs if d and (d / "gsx.cfg").is_file()]


def gsx_profile(names, dirs):
    """(what the best readable profile says, its file), or (None, None). Read only."""
    for f in gsx_files(names, dirs):
        g = read_gsx(f)
        if g:
            return g, f
    return None, None


def profile_stamp(folders):
    """Changes when a profile for this aircraft is added, saved or removed."""
    out = []
    for f in gsx_files([d.name for d in folders], folders):
        try:
            s = f.stat()
            out.append((str(f), s.st_mtime_ns, s.st_size))
        except OSError:
            pass
    return out


def read_gsx(path):
    """{'doors': [(fwd, right, up)], 'engines': [...], 'nose': fwd, 'root': (fwd, right), 'tip': (fwd, right)} or None."""
    cfg = read_cfg(path)

    def pos(sec, key):
        try:
            v = [float(x) for x in cfg.get(sec, {}).get(key, "").split()]
        except ValueError:
            return None
        return (v[1], v[0], v[2]) if len(v) >= 3 and any(v[:3]) else None
    # exit heights count from the aircraft's reference point, or from the ground
    absolute = any(re.match(r"1|true|yes", s.get("absoluteheights", "").strip().lower()) for s in cfg.values())
    doors = []
    for sec in cfg:
        if re.fullmatch(r"(exit|service)\d", sec) and cfg[sec].get("remove", "0").strip() != "1":
            q = pos(sec, "pos")
            if q and q[2] > (0.5 if absolute else -2.0):               # lower ones are built-in stairs, not door sills
                doors.append(q)
    out = {"doors": doors, "engines": [q for q in (pos("aircraft", f"engine{i}pos") for i in range(1, 7)) if q],
           "root": pos("aircraft", "wingrootpos"), "tip": pos("aircraft", "wingtippos"), "nose": None, "absolute": absolute,
           "wide": 2 * max((abs(q[1]) for q in doors), default=0.0), "icao": cfg.get("aircraft", {}).get("icaotype", "").strip().strip('"'),
           "cargo": cfg.get("aircraft", {}).get("iscargo", "0").strip() == "1"}
    n = _numbers(cfg.get("aircraft", {}).get("nosegear", ""))
    if n and n[0] > 1:
        out["nose"] = n[0]
    return out if doors or out["engines"] else None


class Aircraft:
    def __init__(self):
        self.known_for, self.known = None, {}        # see within()
        self.round_for, self.round_rows, self.far = None, [], 0.0                # see rounds()
        self.moved = {}                         # what the pilot has moved, see shift()
        self.edits = {}                         # and what doors were added, removed or moved, see doorset.py
        self.key, self.title, self.source, self.profile = None, "", "typical figures", None
        self.set_type("A320")

    def set_type(self, key, span=None):
        self.key = key
        length, sp, sill, eh, eng = TYPES[key or "A320"]
        k = 1.0
        if key is None and span:                # unknown type: scale an airliner to the wingspan the simulator reports
            k = max(0.2, span / sp)
        self.length, self.span, self.sill = length * k, (span or sp), max(1.0, sill * min(k, 1.5))
        self.typical, self.line, self.raw, self.streamed = self.sill, (self.sill, 0.0), [], False        # line: height of the cabin floor and its slope; raw: doors as the simulator gives them
        self.nose, self.tail = self.length / 2, -self.length / 2
        self.width = max(1.4, min(7.2, BODY.get(key, (3.95, 5.1))[0] * k))
        self.engines = [(s * self.length, x * side * k, eh * k) for s, x in eng for side in (-1, 1)]
        self.engines.sort(key=lambda e: e[1])
        lat = TRACK.get(key) or max(0.9, self.span * 0.095)
        self.gear = {"L": (-1.2 * k, -lat), "R": (-1.2 * k, lat)}
        self.nose_gear = self.nose - BODY.get(key, (0, self.length * 0.1 if self.length < 22 else 5.1))[1]
        self.right_doors, self.firsts = [], {}        # firsts: side -> the first door there, if known
        self.holds, self.told, self.bay = [], set(), None            # cargo doors (forward, right, up) as the simulator names them; those that were seen open; the one firefighters work at: (forward, right, height)
        self.props = key in ("AT7", "DH8")
        self.fan_first = False          # GSX names the front of an engine, everybody else about its middle
        self.sure_doors, self.engine_up, self.freighter = [], {}, False        # doors that somebody measured; engine -> (metres above the floor at a door, where that door is), while the ground is not known
        self.stand, self.down, self.normal = None, None, None         # (height of the reference point, nose up) on its wheels, measured; how it lies when not, see lying(); heights on its wheels
        self.spots = {}                         # where a pool of fuel burns now, if not at its usual place: id -> (forward, right)
        self._legs()
        self.doors = [(self.nose - 5.5 * k, -self.width / 2, self.sill, -90.0), (self.tail + 7.5 * k, -self.width / 2, self.sill, -90.0)]
        self._shape()

    @property
    def light(self):
        """Smaller than an airliner: one door, no slides, a few seats."""
        return not self.key and self.length < 28

    def _light(self, motors):
        """An unknown type that is smaller than an airliner: where its engines are follows from how many there are and of what kind.
        motors: (number, 0 piston, 1 jet, 5 turboprop ..., places of them), as the simulator says; (0, None, []) if it did not."""
        n, kind, _ = motors
        n, prop = n or (1 if self.span < 12.5 else 2), kind in (0, 5) if kind is not None else self.span < 14
        self.props = self.props or not self.key and prop
        if self.key or self.span > 30 or n > 2:
            return
        if prop and self.span < 22:             # long wings and a short body
            self.length = self.span * 0.80
            self.nose, self.tail = self.length / 2, -self.length / 2
            self.nose_gear = self.nose - self.length * 0.16
        long, w = self.length, self.width
        if n == 1:
            self.engines = [(self.nose - 0.9, 0.0, 1.15)] if prop else [(self.tail + long * 0.14, 0.0, self.sill + w * 0.6)]
        elif prop:
            self.engines = [(long * 0.12, r * self.span * 0.17, 1.3) for r in (-1, 1)]
        else:                                   # a business jet
            self.engines = [(self.tail + long * 0.28, r * (w / 2 + 0.6), self.sill + w * 0.45) for r in (-1, 1)]
        self._shape()

    def _legs(self, wheels=()):
        """Every main leg: id -> (name, forward, right). The number comes from the type; the aircraft's own contact points give the places if they agree."""
        gear, mid = self.gear, (self.gear["L"][0] + self.gear["R"][0]) / 2
        self.legs = {"brake_l": ("Main gear left", *gear["L"]), "brake_r": ("Main gear right", *gear["R"])}
        found = []
        for f, r in sorted(wheels):                 # points close together belong to one leg
            near = next((g for g in found if any(abs(f - a) < 2.2 and abs(r - b) < 1.3 for a, b in g)), None)
            near.append((f, r)) if near else found.append([(f, r)])
        found = sorted((sum(a for a, _ in g) / len(g), sum(b for _, b in g) / len(g)) for g in found)
        if self.key in WINGS_AND_BODY:
            wf, wr, bf, br = WINGS_AND_BODY[self.key]
            left, right = sorted(x for x in found if x[1] < -0.8), sorted(x for x in found if x[1] > 0.8)
            own = len(found) == 4 and len(left) == len(right) == 2
            for side, own_side, s, word in (("l", left, -1, "left"), ("r", right, 1, "right")):
                wing, body = (max(own_side, key=lambda x: abs(x[1])), min(own_side, key=lambda x: abs(x[1]))) if own else ((mid + wf, s * wr), (mid + bf, s * br))
                self.legs["brake_" + side] = ("Wing gear " + word, *wing)
                self.legs["body_" + side] = ("Body gear " + word, *body)
        elif self.key in CENTRE and not NO_CENTRE.search(self.title):
            middle = [x for x in found if abs(x[1]) < 0.8]
            self.legs["gear_c"] = ("Centre gear", *(middle[0] if len(middle) == 1 else (mid + CENTRE[self.key], 0.0)))

    def _shape(self):
        """Outline polygons used to keep vehicles clear."""
        w, half = self.width / 2, self.span / 2
        rear_engines = all(abs(e[1]) < w + 2.5 and e[0] < 0 for e in self.engines) if self.engines else False
        root = self.length * (0.02 if rear_engines else 0.12)
        sweep = half * (0.45 if self.span > 22 else 0.05)
        chord, tip = self.length * 0.17, self.length * 0.05
        self.wing_te = root - chord
        self.wing_mid = {s: (root - chord * 0.5 - sweep * 0.5, s * half * 0.52) for s in (-1, 1)}
        self.wing_le = root
        self.wing_shape = (root, sweep, chord, tip)
        tail_half, tw = half * 0.38, self.length * 0.09
        self.cone = self.tail + CONE.get(self.key, 0.0)
        self.hull = [
            [(self.nose, -w * 0.5), (self.nose, w * 0.5), (self.nose - w * 2, w), (self.tail + self.length * 0.12, w), (self.cone, 0.5),
             (self.cone, -0.5), (self.tail + self.length * 0.12, -w), (self.nose - w * 2, -w)],
            [(root, w), (root - sweep, half), (root - sweep - tip, half), (root - chord, w),
             (root - chord, -w), (root - sweep - tip, -half), (root - sweep, -half), (root, -w)],
            [(self.tail + tw * 1.6, 0.6), (self.tail + tw * 0.6, tail_half), (self.tail, tail_half), (self.tail, -tail_half),
             (self.tail + tw * 0.6, -tail_half), (self.tail + tw * 1.6, -0.6)],
        ]
        for fwd, right, _ in self.engines:      # pods ahead of the wing
            if abs(right) < 0.5 and fwd > 0 and self.length < 20:          # in the nose, behind its propeller
                self.hull.append([(self.nose + 0.4, -w), (self.nose + 0.4, w), (self.nose - 1.3, w), (self.nose - 1.3, -w)])
            elif not rear_engines:
                r = min(1.2, self.span * 0.05) + self.span * 0.012
                self.hull.append([(fwd + r * 1.8, right - r), (fwd + r * 1.8, right + r), (fwd - r * 1.8, right + r), (fwd - r * 1.8, right - r)])

    def intake(self, n):
        """How far ahead the front of engine n is. Engines at the tail, or without an outline of their own: a little ahead of their middle."""
        f, r, _ = self.engines[n - 1]
        own = [h for h in self.hull[3:] if geo.poly_dist((f, r), h) < 0.5]
        return max(p[0] for p in own[0]) if own else f + self.fire_size("eng") * 0.8

    def clearance(self, p):
        """Metres from a point (forward, right) to the aircraft."""
        best, x, y = 1e18, p[0], p[1]
        for h, cx, cy, r in self.rounds():                  # a circle around each part: whatever is further away than what was found already cannot be nearer
            if best > 0.0 and math.hypot(x - cx, y - cy) - r < best:
                best = min(best, geo.poly_dist(p, h))
        return best

    def rounds(self):
        """The parts of its outline, each with a circle around it: [(part, x, y, radius)]."""
        of = self.round_for
        if of is None or of[0] is not self.hull or of[1] is not self.hull[1] or of[2] != len(self.hull):
            rows = []
            for h in self.hull:
                cx, cy = (min(q[0] for q in h) + max(q[0] for q in h)) / 2, (min(q[1] for q in h) + max(q[1] for q in h)) / 2
                rows.append((h, cx, cy, max(math.hypot(q[0] - cx, q[1] - cy) for q in h)))
            self.round_for, self.round_rows = (self.hull, self.hull[1], len(self.hull)), rows
            self.far = max(math.hypot(*q) for h in self.hull for q in h)
        return self.round_rows

    def farthest(self):
        """Metres from its origin to the point of its outline that is furthest away."""
        self.rounds()
        return self.far

    def walls(self):
        """The outlines that nobody on foot gets through, the fuselage first. Under the wings and the tailplane of an airliner there is room to stand, and
        under engines that hang as high as those of a turboprop."""
        t = self.targets()
        high = min(t["wing_l"][3], t["wing_r"][3]) > 2.3 and (self.sill > 2.2 or self.key in HIGH_WING)
        over = [h for h in self.hull[3:] if any(geo.poly_dist((f, r), h) < 0.5 and up - self.fire_size("eng") / 2 > 1.85 for f, r, up in self.engines)]
        return [h for i, h in enumerate(self.hull) if not (high and i in (1, 2)) and h not in over]

    def within(self, p, margin):
        """clearance(p) < margin, much faster: one metre further is at most one metre more or less, so what is known close by nearly always settles it."""
        of = self.known_for
        if of is None or of[0] is not self.hull or of[1] is not self.hull[1] or of[2] != len(self.hull):
            self.known_for, self.known = (self.hull, self.hull[1], len(self.hull)), {}
        c = (round(p[0] / 1.5), round(p[1] / 1.5))
        d = self.known.get(c)
        if d is None:
            if len(self.known) > 40000:
                self.known.clear()
            d = self.known[c] = self.clearance((c[0] * 1.5, c[1] * 1.5))
        off = math.hypot(p[0] - c[0] * 1.5, p[1] - c[1] * 1.5) + 1e-6
        return True if d + off < margin else False if d - off > margin else self.clearance(p) < margin

    # ------------------------------------------------ loading
    def load(self, title, model, wingspan_m, folders, points, pods=(), motors=(0, None, ())):
        """folders: the aircraft's own folder, then the one it builds on. points: the simulator's INTERACTIVE POINT rows
        [(fwd, right, up, type)] in metres from the aircraft's reference point; pods: its engines, the same way."""
        self.title, self.source = title, "typical figures"
        names = [d.name for d in folders or [] if d]             # MSFS 2024 streams its own aircraft: a name, but no folder
        folders = [d for d in folders or [] if d and d.is_dir()]
        gsx, file = gsx_profile(names, folders)
        icao = gsx["icao"] if gsx else ""
        key = type_key(title, model) or type_key(icao)
        span = likely_span(key, wingspan_m)
        if not span and gsx and gsx["tip"] and gsx["tip"][1] > 2 and (not key or 0.88 < 2 * gsx["tip"][1] / TYPES[key][1] < 1.15):       # the simulator has not told it yet
            span = 2 * gsx["tip"][1]
        self.set_type(key, span)
        self._light(motors)
        long = next((v for text in (f"{title} {model}".upper(), icao.upper()) for p, v in LENGTHS if re.search(r"(?<![\dA-Z])(?:" + p + ")", text)), None) if key else None
        if long:
            self.length = long
        if gsx and 1.0 < gsx["wide"] < 8:       # its doors are in the skin: as wide as that at least; an unknown type is about that wide
            self.width = max(self.width, min(gsx["wide"], self.width + 0.5)) if key else min(7.2, max(1.4, gsx["wide"] * 1.12))
        self.freighter = bool(gsx and gsx["cargo"] or FREIGHTER.search(f"{title} {' '.join(names[:1])}"))
        cfg = {}
        for n in ("flight_model.cfg", "engines.cfg", "systems.cfg", "aircraft.cfg"):
            cfg[n] = next((c for c in (read_cfg(part(d, n)) for d in folders) if c and (n != "flight_model.cfg" or all_keys(c, "point"))), {})
        fm, eng = cfg["flight_model.cfg"], cfg["engines.cfg"]
        # every position in the cfg files counts from the datum, the simulator counts from the aircraft's own origin
        d0 = next((_numbers(sec["reference_datum_position"]) for sec in fm.values() if "reference_datum_position" in sec), [])
        dz, dx, dy = (d0 + [0.0, 0.0, 0.0])[:3]

        def at(v):
            return (v[0] + dz) * FT, (v[1] + dx) * FT, (v[2] + dy) * FT
        self.profile = None if not file else "shipped" if any(file.parent == d for d in folders) else "own"
        wheels = [(*at(v[1:4]), v[8] * FT if len(v) > 8 else 0.0) for v in all_keys(fm, "point") if len(v) >= 5 and int(v[0]) == 1]
        engines = [at(v) for v in all_keys(eng, "engine") if len(v) >= 3] if fm else []
        doors = []
        for name in ("interactive_point", "exit"):
            for c in (cfg["flight_model.cfg"], cfg["aircraft.cfg"], cfg["systems.cfg"]) if not doors and fm else ():
                doors += [at(v[1:4]) for v in all_keys(c, name) if len(v) >= 5 and int(v[4]) == 0]
        doors += [p[:3] for p in points if p[3] == 0]
        for f, r, up in sorted((p[:3] for p in points if p[3] == 1 and abs(p[1]) > 0.4), reverse=True):
            if all(math.dist((f, r), q[:2]) > 1.5 for q in self.holds):
                self.holds.append((f, r, up))
        # some aircraft (A330 of 2024) board by the second door: the first one is then only listed as an emergency exit
        spare = [p[:3] for p in points if p[3] == 2 and self.width * 0.22 < abs(p[1]) < self.width * 0.5 + 0.9]
        ahead = max((d[0] for d in (doors or spare) if abs(d[1]) > 0.4), default=None)
        firsts = [d for d in spare if ahead is not None and d[0] > ahead + 5]          # less than that: a cockpit window
        # wheels: the main legs, the nose leg, and how far the ground is below the origin
        ground, nose_wheel = None, gsx["nose"] if gsx else None
        if wheels:
            front = max(wheels, key=lambda w: w[0])
            lat = max(abs(w[1]) for w in wheels)
            if lat > 0.8:
                mains = [w for w in wheels if abs(w[1]) > lat * 0.35]
                for side, s in (("L", -1), ("R", 1)):
                    g = [w for w in mains if w[1] * s > 0]
                    if g:
                        self.gear[side] = (sum(w[0] for w in g) / len(g), sum(w[1] for w in g) / len(g))
                if front[0] > self.gear["L"][0] + 1.0 and abs(front[1]) < 0.5:
                    nose_wheel = front[0]
            mains = [w for w in wheels if w is not front] or wheels
            ground = sum(w[2] + w[3] for w in mains) / len(mains)     # once the legs carry the weight
        if gsx and gsx["absolute"] and ground is not None:
            gsx["doors"] = [(f, r, up + ground) for f, r, up in gsx["doors"]]
        mid_gear = (self.gear["L"][0] + self.gear["R"][0]) / 2
        # nose and tail: from the nose wheel; failing that the front door; failing that the main wheels
        over = BODY.get(key, (0, self.length * 0.1 if self.length < 22 else 5.1))[1]
        if self.light and self.length < 14:     # a propeller and its engine ahead of it
            over = self.length * 0.16
        fit = None if wheels else by_doors(key, sorted({round(d[0], 2) for d in (gsx["doors"] if gsx else []) + [p[:3] for p in points if p[3] in (0, 2)]
                                                        if self.width * 0.22 < abs(d[1]) < self.width * 0.5 + 0.9}))
        self.streamed = not wheels
        if nose_wheel is None and fit:
            nose_wheel = fit[0]
        if nose_wheel is not None and abs(nose_wheel - mid_gear) < self.length:
            self.nose, sure_nose = nose_wheel + over, True
        else:
            known = [d[0] for d in (gsx["doors"] if gsx else []) + doors + firsts if abs(d[1]) > 0.4 and abs(d[0]) < self.length * 0.6]
            self.nose = max(known) + (2.0 if self.length < 22 else 5.2 if self.width < 4.6 else 6.6) if known else mid_gear + self.length * 0.46
            if self.light and known and max(known) < mid_gear:             # its only door is behind the wing
                self.nose = mid_gear + self.length * 0.40
            sure_nose = bool(known)
        if not wheels and sure_nose and key:    # encrypted or streamed files: the main wheels are about in the middle on every airliner
            mid_gear = fit[1] if fit else self.nose - over - wheelbase(key, self.length)
            self.gear = {s: (mid_gear, r) for s, (_, r) in self.gear.items()}
        self.nose_gear = self.nose - over if nose_wheel is not None or not wheels else None         # none: a tailwheel aircraft
        front = max((w[0] for w in wheels), default=0)
        self._legs([w[:2] for w in wheels if w[0] < front - 5])
        if key is None and wheels:              # unknown type: the hull's own contact points tell the length
            rows = [v for v in all_keys(fm, "point") if len(v) >= 5 and int(v[0]) != 1]
            mid = [at(v[1:4])[0] for v in rows if abs(v[2]) < 1.0]
            if mid:                             # the tailplane too: on twin booms nothing in the middle reaches that far back
                mid += [at(v[1:4])[0] for v in rows if abs(v[2]) < self.span / 2 / FT * 0.35]
            if mid and 3 < self.nose - min(mid) < 90:
                self.length = self.nose - min(mid)
        self.tail = self.nose - self.length

        def real(d):
            """A left or right door in the side of the fuselage; hidden dummy points lie outside it."""
            return self.tail + self.length * 0.06 < d[0] < self.nose - self.length * 0.03 and self.width * 0.22 < abs(d[1]) < self.width * 0.5 + 0.9
        found = [d for d in (gsx["doors"] if gsx else []) if real(d)]
        own = [d for d in doors if real(d)]
        left = [d for d in found if d[1] < 0] or [d for d in own if d[1] < 0]
        if found or own:
            self.source = "GSX profile" if found else "aircraft files" if fm else "simulator"
        if left and self.length >= 30 and min(d[0] for d in left) > mid_gear - 2:      # only doors ahead of the wing: find the rear one
            behind = [d for d in own + found if d[0] < mid_gear - self.length * 0.12]
            rear = min(behind, key=lambda d: (d[1] > 0, d[0])) if behind else (self.tail + self.length * 0.2, -self.width * 0.42, left[0][2])
            left.append((rear[0], -abs(rear[1]), rear[2]))
        if ground is not None and left:         # door sills as built, if they make sense for the type
            ups = sorted(d[2] - ground for d in left)
            if key is None and 0.3 < ups[0] < 7 or abs(ups[0] - self.sill) < 0.9:
                self.sill = round(ups[0], 2)
        one = {}
        for d in sorted(left, reverse=True):
            if not any(abs(d[0] - f) < 1.2 for f in one):
                one[d[0]] = (d[0], d[1], round(d[2] - ground, 2) if ground is not None and abs(d[2] - ground - self.sill) < 0.8 else self.sill, -90.0)
        if one:
            self.doors = list(one.values())
        else:
            gap = 2.0 if self.length < 22 else 5.5
            self.doors = [(self.nose - gap, -self.width / 2, self.sill, -90.0)]
            if self.length >= 22 and not self.light:
                self.doors.append((self.tail + self.length * 0.2, -self.width * 0.42, self.sill, -90.0))
        self.right_doors = [(d[0], d[1], round(d[2] - ground, 2) if ground is not None and abs(d[2] - ground - self.sill) < 0.8 else self.sill, 90.0)
                            for d in sorted((d for d in found + own if d[1] > 0), reverse=True)]
        reach = max(6.0, self.length * 0.2)      # further back it is the second door
        self.firsts = {}
        for s in (-1, 1):
            c = [d for d in found + own + [x for x in spare if real(x)] if d[1] * s > 0 and d[0] > self.nose - reach]
            if c:
                d = max(c)
                self.firsts[s] = (d[0], d[1], round(d[2] - ground, 2) if ground is not None and abs(d[2] - ground - self.sill) < 0.8 else self.sill, 90.0 * s)
        self.raw = [d for d in found + own + [x for x in spare if real(x)] if not (gsx and gsx["absolute"] and d in found)]
        self.sure_doors = sorted({round(d[0], 1) for d in found + own + [x for x in spare if real(x)]}, reverse=True)
        self._floor([d[:3] for d in self.doors + self.right_doors + list(self.firsts.values())] if ground is not None else [])
        if not engines and not key and self.span < 30 and len(motors[2]) == len(self.engines) and all(self.tail < e[0] < self.nose + 0.5 and abs(e[1]) < self.span / 2 for e in motors[2]) \
                and abs(sum(e[1] for e in motors[2])) < 0.6:
            engines = [(e[0], e[1], self.engines[0][2]) for e in motors[2]]
        if not engines and len(pods) == len(self.engines) and all(self.tail < e[0] < self.nose and self.width * 0.4 < abs(e[1]) < self.span / 2 for e in pods) and abs(sum(e[1] for e in pods)) < 1:
            engines = [(e[0], e[1], self.engines[0][2]) for e in pods]
        sure = bool(gsx and gsx["engines"] and abs(sum(e[1] for e in gsx["engines"])) < 1.5)      # some profiles are half filled in
        self.fan_first = sure
        if sure:
            engines = gsx["engines"]
        if engines and max(abs(e[1]) for e in engines) < self.span / 2 and all(self.tail < e[0] < self.nose + 3 for e in engines):
            eh = self.engines[0][2] if self.engines else 2.0
            self.engines = sorted(((e[0], e[1], e[2] - ground if ground is not None and 0.6 < e[2] - ground < 12 else eh) for e in engines),
                                  key=lambda e: e[1])
        elif not engines:
            self.engines = [(e[0] + (self.nose + self.tail) / 2, e[1], e[2]) for e in self.engines]
        if ground is None:                      # their height above the ground follows from the simulator, see settle()
            known, sills = (gsx["engines"], found) if sure else (pods, own + [x for x in spare if real(x)])         # both from the same source: heights above the same point, wherever that is
            door = max(sills, default=None)
            self.engine_up = {i: (q[2] - door[2], door[0]) for i, e in enumerate(self.engines) for q in known if door and abs(q[1] - e[1]) < 0.7}
            self._engine_heights()
        self._shape()
        rear_engines = self.engines and all(abs(e[1]) < self.width / 2 + 2.5 and e[0] < mid_gear for e in self.engines)
        # the wing: where GSX says, or hung on the main wheels, which sit just ahead of its trailing edge
        root, tip = (gsx or {}).get("root"), (gsx or {}).get("tip")
        half = self.span / 2
        le, sweep, chord, end = self.wing_shape
        if root and tip and tip[1] > half * 0.6 and abs(root[0] - mid_gear) < self.length * 0.25:
            le, sweep = root[0] + chord / 2, root[0] + chord / 2 - (tip[0] + end / 2)
        elif wheels or self.nose != self.length / 2:
            le = mid_gear - self.length * 0.02 + chord
        w = self.width / 2
        if not sure and not rear_engines and key:       # the files give the thrust line's middle; the pod hangs ahead of the wing
            self.engines = [(max(f, le + 0.6 - sweep * (abs(r) - w) / (half - w)), r, h) for f, r, h in self.engines]
            self._shape()
        if self.light and not engines and len(self.engines) == 2 and self.engines[1][1] > w + 0.8:             # propellers ahead of the wing
            self.engines = [(le + 0.4, r, h) for _, r, h in self.engines]
            self._shape()
        self.wing_le, self.wing_te = le, le - chord
        self.wing_mid = {s: (le - chord * 0.5 - sweep * 0.5, s * half * 0.52) for s in (-1, 1)}
        self.hull[1] = [(le, w), (le - sweep, half), (le - sweep - end, half), (le - chord, w),
                        (le - chord, -w), (le - sweep - end, -half), (le - sweep, -half), (le, -w)]
        return self

    # ------------------------------------------------ how high everything is
    def _floor(self, rows, slope=0.0):
        """The cabin floor as a line through the doors: (height at the reference point, metres it rises per metre forward)."""
        if not rows:
            self.line = (self.sill, 0.0)
            return
        n, mf, mh = len(rows), sum(r[0] for r in rows) / len(rows), sum(r[2] for r in rows) / len(rows)
        if max(r[0] for r in rows) - min(r[0] for r in rows) > 8:
            b = sum((r[0] - mf) * (r[2] - mh) for r in rows) / sum((r[0] - mf) ** 2 for r in rows)
            slope = b if abs(b - slope) < 0.03 else slope
        self.line = (mh - slope * mf, slope)

    def _engine_heights(self):
        for i, (up, door) in self.engine_up.items():
            f, r, _ = self.engines[i]
            h, usual = self.floor(door) + up, TYPES[self.key or "A320"][3]
            if abs(h - usual) < 1.0 or abs(r) < 0.7 and 5 < h < 13:         # the third one of an MD-11 is in the fin
                self.engines[i] = (f, r, round(h, 2))

    def floor(self, f):
        """Height of the cabin floor above the ground, f metres ahead of the reference point."""
        return max(0.2, self.line[0] + self.line[1] * f)

    def settle(self, height, nose_up=0.0, afloat=False):
        """The simulator says how high the reference point is above the ground (or the water) and how the aircraft is tilted: every door as high as it
        really is now. Figures that do not fit such an aircraft are ignored. True if anything changed."""
        s, k = math.sin(math.radians(nose_up)), math.cos(math.radians(nose_up))
        rows = [(f, r, height + up * k + f * s) for f, r, up in self.raw]
        rows = [q for q in rows if afloat or abs(q[2] - self.typical) < 1.0]
        if not rows or not afloat and len(rows) < len(self.raw) * 0.6:
            return False
        before = [round(self.line[0], 2), round(self.sill, 2)]
        self._floor(rows, s)

        def there(d):
            h = next((q[2] for q in rows if abs(q[0] - d[0]) < 0.3 and q[1] * d[1] > 0), None)
            return (d[0], d[1], round(max(0.2, self.floor(d[0]) if h is None else h), 2), d[3])
        self.doors, self.right_doors = [there(d) for d in self.doors], [there(d) for d in self.right_doors]
        self.firsts = {i: there(d) for i, d in self.firsts.items()}
        self.sill = max(self.doors, key=lambda d: d[0])[2]
        if not afloat:
            self._engine_heights()
        return before != [round(self.line[0], 2), round(self.sill, 2)]

    def rise(self, f, r, h, nose_up, bank):
        """How much higher than the simulator's reference point a door sill is right now, however the aircraft is tilted; None: not known.
        h: its height over level ground, on the wheels."""
        s, b = math.sin(math.radians(nose_up)), math.sin(math.radians(-bank))              # the simulator counts left side down as positive
        up = next((q[2] for q in self.raw if abs(q[0] - f) < 0.3 and q[1] * r > 0), None)
        if up is None and self.raw:             # not one of the doors it names: the floor between or behind those
            n, mf, mu = len(self.raw), sum(q[0] for q in self.raw) / len(self.raw), sum(q[2] for q in self.raw) / len(self.raw)
            wide = max(q[0] for q in self.raw) - min(q[0] for q in self.raw) > 8
            k = sum((q[0] - mf) * (q[2] - mu) for q in self.raw) / sum((q[0] - mf) ** 2 for q in self.raw) if n > 1 and wide else 0.0
            up = mu + (k if abs(k) < 0.05 else 0.0) * (f - mf)
        if up is None and self.stand and not self.down:
            up = h - self.stand[0] - f * math.sin(math.radians(self.stand[1]))
        return None if up is None else up * math.cos(math.radians(nose_up)) * math.cos(math.radians(bank)) + f * s - r * b

    def lying(self, height, nose_up, bank, gear):
        """How the aircraft lies when it is not on all its wheels: (metres higher at the reference point, degrees nose up, degrees right side down,
        words), all compared to how it stands; or None. gear: how far the nose, left and right wheels are out, 0 to 1; None: they are fixed."""
        up = [q[2] for q in self.raw]
        mean = sum(up) / len(up) if up else None
        s, p0 = self.stand or (self.typical - mean if up and 0 < self.typical - mean < 12 else None, 0.0)
        rise, tilt, roll = None if s is None else height - s, nose_up - p0, -bank           # the simulator counts left side down as positive
        nose, left, right = (g < 0.5 for g in gear) if gear else (False, False, False)
        if not (nose or left or right):         # all out, or nobody knows: only if everything measured says so
            if not self.stand or not up or rise > -0.7 or height + mean > self.typical - 0.7:
                return None
            return rise, tilt, roll, "not on its wheels"
        if left != right:
            roll = abs(roll) * (1 if right else -1)
        if rise is not None and rise > -0.4 and abs(tilt) < 1.5 and abs(roll) < 1.5 and -6.5 < rise:
            return None                         # it stands as always, whatever the wheels say
        if rise is None and abs(tilt) < 1.5 and abs(roll) < 1.5:
            return None                         # only the wheels say so, and nothing to compare it with: it may be an aircraft that never tells
        if rise is None or not -6.5 < rise < 1.5:                   # not known: from the wheels that still carry it, or from the belly
            on = [p for p, gone in (((self.nose_gear, 0.0), nose or self.nose_gear is None), (self.gear["L"], left), (self.gear["R"], right)) if not gone]
            t, b = math.sin(math.radians(tilt)), math.sin(math.radians(roll))
            rise = sum(r * b - f * t for f, r in on) / len(on) if on else -max(0.5, self.typical - 0.4 * self.width)
        return rise, tilt, roll, "on its belly" if left and right else "leaning to the left" if left else "leaning to the right" if right else "on its nose"

    def lie(self, how):
        """Every height as the aircraft lies there. how: from lying(); None: it stands on its wheels again."""
        if self.normal:
            self.line, self.sill, self.doors, self.right_doors, self.firsts, self.engines = self.normal
        self.normal, self.down = None, how
        if not how:
            return
        if self.stand:
            self.settle(*self.stand)
        self.normal = self.line, self.sill, self.doors, self.right_doors, self.firsts, self.engines
        rise, tilt = how[0], math.sin(math.radians(how[1]))

        def there(d):
            return (d[0], d[1], round(max(0.2, d[2] + rise + d[0] * tilt + self.roll(d[1])), 2), d[3])
        self.line = (self.line[0] + rise, self.line[1] + tilt)
        self.doors, self.right_doors = [there(d) for d in self.doors], [there(d) for d in self.right_doors]
        self.firsts = {i: there(d) for i, d in self.firsts.items()}
        self.sill = max(self.doors, key=lambda d: d[0])[2]
        least = self.fire_size("eng") * 0.45                # a pod on the ground: its middle is still that high
        self.engines = [(f, r, round(max(least, h + rise + f * tilt + self.roll(r)), 2)) for f, r, h in self.engines]

    def roll(self, r):
        """How much higher the aircraft is r metres right of its middle, because it leans."""
        return -r * math.sin(math.radians(self.down[2])) if self.down else 0.0

    # ------------------------------------------------ things to aim at
    def left_doors(self, added=True):
        """Those for stairs and crews, as the pilot wants them."""
        return (doorset.kept(self, self.doors) + (doorset.ways(self, -1, True) if added else []) or doorset.ways(self, -1) or self.doors) if self.edits else self.doors

    def rear_door(self):
        return min(self.left_doors(), key=lambda d: d[0])

    def front_door(self, side=-1):
        """The very first door on the left (-1) or right (1); not known: opposite the first one of the other side."""
        d = self.firsts.get(side)
        if not d:
            f, r, up, _ = self.firsts.get(-side) or max(self.doors, key=lambda d: d[0])
            d = f, side * abs(r), max(0.2, up + self.roll(side * abs(r)) * 2), 90.0 * side
        if self.edits:
            d = max(doorset.kept(self, [d]) + doorset.ways(self, side, True) or doorset.ways(self, side) or [d], key=lambda d: d[0])
        return d

    def every_door(self):
        """Forward positions of all doors along the cabin, if those that are known fit the drawing of the type: GSX and the simulator often name
        only the ones for stairs and jetways. Else [], and for a freighter too."""
        row = layout_of(self.key, self.length)
        if not row or self.nose_gear is None or self.freighter:
            return []
        doors = [self.nose_gear - q for q in row[1]]
        hits = sum(min(abs(d - q) for q in doors) < 1.0 for d in self.sure_doors)
        return doors if hits >= 2 and hits >= len(self.sure_doors) * 0.7 else []

    def boarding_door(self):
        """Where the jetway goes: the foremost door that the aircraft uses for passengers."""
        return max(self.left_doors(False), key=lambda d: d[0])

    def rear_right(self):
        """The last door on the right, where caterers dock otherwise; None: this aircraft has none there, or it is the one that everybody uses anyway."""
        rows = doorset.ways(self, 1)
        d = min(rows, key=lambda d: d[0]) if rows and self.rear_door()[1] < 0 else None
        return d if d and d[0] < self.front_door(1)[0] - 2 else None

    def way_out(self, way):
        return self.rear_door() if way == "rear" else self.rear_right() or self.rear_door() if way == "rear_r" else self.boarding_door() if way == "jetway" else self.front_door(1 if way == "front_r" else -1)

    def shift(self, key):
        """(forward, right, up): how far the pilot has moved this place, see Engine.set_spot."""
        if key.startswith("eng_") and self.engines:
            i, n = int(key[4:]), len(self.engines)
            k, s = f"eng_{min(i, n + 1 - i)}", (self.engines[min(i, n) - 1][1] > 0) * 2 - 1
        else:
            k, s = pair(key)
        t = self.moved.get(k)
        return (t["f"], t["r"] * s, t["h"]) if t else (0.0, 0.0, 0.0)

    def targets(self):
        """id -> (label, forward, right, height)"""
        def over(p):
            top = HIGH_WING.get(self.key, 0.0)
            return max(0.4, self.floor(p[0]) + top + self.roll(p[1])) if self.down else self.floor(p[0]) + top
        out = {**{k: (*v, 0.5) for k, v in self.legs.items()},
               "wing_l": ("Left wing", *self.wing_mid[-1], over(self.wing_mid[-1])), "wing_r": ("Right wing", *self.wing_mid[1], over(self.wing_mid[1]))}
        if self.nose_gear is not None:
            out = {"gear_n": ("Nose gear", self.nose_gear, 0.0, 0.4), **out}
        for i, (f, r, h) in enumerate(self.engines):
            out[f"eng_{i + 1}"] = (f"Engine {i + 1}" if len(self.engines) > 1 else "Engine", f - 0.5 * self.fire_size("eng") * self.fan_first, r, h)
        if self.has_apu():                      # the end of the tail cone, a little outside: the water has to reach it, not to pass through the tail
            out["apu"] = ("APU", self.cone - 0.3, 0.0, self.floor(self.tail) + APU_UP.get(self.key, self.width * (0.5 if self.width > 5 else 0.45)))
        for k, word in (("gnd_l", "left"), ("gnd_r", "right")):
            out[k] = ("Ground " + word, *(self.spots.get(k) or self.ground_spot(k)), 0.3)
        for k, s, word in (("leak_l", -1, "left"), ("leak_r", 1, "right")):         # out of the tank in the wing: aimed at is the puddle under it
            out[k] = ("Fuel leak " + word, *self.wing_mid[s], 0.2)
        if self.bay:
            out["hold"] = ("Cargo hold", *self.bay)
        if self.moved:
            for k, (name, f, r, h) in list(out.items()):
                df, dr, dh = self.shift(k)
                if df or dr or dh:
                    out[k] = (name, f + df, r + dr, h if k.startswith("leak") else max(0.1, h + dh))
        return out

    def datum(self):
        """Height of the simulator's reference point above the ground while the aircraft stands."""
        if self.stand:
            return self.stand[0]
        up = [q[2] for q in self.raw]
        s = self.typical - sum(up) / len(up) if up else 0.0
        return s if 0.2 < s < 12 else self.typical * 0.8

    def ground_spot(self, key):
        """On the ground behind the outer part of a wing, where fuel from the tank vents ends up."""
        w, half = self.width / 2, self.span / 2
        le, sweep, chord, tip = self.wing_le, self.wing_shape[1], self.wing_shape[2], self.wing_shape[3]
        r = half * 0.72
        k = (r - w) / max(1.0, half - w)
        return le - sweep * k - (chord + (tip - chord) * k) - 1.5 - self.fire_size(key) * 0.4, r if key == "gnd_r" else -r

    def fire_size(self, key):
        """Width in metres of a fire there, once it is at its worst: as big as the part that burns."""
        k = self.length / 37.6
        if key.startswith("eng"):
            rear = self.engines and all(abs(e[1]) < self.width / 2 + 2.5 and e[0] < self.wing_te for e in self.engines)
            return max(0.6, min(4.4, 2.3 * k ** 0.75 * (0.7 if rear else 1.0) * (0.75 if self.key in ("AT7", "DH8") else 1.0)))
        if key.startswith("wing"):
            return max(0.7, min(6.5, 0.85 * self.length * 0.11))
        if key.startswith("gnd"):
            return max(1.0, min(6.8, 4.2 * k ** 0.6))
        if key.startswith("leak"):              # the puddle
            return max(2.6, min(7.8, 5.2 * k ** 0.6))
        if key == "apu":
            return max(0.6, 1.0 * k ** 0.6)
        return max(0.5, min(2.2, 1.35 * k ** 0.6)) * (0.65 if key == "gear_n" else 1.0)

    def fire_base(self, key):
        """(forward, right, height) of the foot of the flames."""
        _, f, r, h = self.targets()[key]
        size = self.fire_size(key)
        if key.startswith("eng"):               # around the cowling, not in the intake, and in front of the wing, not through it
            return self.engines[int(key[4:]) - 1][0] + self.shift(key)[0] + size * (-0.75 if self.fan_first else -0.10), r, max(0.0, h - size * 0.04)
        if key == "apu":
            return f + 0.2, r, h - size * 0.15
        if key.startswith("leak"):
            return f, r, max(0.4, self.targets()["wing" + key[4:]][3] - self.shift("wing" + key[4:])[2] + self.shift(key)[2])
        return f, r, h if key.startswith("wing") else max(0.0, self.shift(key)[2])

    def outlet(self, i):
        """(forward, right, height) of the end of engine i, where its smoke comes out."""
        f, r, h = self.engines[i]
        df, dr, dh = self.shift(f"eng_{i + 1}")
        return min(p[0] for p in self.hull[3 + i]) + 0.4 + df if len(self.hull) > 3 + i else f - self.fire_size("eng") * 0.6 + df, r + dr, max(0.2, h + dh)

    def has_apu(self):
        """In the tail, as on nearly every airliner. The ATR has none; small aircraft of unknown type: better not to claim one."""
        return self.key != "AT7" and (self.key is not None or self.length >= 22)

    def summary(self):
        return {"title": self.title, "type": self.key, "source": self.source, "length": round(self.length, 1), "span": round(self.span, 1),
                "nose": round(self.nose, 1), "tail": round(self.tail, 1), "width": round(self.width, 1), "sill": self.sill, "floor": [round(x, 3) for x in self.line],
                "engines": [[round(e[0], 1), round(e[1], 1)] for e in self.engines], "doors": [[round(d[0], 1), round(d[1], 1)] for d in self.doors],
                "hull": [[[round(a, 1), round(b, 1)] for a, b in h] for h in self.hull],
                "targets": {k: {"name": v[0], "fwd": round(v[1], 1), "right": round(v[2], 1)} for k, v in self.targets().items() if not k.startswith(("leak", "hold"))},
                "leaks": {k: {"name": v[0]} for k, v in self.targets().items() if k.startswith("leak")}}
