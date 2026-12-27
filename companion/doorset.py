"""Which doors an aircraft has: those that GSX, the simulator or the drawing of its type name, and what the pilot changed about them.

The changes are remembered for the aircraft type, in the settings under "doors":
    {"off": {"rear": "both"}, "move": {"front": {"f": 0.3, "r": 0.0, "h": 0.0}}, "add": [{"id": "extra 1", "deck": "upper", "f": 12.5, "r": 0.0, "h": 0.0, "side": "both"}]}
f: metres ahead of the aircraft's reference point (of a move: forward), r: outwards, h: up. A passenger door that was added has a slide like all the others,
unless it would end on the wing; a cargo door has none: smoke from the hold comes out there, and firefighters get at the hold there."""
from __future__ import annotations

import math

MOST, HOLDS = 16, 4                     # passenger doors, both sides together (an A380 has 16), and cargo doors
UPPER = 2.8                             # metres from the main deck to the upper one: A380 and 747
SIDES = {"left": (-1,), "right": (1,), "both": (-1, 1), None: ()}
FAR = 3.0                               # metres that a door can be moved


def own(c):
    """Every passenger door that is known without the pilot, left side first, front to back: (name, side, forward, metres out, height of its sill).
    A side that the aircraft's files do not describe mirrors the other one."""
    sides, out = {}, []
    for s, known in ((-1, list(c.doors)), (1, list(c.right_doors))):
        if s in c.firsts:
            known.append(c.firsts[s])
        rows = []
        for f, r, sill, _ in sorted(known, key=lambda d: -d[0]):
            if all(abs(f - q[0]) > 2.0 for q in rows):
                rows.append((f, abs(r), sill))
        sides[s] = rows
    for s in (-1, 1):
        sides[s] = sorted(sides[s] + [(q[0], q[1], q[2] + 2 * c.roll(s * q[1])) for q in sides[-s] if all(abs(q[0] - p[0]) > 3.5 for p in sides[s])], key=lambda d: -d[0]) if c.length >= 15 and not c.light or not sides[s] and s < 0 else sides[s]
        for f in c.every_door():                # those that neither GSX nor the simulator names
            if sides[s] and all(abs(f - p[0]) > 3.0 for p in sides[s]):
                near = min(sides[s], key=lambda p: abs(p[0] - f))
                r = near[1] if abs(near[0] - f) < 7 else c.width * 0.49
                sides[s] = sorted(sides[s] + [(f, r, c.floor(f) + c.roll(s * r))], key=lambda d: -d[0])
    for s in (-1, 1):
        n = len(sides[s])
        out += [("front" if i == 0 else "rear" if i == n - 1 else f"number {i + 1}", s, *q) for i, q in enumerate(sides[s])]
    return out


def every(c):
    """The same as the pilot wants them: without those that were removed, and with those that were added."""
    t, rows = c.edits, own(c)
    if not t:
        return rows
    rows = [q for q in (edited(c, *q) for q in rows) if q]
    for a in t.get("add", ()):
        if a["deck"] != "cargo":
            for s in SIDES[a["side"]]:
                r = c.width * (0.42 if a["deck"] == "upper" else 0.49) + a["r"]
                rows.append((a["id"], s, a["f"], r, max(0.3, c.floor(a["f"]) + c.roll(s * r) + UPPER * (a["deck"] == "upper") + a["h"])))
    return sorted(rows, key=lambda q: (q[1], -q[2]))


def edited(c, name, s, f, r, sill):
    """One of the aircraft's own doors where the pilot put it; None: removed."""
    if s in SIDES[c.edits.get("off", {}).get(name)]:
        return None
    m = c.edits.get("move", {}).get(name)
    return (name, s, f + m["f"], r + m["r"], sill + m["h"]) if m else (name, s, f, r, sill)


def kept(c, rows):
    """Of these (forward, right, sill, heading) what is left after the pilot's changes: for the crews and their stairs, and for smoke."""
    names, out = own(c), []
    for f, r, sill, h in rows:
        s = 1 if r > 0 else -1
        near = min((q for q in names if q[1] == s), key=lambda q: abs(q[2] - f), default=None)
        q = edited(c, near[0] if near and abs(near[2] - f) < 2.1 else "", s, f, abs(r), sill)
        if q:
            out.append((q[2], s * q[3], q[4], h))
    return out


def ways(c, side, added=False):
    """Doors on one side of the main deck, for crews and their stairs. added: only those that the pilot added."""
    deck = {a["id"]: a["deck"] for a in c.edits.get("add", ())}
    return [(f, s * r, sill, 90.0 * s) for name, s, f, r, sill in every(c) if s == side and deck.get(name, "" if added else "main") == "main"]


def holds(c):
    """Cargo doors: (name, forward, right, height of the sill, was it added). The simulator's own ones as high as the simulator says."""
    out, base = [], c.datum()
    for i, (f, r, up) in enumerate(c.holds):
        q = edited(c, f"cargo {i + 1}", 1 if r > 0 else -1, f, min(abs(r), c.width / 2 + 0.2), max(0.6, min(c.sill + 0.6, up + base)))
        if q:
            out.append((q[0], q[2], q[1] * q[3], q[4], False))
    for a in c.edits.get("add", ()):
        if a["deck"] == "cargo":
            for s in SIDES[a["side"]]:
                out.append((a["id"], a["f"], s * (c.width * 0.49 + a["r"]), max(0.4, below(c, a["f"]) + a["h"]), True))
    return out


def below(c, f):
    """How high the sill of a hold under the cabin floor usually is."""
    return max(0.6, c.floor(f) - (2.0 if c.width > 4.6 else 1.35))


class Doors:
    """What the pilot changes, on the settings page."""

    def __init__(self, engine):
        self.e, self.known = engine, (None, [])

    def table(self):
        return self.e.config["doors"].get(self.e.type_name(), {})

    def keep(self, t):
        e, t = self.e, {k: v for k, v in t.items() if v}
        if t:
            e.config["doors"][e.type_name()] = t
        else:
            e.config["doors"].pop(e.type_name(), None)
        e.craft.edits = t
        e.save()

    def order(self, q):
        """do: add (deck: main, upper, cargo; side), drop, side, move (f, r, h: by how much), back (id: only this one to its place; else everything as it was)."""
        e, c, do, id_ = self.e, self.e.craft, q.get("do"), str(q.get("id") or "")
        old, here = self.table(), {x["id"]: x for x in self.rows()}
        t = {"off": dict(old.get("off", {})), "move": {k: dict(v) for k, v in old.get("move", {}).items()}, "add": [dict(a) for a in old.get("add", ())]}
        mine = next((a for a in t["add"] if a["id"] == id_), None)
        if not c.length or do not in ("add", "back") and id_ not in here:
            return False
        if do != "move" and e.evac.on:
            e.note("Pack the slides up first, then change the doors", "warn")
            return False
        side = q.get("side") if q.get("side") in ("left", "right", "both") else None
        if do == "add":
            deck = q.get("deck") if q.get("deck") in ("main", "upper", "cargo") else "main"
            side = side or ("right" if deck == "cargo" else "both")
            if not self.room(deck, len(SIDES[side])):
                return False
            word = "extra cargo" if deck == "cargo" else "extra"
            n = next(n for n in range(1, 99) if not any(a["id"] == f"{word} {n}" for a in t["add"]))
            t["add"].append({"id": f"{word} {n}", "deck": deck, "f": round(self.gap(), 2), "r": 0.0, "h": 0.0, "side": side})
        elif do == "back":
            if not id_:
                t = {}
            elif mine:
                mine.update(r=0.0, h=0.0)
            else:
                t["move"].pop(id_, None)
        elif do == "drop":
            if here[id_]["deck"] != "cargo" and sum(x["deck"] != "cargo" for x in here.values()) < 2:
                e.note("The last door has to stay", "warn")
                return False
            t["add"] = [a for a in t["add"] if a["id"] != id_]
            if not mine:
                t["off"][id_] = "both"
            t["move"].pop(id_, None)
            if id_ in e.slide_spots():
                e.nudge("slides", id_, None)
        elif do == "side" and side:
            x = here[id_]
            if side == "both" and x["side"] != "both" and not self.room(x["deck"], 1):
                return False
            if mine:
                mine["side"] = side
            elif x["deck"] == "cargo":          # it is where the simulator says
                return False
            else:
                t["off"].pop(id_, None)
                if side != "both":
                    t["off"][id_] = "left" if side == "right" else "right"
        elif do == "move":
            by = {k: float(q.get(k) or 0.0) for k in "frh"}
            row = mine or t["move"].setdefault(id_, {"f": 0.0, "r": 0.0, "h": 0.0})
            was = dict(row)
            for k in "frh":
                row[k] = round(row[k] + by[k], 2)
            if mine:
                row["f"] = max(c.tail + 2.0, min(c.nose - 1.0, row["f"]))
            for k in "rh" if mine else "frh":
                row[k] = max(-FAR, min(FAR, row[k]))
            if not mine and not any(row.values()):
                del t["move"][id_]
            if e.evac.on:                       # slides that are out follow
                e.evac.move(*(row[k] - was[k] for k in "frh"), door=id_)
        else:
            return False
        self.keep(t)
        return True

    def room(self, deck, more):
        """Is there room for so many more? Tells the pilot if not."""
        c = self.e.craft
        n, most, word = (len(holds(c)), HOLDS, "cargo doors") if deck == "cargo" else (len(every(c)), MOST, "doors")
        if n + more > most:
            self.e.note(f"{most} {word} are the most: remove one first", "warn")
        return n + more <= most

    def gap(self):
        """Where a new one is put first: in the middle of the longest piece without any, of whatever deck: seen from above none hides another."""
        c = self.e.craft
        at = sorted({round(c.nose - x["at"], 1) for x in self.rows()} | {c.nose - c.length * 0.02, c.tail + c.length * 0.15})
        a, b = max(zip(at, at[1:]), key=lambda q: q[1] - q[0])
        return (a + b) / 2

    def rows(self):
        """For the settings page, one for both sides, front to back: at: metres behind the nose; slide: False if it would end on the wing, None: there is none."""
        e, c = self.e, self.e.craft
        if not c.length:
            return []
        sign = (id(c), c.title, len(c.doors), len(c.right_doors), len(c.sure_doors), len(c.holds), round(c.sill, 1), repr(self.table()), repr(e.slide_spots()))
        if self.known[0] != sign:
            t, add, out = self.table(), {a["id"]: a for a in self.table().get("add", ())}, {}
            for x in e.evac.doors():
                name = x.name.rsplit(" ", 1)[0]
                if e.evac.slides() and x.sill >= 1.6:
                    x.fit(e.evac.models)
                row = out.setdefault(name, {"id": name, "deck": add.get(name, {}).get("deck", "main"), "side": "", "at": 0.0, "slide": None})
                row["side"], row["at"] = "both" if row["side"] else "left" if x.side < 0 else "right", round(c.nose - x.f + e.evac.shift(x.name)[0], 2)         # the door, not its slide
                row["slide"] = None if not x.model else bool(row["slide"]) or not e.evac.over_wing(x)
            for name, f, r, _, _ in holds(c):
                row = out.setdefault(name, {"id": name, "deck": "cargo", "side": "", "at": round(c.nose - f, 2), "slide": None})
                row["side"] = "both" if row["side"] else "left" if r < 0 else "right"
            for k, row in out.items():
                m = add.get(k) or t.get("move", {}).get(k) or {}
                row.update(added=k in add, f=0.0 if k in add else m.get("f", 0.0), r=m.get("r", 0.0), h=m.get("h", 0.0))
            self.known = sign, sorted(out.values(), key=lambda x: (("main", "upper", "cargo").index(x["deck"]), x["at"]))
        return self.known[1]

    def snapshot(self):
        rows = self.rows()
        n = lambda want: sum(len(SIDES[x["side"]]) for x in rows if want(x))
        return {"list": rows, "count": n(lambda x: x["deck"] != "cargo"), "slides": n(lambda x: x["slide"]), "most": MOST, "holds": HOLDS, "changed": bool(self.table())}


def opened(c, row):
    """A cargo door that was added, and the simulator does not say that it is open. Is one of its own there that has been seen open before? Then it is shut now;
    otherwise this aircraft never tells, and it counts as open."""
    _, f, r, _, _ = row
    return not any(math.dist((f, r), q) < 3.0 for q in c.told)
