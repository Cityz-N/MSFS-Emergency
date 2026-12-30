"""A rocket launch: where everything is at any moment. Knows neither the simulator nor any story, see launch.py.

    q = Launch(azimuth=90, wind=(4, 2)).at(t)       t: seconds since lift-off, begins at -5

    .rocket  (east, north, up, tilt, state) or None. Metres from the pad; up is above the ground there.
    .trail   [(number of the piece, east, north, up, tilt, state), ...]
    .cloud   state of the cloud on the ground, or None        .light   True while the pad is lit up by the flame
    .done    nothing is left

All models stand upright (+Y): the heading is the azimuth, and the pitch is the tilt (nose down is positive, as everywhere in the mod).
The way up is the same every time, so each piece of smoke is a model of its own that fits its place."""
import bisect
import math
from types import SimpleNamespace

FT = 0.3048
CUT = 20000.0                   # metres above the pad where the engines stop; the rocket is gone below 70,000 ft
TABLE = 8.0                     # the nozzles stand so high above the ground
IGNITE, COAST = -3.0, 1.8       # seconds
GROWN = 40.0                    # state of a piece of smoke when the rocket is 4 lengths of it away; from there on it only gets older
LIFE = 420.0                    # seconds that takes
CLOUD = 300.0                   # seconds the cloud on the ground stays
STEP = 0.05

# name as it is said, latitude, longitude, height in feet (roughly), azimuth over the sea or empty land, which rocket. Places: Wikipedia, 2026-12-28; the heights only catch nonsense, see launch.py
SITES = [
    ("Kennedy Space Center", 28.6083, -80.6044, 40, 90, "Heavy"), ("Cape Canaveral", 28.5619, -80.5772, 20, 45, "Slim"),
    ("Kourou", 5.2650, -52.7919, 40, 90, "Heavy"), ("Vandenberg", 34.6331, -120.6131, 370, 190, "Slim"),
    ("Starbase in Texas", 25.9970, -97.1570, 10, 97, "Heavy"), ("Wallops Island", 37.8340, -75.4878, 10, 130, "Slim"),
    ("Baikonur", 45.9203, 63.3422, 300, 63, "Slim"), ("Plesetsk", 62.9200, 40.4669, 430, 20, "Slim"), ("Vostochny", 51.8828, 128.3328, 920, 60, "Slim"),
    ("Jiuquan", 40.9579, 100.2909, 3300, 135, "Slim"), ("Xichang", 28.2456, 102.0267, 6000, 100, "Heavy"), ("Taiyuan", 38.8487, 111.6080, 4900, 190, "Slim"), ("Wenchang", 19.6145, 110.9511, 30, 100, "Heavy"),
    ("Tanegashima", 30.4022, 130.9750, 150, 95, "Heavy"), ("Sriharikota", 13.7200, 80.2306, 20, 105, "Heavy"),
    ("Mahia", -39.2615, 177.8652, 341, 180, "Slim"), ("Naro", 34.4318, 127.5364, 350, 170, "Slim"),
]


def smooth(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def radius(s):
    """Of the smoke when it has spread, s metres along the way."""
    return 80.0 + 0.0280 * s


def tilt(t):
    """Over the sea it leans further and further: an arc (user, 2026-12-28)."""
    return 76.0 * smooth((t - 6.0) / 98.0)


def _fly():
    """[(seconds, metres flown, along the ground, up)] until the engines stop."""
    t = s = x = h = v = 0.0
    out = [(t, s, x, h)]
    while h < CUT:
        v += (3.0 + 0.11 * t) * STEP
        s += v * STEP
        a = math.radians(tilt(t))
        x, h, t = x + v * STEP * math.sin(a), h + v * STEP * math.cos(a), t + STEP
        out.append((t, s, x, h))
    return out, v


WAY, FAST = _fly()
END, LONG = WAY[-1][0], WAY[-1][1]
_S = [q[1] for q in WAY]


def flown(t):
    """Metres; after the engines have stopped it goes on, for the smoke that is still spreading."""
    if t <= 0:
        return 0.0
    if t >= END:
        return LONG + FAST * (t - END)
    k = t / STEP
    i = min(len(WAY) - 2, int(k))
    return WAY[i][1] + (WAY[i + 1][1] - WAY[i][1]) * (k - i)


def place(s):
    """(along the ground, up) after s metres."""
    if s >= LONG:
        a = math.radians(tilt(END))
        return WAY[-1][2] + (s - LONG) * math.sin(a), WAY[-1][3] + (s - LONG) * math.cos(a)
    i = max(0, min(len(WAY) - 2, bisect.bisect_right(_S, s) - 1))
    a, b = WAY[i], WAY[i + 1]
    k = (s - a[1]) / (b[1] - a[1])
    return a[2] + (b[2] - a[2]) * k, a[3] + (b[3] - a[3]) * k


def when(s):
    """Seconds at which s metres have been flown."""
    if s >= LONG:
        return END + (s - LONG) / FAST
    i = max(0, min(len(WAY) - 2, bisect.bisect_right(_S, s) - 1))
    return WAY[i][0] + STEP * (s - _S[i]) / (_S[i + 1] - _S[i])


def _pieces():
    """[(start, length)]: ten times as long as the smoke is wide there."""
    out, s = [], 0.0
    while s < LONG:
        n = 10 * radius(s)
        if s + 1.5 * n > LONG:
            n = LONG - s
        out.append((s, n))
        s += n
    return out


PIECES = _pieces()


class Launch:
    def __init__(self, azimuth=90.0, wind=(0.0, 0.0)):
        """wind: metres per second towards the east and the north; all of the smoke drifts with it, so it stays in one piece."""
        a = math.radians(azimuth)
        self.dir, self.wind = (math.sin(a), math.cos(a)), wind

    def spot(self, s, since=0.0):
        x, h = place(s)
        return x * self.dir[0] + self.wind[0] * since, x * self.dir[1] + self.wind[1] * since, h + TABLE

    def at(self, t):
        q = SimpleNamespace(rocket=None, trail=[], cloud=None, light=IGNITE < t < 14.0, done=False)
        s = flown(t)
        if t < END + COAST:
            flame = 25.0 * smooth((t - IGNITE) / 2.0) + 75.0 * max(0.0, min(1.0, t / END))
            q.rocket = (*self.spot(s), tilt(min(t, END)), flame * (1 - smooth((t - END) / 1.2)))
        # it begins to drift when the rocket is gone, all of it at once: so it never tears, and never leaves the flame
        e = max(0.0, t - END - COAST)
        late = e * e / 80 if e < 40 else e - 20
        for i, (at, n) in enumerate(PIECES):
            if s <= at:
                break
            grown = when(at + 4 * n)
            state = GROWN * (s - at) / (4 * n) if t < grown else GROWN + (100 - GROWN) * (t - grown) / LIFE
            if state >= 100:
                continue
            a, b = place(at), place(at + n)
            q.trail.append((i, *self.spot(at, late), math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])), state))
        if IGNITE < t < CLOUD:
            e = t - IGNITE
            q.cloud = 40.0 * (e / 30.0) if e < 30 else 40 + 60 * (e - 30) / (CLOUD - 30 - IGNITE)
        q.done = t > END and not (q.rocket or q.trail or q.cloud is not None)
        return q


if __name__ == "__main__":
    print(f"engines stop after {END:.0f} s, {CUT / FT:,.0f} ft up, {WAY[-1][2] / 1000:.1f} km away from the pad, at {FAST:.0f} m/s; {len(PIECES)} pieces of smoke of {PIECES[0][1]:.0f} to {max(p[1] for p in PIECES):.0f} m")
    for t in (0, 5, 10, 20, 40, 60, 80):
        s = flown(t)
        print(f"  {t:3d} s: {place(s)[1] / FT:7,.0f} ft, tilted {tilt(t):4.1f}")
