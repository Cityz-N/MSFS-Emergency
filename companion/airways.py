"""Fixes on upper airways out of the simulator itself, for everybody without Little Navmap (user, 2026-12-29: "they're also built into the game").

The simulator only lists the waypoints around the aircraft. But each of them says which airways it is on, and which point comes next. So the way out of a closed area is found from point to point along the
upper airways, always the one first that is nearest to the edge, until some lie outside. That begins as soon as the pilot is in such an area: when a controller needs a fix, it is there already.

Uses the simulator link's connection, like diversions.py: call(function, ...) and sent(what)."""
from __future__ import annotations

import heapq
import logging
import struct
import time

import firs

log = logging.getLogger("airways")
D_FIX, R_NEAR, R_FIX = 13, 9, 9000000
WAYPOINT, ROUTE = 21, 22                                # numbers of these kinds in the answers
FIELDS = {WAYPOINT: ("WAYPOINT", "<dd8s8s", ["LATITUDE", "LONGITUDE", "ICAO", "REGION"]),
          ROUTE: ("ROUTE", "<i8s8sidd8s8si", ["TYPE", "NEXT_ICAO", "NEXT_REGION", "NEXT_TYPE", "NEXT_LATITUDE", "NEXT_LONGITUDE", "PREV_ICAO", "PREV_REGION", "PREV_TYPE"])}
UPPER = (2, 3)                                          # types of an airway: jet, or both
AT_ONCE, MOST, ENOUGH, LATE = 8, 260, 14, 6.0           # questions at the same time and in all; fixes outside that are enough; seconds for an answer
FIRST = 24                                              # so many of the waypoints around the aircraft are tried at first
OUT = 8.0, 110.0                                        # nautical miles outside the edge


def text(b):
    return b.split(b"\0")[0].decode("ascii", "ignore").strip()


class Airways:
    def __init__(self):
        self.link = None
        self.forget()

    def forget(self):
        self.area, self.found, self.asked, self.heap, self.seen = None, {}, {}, [], set()
        self.many, self.listed_at, self.around, self.rest = 0, 0.0, {}, []

    def open(self, link):
        """A new session with the simulator."""
        self.forget()
        self.link, self.seq = link, 0
        names = ["OPEN WAYPOINT", *FIELDS[WAYPOINT][2], "OPEN ROUTE", *FIELDS[ROUTE][2], "CLOSE ROUTE", "CLOSE WAYPOINT"]
        for n in names:
            link.call("AddToFacilityDefinition", D_FIX, n.encode())
            link.sent("fix field " + n)

    # ------------------------------------------------ for detour.py
    def rows(self):
        """[(ident, latitude, longitude, region)] of the fixes outside that were found so far."""
        return [(k[0], *p, k[1]) for k, p in self.found.items()]

    # ------------------------------------------------ the search
    def left(self, p):
        """Nautical miles from there to the edge; below 0: outside."""
        return self.area.radius - firs.nm(self.area.at, p)

    def add(self, key, p, more=0.0):
        """key: (ident, region). p: where it is; None: not known yet, then as good as the one that has named it (more)."""
        if key in self.seen or not key[0]:
            return
        self.seen.add(key)
        heapq.heappush(self.heap, (max(0.0, self.left(p)) + 0.2 * firs.nm(self.here, p) if p else more, key))

    def listed(self, rows):
        """Part of the simulator's list of waypoints around the aircraft: [(ident, region, latitude, longitude)]"""
        if self.area is None:
            return
        for ident, region, lat, lon in rows:
            if len(ident) == 5 and ident.isalpha():
                self.around[ident, region] = lat, lon

    def tick(self, lat, lon, area):
        """area: the closed area where the pilot is, see detour.Area, or None."""
        now = time.time()
        self.here = lat, lon
        if not self.link:
            return
        if area is None:
            if self.area is not None:
                self.forget()
            return
        if self.area is None or self.area.at != area.at:
            self.forget()
            self.area, self.listed_at = area, now
            self.link.call("RequestFacilitiesList", 1, R_NEAR)
            self.link.sent("waypoint list")
            return
        if now - self.listed_at < 1.5:                  # the list comes in several parts
            return
        if self.around:
            self.rest = sorted(self.around.items(), key=lambda q: max(0.0, self.left(q[1])) + 0.6 * firs.nm(self.here, q[1]))
            self.around = {}
        if self.rest and not self.heap and not self.asked and len(self.found) < ENOUGH:             # the next ones, if no upper airway leads over the first
            for key, p in self.rest[:FIRST]:
                self.add(key, p)
            self.rest = self.rest[FIRST:]
        for req in [k for k, q in self.asked.items() if now - q["t"] > LATE]:
            self.asked.pop(req)
        while self.heap and len(self.asked) < AT_ONCE and self.many < MOST and len(self.found) < ENOUGH:
            cost, (ident, region) = heapq.heappop(self.heap)
            self.seq, self.many = self.seq + 1, self.many + 1
            self.asked[R_FIX + self.seq] = {"key": (ident, region), "rows": {}, "t": now, "cost": cost}
            self.link.call("RequestFacilityData", D_FIX, R_FIX + self.seq, ident.encode(), region.encode())
            self.link.sent(f"fix request {ident}")

    def facility(self, req, kind, body):
        q = self.asked.get(req)
        if q and kind in FIELDS and len(body) >= struct.calcsize(FIELDS[kind][1]):
            q["rows"].setdefault(kind, []).append(dict(zip(FIELDS[kind][2], struct.unpack_from(FIELDS[kind][1], body))))

    def finished(self, req):
        q = self.asked.pop(req, None)
        if not q or self.area is None or not q["rows"].get(WAYPOINT):
            return
        head, routes = q["rows"][WAYPOINT][0], [r for r in q["rows"].get(ROUTE, ()) if r["TYPE"] in UPPER]
        p = head["LATITUDE"], head["LONGITUDE"]
        if not routes or not -90.0 <= p[0] <= 90.0:     # no upper airway leads over it
            return
        ident = q["key"][0]
        if OUT[0] < -self.left(p) < OUT[1]:
            if len(ident) == 5 and ident.isalpha():
                self.found[q["key"]] = p
                if len(self.found) in (1, ENOUGH):
                    log.info("%d fixes outside the closed area after %d questions: %s", len(self.found), self.many, ident)
            return                                      # out already: nobody has to go on from here
        if self.left(p) <= -OUT[1]:
            return
        for r in routes:
            a, b = (text(r["NEXT_ICAO"]), text(r["NEXT_REGION"])), (text(r["PREV_ICAO"]), text(r["PREV_REGION"]))
            at = r["NEXT_LATITUDE"], r["NEXT_LONGITUDE"]
            self.add(a, at if any(at) else None, q["cost"] + 20.0)
            self.add(b, None, q["cost"] + 20.0)
