"""The jetway at the pilot's own stand: docks and goes back when the panel says so.

It is the simulator's own one, and the simulator moves it: its event TOGGLE_JETWAY only ever says "the other way", so what the panel offers comes from
how far the jetway is now (RequestJetwayData). GSX and the simulator's ground services move the same one, so it may also move without us."""
from __future__ import annotations

STATES = {0: "in", 1: "docking", 2: "docking", 3: "docking", 4: "leaving", 5: "leaving", 6: "leaving", 7: "docked"}
OLD = 20.0              # seconds after which an answer does not count any more
PATIENCE = 12.0         # seconds until it has to have started


class Jetway:
    def __init__(self, engine):
        self.e, self.toggle = engine, None      # toggle: set by whoever talks to the simulator; without it there is no jetway (another aircraft)
        self.reset()

    def reset(self):
        self.stand, self.state, self.heard, self.told_at, self.was = None, None, -99.0, None, None

    def here(self):
        """The stand with a jetway where the aircraft is parked, or None."""
        e = self.e
        if not self.toggle or not e.ac or not e.ac["ground"] or not e.airport or e.wild or not e.stopped:
            return None
        s = e.at_stand()
        return s if s and s.jetway else None

    def now(self):
        """"in", "docking", "docked" or "leaving"; None: the simulator does not say."""
        s = self.here()
        return self.state if s and s is self.stand and self.e.clock - self.heard < OLD else None

    def told(self, rows):
        """The simulator's answer: [(number of the stand, how far)]. A stand for big aircraft may have several."""
        s = self.here()
        got = {STATES.get(k) for no, k in rows if s and no == s.id} - {None}
        if got:
            self.stand, self.heard = s, self.e.clock
            self.state = next(k for k in ("docking", "leaving", "docked", "in") if k in got)

    def order(self):
        e, state = self.e, self.now()
        if not self.here():
            e.note("The aircraft has to be parked at a stand with a jetway", "warn")
        elif state in ("docking", "leaving"):
            e.note("The jetway is moving already", "warn")
        elif state != "in" and any(m["exit"] == "jetway" and m["step"] >= 4 for m in e.jobs):
            e.note("The jetway is in use: wait until everybody is through", "warn")
        elif e.evac.on and e.evac.left and any(x.way == "jetway" for x in e.evac.exits):
            e.note("People are leaving through the jetway: wait until everybody is out", "warn")
        elif state != "docked" and e.evac.on:
            e.note("Not during an evacuation", "warn")
        else:
            self.toggle()
            self.told_at, self.was = e.clock, state
            e.note("The jetway goes back" if state == "docked" else "The jetway comes to the aircraft" if state else "The jetway moves")

    def tick(self):
        if self.told_at is None:
            return
        state = self.now()
        if state != self.was:
            self.told_at = None
        elif self.e.clock > self.told_at + PATIENCE:
            self.told_at = None
            if state:
                self.e.note("The simulator did not move the jetway", "warn")

    def closed(self):
        """Why nobody can leave through it now, or None: also if the simulator does not say how far it is."""
        return {"in": "not docked", "leaving": "not docked"}.get(self.now())

    def snapshot(self):
        return {"state": self.now()} if self.here() else None
