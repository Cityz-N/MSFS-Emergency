"""Where the pilot's camera is, so that everything is heard from there. Only MSFS 2024 tells it, and only its own SimConnect library can ask: a second small
connection, open while there is something to hear. It never moves or takes the camera. Without it things are heard from the aircraft."""
from __future__ import annotations

import ctypes as C
import logging
import struct
import threading
import time
from ctypes import wintypes as W
from pathlib import Path

from simlink import sim_runs

log = logging.getLogger("ears")
HERE = Path(__file__).resolve().parent
DLLS = (HERE / "SimConnect2024.dll", Path(r"C:\MSFS 2024 SDK\SimConnect SDK\lib\SimConnect.dll"))
QUIT, EXCEPTION, CAMERA = 3, 1, 40          # kinds of messages
WORLD = 2                                   # places as latitude, longitude and height
OLD = 1.5                                   # seconds
TRIES, PAUSE = 5, 30.0                      # every refused try loses four Windows handles inside SimConnect.dll: only a few, and not one after the other


def heading(b, h):
    """The simulator puts the heading where its documents have the bank. The camera is hardly ever tilted, so the larger of the two it is, whatever the order."""
    return (b if abs(b) > abs(h) else h) % 360


class Ears(threading.Thread):
    def __init__(self, link):
        super().__init__(daemon=True, name="ears")
        self.link, self.at, self.time, self.stopping, self.asked = link, None, 0.0, False, 0

    def now(self):
        """(latitude, longitude, metres above the sea, heading) or None."""
        return self.at if time.monotonic() - self.time < OLD else None

    def wanted(self):
        return self.link.connected and self.link.year == 2024 and bool(self.link.live)

    def run(self):
        path = next((p for p in DLLS if p.is_file()), None)
        try:
            dll = path and C.WinDLL(str(path))
            dll.SimConnect_CameraGet
        except (OSError, AttributeError) as ex:
            log.info("the camera's place is not known: %s", ex)
            return
        failed = 0
        while not self.stopping and failed < TRIES:
            time.sleep(1.0)
            if self.wanted() and sim_runs():
                h = W.HANDLE()
                if dll.SimConnect_Open(C.byref(h), b"MSFS Emergency ears", None, 0, None, 0) >= 0 and h.value:
                    failed = 0
                    try:
                        self.listen(dll, h)
                    finally:
                        dll.SimConnect_Close(h)
                        self.at = None
                    time.sleep(2.0)
                else:
                    failed += 1
                    log.info("the simulator did not let us ask for the camera's place (%d of %d)", failed, TRIES)
                    time.sleep(PAUSE)

    def listen(self, dll, h):
        p, n, idle = C.c_void_p(), W.DWORD(), 0
        while not self.stopping and idle < 50:              # nothing of ours is out any more for five seconds: no need to ask
            idle = 0 if self.wanted() else idle + 1
            dll.SimConnect_CameraGet(h, WORLD)
            self.asked += 1
            time.sleep(0.1)
            while dll.SimConnect_GetNextDispatch(h, C.byref(p), C.byref(n)) >= 0 and p.value:
                b = C.string_at(p.value, n.value)
                kind = struct.unpack_from("<I", b, 8)[0]
                if kind == QUIT:
                    return
                if kind == CAMERA and len(b) >= 96:
                    lat, lon, alt, where, _, _, _, _, pitch, x, y, *_ = struct.unpack_from("<3dII3d3fIId", b, 12)
                    if where == WORLD and abs(lat) <= 90 and abs(lat) + abs(lon) > 0.01:
                        self.at, self.time = (lat, lon, alt, heading(x, y)), time.monotonic()
