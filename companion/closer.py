"""What is far away is drawn smaller, but closer.

MSFS 2024 does not draw our objects any more somewhere between 10 and 20 nautical miles, however large they are (measured by the user, 2026-12-28). So everything of a scene is moved towards the pilot along his
line of sight, and is as much smaller as it is closer: from the cockpit it looks exactly the same, also while he flies past it. The smaller models are made by build/shrink.py; their titles end with the
word for their size."""
FT = 0.3048
SIZES = {1 / 3: "Third", 1 / 5: "Fifth", 1 / 9: "Ninth"}
REACH = 15000.0                     # metres: up to there everything has been seen in the simulator
DEEP = -9000.0                      # feet below the pilot: there waits what nobody is to see yet


def size(farthest, choices):
    """The largest of these sizes with which something so many metres away is still drawn."""
    return next((k for k in sorted(choices, reverse=True) if farthest * k <= REACH), min(choices))


EYES = 3.0 / FT                     # feet from where the simulator says that the aircraft is to the pilot's eyes


def draw(e, o, pos, feet, k):
    """Puts the object where it is seen. pos: its true place on the map of the engine, feet: its true height above the sea."""
    here, high = e.pos, (e.ac.get("alt") or 0.0) + EYES
    o.pos = here[0] + (pos[0] - here[0]) * k, here[1] + (pos[1] - here[1]) * k
    o.alt = high + (feet - high) * k


def true(e, o, k):
    """The other way round: (its true place, its true height in feet)."""
    here, high = e.pos, (e.ac.get("alt") or 0.0) + EYES
    return (here[0] + (o.pos[0] - here[0]) / k, here[1] + (o.pos[1] - here[1]) / k), high + (o.alt - high) / k


def hide(e, o, pos):
    """It exists already, but is not to be seen: far below the ground."""
    o.pos, o.alt = pos, (e.ac.get("alt") or 0.0) + DEEP
