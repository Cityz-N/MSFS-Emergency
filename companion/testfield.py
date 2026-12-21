"""A made-up airport for the pretend aircraft, where no Little Navmap database is at hand: one runway, a taxiway beside it and an apron."""
import airport

LAT, LON = 49.0, 2.5
NEAR = {"XAAA": {"lat": 49.6, "lon": 2.2, "name": "Northfield", "rwy": 2800}, "XBBB": {"lat": 48.4, "lon": 3.4, "name": "Old Mill", "rwy": 2100},
        "XCCC": {"lat": 49.1, "lon": 4.0, "name": "Riverside", "rwy": 3200}, "XDDD": {"lat": 49.1, "lon": 2.8, "name": "Short Strip", "rwy": 700}}


def field():
    points, index, paths, stands = [], {}, [], []

    def point(x, y, kind=1):
        if (x, y) not in index:
            index[(x, y)] = len(points)
            points.append({"TYPE": kind, "BIAS_X": float(x), "BIAS_Z": float(y)})
        return index[(x, y)]

    def line(*places, kind=1):
        for a, b in zip(places, places[1:]):
            paths.append({"TYPE": kind, "WIDTH": 23.0, "START": point(*a), "END": point(*b), "NAME_INDEX": 0})
    for y in (-1450, 0, 1450):
        point(100, y, 2)
        line((0, y), (100, y), (200, y))
    line(*[(0, y) for y in range(-1450, 1451, 50)], kind=2)
    line(*[(200, y) for y in range(-1450, 1451, 50)])
    line(*[(400, y) for y in range(-300, 301, 20)])
    for y in (-300, 300):
        line((200, y), (300, y), (400, y))
    for i, y in enumerate(range(-200, 201, 80)):
        stands.append({"TYPE": 9, "NAME": 13, "SUFFIX": 0, "NUMBER": 11 + i, "HEADING": 90.0, "RADIUS": 30.0, "BIAS_X": 470.0, "BIAS_Z": float(y)})
        paths.append({"TYPE": 3, "WIDTH": 20.0, "START": point(400, y), "END": i, "NAME_INDEX": 0})
    ap = airport.from_facility("TEST", {"LATITUDE": LAT, "LONGITUDE": LON, "ALTITUDE": 0.0}, points, stands, paths, ["A"],
                               [{"LATITUDE": LAT, "LONGITUDE": LON, "HEADING": 0.0, "LENGTH": 3000.0, "WIDTH": 45.0, "PRIMARY_NUMBER": 36, "PRIMARY_DESIGNATOR": 0, "SECONDARY_NUMBER": 18, "SECONDARY_DESIGNATOR": 0}])
    ap.name, ap.source = "Testfield", "the program itself"
    return ap
