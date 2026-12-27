"""What a vehicle and its crew are doing just now, and where at the aircraft, in a few words: for the list in the panel."""
from __future__ import annotations

from survey import the

HELD = 7.0              # seconds that "talking" stays in the list: a voice alone comes and goes too quickly to be read
STANDING = {"crash": "Standing by with foam", "engine": "Standing by with hoses", "ambulance": "Paramedics standing by", "police": "Keeping the area clear", "command": "Directing the crews",
            "hazmat": "Checking for leaks", "ops": "Watching over the area", "engineer": "Having a look from outside", "bus": "Waiting for passengers", "tv": "Setting up the camera"}
NOBODY = ("crash", "engine", "ambulance", "police", "hazmat", "engineer")          # these say it only while somebody of them stands outside


def doing(e, u):
    """None: its label says it best, as for everybody who drives, waits at a gate or sprays with the truck's own cannon."""
    if u.hidden or u.moving or u.leaving or u.scene or u.kind in ("stairs", "tug"):
        return None
    if u.jet or u in e.hoses.values() and u.label != "In position":
        return None
    talking = {id(t.person) for t in e.chatter.now if t.person}
    if talking and any(id(p) in talking for p in _people(e, u)):
        u.talked = e.clock
    talks = e.clock - getattr(u, "talked", -99.0) < HELD
    for m in e.jobs:
        if u is m["amb"] and m["step"] >= 4:
            if m["step"] == 5:
                return "Waiting for " + the(m["name"])
            return "Talking to the passenger" if talks and _with_somebody(m) else m["stage"]
    return _hoses(e, u) or _survey(e, u) or _bus(e, u) or _news(e, u) or (_crew(e, u, talks) if u.label == "In position" else None)


def where(e, u, team):
    """Where it stands, as seen from the aircraft. None: it drives, waits somewhere else, or what it does names the part already."""
    if u.hidden or u.moving or u.leaving or u.scene or u.kind in ("stairs", "tug") or not e.ac or not e.ac["ground"]:
        return None
    if u.jet or u in e.hoses.values() or e.lines.busy(u) or u in team:
        return None
    c, (f, r) = e.craft, e.l(u.pos)
    far = c.clearance((f, r))
    if far > 150:
        return None
    side, half = "left" if r < 0 else "right", c.span / 2
    _, sweep, chord, tip = c.wing_shape[:4]
    k = max(0.0, min(1.0, (abs(r) - c.width / 2) / max(1.0, half - c.width / 2)))
    lead = c.wing_le - sweep * k                    # the edges of the wing as far out as it stands
    trail = lead - (chord + (tip - chord) * k)
    beside = "" if abs(r) < c.width / 2 + 2 else ", " + side
    if f > c.nose:
        text = "Ahead of the nose" + beside
    elif f < c.tail:
        text = "Behind the tail" + beside
    elif f > lead:
        text = f"Beside the nose, {side}" if f > c.nose - 0.35 * (c.nose - c.wing_le) else f"Ahead of the {side} wing"
    elif f < trail:
        text = f"Beside the tail, {side}" if f < c.tail + 0.35 * (c.wing_te - c.tail) else f"Behind the {side} wing"
    else:
        text = f"Off the {side} wing tip" if abs(r) > half else f"Under the {side} wing"
    return text + (f", {round(far / 10) * 10} m away" if far >= 25 else "")


def _people(e, u):
    return [p for p in u.crew if not p.prop] + [p for m in e.jobs if u is m["amb"] for p in m["people"]]


def _with_somebody(m):
    """Is somebody of the passengers outside with them?"""
    return any(not p.obj.dead and not p.obj.title.startswith(("MX Paramedic", "MX Doctor", "MX Medic", "MX Firefighter", "MX Policeman", "MX Engineer")) for p in m["people"])


def _hoses(e, u):
    team = [x for x in e.lines.all if x.u is u]
    if not team:
        return None
    works, spots = next((x for x in team if x.jet and x.key), None), e.craft.targets()
    if works:
        name = (spots.get(works.key) or ("fire",))[0]
        return ("Extinguisher" if not works.outlet else "Foam" if works.foam else "Hose") + " on " + the(name)
    if all(x.stage == "back" for x in team):
        return "Putting the hoses away" if any(x.outlet for x in team) else "Bringing the extinguisher back"
    part = next((spots[x.key][0] for x in team if x.key in spots), None)
    return ("Setting up the hoses" if any(x.outlet for x in team if x.stage != "back") else "Fetching the extinguisher") + (" for " + the(part) if part else "")


def _survey(e, u):
    s = e.survey
    if not s.on or u not in s.team():
        return None
    if u.kind == "ops" and s.rounds:
        now = next((x[2] for x in s.rounds.values() if x[2] and not x[0].way), None)
        if now:
            (f, r), c = now[1], e.craft
            return "Looking at " + ("the nose" if f > c.nose - 6 else "the tail" if f < c.tail + 6 else "the left wing" if r < 0 else "the right wing")
    return u.label if u.label != "In position" else None


def _bus(e, u):
    g = e.evac.loads.get(u)
    return f"{g['n']} passenger{'s' if g['n'] > 1 else ''} on board" if g and g["n"] else None


def _news(e, u):
    t = e.news.teams.get(u)
    if not t:
        return None
    if t.guest:
        return "Talking to a passenger" if not t.first.way else "On the way to a passenger"
    return "Packing up" if t.going else "Setting up the camera" if any(p.way for p in t.men) else "Filming the aircraft"


def _crew(e, u, talks):
    crew = [p for p in u.crew if not p.prop and not p.obj.dead]
    if any(p.way for p in crew):
        return "Crew getting into position"
    if talks and len(crew) > 1:
        return "Talking to each other"
    if u.kind in NOBODY and not crew:
        return "Standing by"
    return STANDING.get(u.kind)
