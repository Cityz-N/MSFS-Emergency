"""The real NOTAMs of the airports in the user's SimBrief plan (user, 2026-12-27): what concerns the ground is understood, said in plain words, and shown where it names a place clearly.

take(): the few fields that are needed, out of SimBrief's answer. understand(): one of them as a Notice, or None. notes(): what dispatch says about an airport. Closed: barriers, cones, machines and the lit cross.
Whatever is not clear is only said, or left out: a wrong barrier is worse than none."""
from __future__ import annotations

import datetime
import logging
import math
import re
import time

import geo
import roadworks
from people import Obj

log = logging.getLogger("notams")
GROUND = ("QMP", "QMX", "QMR", "QMN", "QMK", "QLY", "QLX", "QFA", "QST")
NATO = {w: w[0] for w in "ALFA ALPHA BRAVO CHARLIE DELTA ECHO FOXTROT GOLF HOTEL INDIA JULIET JULIETT KILO LIMA MIKE NOVEMBER OSCAR PAPA QUEBEC ROMEO SIERRA TANGO UNIFORM VICTOR WHISKEY XRAY YANKEE ZULU".split()}
CLOSED = r"(?:CLSD|CLOSED)"
WORKS = re.compile(r"\b(WIP|WORKS?|MAINT\w*|CONSTRUCTION|REPAIRS?|RESURFACING)\b")
ONLY = re.compile(r"\b(EXC|EXCEPT|PPR|BTN|BETWEEN|PORTION|PART|PARTLY|PARTIALLY|EASTERN|WESTERN|NORTHERN|SOUTHERN|(?:EAST|WEST|NORTH|SOUTH|NORTHEAST|NORTHWEST|SOUTHEAST|SOUTHWEST|E|W|N|S|NE|NW|SE|SW)(?:ERN)? OF|END OF|ACFT WITH|WINGSPAN|WING SPAN|LDG|TKOF|LANDING|TAKE-?OFF|DEP|ARR|AVBL|AVAILABLE|EXPECT|MAY BE|IF|OR|OPEN)\b")          # it holds for a part only, or for some
DAYS = "MON TUE WED THU FRI SAT SUN".split()
MANY, NEAR = 5, 3500.0                      # closures that are shown at one airport; metres from the aircraft, further away nothing is put down
LEAVE = 14.0                                # metres from the aircraft: whoever is sent that way is let through


# ---------------------------------------------------------------- out of SimBrief's answer
def take(rows):
    """[{...}] of one airport, from the "notam" list of either kind of answer."""
    out = []
    for n in rows if isinstance(rows, list) else [rows]:
        if not isinstance(n, dict) or not str(n.get("notam_qcode") or "").startswith(GROUND) or not isinstance(n.get("notam_text"), str):
            continue
        out.append({"id": str(n.get("notam_id") or ""), "q": str(n["notam_qcode"])[:5], "text": " ".join(n["notam_text"].upper().split())[:900], "from": when(n.get("date_effective")), "to": when(n.get("date_expire")),
                    "sched": " ".join(n["notam_schedule"].upper().split())[:200] if isinstance(n.get("notam_schedule"), str) else ""})
    return out[:80]


def when(x):
    """Seconds since 1970, or None: "2026-12-18T20:03:00Z"."""
    try:
        return datetime.datetime.strptime(str(x)[:16], "%Y-%m-%dT%H:%M").replace(tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        return None


def valid(n, at, clock=None):
    """Is it in force then? True, False, or None: at times that are written in a way nobody but a pilot can read. clock: seconds of the day in the simulator, for hours that come back every day."""
    if n["from"] and at < n["from"] or n["to"] and at > n["to"]:
        return False
    if not n["sched"] or n["sched"] in ("H24", "DAILY H24"):
        return True
    m = re.fullmatch(r"(?:(DAILY|DLY)|([A-Z]{3})(?:-([A-Z]{3}))?)?[ :]*(\d{4})-(\d{4})", n["sched"])
    if not m or m[2] and (m[2] not in DAYS or m[3] and m[3] not in DAYS):
        return None
    day, now = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).weekday(), (at if clock is None else clock) % 86400 / 60
    a, b = (int(x[:2]) * 60 + int(x[2:]) for x in (m[4], m[5]))
    if a > b and now < b:                   # it began yesterday
        day, now = (day - 1) % 7, now + 1440
    if a > b:
        b += 1440
    if m[2]:
        i, j = DAYS.index(m[2]), DAYS.index(m[3] or m[2])
        if (day - i) % 7 > (j - i) % 7:
            return False
    return a <= now < b


# ---------------------------------------------------------------- what it says
class Notice:
    """what: stand taxiway runway apron lights work. names: which ones. ends: between these two. clear: may it be shown? limit: widest wings in metres. works: somebody is digging there."""

    def __init__(self, n, what, names=(), **k):
        self.n, self.what, self.names = n, what, list(names)
        self.ends, self.clear, self.limit, self.works, self.closed = k.get("ends"), k.get("clear", False), k.get("limit"), bool(WORKS.search(n["text"])), k.get("closed", False)

    def words(self, span=0.0):
        """A sentence for the pilot, or "" if it is nothing for this aircraft."""
        one, why = len(self.names) == 1, ", because of works" if self.works and self.closed else ""
        who = series(self.names)
        if self.limit:
            if span <= self.limit or not self.names:
                return ""
            return f"{'For landing, runway' if self.what == 'runway' and self.n['text'].startswith('LDG') else 'Runway' if self.what == 'runway' else 'Taxiway'} {who} is only for wings of up to {self.limit:.0f} metres, and ours are wider."
        if self.what == "lights":
            return f"The edge lights of taxiway{'' if one else 's'} {who} are out." if self.names else ""
        if self.what == "work":
            return f"They are working on runway {who}." if self.names else ""
        if not self.closed:
            return ""
        if self.what == "apron":
            return f"Part of the apron is closed{why}."
        if not self.names:
            return f"Part of a taxiway is closed{why}." if self.what == "taxiway" else f"Some stands are closed{why}." if self.what == "stand" else ""
        part = f" between {self.ends[0]} and {self.ends[1]}" if self.ends else ""
        some = "" if self.clear or self.ends else "partly "
        if self.what == "stand" and len(self.names) > 6:
            return f"{len(self.names)} stands are closed{why}, among them {series(self.names[:3])}."
        kind = {"stand": "Stand", "taxiway": "Taxiway", "runway": "Runway"}[self.what] + ("" if one else "s")
        return f"{kind} {who} {'is' if one else 'are'} {some}closed{part}{why}."


def series(a):
    return a[0] if len(a) == 1 else ", ".join(a[:-1]) + " and " + a[-1] if a else ""


def listed(text, one):
    """The names at the beginning of this text: "P91, P92 AND P93 CLSD" -> ([P91, P92, P93], "CLSD")."""
    out, rest = [], text.strip()
    while True:
        m = re.match(rf"({one})\b(?:\s+(?:TO|THRU)\s+({one})\b)?\s*(,|/|&|\bAND\b)?\s*", rest)
        if not m:
            return out, rest
        out += span_of(m[1], m[2]) if m[2] else [m[1]]
        rest = rest[m.end():]
        if not m[3]:
            return out, rest


def span_of(a, b):
    """G31 TO G36"""
    m, k = re.fullmatch(r"([A-Z]*)(\d+)", a), re.fullmatch(r"([A-Z]*)(\d+)", b)
    if not m or not k or k[1] not in ("", m[1]) or not 0 < int(k[2]) - int(m[2]) < 40:
        return [a, b]
    return [f"{m[1]}{i}" for i in range(int(m[2]), int(k[2]) + 1)]


def understand(n):
    q, t = n["q"], re.sub(r"\b(" + "|".join(NATO) + r")\b", lambda m: NATO[m[1]], n["text"])
    t = re.sub(r"^[A-Z0-9 ,:-]{0,60}?\d{4}-\d{4}[ :,]+(?=(TWY|RWY|ACFT|STAND|PARKING|APRON))", "", t)            # the hours are written in front of it as well
    shut = q[3:] in ("LC", "HW", "AU") or bool(re.search(rf"\b{CLOSED}\b", t))
    wide = re.search(r"WING ?SPAN\D{0,40}?(\d{2})(?:[.,](\d+))? ?(M|FT)?\b", t)
    if q[3:] in ("CN", "OK", "AO"):
        return None
    if q[:3] in ("QMX", "QLY", "QLX"):
        m = re.search(r"\b(?:TWYS?|TAXIWAYS?)\s+(?:EDGE LIGHTS? )?", t)
        names, rest = listed(t[m.end():], r"(?!TO\b|OF\b|ON\b|BTN\b|CLSD\b|AND\b|NOT\b|IS\b|ARE\b|DUE\b|NOW\b)[A-Z]{1,3}(?:-?\d{1,2}[A-Z]?)?") if m else ([], t)
        names = [x.replace("-", "") for x in names if len(x) < 6]
        if q[:3] != "QMX":
            return Notice(n, "lights", names) if q[3:] in ("AS", "AU", "LC") or "U/S" in t else None
        if wide and names and not shut:
            return Notice(n, "taxiway", names, limit=metres(wide))
        if wide or not shut or re.match(r"(?:DIRECTION|INDICATION|SIGN|PANEL|LIGHT|LGT|CL |CENTRE|EDGE|STOP ?BAR)", rest):
            return None
        m = re.match(rf"(?:IS |ARE )?(?:{CLOSED} )?(?:BTN|BETWEEN)\s+(?:TWYS? |TAXIWAYS? )?([A-Z]{{1,3}}\d{{0,2}})\s+(?:AND|/|-)\s+(?:TWYS? |TAXIWAYS? )?([A-Z]{{1,3}}\d{{0,2}})\b\s*(?:(?:IS |ARE )?{CLOSED})?(.*)", rest)
        if m and len(names) == 1 and not (ONLY.search(m[3]) or re.search(r"(?:FOR|TO) (?!WIP|WORK|MAINT|REPAIR)", m[3])):
            return Notice(n, "taxiway", names, ends=(m[1], m[2]), clear=True, closed=True)
        return Notice(n, "taxiway", names, clear=bool(names) and whole(rest), closed=True)
    if q[:3] == "QMR":
        m = re.search(r"\bRWYS?\s+(\d{2}[LRC]?(?:/\d{2}[LRC]?)?)\b\s*", t)
        if not m:
            return None
        rest = t[m.end():]
        if wide and not shut:
            return Notice(n, "runway", [m[1]], limit=metres(wide))
        if wide or not shut or not re.match(rf"(?:IS |TEMPO |TEMPORARILY )?{CLOSED}\b", rest):
            return None
        return Notice(n, "runway", [m[1]], clear=whole(rest), closed=True)
    if q[:3] in ("QMP", "QST"):
        if not shut or q[3:] in ("XX", "CH", "TT") and not re.search(rf"{CLOSED}\b", t) or wide:
            return None
        m = re.search(r"\b(?:ACFT |PARKING |PRKG )?(?:STANDS?|GATES?|PSNS?|POSITIONS?)\s*(?:NR |NO |NUMBERS? )?:?\s*", t)
        names, rest = listed(t[m.end():], r"[A-Z]{0,2}\d{1,3}[A-Z]?") if m else ([], t)
        return Notice(n, "stand", names, clear=bool(names) and whole(rest), closed=True)
    if q[:3] in ("QMN", "QMK"):
        return Notice(n, "apron", closed=True) if q[3:] == "LC" or re.search(rf"\bAPRON\b[^.]*\b{CLOSED}\b", t) else None
    if q[:3] == "QFA":                      # the airport as a whole: only if somebody works on a runway
        m = re.search(r"(?:REPAIR|MAINTENANCE|WORKS?|WIP)\b[^.]{0,40}\b(?:RUNWAY|RWY)\s+(\d{2}[LRC]?(?:/\d{2}[LRC]?)?)", t)
        return Notice(n, "work", [m[1]]) if m else None
    return None


def metres(m):
    v = float(m[1] + "." + (m[2] or "0"))
    return v * 0.3048 if m[3] == "FT" else v


def whole(rest):
    """Is all of it closed, for everybody? "CLSD DUE TO WIP" yes, "CLSD TO ACFT WITH ..." and "CLSD EXC ..." no. rest: what follows the names."""
    m = re.match(rf"(?:IS |ARE |TEMPO |TEMPORARILY )?{CLOSED}\b(.*)", rest)
    return bool(m) and not ONLY.search(m[1].split(". ")[0]) and not re.match(r"\s*(?:FOR|TO)\s+(?!WIP|WORK|MAINT|REPAIR|OPERATIONAL|SAFETY|CONSTRUCTION)", m[1])


RANK = {"runway": 0, "work": 1, "taxiway": 2, "stand": 3, "apron": 4, "lights": 5}


def notes(rows, span, at, clock=None, most=3):
    """What dispatch says about one airport, in up to so many sentences: the runway first. "" if there is nothing worth it."""
    out = {}
    for n in rows or ():
        k = understand(n)
        if not k or valid(n, at, clock) is False:
            continue
        w = k.words(span)
        if w and valid(n, at, clock) is None:
            w = w[:-1] + ", at certain hours."
        if w:
            out.setdefault(w, (0 if k.limit else 1, RANK[k.what], not k.names))
    return " ".join(sorted(out, key=out.get)[:most])


# ---------------------------------------------------------------- where it is
def stand_of(ap, name):
    """Stands with that name: "P91" is Parking 91, "B7" Gate B 7, "91" any 91. Only if there is just one."""
    m = re.fullmatch(r"([A-Z]*)(\d+)([A-Z]?)", name)
    if not m:
        return None
    hits = []
    for s in ap.stands:
        if s.type in (12, 13):
            continue
        q = re.fullmatch(r"(.*?)\s*(\d+)\s*([A-Z]?)", s.name.upper())
        if not q or int(q[2]) != int(m[2]) or q[3] != m[3]:
            continue
        word = q[1].split()
        letter = word[-1] if word and len(word[-1]) <= 2 else ""
        if m[1] == letter or not letter and m[1] == "P" and word[:1] == ["PARKING"] or not m[1]:          # "G1" may be anywhere: at TFFF it is not Gate 1
            hits.append(s)
    return hits[0] if len(hits) == 1 else None


def pieces(ap, name):
    return [(a, b, w) for a, b, kind, w, nm in ap.lines if nm and nm.upper().replace("-", "") == name]


def ends_of(ap, name, between=None):
    """[(where, direction outwards, width)]: where the closed taxiway begins and ends, or None if the airport's data do not know it well enough."""
    mine = pieces(ap, name)
    if not mine:
        return None
    key = lambda p: (round(p[0]), round(p[1]))
    net, at = {}, {}
    for a, b, w in mine:
        for p, q in ((a, b), (b, a)):
            net.setdefault(key(p), []).append((key(q), geo.dist(p, q), w or 23.0))
            at[key(p)] = p
    if between:                             # the way along it from the one to the other
        side = []
        for other in between:
            far = [p for a, b, _ in pieces(ap, other) for p in (a, b)]
            hit = min(((geo.dist(at[k], p), k) for k in at for p in far), default=(9e9, None))
            if hit[0] > 40.0:
                return None
            side.append(hit[1])
        a, z = side
        best, back, todo = {a: 0.0}, {}, [a]
        while todo:
            u = min(todo, key=best.get)
            todo.remove(u)
            for v, d, _ in net[u]:
                if best[u] + d < best.get(v, 9e9):
                    best[v], back[v] = best[u] + d, u
                    todo.append(v)
        if a == z or z not in best or best[z] < 60.0:
            return None
        way = [z]
        while way[-1] != a:
            way.append(back[way[-1]])
        p = geo.Path([at[k] for k in way])
        w = net[a][0][2]
        return [(p.at(30.0), geo.heading(p.at(30.0), p.at(0.0)), w), (p.at(p.length - 30.0), geo.heading(p.at(p.length - 30.0), p.at(p.length)), w)] if p.length > 90.0 else None
    if sum(geo.dist(a, b) for a, b, _ in mine) < 60.0:
        return None
    out = []
    for k, to in net.items():
        if len({v for v, *_ in to}) != 1:
            continue
        v, d, w = to[0]                     # an end: a little way in from there
        was, u, left = k, v, 25.0
        while d < left and len({x for x, *_ in net[u] if x != was}) == 1:
            left -= d
            nxt = next(x for x in net[u] if x[0] != was)
            was, u, d = u, nxt[0], nxt[1]
        p = geo.lerp(at[was], at[u], min(0.9, left / max(1.0, d)))
        out.append((p, geo.heading(at[u], at[was]), w))
    return out if 1 <= len(out) <= 6 else None


class Closed:
    """What the NOTAMs close at the airport where the aircraft is: put down when it comes near, taken away before it touches anything. It is nothing but looks: nobody is stopped by it."""

    def __init__(self, engine):
        self.e, self.rows, self.key, self.sites, self.next, self.off = engine, [], None, [], 0.0, None

    def give(self, icao, rows):
        """The NOTAMs of this airport. Nothing: none, or the user does not want them."""
        key = (icao, tuple(n["id"] for n in rows))
        if key != self.key:
            self.clear_all()
            self.key, self.rows, self.next, self.off = key, rows, 0.0, None

    def tick(self, dt, at=None):
        e = self.e
        if not self.rows and not self.sites:
            return
        if not e.ac or not e.airport or e.wild or e.frame is None or e.airport.icao != self.key[0]:
            for s in self.sites:
                self.drop(s)
            self.sites = []
            return
        self.next -= dt
        if self.next <= 0.0:
            self.next = 5.0
            self.look(time.time() if at is None else at)
        for s in self.sites:
            if s["objects"] and geo.dist(s["pos"], e.pos) < s["far"] + 160.0 and self.touched(s):
                self.drop(s)
                s["done"] = True            # and it stays away
                e.note(f"{s['what']} is closed, but they let you through")

    def touched(self, s):
        e = self.e
        if not e.ac["ground"]:
            return s["runway"] and e.ac.get("agl", 1e9) < 500 and s["strip"] and abs(s["strip"].local(e.pos)[1]) < 80.0
        return any(e.craft.clearance(e.l(o.pos)) < LEAVE for o in s["objects"] if geo.dist(o.pos, e.pos) < 120.0 and not o.title.endswith("Works X"))

    def look(self, at):
        """Which of them are in force, and near enough."""
        import strangers
        e = self.e
        if self.off:
            return
        if not self.sites:
            for n in self.rows:
                k = understand(n)
                if k and k.closed and k.clear and len(self.sites) < MANY:
                    self.sites += self.places(k)[:MANY - len(self.sites)]
        for s in self.sites:
            far = geo.dist(s["pos"], e.pos)
            ok = not s["done"] and valid(s["n"], at, e.ac.get("zulu")) is True and far < NEAR + s["far"]
            if s["objects"] and not ok:
                self.drop(s)
            elif ok and not s["objects"]:
                if any(geo.dist(q, p) < half + 25.0 for q, half in strangers.real(e) for p in s["spots"]) or any(geo.dist(u.pos, p) < 16.0 for u in e.everybody() for p in s["spots"]):
                    continue                # somebody real uses it: they know better
                s["objects"] = s["make"]()
                if self.touched(s) or s["runway"] and e.airport.on_runway(e.pos) in s["ways"]:
                    s["objects"], s["done"] = [], True
                else:
                    log.info("closed by NOTAM %s: %s, %d things", s["n"]["id"], s["what"], len(s["objects"]))

    def drop(self, s):
        for o in s["objects"]:
            o.dead = True
        s["objects"] = []

    # ------------------------------------------------ what stands there
    def places(self, k):
        ap, out = self.e.airport, []
        if k.what == "stand":
            for name in k.names:
                s = stand_of(ap, name)
                if s:
                    out.append(self.site(k, "Stand " + name, s.pos, [s.pos], lambda s=s: self.stand(s, k.works), far=s.radius))
        elif k.what == "runway":
            r = ap.runway(k.names[0].split("/")[0])
            if r:
                ways = [q for q in ap.runways if ap.strip_name(q) == ap.strip_name(r)]
                mid = geo.step(r.threshold, r.heading, r.length / 2)
                out.append(self.site(k, "Runway " + k.names[0], mid, [geo.step(r.threshold, r.heading, x) for x in range(0, int(r.length), 60)], lambda: self.runway(ways, k.works, mid, r), far=r.length / 2, runway=True, strip=r, ways=ways))
        elif k.what == "taxiway":
            for name in k.names:
                ends = ends_of(ap, name, k.ends)
                if ends and not any(ap.on_runway(p, 30.0) for p, *_ in ends):
                    mid = ends[0][0]
                    out.append(self.site(k, "Taxiway " + name, mid, [p for p, *_ in ends], lambda ends=ends: self.taxiway(ends), far=max(geo.dist(mid, p) for p, *_ in ends)))
        return out

    @staticmethod
    def site(k, what, pos, spots, make, far=0.0, runway=False, strip=None, ways=()):
        return {"n": k.n, "what": what, "pos": pos, "spots": spots, "make": make, "far": far, "runway": runway, "strip": strip, "ways": ways, "objects": [], "done": False}

    @staticmethod
    def put(title, at, hdg, f, r, turn=0.0, state=0.0):
        return Obj(title, geo.to_world(at, hdg, f, r), (hdg + turn) % 360, 0.0, state)

    def digging(self, at, hdg):
        """Somebody works there: the same things as at a building site, but nobody drives."""
        put = lambda *a: self.put(*a[:1], at, hdg, *a[1:])
        out = [put("MX Works Dirt", 0.0, 0.0, 40.0, 100.0), put("MX Works Heap", 6.5, 6.5, 100.0, 100.0), put("MX Works Excavator", 6.6, -1.0, 180.0, 1.0), put("MX Road Worker", -3.0, -3.4, 60.0, 3.0), put("MX Road Worker", -1.5, 5.0, 250.0, 0.0)]
        if self.e.ac and self.e.ac.get("night"):
            out.append(put("MX Works Light", -7.5, 6.5, 200.0))
        return out

    def stand(self, s, works):
        back = -max(8.0, min(24.0, s.radius))           # behind it: from there an aircraft would come
        n = max(2, min(5, int(s.radius / 4)))
        out = [self.put("MX Works Barrier", s.pos, s.heading, back, 3.0 * (i - (n - 1) / 2)) for i in range(n)]
        out += [self.put("MX Works Cone", s.pos, s.heading, back, x * (1.5 * n + 1.4)) for x in (-1, 1)]
        return out + (self.digging(s.pos, s.heading) if works and s.radius > 11.0 else [])

    def taxiway(self, ends):
        out = []
        for p, h, w in ends:
            n = max(3, min(9, round(w / 3.0)))
            out += [self.put("MX Works Barrier", p, h, 0.0, 3.0 * (i - (n - 1) / 2)) for i in range(n)] + [self.put("MX Works Cone", p, h, 2.0, x * (1.5 * n + 0.8)) for x in (-1, 1)]
        return out

    def runway(self, ways, works, mid, r):
        out = [self.put("MX Works Cross", q.threshold, q.heading, 45.0, 0.0, 180.0) for q in ways]
        if ways:
            out += [self.put("MX Works X", ways[0].threshold, ways[0].heading, a, 0.0) for a in roadworks.marks(self.e, ways[0], [(ways[0].length / 2, 60.0)] if works else [])]
        return out + (self.digging(mid, r.heading) if works else [])

    # ------------------------------------------------ for the others
    def objects(self):
        return [o for s in self.sites for o in s["objects"] if not o.dead]

    def discs(self):
        """What our own vehicles have to drive around. A row of barriers is no wall for them: they go past its end."""
        return [(o.pos, 9.0 if o.title.endswith(("Dirt", "Heap")) else 6.0 if o.title.endswith("Cross") else 4.0 if o.title.endswith("Excavator") else 1.6) for o in self.objects() if not o.title.endswith(("Cone", "Worker", "Works X"))]

    def clear_all(self):
        """Everything away, and it stays away at this airport."""
        for s in self.sites:
            self.drop(s)
        self.sites, self.off = [], True

    def snapshot(self):
        return [{"x": round(p[0]), "y": round(p[1])} for s in self.sites if s["objects"] for p in ([s["pos"]] if s["runway"] else s["spots"])]


def samples():
    """Sentences as they are said, for make_speech.py."""
    n = {"text": "WIP", "q": "QMXLC", "id": ""}
    out = [Notice(n, w, k, closed=True, clear=c).words() for w, k in (("stand", ["P91"]), ("stand", ["P91", "P92"]), ("taxiway", ["B"]), ("taxiway", ["B", "C4"]), ("runway", ["06/24"]), ("taxiway", []), ("stand", []), ("apron", [])) for c in (True, False)]
    out += [Notice(n, "taxiway", ["B"], ends=("B3", "B5"), closed=True).words(), Notice(n, "stand", [f"G{i}" for i in range(8)], closed=True).words(), Notice(n, "work", ["06/24"]).words(),
            Notice(n, "lights", ["E4"]).words(), Notice(n, "lights", ["E4", "W4"]).words(), Notice(n, "taxiway", ["W1"], limit=36).words(60), Notice(n, "runway", ["20"], limit=36).words(60)]
    return out + [x[:-1] + ", at certain hours." for x in out[:3]]
