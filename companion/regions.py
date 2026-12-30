"""Which police cars, ambulances and fire engines come: American, European or Asian ones, in the colours of the country the airport is in (user, 2026-12-28).

By the first letters of the airport's ICAO code; in open country by where it is. The models are in build/region_models.py: lengths and seats have to be the same there."""

AUTO, AMERICA, EUROPE, ASIA = "", "america", "europe", "asia"
CHOICES = (AUTO, AMERICA, EUROPE, ASIA)
# the longest beginning that fits: (region, whose colours). No colours: the neutral ones of that region
PLACES = {"K": (AMERICA, ""), "C": (AMERICA, ""), "M": (AMERICA, ""), "S": (AMERICA, ""), "T": (AMERICA, ""), "P": (AMERICA, ""),
          "E": (EUROPE, ""), "L": (EUROPE, ""), "B": (EUROPE, ""), "U": (EUROPE, ""), "D": (EUROPE, ""), "F": (EUROPE, ""), "G": (EUROPE, ""), "H": (EUROPE, ""), "O": (EUROPE, ""),
          "Y": (EUROPE, ""), "N": (EUROPE, ""), "A": (EUROPE, ""), "R": (ASIA, ""), "V": (ASIA, ""), "W": (ASIA, ""), "Z": (ASIA, "China"),
          "EG": (EUROPE, "Uk"), "ED": (EUROPE, "Germany"), "ET": (EUROPE, "Germany"), "LF": (EUROPE, "France"), "LI": (EUROPE, "Italy"), "LE": (EUROPE, "Spain"), "GC": (EUROPE, "Spain"),
          "GE": (EUROPE, "Spain"), "EH": (EUROPE, "Netherlands"), "RJ": (ASIA, "Japan"), "RO": (ASIA, "Japan"), "ZK": (ASIA, ""), "ZM": (ASIA, "")}
TITLES = {EUROPE: {"engine": "MX Fire Engine Europe", "ambulance": "MX Ambulance Europe", "police": "MX Police Car Europe", "command": "MX Command Car Europe", "hazmat": "MX Hazmat Truck Europe"},
          ASIA: {"engine": "MX Fire Engine Asia", "ambulance": "MX Ambulance Asia", "police": "MX Police Car Asia", "command": "MX Command Car Asia", "hazmat": "MX Hazmat Truck Asia"}}
PAINTED = {EUROPE: ("engine", "ambulance", "police", "command", "hazmat"), ASIA: ("engine", "ambulance", "police", "command", "hazmat")}            # these have the colours of single countries
ENGLISH = {"MX Command Car Europe Uk": "MX Command Car Europe", "MX Hazmat Truck Europe Uk": "MX Hazmat Truck Europe"}          # nothing else is written on those there
LONG = {EUROPE: {"engine": 8.6, "ambulance": 6.6, "police": 4.9, "command": 4.9, "hazmat": 8.6}, ASIA: {"engine": 7.5, "ambulance": 5.7, "police": 4.9, "command": 4.9, "hazmat": 7.5}}
# as SEATS in engine.py: metres ahead of the middle, to the right of it, how high, which way they look, how far it leans back
SEATS = {EUROPE: {"ambulance": ((-1.42, 0.76, 0.98, -90, 0), (-2.05, 0.76, 0.98, -90, 0)), "engine": ((2.03, 0.0, 1.445, 0, 0), (2.93, -0.62, 1.445, 180, 0), (2.93, 0.62, 1.445, 180, 0))},
         ASIA: {"ambulance": ((-0.97, 0.70, 0.98, -90, 0), (-1.60, 0.70, 0.98, -90, 0)), "engine": ((1.75, 0.0, 1.37, 0, 0), (2.57, -0.57, 1.37, 180, 0), (2.57, 0.57, 1.37, 180, 0))}}


def place(icao="", lat=None, lon=None):
    """(region, whose colours) there."""
    icao = (icao or "").upper()
    if len(icao) == 4 and icao.isalpha():               # K1G4 and the like are small American fields, others of that kind say nothing
        return PLACES.get(icao[:2]) or PLACES.get(icao[0]) or (AMERICA, "")
    if lat is None or lon is None:
        return AMERICA, ""
    if lon < -30.0:
        return AMERICA, ""
    return (ASIA, "") if lon > 65.0 and -12.0 < lat < 54.0 else (EUROPE, "")


def title(kind, american, choice, icao="", lat=None, lon=None, colour="", num=0):
    """The model of a vehicle. american: its title there. choice: what the user has chosen. colour: of the fire engine, if they want another one than red. num: the second, fourth.. of its kind."""
    region, whose = place(icao, lat, lon)
    if choice in CHOICES[1:] and choice != region:
        region, whose = choice, ""
    paint = colour if kind == "engine" and region != ASIA else ""
    if region == AMERICA or kind not in TITLES[region]:
        return american + (" " + paint if paint else "")
    paint = paint or (whose if kind in PAINTED[region] else "")
    if kind == "ambulance" and paint == "France" and num and num % 2 == 0:
        paint = "France2"                               # besides the fire service a private one, white (photographs of the user)
    name = TITLES[region][kind] + (" " + paint if paint else "")
    return ENGLISH.get(name, name)


def region_of(name):
    """Of a model, by its title."""
    return next((r for r, those in TITLES.items() if any(name.startswith(t) for t in those.values())), AMERICA)


# Local animation anchors measured in metres from the vehicle origin. Positive
# forward and right. Paint variants share the body, including France2.
# build/region_models.py: doors(), ambulance body, roller(), squeeze().
CAR_ACCESS = dict(cab=0.405, cab_side=1.84)
POLICE_ACCESS = dict(CAR_ACCESS, hinge=(-0.12, 0.848), handle_arm=0.96, bench=-0.84)
ACCESS = {
    EUROPE: {
        "police": POLICE_ACCESS, "command": CAR_ACCESS,
        "ambulance": dict(cab=1.35, cab_side=1.97, bed=(-2.0, -0.12)),
        "engine": dict(cab=2.29, cab_side=2.18, outlet=(0.80, 1.25)),
        "hazmat": dict(cab=2.29, cab_side=2.18),
    },
    ASIA: {
        "police": POLICE_ACCESS, "command": CAR_ACCESS,
        "ambulance": dict(cab=1.57, cab_side=1.91, bed=(-1.55, -0.12)),
        "engine": dict(cab=2.29 * 0.87, cab_side=2.08, outlet=(0.80 * 0.87, 1.25 * 0.92)),
        "hazmat": dict(cab=2.29 * 0.87, cab_side=2.08),
    },
}


def spec(kind, name):
    """Leave the original fleet dimensions and animation paths unchanged."""
    region = region_of(name)
    long = LONG.get(region, {}).get(kind)
    return dict(ACCESS[region][kind], len=long) if long else {}


def seats(kind, name):
    return SEATS.get(region_of(name), {}).get(kind)
