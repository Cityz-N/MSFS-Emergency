"""Our own people: who there is, and which frames of their movement do what (data/actors.json, written by build/actors.py)."""
from __future__ import annotations

import json
from types import SimpleNamespace


def load(data):
    """pilots, cabin (crew) and folk (passengers), and the same with life vests: vest_pilots, vest_cabin, vest_folk. sailor: the crew of a rescue boat. Each of them: {"title", "role", "walk": (first, last frame), "idle", "run", ...}"""
    d = json.loads((data / "actors.json").read_text(encoding="utf-8"))
    rows = [{**{k: tuple(v) if isinstance(v, list) else v for k, v in row.items()}, "title": t, "role": next((r for w, r in (("Pilot", "pilot"), ("Cabin", "cabin"), ("Sailor", "sailor")) if w in t), None)} for t, row in d["people"].items()]
    for r in rows:
        if "chair" in r:                        # how they sit in a vehicle, see Unit.take_in
            r["sits"] = (r["title"], float(r["chair"]), *r["seat"])
    out = SimpleNamespace(climb=d["climb"], mount=d["mount"], sits=d["sits"], sailor=next(r for r in rows if r["role"] == "sailor"))
    for name, role in (("pilots", "pilot"), ("cabin", "cabin"), ("folk", None)):
        for vest in (False, True):
            setattr(out, "vest_" * vest + name, [r for r in rows if r["role"] == role and (" Vest " in r["title"]) == vest])
    return out


def staff(n, freighter=False):
    """Of n people on board: (cabin crew, pilots)."""
    if freighter:
        return 0, n
    pilots = min(2, n // 3)
    return 0 if n < 22 else max(1, min(16, round((n - pilots) / 38))), pilots
