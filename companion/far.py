"""An aircraft of ours that is far away, drawn smaller and closer (user, 2026-12-29: "why can you show a rocket 60nm away and an aircraft landing 10nm away?").

The simulator draws its own airliners only from 2 to 3 nautical miles on, and nobody can make smaller copies of those. So a plain airliner of ours (build/far_models.py), a fifth as large and five times closer,
stands for it until the real one is to be seen. Nothing of it is ever closer to the pilot than NEAR / 5 metres."""
from __future__ import annotations

import closer
import geo
from people import Obj

NEAR, FAR = 3900.0, 24000.0                             # metres: from here on the real one is seen; farther away nobody needs it
SIZE = 1 / 5
FT = 0.3048


class Far:
    def __init__(self, engine):
        self.e, self.all = engine, {}                   # number of the real object -> ours

    def real(self):
        """[the aircraft that stories are about]"""
        e = self.e
        out = [e.crossing.obj] if e.crossing.obj and e.crossing.phase in ("ready", "there", "gone") else []
        return out + [s.plane.obj for s in e.strangers.all if s.plane and s.phase in ("there", "leaving")]

    def tick(self, dt):
        e, seen = self.e, set()
        if e.ac and e.frame is not None and e.airport and not e.ac["ground"]:
            for o in self.real():
                d = geo.dist(o.pos, e.pos)
                if o.dead or not NEAR < d < FAR:
                    continue
                q = self.all.get(o.id)
                if q is None or q.dead:
                    q = self.all[o.id] = Obj("MX Airliner Fifth", o.pos, o.hdg, 0.0, 0.0)
                feet = o.alt if o.alt is not None else o.ground if o.ground is not None else e.airport.alt_ft
                closer.draw(e, q, o.pos, feet, SIZE)
                q.hdg, q.pitch, q.state = o.hdg, o.pitch, 1.0
                seen.add(o.id)
                o.veil = True
        for o in self.real():
            if o.id not in seen:
                o.veil = False
        for k in [k for k in self.all if k not in seen]:
            self.all.pop(k).dead = True

    def objects(self):
        return [o for o in self.all.values() if not o.dead]

    def clear_all(self):
        for o in self.all.values():
            o.dead = True
        self.all = {}
