"""Aircraft in MSFS 2024. That simulator only makes its newer aircraft, those for traffic among them, for programs that use its own SimConnect library, and only it can
tell what they are called. So this is a second connection beside the main one, only in MSFS 2024, opened the first time an aircraft is wanted and kept until the program
or the simulator stops: what a connection has made vanishes with it. Everything else, moving them included, is done by simlink.py."""
from __future__ import annotations

import collections
import ctypes as C
import logging
import random
import re
import struct
import threading
import time
from ctypes import wintypes as W

from ears import DLLS
from simlink import INITPOS, sim_runs

log = logging.getLogger("hangar")
QUIT, EXCEPTION, ASSIGNED, LIST = 3, 1, 12, 38              # kinds of messages
AIRCRAFT = 2                                                # what is asked for in the list
ASK, MAKE = 50, 1000                                        # our numbers for requests
WAIT = 25.0                                                 # seconds for the list
JETS = (r"f/?a[ -]?18", r"hornet", r"\bf-?18", r"\bt-?38", r"talon", r"\bf-?(5|14|15|16|22|35)\b")
MADE = r"passive|traffic|\bai\b"                             # made for traffic: light, and without a cockpit
SORTS = {"jet": JETS,                                       # see escort.py; the others: strangers.py
         "airliner": (r"\ba-?320", r"\ba-?20n", r"\b(b|boeing )?-?737", r"\bb-?38m", r"\ba-?3(19|21)"),
         "bizjet": (r"citation|\bcj-?[1-4]", r"learjet|longitude|latitude", r"phenom|\bpc-?24|challenger|falcon|gulfstream"),
         "prop": (r"\bc?-?172", r"\bc?-?1[58]2", r"\bsr-?22|\bda-?40|\bpa-?28|bonanza|\bg-?36")}
GREY = re.compile(r"(?i)navy|marine|usn|usmc|vfa|vmfa|air force|usaf|military")


def pick(rows, words=JETS):
    """(title, livery) of the best fighter in the simulator's list: first by type, those made for traffic before others, then a military paint."""
    for w in words:
        hit = [(t, l) for t, l in rows if re.search(w, t, re.I)]
        if hit:
            return min(hit, key=lambda q: (not re.search(MADE, q[0], re.I), not GREY.search(q[1]), "blue angel" in q[1].lower(), q))
    return None


def dress(rows, words, rng=random):
    """(title, livery) of an ordinary aircraft: one made for traffic if there is any, in any of its paints."""
    for only in (MADE, ""):
        for w in words:
            hit = sorted({t for t, _ in rows if re.search(w, t.replace("_", " "), re.I) and re.search(only, t, re.I)})
            if hit:
                title = min(hit, key=len)
                return title, rng.choice(sorted({l for t, l in rows if t == title and l}) or [""])
    return None


class Hangar(threading.Thread):
    def __init__(self, link, load=None):
        super().__init__(daemon=True, name="hangar")
        self.link, self.load = link, load or self.library
        self.orders, self.stopping, self.known, self.failed = collections.deque(), False, None, 0
        self.mine = set()                                   # objects that were made here: only this connection can take them away

    @staticmethod
    def library():
        path = next((p for p in DLLS if p.is_file()), None)
        return path and C.WinDLL(str(path))

    # ------------------------------------------------ for simlink.py
    def make(self, oid, sort, at):
        self.orders.append(("make", oid, sort, at))

    def remove(self, sim):
        self.orders.append(("remove", sim))

    # ------------------------------------------------ the connection
    def run(self):
        try:
            dll = self.load()
            dll.SimConnect_AICreateNonATCAircraft_EX1.argtypes = [W.HANDLE, C.c_char_p, C.c_char_p, C.c_char_p, INITPOS, W.DWORD]
        except (OSError, AttributeError) as ex:
            log.info("no library of MSFS 2024: %s", ex)
            return self.nothing()
        while not self.stopping and self.failed < 3:
            time.sleep(0.5)
            if not (self.link.connected and self.link.year == 2024 and self.needed() and sim_runs()):
                continue
            h = W.HANDLE()
            if dll.SimConnect_Open(C.byref(h), b"MSFS Emergency hangar", None, 0, None, 0) >= 0 and h.value:
                try:
                    self.serve(dll, h)
                except Exception:
                    log.exception("hangar")
                    self.failed += 1
                finally:
                    dll.SimConnect_Close(h)
                    self.mine.clear()
                    self.orders.clear()
            else:
                self.failed += 1
                time.sleep(10)
        if not self.stopping:
            self.nothing()

    def needed(self):
        return self.link.e.escort.wanted or self.link.e.strangers.wanted

    def nothing(self):
        """No aircraft from this simulator: the stories are told without them."""
        if self.link.year in (None, 2024):
            self.link.commands.append(self.link.e.escort.failed)
            self.link.commands.append(lambda: self.link.e.strangers.missing.update(k for k in SORTS if k != "jet"))

    def refuse(self, oid, sort):
        """This one cannot be made."""
        def tell():
            if sort == "jet":
                return self.link.e.escort.failed()
            r = self.link.live.get(oid)
            if r:
                self.link.no_plane(r["obj"])
        self.link.commands.append(tell)

    def messages(self, dll, h):
        p, n = C.c_void_p(), W.DWORD()
        while dll.SimConnect_GetNextDispatch(h, C.byref(p), C.byref(n)) >= 0 and p.value:
            b = C.string_at(p.value, n.value)
            yield struct.unpack_from("<I", b, 8)[0], b

    def look(self, dll, h):
        """What aircraft there are: [(title, livery)]."""
        dll.SimConnect_EnumerateSimObjectsAndLiveries(h, ASK, AIRCRAFT)
        rows, end = [], time.monotonic() + WAIT
        while time.monotonic() < end and not self.stopping:
            for kind, b in self.messages(dll, h):
                if kind == LIST:
                    _, n, entry, of = struct.unpack_from("<4I", b, 12)
                    for i in range(n):
                        at = 28 + 512 * i
                        rows.append(tuple(b[at + k:at + k + 256].split(b"\0")[0].decode("utf-8", "replace") for k in (0, 256)))
                    if entry + 1 >= of:
                        return rows
                elif kind in (QUIT, EXCEPTION):
                    return rows
            time.sleep(0.02)
        return rows

    def serve(self, dll, h):
        link = self.link
        if self.known is None:
            rows = self.look(dll, h)
            best = pick(rows)
            log.info("%d aircraft and liveries in the simulator's list; jets: %s", len(rows), best)
            log.info("others that would do: %s", [q for q in rows if any(re.search(w, q[0], re.I) for w in JETS)][:12])
            found = {"jet": best, **{k: dress(rows, w) for k, w in SORTS.items() if k != "jet"}}
            log.info("on the ground: %s; made for traffic: %s", {k: v for k, v in found.items() if k != "jet"}, sorted({t for t, _ in rows if re.search(MADE, t, re.I)})[:60])
            if not any(found.values()):
                self.failed += 1
                raise LookupError("no aircraft in the list")
            self.known = {k: v for k, v in found.items() if v}
        with link.lock:
            link.e.planes.update(self.known)
            link.e.strangers.missing.update(k for k in SORTS if k != "jet" and k not in self.known)
        if "jet" not in self.known:
            link.commands.append(link.e.escort.failed)
        asked, used = {}, time.monotonic()
        while not self.stopping and link.connected and link.year == 2024:
            while self.orders:
                what, *q = self.orders.popleft()
                used = time.monotonic()
                if what == "make":
                    oid, sort, at = q
                    if sort not in self.known:
                        self.refuse(oid, sort)
                        continue
                    title, livery = self.known[sort]        # it may have been asked for before its name was known
                    dll.SimConnect_AICreateNonATCAircraft_EX1(h, title.encode(), livery.encode(), b"ESCORT", at, MAKE + oid)
                    n = W.DWORD()
                    dll.SimConnect_GetLastSentPacketID(h, C.byref(n))
                    asked[n.value] = oid, sort
                else:
                    self.mine.discard(q[0])
                    dll.SimConnect_AIRemoveObject(h, q[0], ASK + 1)
            for kind, b in self.messages(dll, h):
                if kind == QUIT:
                    return
                if kind == ASSIGNED:
                    req, sim = struct.unpack_from("<II", b, 12)
                    self.mine.add(sim)
                    dll.SimConnect_AIReleaseControl(h, sim, ASK + 2)
                    link.commands.append(lambda oid=req - MAKE, sim=sim: link.assigned(oid, sim))
                elif kind == EXCEPTION:
                    code, sent = struct.unpack_from("<II", b, 12)
                    log.warning("exception %d (%s)", code, "an aircraft" if sent in asked else "?")
                    if sent in asked:
                        self.refuse(*asked[sent])
            if not self.mine and not self.orders and not self.needed() and time.monotonic() - used > 60:
                return                                      # nobody needs it any more
            time.sleep(0.01)
