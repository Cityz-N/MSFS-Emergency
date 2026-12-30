"""The panel's colours: four themes that can be edited. The light one is what a new installation starts with."""
from __future__ import annotations

import re

COLOURS = ("bg", "bg2", "box", "accent", "text", "icon_bg", "icon_fg")
NUMBERS = {"alpha": (0.05, 1.0), "box_alpha": (0.05, 1.0), "icon_alpha": (0.0, 1.0), "icon_idle": (0.01, 1.0), "grad_dir": (0, 360), "grad_size": (0, 100)}
REST = {"grad": False, "grad_dir": 160, "grad_size": 100, "icon_alpha": 1.0, "icon_idle": 0.12}         # icon_alpha: only what is behind the symbol, so that it never disappears
THEMES = {
    "dark": {"bg": "#050e17", "bg2": "#16406e", "box": "#0b1826", "accent": "#96aaff", "text": "#e6e9f0", "icon_bg": "#0b1826", "icon_fg": "#96aaff", "alpha": 0.94, "box_alpha": 1.0},
    "black": {"bg": "#000000", "bg2": "#3a3a3a", "box": "#0e0e0e", "accent": "#96aaff", "text": "#e6e9f0", "icon_bg": "#0e0e0e", "icon_fg": "#96aaff", "alpha": 0.94, "box_alpha": 1.0},
    "light": {"bg": "#eceff5", "bg2": "#b9cdf2", "box": "#ffffff", "accent": "#d43535", "text": "#151a26", "icon_bg": "#ffffff", "icon_fg": "#d43535", "alpha": 1.0, "box_alpha": 1.0, "icon_idle": 0.2},
    "custom": {"bg": "#1a1033", "bg2": "#5a2a8a", "box": "#2a1d4d", "accent": "#b69cff", "text": "#efeaff", "icon_bg": "#2a1d4d", "icon_fg": "#b69cff", "alpha": 0.85, "box_alpha": 0.7},
}
# the window beside the icon, and the icon itself (user, 2026-12-29). "classic" and "round": as they were until 4.1.0
POP = {"window": ("clear", "classic"), "text": ("wide", "soft", "widest", "thin", "outline", "none"), "shade": ("faint", "strong", "off"), "tint": ("line", "black"), "line": ("on", "off"), "icon": ("logo", "round")}
INKS = {"logo": "#ffffff", "ink": "#ffffff"}              # the symbol, and the letters of the transparent window
# sliders of that window: spread, edge and wide in hundredths of the letters' size, the others in per cent (user, 2026-12-29: "keep the boxes but also add sliders")
SLIDERS = {"size": (80, 160, 100), "spread": (0, 200, 88), "dark": (0, 100, 100), "edge": (0, 15, 0), "depth": (0, 100, 16), "length": (20, 100, 85), "wide": (5, 60, 25)}
# what a button sets. The sliders are what counts: moved to anything else, the button is "own"
AROUND = {"wide": {"spread": 88, "dark": 100, "edge": 0}, "soft": {"spread": 56, "dark": 100, "edge": 0}, "widest": {"spread": 138, "dark": 100, "edge": 0},
          "thin": {"spread": 0, "dark": 60, "edge": 5}, "outline": {"spread": 0, "dark": 100, "edge": 8}, "none": {"spread": 0, "dark": 100, "edge": 0}}
SHADE = {"line": {"faint": 16, "strong": 30, "off": 0}, "black": {"faint": 35, "strong": 60, "off": 0}}         # black needs more to be seen
START = {"theme": "light", "looks": {}, "scale": 100, "glass": False, "anim": False, "pop": {}, "look": 2}         # look: which starting colours these settings know, see older()
LIGHT1 = {"accent": "#3553d4", "icon_fg": "#3553d4", "alpha": 0.97, "icon_idle": 0.12}                  # the light theme until 3.2


def clean(d):
    """Only known names with sensible values."""
    out = {}
    for k, v in (d.items() if isinstance(d, dict) else ()):
        if k in COLOURS and isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v):
            out[k] = v.lower()
        elif k in NUMBERS and isinstance(v, (int, float)) and not isinstance(v, bool) and v == v:
            lo, hi = NUMBERS[k]
            out[k] = round(max(lo, min(hi, v)), 2)
        elif k == "grad":
            out[k] = bool(v)
    return out


def older(saved):
    """The settings of an earlier version, so that its panel looks as it did: they followed Clearway or were dark, and the light theme was blue."""
    if saved.get("look", 1) < 2:
        looks = saved.get("looks") if isinstance(saved.get("looks"), dict) else {}
        saved["look"], saved["looks"] = 2, {**looks, "light": {**LIGHT1, **clean(looks.get("light"))}}
        saved["theme"] = saved["theme"] if saved.get("theme") in THEMES else "dark"
        saved.setdefault("anim", True)
    return saved


class Look:
    def __init__(self, config):
        self.c = config
        for k, v in START.items():
            config.setdefault(k, dict(v) if isinstance(v, dict) else v)

    def theme(self):
        return self.c["theme"] if self.c["theme"] in THEMES else "light"

    def values(self):
        t = self.theme()
        return {**REST, **THEMES[t], **clean(self.c["looks"].get(t))}

    def pop(self):
        """How the window beside the icon looks: the first of each choice unless another one was picked."""
        c = self.c["pop"] if isinstance(self.c["pop"], dict) else {}
        out = {k: c[k] if c.get(k) in v else v[0] for k, v in POP.items()}
        out.update({k: c[k] if isinstance(c.get(k), str) and re.fullmatch(r"#[0-9a-f]{6}", c[k]) else v for k, v in INKS.items()})
        first = {"depth": SHADE[out["tint"]][out["shade"]], **AROUND[out["text"]]}
        for k, (lo, hi, usual) in SLIDERS.items():
            n = c.get(k)
            out[k] = n if isinstance(n, int) and not isinstance(n, bool) and lo <= n <= hi else first.get(k, usual)
        out["text"] = next((n for n, v in AROUND.items() if all(out[k] == x for k, x in v.items())), "own")
        out["shade"] = next((n for n, x in SHADE[out["tint"]].items() if out["depth"] == x), "own")
        return out

    def change_pop(self, q):
        p = self.pop()
        shade = p["shade"]
        p.update({k: v for k, v in q.items() if k in POP and v in POP[k]})
        p.update({k: v.lower() for k, v in q.items() if k in INKS and isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v)})
        if q.get("text") in AROUND:
            p.update(AROUND[q["text"]])
        if q.get("shade") in SHADE["line"] or q.get("tint") in SHADE and shade != "own":
            p["depth"] = SHADE[p["tint"]][p["shade"]]
        for k, (lo, hi, _) in SLIDERS.items():
            if isinstance(q.get(k), (int, float)) and not isinstance(q[k], bool) and q[k] == q[k]:
                p[k] = int(max(lo, min(hi, q[k])))
        self.c["pop"] = p
        self.c["pop"] = self.pop()

    def change(self, q):
        if isinstance(q.get("pop"), dict):
            self.change_pop(q["pop"])
        if q.get("theme") in THEMES:
            self.c["theme"] = q["theme"]
        t = self.theme()
        if q.get("reset"):
            self.c["looks"].pop(t, None)
        if q.get("set"):
            self.c["looks"][t] = {**clean(self.c["looks"].get(t)), **clean(q["set"])}
        for k in ("glass", "anim"):
            if isinstance(q.get(k), bool):
                self.c[k] = q[k]
        if isinstance(q.get("scale"), (int, float)):
            self.c["scale"] = int(max(70, min(160, q["scale"])))

    def snapshot(self):
        t = self.theme()
        return {"theme": t, "v": self.values(), "edited": self.values() != {**REST, **THEMES[t]}, "scale": self.c["scale"], "glass": self.c["glass"], "anim": self.c["anim"], "pop": self.pop()}
