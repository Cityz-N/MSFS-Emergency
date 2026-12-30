"""An evacuation without slides (user, 2026-12-29): out by whatever is connected to the aircraft right now, the jetway or stairs. If nothing is, they jump, which only works where a door is low: small aircraft,
or an airliner on its belly.

Known are the simulator's jetway (jetway.py), our own stairs at a door, and stairs of GSX or of the simulator, which are recognised by their names among the vehicles around (seen). Of those nobody tells how
their steps run: people walk down an even slope there."""
from __future__ import annotations

import math
import re

import geo
import motion

STAIRS = re.compile(r"staircase|(?:^|[_ ])(?:air|boarding|passenger)[_ ]?stairs|(?:^|[_ ])stairs(?:$|[_ ])|aviramp", re.I)
NOT = re.compile(r"pointer|operator|driver|crew|(?:^|[_ ])man\d", re.I)            # the people who work there, and the pointers of GSX's editor
JUMP = 2.2                      # metres: from a door higher than this nobody can jump
STILL, FRESH = 3.0, 12.0        # seconds at one place until they count as connected, and until a sighting is too old
STEEP, FLAT = math.tan(math.radians(33.0)), 1.2         # of stairs whose steps are not known: how steep, and how long the platform at the door is
EASY = 1.45                     # metres per second on steps
JOINED = ("jetway", "stairs", "steps")
WORDS = {"jetway": "by the jetway", "stairs": "down the stairs", "steps": "down the stairs", "jump": "they jump down"}


def seen(e, oid, title, pos, hdg):
    """A vehicle near the aircraft, as the simulator lists them every few seconds."""
    if not STAIRS.search(title) or NOT.search(title):
        return
    was = e.steps_seen.get(oid)
    since = was[3] if was and geo.dist(was[0], pos) < 0.4 and abs(geo.turn(was[1], hdg)) < 3 else e.clock
    e.steps_seen[oid] = (pos, hdg, e.clock, since)


def beside(e, x):
    """Somebody else's stairs at this door: their number, or None."""
    for oid, (pos, hdg, at, since) in e.steps_seen.items():
        if e.clock - at > FRESH or at - since < STILL:
            continue
        f, r = e.l(pos)
        across = abs(geo.turn(e.hdg + 90, hdg)) % 180
        if abs(f - x.f) < 2.0 and x.out - 1.0 < r * x.side < x.out + 13.0 and min(across, 180 - across) < 25:
            return oid
    return None


def joined(e, x):
    """(what is connected to this door, which one), or None."""
    if x.side < 0 and abs(x.f - e.craft.boarding_door()[0]) < 2.5 and e.jetway.now() == "docked":
        return "jetway", None
    for m in e.jobs:
        if m["stairs"] and 3 <= m["step"] <= 6 and m["side"] == x.side and abs(m["door"][0] - x.f) < 2.0 and not m["stairs"].leaving:
            return "stairs", m
    oid = beside(e, x)
    return ("steps", oid) if oid is not None else None


def there(e, x):
    """Is it still connected?"""
    if x.way == "jetway":
        return e.jetway.now() in ("docked", None)
    if x.way == "steps":
        return x.link in e.steps_seen and e.clock - e.steps_seen[x.link][2] < FRESH + 6
    return x.way != "stairs" or not x.unit.obj.dead and x.unit.creep is None


def fit(e, x, way, link):
    """This exit leads over that: where people walk, seen from the door."""
    x.way, x.link, x.no, x.model = way, link, None, None
    x.unit = link["stairs"] if way == "stairs" else None
    s, inside = x.side, (*e.w(x.f, x.side * (x.out + 0.1)), x.sill)
    if way == "jetway":
        x.points = [inside, (*e.w(x.f, s * (x.out + 3.2)), x.sill)]            # out of sight in there
    elif way == "stairs":
        from engine import stair_line
        row = next(q for q in e.stairs_rows if q[0] == link["state"])
        treads = e.stairs_treads[row[0]]
        line = [(z, h) for z, h in reversed(stair_line(treads, row[2]))]
        axis = geo.step((0.0, 0.0), e.hdg - 90 * s, 1.0)
        pts = [(*e.w(link["door"][0], link["origin"] - s * z), h) for z, h in line]
        x.points = [inside, *motion.stair_path(pts, treads, e.w(link["door"][0], link["origin"]), axis)]
        x.line = [(0.0, 0.0), (max(1.0, link["origin"] * s - line[-1][0] - x.out), -x.sill)]
    elif way == "steps":
        far = FLAT + x.sill / STEEP
        x.points = [inside, (*e.w(x.f, s * (x.out + FLAT)), x.sill), (*e.w(x.f, s * (x.out + far)), 0.0)]
        x.line = [(0.0, 0.0), (FLAT, 0.0), (far, -x.sill)]


def tiers(e, every):
    """What to try, one after the other: first only what is connected, then the jump. Each step prepares the exits."""
    def connected():
        for x in every:
            q = joined(e, x)
            if q:
                fit(e, x, *q)
            else:
                x.way, x.no = None, "nothing connected"

    def jump():
        for x in every:
            x.way, x.link, x.unit, x.model = "jump", None, None, None
            x.line = [(0.0, 0.0), (0.9, -x.sill)]
            x.no = "nothing connected" if x.sill > JUMP else None
    return connected, jump


def ways(e):
    """For the panel: {"how": words, or None if it cannot be done, "why": words}; None: no question of it now."""
    if not e.ac or not e.ac["ground"] or e.afloat or not e.airport or not e.stopped:
        return None
    every = e.evac.doors()
    if not every:
        return None
    how = {q[0] for x in every for q in [joined(e, x)] if q}
    if how:
        return {"how": " and ".join(w for w in ("jetway", "stairs") if w in {"stairs" if q == "steps" else q for q in how}), "why": ""}
    least = min(x.sill for x in every)
    if least <= JUMP:
        return {"how": "jump", "why": f"{least:.1f}"}
    return {"how": None, "why": f"{least:.1f}"}
