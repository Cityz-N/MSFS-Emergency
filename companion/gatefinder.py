"""What GateFinder already knows about this flight: destination, stand, runway and the taxi route. Optional."""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.request

URL = "http://127.0.0.1:8420/api/current?have_dep={0}&have_arr={1}"


def points(v):
    out = []
    for p in v or []:
        try:
            out.append((float(p[0]), float(p[1])))
        except (TypeError, ValueError, IndexError, KeyError):
            return []
    return out


def parse(d):
    """{origin, dest, dest_pos, airports: {icao: {gate, runway, route}}} or None."""
    if not isinstance(d, dict):
        return None
    out = {"origin": None, "dest": None, "dest_pos": None, "airports": {}}
    for side, key in (("departure", "origin"), ("arrival", "dest")):
        a = d.get(side)
        if not isinstance(a, dict) or not re.fullmatch(r"[A-Z0-9]{3,5}", str(a.get("icao") or "").upper()):
            continue
        icao = str(a["icao"]).upper()
        out[key] = icao
        if side == "arrival":
            try:
                out["dest_pos"] = (float(a["lat"]), float(a["lon"]))
            except (KeyError, TypeError, ValueError):
                pass
        tr = a.get("taxi_route") if isinstance(a.get("taxi_route"), dict) else {}
        out["airports"][(icao, side)] = {"gate": str(a.get("gate") or ""), "runway": str(a.get("selected_runway") or ""), "route": points(tr.get("route_points"))}
    return out if out["airports"] else None


class Link(threading.Thread):
    def __init__(self, url=URL):
        super().__init__(daemon=True)
        self.url, self.data, self.flying, self.misses = url, None, False, 0

    def poll(self):
        d = self.data or {}
        with urllib.request.urlopen(self.url.format(d.get("origin") or "", d.get("dest") or ""), timeout=6) as r:
            return parse(json.loads(r.read()))

    def run(self):
        while True:
            try:
                self.data, self.misses = self.poll(), 0
            except (OSError, ValueError):
                self.misses += 1
                if self.misses > 3:
                    self.data = None
            time.sleep(30 if self.data is None or self.flying else 6)


def match_stand(airport, gate):
    """GateFinder writes 'B 3' or '331'; the airport has 'Gate B 3' or 'Parking 331'."""
    g = re.sub(r"[^A-Z0-9]", "", gate.upper())
    if not g:
        return None
    for s in airport.stands:
        w = s.name.upper().split()
        if g in (w[-1], "".join(w[-2:]), "".join(w)):
            return s
    return None
