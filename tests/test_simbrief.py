"""SimBrief's flight plan, read offline from made-up answers shaped like SimBrief's own, and what the events make of it.
    python -X utf8 tests/test_simbrief.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "companion"))
import events  # noqa: E402
import simbrief  # noqa: E402

FAILS = []


def check(ok, text):
    print(("  ok    " if ok else "  FAIL  ") + text)
    if not ok:
        FAILS.append(text)


def ofp(pax="174", cargo="3120", units="kgs", name="A320-200", alt=None):
    return {"fetch": {"status": "Success"}, "params": {"units": units, "time_generated": "1766300000"},
            "general": {"icao_airline": "AFR", "flight_number": "1234", "initial_altitude": "36000", "route": "LGL5W LGL UN491 BIBAX", "passengers": pax},
            "origin": {"icao_code": "LFPG", "pos_lat": "49.009722", "pos_long": "2.547778"},
            "destination": {"icao_code": "EGLL", "pos_lat": "51.4775", "pos_long": "-0.461389"},
            "alternate": alt if alt is not None else {"icao_code": "EGKK", "pos_lat": "51.148056", "pos_long": "-0.190278"},
            "aircraft": {"icaocode": "A320", "name": name}, "weights": {"pax_count": pax, "cargo": cargo}, "times": {"est_time_enroute": "4140"}}


p = simbrief.parse(ofp())
check(p["origin"] == "LFPG" and p["dest"] == "EGLL" and p["alt"] == "EGKK" and abs(p["dest_pos"][0] - 51.4775) < 1e-6, "airports and positions")
check(p["pax"] == 174 and p["cargo_kg"] == 3120 and not p["freighter"] and p["callsign"] == "AFR1234" and p["level"] == 360 and p["minutes"] == 69, f"the rest: {p}")
check(simbrief.parse(ofp(pax="0", cargo="40000", name="B777-200F"))["freighter"], "no passengers and cargo: a freighter")
check(simbrief.parse(ofp(pax="0", cargo="0", units="lbs", name="747-8F"))["freighter"], "no passengers, a freighter's name")
check(simbrief.parse(ofp(cargo="2000", units="lbs"))["cargo_kg"] == 907, "pounds become kilograms")
check(simbrief.parse(ofp(alt=[{"icao_code": "EGSS", "pos_lat": "51.885", "pos_long": "0.235"}, {"icao_code": "EGKK"}]))["alt"] == "EGSS", "several alternates: the first")
check(simbrief.parse(ofp(alt=""))["alt"] is None, "no alternate")
for bad in ({"fetch": {"status": "Error: Unknown UserID"}}, {}, None):
    try:
        simbrief.parse(bad)
        check(False, f"refused: {bad}")
    except ValueError:
        check(True, f"refused: {bad}")
titles = {t: bool(simbrief.FREIGHTER.search(t)) for t in ("PMDG 777F", "Boeing 747-8F Cargolux", "BlueBird 757-200SF DHL", "PMDG 737-800BCF", "Airbus A320 Neo Air France", "Fenix A320 SFO",
                                                          "FlyByWire A32NX", "PMDG 777-300ER", "iniBuilds A300-600R F")}
check(titles == {**{k: True for k in list(titles)[:4]}, **{k: False for k in list(titles)[4:8]}, "iniBuilds A300-600R F": True}, f"freighters by their name {titles}")

print("\nEvents on a cargo flight")
d = events.Director(seed=4)
ac = {"lat": 50.5, "lon": 1.0, "ground": False, "gs": 450, "agl": 35000, "vs": 0, "brake": False, "engines": True}
d.ac, d.last, d.plan = ac, "r", {**p, "freighter": True, "span": 35}
seen = [d.choose(None, "r") for _ in range(300)]
check(all(d.flies(x) for x in seen) and not [x for x in seen if events.PAX_ONLY.search(x["title"] + x["text"]) and x["kind"] != "F"], "only stories without passengers")
check(len({x["cat"] for x in seen}) >= 4 and sum(x["kind"] == "F" for x in seen) > 60, f"{len({x['cat'] for x in seen})} kinds, {sum(x['kind'] == 'F' for x in seen)} of 300 made for freighters")
d.fire(next(x for x in d.all if x["title"] == "Smoke on the main deck"))
a = d.s["active"]
check(a["from"] == "First officer" and a["alternates"] and a["alternates"][0]["icao"] == "EGKK" and a["alternates"][0].get("planned"), f"the alternate of the plan comes first: {[x['icao'] for x in a['alternates']]}")
g = next(x for x in d.all if x.get("tree") == "gear" or d.tree_of(x) == "gear")
d.fire(g)
labels = [q["label"] for n in d.trees["gear"].values() for q in n["ask"] if d.fits_flight(q)]
check(not [l for l in labels if "assenger" in l or "cabin" in l] and "Brief each other for a landing like this" in labels, "gear: no cabin to prepare, the crew brief each other")
d.s["flight"] = "pax"
check(not d.cargo and not [x for x in (d.choose(None, "r") for _ in range(300)) if x["kind"] == "F"], "set to passengers in the settings: no freighter stories")
d.s["flight"], d.plan = "cargo", {}
check(d.cargo, "set to cargo in the settings, without any plan")
d.s["flight"] = "auto"
w = d.words()
check(w["alt"] == "your alternate" and w["dest"] == "your destination", "without a plan the words still read well")

print("\nFAILED: " + "; ".join(FAILS) if FAILS else "\nall passed")
sys.exit(bool(FAILS))
