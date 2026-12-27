"""What the weather is like, in the few words that the stories use: ice snow rain wind fog storm warm.

At the aircraft: from the simulator itself. At the destination, and for thunderstorms: from the airport's public weather report (METAR),
taken from SimBrief's flight plan or asked for at aviationweather.gov by airport code. Nothing else is sent, and it can be switched off."""
import logging
import re
import threading
import time
import urllib.request

log = logging.getLogger("weather")
URL = "https://aviationweather.gov/api/data/metar?format=raw&ids="


def words(temp=None, wind=0.0, vis=None, rain=False, snow=False, icy=False, storm=False):
    out = {"storm"} if storm else set()
    if temp is not None:
        out |= {"ice"} if temp <= 3 else {"warm"} if temp >= 18 else set()
    out |= {k for k, v in (("ice", icy), ("snow", snow), ("rain", rain), ("wind", wind >= 25), ("fog", vis is not None and vis < 1500)) if v}
    return out


def metar(text):
    """The same words from a METAR, or None if it cannot be read."""
    r = read(text)
    return r and r[0]


def read(text):
    """(words, numbers) from a METAR, or None. Numbers: temp, wind, gust in knots, dir, vis in metres, base of the clouds in feet, miles: the airport counts in miles. Only what is in there."""
    text = " ".join(str(text or "").upper().replace("=", " ").split())
    text = re.split(r" (?:RMK|TEMPO|BECMG|NOSIG)\b", text)[0]
    t = re.search(r" (M?\d\d)/(?:M?\d\d|//)?(?= |$)", text)
    w = re.search(r" (?:\d{3}|VRB|///)P?(\d{2,3})(?:G(\d{2,3}))?(KT|MPS)", text)
    if not t and not w:
        return None
    temp = int(t.group(1).replace("M", "-")) if t else None
    wind = max(int(w.group(1)), int(w.group(2) or 0)) * (1.94 if w.group(3) == "MPS" else 1) if w else 0
    vis = None
    m = re.search(r" (\d{4})(?:NDV)?(?= |$)", text[text.find(w.group(0)) + len(w.group(0)):] if w else text)
    us = re.search(r" (M|P)?(?:(\d+) )?(\d+)(?:/(\d+))?SM", text)
    if us:
        vis = (int(us.group(2) or 0) + int(us.group(3)) / int(us.group(4) or 1)) * 1609
    elif m:
        vis = int(m.group(1))
    clouds = [int(x) * 100 for x in re.findall(r" (?:BKN|OVC|VV)(\d{3})", text)]
    k = 1.94 if w and w.group(3) == "MPS" else 1
    d = re.search(r" (\d{3})P?\d{2,3}(?:G\d{2,3})?(?:KT|MPS)", text)
    numbers = {"temp": temp, "wind": round(int(w.group(1)) * k) if w else None, "gust": round(int(w.group(2)) * k) if w and w.group(2) else None, "dir": int(d.group(1)) if d else None,
               "vis": 10000 if "CAVOK" in text else round(vis) if vis is not None else None, "base": min(clouds) if clouds else None, "miles": bool(us)}
    now = re.findall(r" ([+-]?(?:MI|BC|PR|DR|BL|SH|TS|FZ)*(?:DZ|RA|SN|SG|PL|GR|GS|IC|UP|TS)+)(?= |$)", text)          # not "in the vicinity", not "recently"
    now = " ".join(now)
    return words(temp, wind, vis, rain="RA" in now, snow="SN" in now or "SG" in now, icy="FZ" in now, storm="TS" in now), numbers


class Reports:
    """METARs by airport code, fetched in the background and kept for 20 minutes."""

    def __init__(self):
        self.on, self.got, self.busy = True, {}, False
        self.numbers = {}                       # airport -> what read() has found, for reports of other crews

    def give(self, icao, text):
        """One that came with the flight plan: used until there is a newer one."""
        r = read(text) if icao and icao not in self.got else None
        if r:
            self.got[icao], self.numbers[icao] = (0.0, r[0]), r[1]

    def ask(self, icao):
        """The words for an airport, or None as long as nothing is known."""
        if not icao or not re.fullmatch(r"[A-Z][A-Z0-9]{3}", icao):
            return None
        when, w = self.got.get(icao, (0.0, None))
        if self.on and not self.busy and time.time() - when > 1200:
            self.busy = True
            self.got[icao] = (time.time() - 900, w)         # no answer: again in five minutes
            threading.Thread(target=self._fetch, args=(icao,), daemon=True).start()
        return w

    def _fetch(self, icao):
        try:
            with urllib.request.urlopen(urllib.request.Request(URL + icao, headers={"User-Agent": "flight-events-companion"}), timeout=12) as r:
                w = read(r.read(4000).decode("ascii", "ignore").strip().split("\n")[0])
            if w is not None:
                self.got[icao], self.numbers[icao] = (time.time(), w[0]), w[1]
        except Exception as ex:
            log.info("no weather report: %s", type(ex).__name__)
        finally:
            self.busy = False
