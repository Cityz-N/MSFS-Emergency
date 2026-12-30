"""The latest SimBrief flight plan of the user, read from SimBrief's public address for it (no key, no sign-in: only the user name
or pilot ID that the user typed in the settings). Nothing is sent anywhere else, and nothing is changed at SimBrief."""
import json
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import notams

log = logging.getLogger("simbrief")
URL = "https://www.simbrief.com/api/xml.fetcher.php?{}={}&json=1"
FREIGHTER = re.compile(r"(?i)(\bfreighter\b|\bcargo\b|\b(BCF|BDSF|SF|ERF|LRF|PCF|P2F|F)\b|\d+(?:BC|BDS|S|ER|LR|PC|P2)?F\b)")


def first(x):
    return x[0] if isinstance(x, list) and x else x


def get(d, *keys):
    for k in keys:
        d = first(d)
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    d = first(d)
    return None if d in ("", {}, None) else d


def num(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def place(d, key):
    code, lat, lon = get(d, key, "icao_code"), get(d, key, "pos_lat"), get(d, key, "pos_long")
    if not code:
        return None, None
    return str(code).upper(), (num(lat), num(lon)) if lat is not None and lon is not None else None


def parse(d):
    """The parts that the events use, from SimBrief's answer (json=1, or the newer json=v2)."""
    if not isinstance(d, dict) or get(d, "fetch", "status") not in (None, "Success"):
        raise ValueError(str(get(d, "fetch", "status") or "no flight plan"))
    origin, opos = place(d, "origin")
    dest, dpos = place(d, "destination")
    if not origin or not dest:
        raise ValueError("no flight plan")
    alt, apos = place(d, "alternate")
    kg = 1.0 if str(get(d, "params", "units") or "kgs").lower().startswith("kg") else 0.4536
    raw_pax = get(d, "weights", "pax_count")
    if raw_pax in (None, ""):
        raw_pax = get(d, "general", "passengers")
    pax = int(num(raw_pax))
    cargo = num(get(d, "weights", "cargo")) * kg
    name = " ".join(str(x) for x in (get(d, "aircraft", "name"), get(d, "aircraft", "icaocode")) if x)
    airline, number = get(d, "general", "icao_airline") or "", get(d, "general", "flight_number") or ""
    fixes = d.get("navlog")                                 # "get" would take only the first of a list
    fixes = fixes.get("fix") if isinstance(fixes, dict) else fixes
    route = [(round(num(q.get("pos_lat")), 3), round(num(q.get("pos_long")), 3)) for q in (fixes if isinstance(fixes, list) else []) if isinstance(q, dict) and q.get("pos_lat") and q.get("pos_long")]
    return {
        "route_pos": route[:400],
        "dest_metar": str(get(d, "destination", "metar") or get(d, "weather", "dest_metar") or "")[:300],
        "origin": origin, "origin_pos": opos, "dest": dest, "dest_pos": dpos, "alt": alt, "alt_pos": apos,
        "pax": pax, "pax_known": raw_pax not in (None, ""), "cargo_kg": round(cargo), "freighter": pax == 0 and (cargo > 0 or bool(FREIGHTER.search(name))),
        "type": str(get(d, "aircraft", "icaocode") or ""), "aircraft": name, "callsign": f"{airline}{number}" if airline else str(number),
        "level": int(num(get(d, "general", "initial_altitude"))) // 100, "minutes": round(num(get(d, "times", "est_time_enroute")) / 60),
        "route": str(get(d, "general", "route") or "")[:400], "made": int(num(get(d, "params", "time_generated"))),
        "notams": {str(first(d[k]).get("icao_code") or "").upper(): notams.take(first(d[k]).get("notam") or []) for k in ("destination", "origin") if isinstance(first(d.get(k)), dict)},
    }


class SimBrief:
    """Fetches the plan in the background: when asked, and every 15 minutes while the user name is set."""
    EVERY = 900

    def __init__(self, user=""):
        self.user, self.plan, self.error, self.when, self.busy = user.strip(), None, "", 0.0, False

    def due(self):
        return bool(self.user) and not self.busy and time.time() - self.when > (self.EVERY if not self.error else 120)

    def fetch(self, wait=False):
        if not self.user or self.busy:
            return
        self.busy = True
        t = threading.Thread(target=self._fetch, args=(self.user,), daemon=True)
        t.start()
        if wait:
            t.join(20)

    def _fetch(self, user):
        try:
            key = "userid" if user.isdigit() else "username"
            req = urllib.request.Request(URL.format(key, urllib.parse.quote(user)), headers={"User-Agent": "flight-events-companion"})
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    data = json.loads(r.read().decode("utf-8", "replace"))
            except urllib.error.HTTPError as ex:      # 400: unknown user, or no plan yet
                raise ValueError("SimBrief does not know this user name or pilot ID, or there is no flight plan yet") from ex
            plan = parse(data)
            if user == self.user:
                self.plan, self.error = plan, ""
                log.info("SimBrief plan %s-%s, %d passengers, %d kg cargo", plan["origin"], plan["dest"], plan["pax"], plan["cargo_kg"])
        except ValueError as ex:
            self.error = str(ex)
        except Exception as ex:
            self.error = f"SimBrief could not be reached ({type(ex).__name__})"
            log.info("simbrief: %s", ex)
        finally:
            self.when, self.busy = time.time(), False

    def set_user(self, user):
        user = str(user or "").strip()[:60]
        if user != self.user:
            self.user, self.plan, self.error, self.when = user, None, "", 0.0

    def snapshot(self):
        p = self.plan
        return {"user": self.user, "busy": self.busy, "error": self.error, "when": self.when,
                "plan": {k: p[k] for k in ("origin", "dest", "alt", "pax", "cargo_kg", "freighter", "type", "aircraft", "callsign", "level", "minutes", "made")} if p else None}
