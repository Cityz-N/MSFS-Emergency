"""Panel colours.   python tests/test_look.py"""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "companion"))
from engine import Engine
from aircraft import Aircraft
from look import REST, THEMES, Look, clean

c = {}
k = Look(c)
s = k.snapshot()
assert s["theme"] == "light" and s["v"] == {**REST, **THEMES["light"]} and not s["edited"] and not s["anim"] and not s["glass"] and s["scale"] == 100           # a first installation
assert "clearway" not in json.dumps(s)
k.change({"theme": "clearway"})                                                     # not a theme any more
assert k.theme() == "light"
k.change({"theme": "custom"})
k.change({"set": {"bg": "#FF0000", "alpha": 7, "text": "red;}", "nope": 1}})
assert k.theme() == "custom" and k.values()["bg"] == "#ff0000" and k.values()["alpha"] == 1 and k.values()["text"] == THEMES["custom"]["text"] and k.snapshot()["edited"]
k.change({"reset": True, "scale": 999})
assert k.values()["bg"] == THEMES["custom"]["bg"] and c["scale"] == 160 and not k.snapshot()["edited"]
k.change({"theme": "dark", "glass": True, "anim": True})
assert k.snapshot()["glass"] and k.snapshot()["anim"]
assert k.values()["icon_alpha"] == 1.0                 # solid until the slider is moved
k.change({"set": {"icon_alpha": 0.3}})
assert k.values()["icon_alpha"] == 0.3 and k.snapshot()["edited"] and clean({"icon_alpha": -2}) == {"icon_alpha": 0.0}
k.change({"reset": True})
assert k.values()["icon_alpha"] == 1.0
assert clean(None) == {} and clean({"alpha": True, "bg": 3}) == {}

with tempfile.TemporaryDirectory() as d:                                            # settings on the disk: a new installation, and who had an earlier version keeps their look
    f = Path(d) / "config.json"
    look = lambda saved: (f.write_text(json.dumps(saved)) if saved is not None else f.unlink(missing_ok=True), Look(Engine(Aircraft(), f).config).snapshot())[1]
    assert look(None)["theme"] == "light" and look(None)["v"]["accent"] == "#d43535" and not look(None)["anim"]
    assert look({"theme": "clearway"})["theme"] == "dark" and look({"volume": 50})["theme"] == "dark" and look({"volume": 50})["anim"]
    old = look({"theme": "light", "looks": {}, "anim": True})
    assert old["theme"] == "light" and old["v"]["accent"] == "#3553d4" and old["v"]["alpha"] == 0.97 and old["v"]["icon_idle"] == 0.12
    mine = look({"theme": "light", "looks": {"light": {"accent": "#d43535", "icon_fg": "#d43535", "alpha": 1.0, "icon_idle": 0.2}}, "anim": False})
    assert mine["v"] == {**REST, **THEMES["light"]} and not mine["edited"] and not mine["anim"]
    assert look({"theme": "light", "looks": {}, "look": 2, "anim": False})["v"]["accent"] == "#d43535"
    assert look({"theme": "black", "looks": {"black": {"bg": "#101010"}}})["v"]["bg"] == "#101010"
first = Look({}).snapshot()["pop"]
assert first == {"window": "clear", "text": "wide", "shade": "faint", "tint": "line", "line": "on", "icon": "logo", "logo": "#ffffff", "ink": "#ffffff", "size": 100,
                 "spread": 88, "dark": 100, "edge": 0, "depth": 16, "length": 85, "wide": 25}, first
k = Look({"pop": "nonsense"})
k.change({"pop": {"window": "classic", "text": "glitter", "logo": "#AABBCC", "ink": "#102030", "size": 999, "other": 1}})
assert k.snapshot()["pop"] == {**first, "window": "classic", "logo": "#aabbcc", "ink": "#102030", "size": 160}, k.snapshot()["pop"]            # only what exists is taken
k = Look({})
pop = lambda **q: (k.change({"pop": q}), k.snapshot()["pop"])[1]
p = pop(text="outline")
assert (p["text"], p["spread"], p["edge"], p["dark"]) == ("outline", 0, 8, 100), p                # a button moves its sliders
p = pop(spread=40)
assert (p["text"], p["spread"], p["edge"]) == ("own", 40, 8) and k.pop() == p, p                   # a moved slider: no button is lit, the others stay
assert pop(spread=0)["text"] == "outline" and pop(text="wide") == first                            # and back
assert pop(shade="strong")["depth"] == 30 and pop(tint="black")["depth"] == 60                     # black needs more
assert pop(depth=44)["shade"] == "own" and pop(tint="line")["depth"] == 44                         # his own strength stays
assert pop(shade="off")["depth"] == 0 and pop(depth="x", wide=-5)["wide"] == 5
print("all passed")
