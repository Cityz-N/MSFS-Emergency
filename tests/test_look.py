"""Panel colours.   python tests/test_look.py"""
import json, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "companion"))
from look import THEMES, Look, clean

with tempfile.TemporaryDirectory() as d:
    f = Path(d) / "config.json"
    c = {"theme": "clearway"}
    k = Look(c, f)
    assert k.snapshot()["theme"] == "dark" and not k.snapshot()["clearway"]            # no Clearway
    f.write_text(json.dumps({"theme": "custom", "theme_colors": {"custom": {"bg": "#2b2b2b", "alpha": 0.19, "sea": "#000000"}}}))
    v = k.values()
    assert k.theme() == "clearway" and v["bg"] == "#2b2b2b" and v["alpha"] == 0.19 and "sea" not in v
    k.change({"set": {"bg": "#ff0000"}})                                               # Clearway's own look is never edited
    assert k.values()["bg"] == "#2b2b2b" and c["looks"] == {}
    k.change({"copy": True})
    k.change({"set": {"bg": "#FF0000", "alpha": 7, "text": "red;}", "nope": 1}})
    assert k.theme() == "custom" and k.values()["bg"] == "#ff0000" and k.values()["alpha"] == 1 and k.values()["text"] == THEMES["custom"]["text"]
    k.change({"reset": True, "scale": 999})
    assert k.values()["bg"] == THEMES["custom"]["bg"] and c["scale"] == 160 and not k.snapshot()["edited"]
    f.write_text(json.dumps({"theme": "dark", "panel_glass": True, "panel_animations": False}))
    k.seen = None
    k.change({"theme": "clearway"})
    assert k.snapshot()["glass"] and not k.snapshot()["anim"]                           # Clearway's glass and animations are followed
    k.change({"theme": "dark", "glass": False, "anim": True})
    assert not k.snapshot()["glass"] and k.snapshot()["anim"]
    f.write_text(json.dumps({"theme": "custom", "theme_colors": {"custom": {"bg": "#2b2b2b"}}}))
    k.seen = None
    k.clearway()
    f.write_text("{half")
    assert k.clearway()["bg"] == "#2b2b2b"
    assert clean(None) == {} and clean({"alpha": True, "bg": 3}) == {}
    json.dumps(c)
print("all passed")
