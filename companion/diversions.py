"""Airports to divert to, asked from the simulator a few at a time, for PCs without a Little Navmap database. Kept from one flight to the next."""
from __future__ import annotations

import json
import logging
import math
import struct
import time

import detour
import firs
import geo

log = logging.getLogger("sim")
D_LENGTH, R_ALL, R_LENGTH = 11, 8, 8000000
LENGTH = {0: ("AIRPORT", "<dd64s", ["LATITUDE", "LONGITUDE", "NAME64"]), 1: ("RUNWAY", "<if", ["SURFACE", "LENGTH"])}
REACH = 250 * 1852.0
OUTSIDE = 480                                   # so many airports around a closed area are asked for their runways, four in a second
SOFT = {1, 2, 3, 5, 6, 7, 8, 9, 11, 12, 13, 14, 20, 21, 22, 24}         # surfaces: grass, water, snow, gravel ...


def runway_needed(span):
    return 2500 if span > 50 else 1900 if span > 25 else 1000


def longest_hard(runways):
    return max((r["LENGTH"] for r in runways if r["SURFACE"] not in SOFT), default=0.0)


def suitable(known, at, span, exclude=(), here=None, limit=4, reach=300, least=8, near=False):
    """Airports with a long enough hard runway around a point, one in each direction, nearest first. known: {code: {lat, lon, name, rwy}}"""
    f, g, out = geo.Frame(*at), geo.Frame(*(here or at)), []
    for code, a in known.items():
        if a["rwy"] < runway_needed(span) or code in exclude:
            continue
        d = math.hypot(*f.xy(a["lat"], a["lon"])) / 1852
        if least < d < reach:
            x, y = g.xy(a["lat"], a["lon"])
            out.append((d, round(math.degrees(math.atan2(*f.xy(a["lat"], a["lon"])))) % 360, {"icao": code, "name": a["name"], "nm": round(math.hypot(x, y) / 1852), "brg": round(math.degrees(math.atan2(x, y))) % 360,
                            "rwy": round(a["rwy"] / 50) * 50}))
    return detour.nearest(out) if near else detour.spread(out, limit)


class Book:
    """Uses the simulator link's connection: call(function, ...) and sent(what)."""

    def __init__(self, path=None, known=None):
        self.path, self.known = path, dict(known or {})
        if path and path.exists():
            try:
                self.known = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass

    def alternates(self, at, span, exclude=(), here=None):
        return suitable(self.known, at, span, exclude, here)

    def open(self, link):
        """A new session with the simulator."""
        self.link, self.all, self.part, self.asked, self.seq, self.bad, self.todo = link, {}, {}, {}, 0, set(), []
        self.asked_all = self.next = 0.0
        self.outer = None                                   # the closed area whose surroundings are looked through
        names = ["OPEN AIRPORT", *LENGTH[0][2], "OPEN RUNWAY", *LENGTH[1][2], "CLOSE RUNWAY", "CLOSE AIRPORT"]
        for n in names:
            link.call("AddToFacilityDefinition", D_LENGTH, n.encode())
            link.sent("length field " + n)

    def look(self, area, here):
        """In a closed area the airports outside it are wanted first, however far away (user, 2026-12-29)."""
        if area is None:
            self.outer = None
        elif self.all and self.outer != area.at:
            self.outer = area.at
            away = [(firs.nm(here, (v[1], v[2])), k, v[0]) for k, v in self.all.items()
                    if len(k) == 4 and k.isalpha() and k[:2] not in detour.AVOID and k not in self.known and k not in self.bad and area.radius + 10.0 < firs.nm(area.at, (v[1], v[2])) < area.radius + 420.0]
            self.todo = sorted(away)[:OUTSIDE]

    def listed(self, rows, last):
        """Part of the simulator's list of all airports: {code: (region, lat, lon)}"""
        self.part.update(rows)
        if last:
            self.all, self.part = self.part, {}
            log.info("%d airports in the simulator's list", len(self.all))

    def tick(self, lat, lon):
        now = time.time()
        for req in [k for k, r in self.asked.items() if now - r["t"] > 10]:
            self.failed(req)
        if not self.asked_all or now - self.asked_all > 900:
            self.asked_all, self.next = now, now + 5
            self.link.call("RequestFacilitiesList", 0, R_ALL)
        if self.asked or now < self.next:
            return
        self.next = now + 1
        if not self.todo:
            f = geo.Frame(lat, lon)
            away = [(math.hypot(*f.xy(v[1], v[2])), k, v[0]) for k, v in self.all.items()
                    if abs(v[1] - lat) < 4.2 and len(k) == 4 and k.isalpha() and k not in self.known and k not in self.bad]
            self.todo = sorted(a for a in away if a[0] < REACH)[:200]
            if not self.todo:
                self.next = now + 30
                return
        for _, code, region in self.todo[:4]:
            self.seq += 1
            req = R_LENGTH + self.seq
            self.asked[req] = {"code": code, "rows": {}, "t": now}
            self.link.call("RequestFacilityData", D_LENGTH, req, code.encode(), region.encode())
            self.link.sent(f"length request {req}")
        self.todo = self.todo[4:]

    def facility(self, req, kind, body):
        r = self.asked.get(req)
        if r and kind in LENGTH and len(body) >= struct.calcsize(LENGTH[kind][1]):
            r["rows"].setdefault(kind, []).append(dict(zip(LENGTH[kind][2], struct.unpack_from(LENGTH[kind][1], body))))

    def finished(self, req):
        r = self.asked.pop(req, None)
        if r and r["rows"].get(0):
            head = r["rows"][0][0]
            self.known[r["code"]] = {"lat": round(head["LATITUDE"], 5), "lon": round(head["LONGITUDE"], 5), "rwy": round(longest_hard(r["rows"].get(1, ()))),
                                     "name": head["NAME64"].split(b"\0")[0].decode("utf-8", "replace")}
        elif r:
            self.bad.add(r["code"])

    def failed(self, req):
        r = self.asked.pop(req, None)
        if r:
            self.bad.add(r["code"])

    def save(self):
        if self.path and self.known:
            try:
                self.path.write_text(json.dumps(self.known, separators=(",", ":")), encoding="utf-8")
            except OSError:
                pass
