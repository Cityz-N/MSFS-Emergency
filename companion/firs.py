"""Which flight information region is where, for closed airspaces (user, 2026-12-29: "make sure you know the boundaries of FIRs").

With Little Navmap installed, the real outlines are read from the file with the airspaces that it brings along (Navigraph): only read on this PC, never copied into the mod. Without it: the region whose middle
is nearest, from the table below. That is rough at the edges, but always a neighbour and never one on the other side of the world."""
from __future__ import annotations

import logging
import math
import os
import sqlite3
import struct
from pathlib import Path

log = logging.getLogger("firs")
STEP, SOON, FAR = 15.0, 60.0, 1000.0            # nautical miles: from point to point along the way; nothing closer than that closes ahead; how far to look without a destination
NEAREST = 900.0                                 # the table: farther from any middle nobody knows

# name: roughly its middle
MIDDLE = """Accra 6.5 0; Addis Ababa 9 40; Aktobe 49 57; Albuquerque 34 -107; Algiers 29 3; Almaty 45 77; Amazonica -5 -61; Amman 31 37; Amsterdam 52.8 5; Anchorage 63 -152; Anchorage Arctic 74 -155; Anchorage Oceanic 54 -165;
Ankara 39 35; Antananarivo -19 47; Antofagasta -24 -71; Ashgabat 38 59; Asmara 16 39; Astana 51 70; Asuncion -23 -58; Athens 38 24; Atlanta 34 -84; Atlantico -15 -25; Auckland Oceanic -35 -165; Baghdad 33 44; Bahrain 26.6 50.5;
Baku 40.5 49; Bangkok 13.5 101; Barcelona 40.5 2; Barranquilla 9.5 -75; Beijing 40 114; Beira -18 37; Beirut 34 35; Belgrade 44 20.5; Bishkek 42.5 75; Bodo Oceanic 73 5; Bogota 4 -73; Bordeaux 45 -0.5; Boston 43.5 -71;
Brasilia -16 -47; Bratislava 48.7 19.5; Brazzaville 2 17; Bremen 53.3 10; Brest 47.8 -4; Brindisi 39.5 18; Brisbane -20 147; Brussels 50.7 4.7; Bucharest 45.5 25; Budapest 47.2 19.3; Bujumbura -3.4 30; Cairo 27 30; Canaries 27 -15;
Cape Town -33 20; Casablanca 32 -7; Cayenne 5 -48; Central American 14 -87; Chennai 12 81; Chicago 42 -90; Chisinau 47 28.7; Cleveland 41 -81.5; Colombo 3 84; Comodoro Rivadavia -46 -67; Copenhagen 56 10.5; Cordoba -30 -64;
Curacao 13.5 -69; Curitiba -26 -51; Dakar 14 -10; Dakar Oceanic 9 -27; Damascus 35 38.5; Dar-es-Salaam -6.5 36; Delhi 28.5 76; Denver 40 -106; Dhaka 23.7 90.5; Dnipro 48 35; Doha 25.5 51.4; Dushanbe 38.7 70; Edmonton 60 -115;
Emirates 24.4 54.5; Entebbe 1.3 32.5; Ezeiza -37 -60; Fort Worth 33 -99; Fukuoka 35 140; Gaborone -22 24; Gander Domestic 51 -57; Gander Oceanic 52 -42; Georgetown 5 -59; Guangzhou 24 112; Guayaquil -1.5 -80; Guwahati 26 93;
Hanoi 20 106; Harare -19 30; Havana 22 -79.5; Helsinki 63 26; Ho Chi Minh 12 109; Hong Kong 20.5 114.5; Honiara -9 161; Houston 30 -94; Houston Oceanic 26 -92; Incheon 36 127; Indianapolis 39 -85; Irkutsk 56 105;
Isla de Pascua -27 -110; Istanbul 40.5 28.5; Jacksonville 30 -81.5; Jakarta -4 105; Jeddah 24 44; Johannesburg -26 28; Johannesburg Oceanic -45 20; Juba 7.5 30; Kabul 34 66; Kaliningrad 54.8 20.8; Kano 9 7; Kansas City 38 -95;
Karachi 27 66; Kathmandu 28 84; Khabarovsk 50 135; Khartoum 16 30; Kigali -2 30; Kingston 17.5 -77; Kinshasa -3 23; Kolkata 22 87; Kota Kinabalu 5 115; Krasnoyarsk 65 95; Kuala Lumpur 5 101; Kunming 25.5 101; Kuwait 29.3 47.8;
Kyiv 50 31; La Paz -17 -65; Lahore 32 72.5; Langen 50.3 8.5; Lanzhou 36 101; Lilongwe -13.5 34; Lima -10 -77; Lisbon 39 -10; Ljubljana 46.1 14.7; London 52 -1; Los Angeles 35 -118; Luanda -12 15; Lusaka -14 28; Lviv 49.3 25;
Madrid 40.5 -5; Magadan 64 155; Maiquetia 8 -66; Male 2 73; Malta 34.5 16; Manila 13 123; Marseille 43.8 5.5; Mauritius -20 62; Mazatlan 24 -106; Mazatlan Oceanic 16 -112; Melbourne -33 135; Memphis 35 -90; Mendoza -34 -68;
Merida 19 -90; Mexico 20 -101; Miami 26.5 -80.5; Miami Oceanic 23 -72; Milan 45.3 9.5; Minneapolis 46 -96; Minsk 53.6 28; Mogadishu 4 48; Moncton 46.5 -65; Monterrey 26 -100; Montevideo -34 -55; Montreal 51 -73; Moscow 56 38;
Mumbai 17 70; Munich 48.7 11.8; Muscat 21 59; N'Djamena 14 18; Nadi -18 175; Nairobi 0.5 38; Nassau 25 -77; Nauru -0.5 167; New York 41.5 -75.5; New York Oceanic 32 -58; New Zealand -41 174; Niamey 17 5; Nicosia 34.7 33;
Novosibirsk 57 82; Nuuk 68 -42; Oakland 39 -121; Oakland Oceanic 25 -160; Odesa 46.3 31; Osh 40.5 73; Panama 8 -80; Paramaribo 5 -55.5; Paris 48.7 2.5; Phnom Penh 12.5 105; Piarco 13 -52; Polaris 64 13; Port Moresby -6 146;
Port-au-Prince 19 -73; Prague 49.8 15.3; Pristina 42.5 21; Puerto Montt -42 -74; Punta Arenas -52 -73; Pyongyang 40 127; Recife -9 -38; Reims 48.8 5; Resistencia -26 -59; Reykjavik 66 -18; Riga 57 24.5; Roberts 7.5 -10;
Rome 42 11.5; Rostov-na-Donu 46 42; Sal Oceanic 16 -25; Salt Lake City 43 -112; Samara 54 51; Samarkand 39.7 66; San Juan Oceanic 19 -65; Sanaa 14 48; Santa Maria Oceanic 36 -30; Santiago -33 -73; Santo Domingo 18 -70;
Sanya 18 110; Sarajevo 44.2 17.8; Scottish 57 -4; Seattle 46 -121; Seychelles -6 55; Shanghai 31 119; Shannon 53 -9; Shanwick Oceanic 53 -22; Shenyang 44 125; Shymkent 43 68; Simferopol 44.5 34; Singapore 2 106; Skopje 41.6 21.7;
Sofia 42.7 25.3; St Petersburg 63 35; Sweden 62 16; Switzerland 46.8 8.2; Tahiti Oceanic -18 -145; Taipei 24 121; Tallinn 58.8 25; Tashkent 41 65; Tbilisi 42 43.5; Tehran 33 54; Tel Aviv 31.5 34.7; Tirana 41 19.8; Toronto 47 -81;
Tripoli 28 17; Tunis 34.5 10; Turkmenabat 39 63; Turkmenbashi 40 54; Tyumen 63 70; Ujung Pandang -4 125; Ulaanbaatar 47 104; Urumqi 43 85; Vancouver 53 -125; Vienna 47.6 14; Vientiane 18.5 103; Vilnius 55.3 24; Warsaw 52 19.3;
Washington 38 -77; Windhoek -22 15; Winnipeg 53 -96; Wuhan 29.5 113; Yakutsk 65 128; Yangon 17 95; Yekaterinburg 57 61; Yerevan 40.2 45; Zagreb 45 16; Bahrain Oceanic 27.5 50.5; Dashoguz 41.5 59"""


def table():
    out = {}
    for row in MIDDLE.replace("\n", " ").split(";"):
        name, lat, lon = row.strip().rsplit(" ", 2)
        out[name] = float(lat), float(lon)
    return out


TABLE = table()
NAMES = list(TABLE)
SAME = {k.upper(): k for k in NAMES} | {"FT WORTH": "Fort Worth", "SIMFEROPOL'": "Simferopol", "DAR-ES-SALAAM": "Dar-es-Salaam", "HONOLULU CONTROL FACILITY": "Oakland Oceanic"}


def nm(a, b):
    """Nautical miles between two places."""
    p, q = math.radians(a[0]), math.radians(b[0])
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 6880.13 * math.asin(min(1.0, math.sqrt(h)))


def between(a, b, k):
    """The place at that part of the shortest way."""
    v = [(math.cos(math.radians(p[0])) * math.cos(math.radians(p[1])), math.cos(math.radians(p[0])) * math.sin(math.radians(p[1])), math.sin(math.radians(p[0]))) for p in (a, b)]
    w = math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(*v)))))
    if w < 1e-6:
        return a
    s, t = math.sin((1 - k) * w) / math.sin(w), math.sin(k * w) / math.sin(w)
    x, y, z = (s * p + t * q for p, q in zip(*v))
    return math.degrees(math.atan2(z, math.hypot(x, y))), math.degrees(math.atan2(y, x))


def outlines():
    """[(name, (west, east, south, north), [(longitude, latitude)])] out of Little Navmap's file, or []."""
    f = Path(os.path.expandvars(r"%APPDATA%\ABarthel\little_navmap_db\little_navmap_navigraph.sqlite"))
    if not f.exists():
        return []
    out = []
    try:
        con = sqlite3.connect("file:" + str(f).replace("\\", "/") + "?mode=ro", uri=True)
        try:
            for name, w, e, s, n, g in con.execute("select name,min_lonx,max_lonx,min_laty,max_laty,geometry from boundary where type='FIR'"):
                key = str(name or "").upper().replace(" FIR", "").strip()
                many = struct.unpack(">I", g[:4])[0] if g and len(g) > 28 else 0
                if key in ("", "NO") or not 3 <= many <= (len(g) - 4) // 8:
                    continue
                q = struct.unpack(f">{2 * many}f", g[4:4 + 8 * many])
                out.append((SAME.get(key, key.title()), (w, e, s, n), list(zip(q[::2], q[1::2]))))
        finally:
            con.close()
    except (sqlite3.Error, struct.error, OSError) as ex:
        log.info("no outlines of the regions: %r", ex)
        return []
    return out


def inside(lon, lat, ring):
    hit, (x0, y0) = False, ring[-1]
    for x, y in ring:
        if (y > lat) != (y0 > lat) and lon < (x0 - x) * (lat - y) / (y0 - y) + x:
            hit = not hit
        x0, y0 = x, y
    return hit


class Firs:
    def __init__(self, rows=None):
        self._rows, self.kept = rows, {}

    @property
    def rows(self):
        if self._rows is None:
            self._rows = outlines()
            log.info("regions: %s", f"{len(self._rows)} outlines of Little Navmap" if self._rows else "the table")
        return self._rows

    def at(self, lat, lon):
        """The name of the region there, or ""."""
        key = round(lat, 1), round(lon, 1)
        if key not in self.kept:
            if len(self.kept) > 6000:
                self.kept.clear()
            self.kept[key] = self.find(lat, lon)
        return self.kept[key]

    def find(self, lat, lon):
        lon = (lon + 180.0) % 360.0 - 180.0
        hits = [(e - w, name) for name, (w, e, s, n), ring in self.rows if s <= lat <= n and w <= lon <= e and e - w < 300.0 and inside(lon, lat, ring)]
        if hits:
            return min(hits)[1]                 # where two are on top of each other: the smaller one
        d, name = min((nm((lat, lon), q), name) for name, q in TABLE.items())
        return name if d < NEAREST else ""

    def along(self, points):
        """[(region, nautical miles until it begins)] on a way, in the order in which they come."""
        out, gone = [], 0.0
        for a, b in zip(points, points[1:]):
            long = nm(a, b)
            for i in range(int(long / STEP) + 1):
                name = self.at(*between(a, b, i * STEP / long if long else 0.0))
                if name and (not out or out[-1][0] != name):
                    out.append((name, gone + i * STEP))
            gone += long
        if points:
            name = self.at(*points[-1])
            if name and (not out or out[-1][0] != name):
                out.append((name, gone))
        return out

    def way(self, ac, plan):
        """What is still ahead: along the route of SimBrief, else straight to the destination, else straight on."""
        if not ac or ac.get("lat") is None:
            return []
        here, plan = (ac["lat"], ac["lon"]), plan or {}
        to, route = plan.get("dest_pos"), [tuple(p) for p in plan.get("route_pos") or ()]
        if to and route:
            i = min(range(len(route)), key=lambda k: nm(here, route[k]))
            if nm(here, route[i]) < 250.0:
                rest = [p for p in route[i:] if nm(p, to) < nm(here, to) + 30.0]
                return [here, *rest, tuple(to)]
        if to:
            return [here, tuple(to)]
        h, d = math.radians(ac.get("hdg") or 0.0), FAR / 60.0
        lat = max(-80.0, min(80.0, here[0] + d * math.cos(h)))
        return [here, (lat, here[1] + d * math.sin(h) / max(0.2, math.cos(math.radians(here[0]))))]

    def ahead(self, ac, plan):
        """The regions that he still has to cross: not the one he is in, not the one of the destination, and none that he has reached before anybody could act on it."""
        way = self.along(self.way(ac, plan))
        last = self.at(*plan["dest_pos"]) if plan and plan.get("dest_pos") else ""
        now = way[0][0] if way else ""
        return [name for name, d in way[1:] if d > SOON and name not in (now, last)]


_shared = None


def shared():
    global _shared
    _shared = _shared or Firs()
    return _shared
