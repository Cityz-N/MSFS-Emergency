"""The panel's colours: four themes that can be edited. The light one is what a new installation starts with."""
from __future__ import annotations

import re

COLOURS = ("bg", "bg2", "box", "accent", "text", "icon_bg", "icon_fg")
NUMBERS = {"alpha": (0.05, 1.0), "box_alpha": (0.05, 1.0), "icon_alpha": (0.0, 1.0), "icon_idle": (0.05, 1.0), "grad_dir": (0, 360), "grad_size": (0, 100)}
REST = {"grad": False, "grad_dir": 160, "grad_size": 100, "icon_alpha": 1.0, "icon_idle": 0.12}         # icon_alpha: only what is behind the symbol, so that it never disappears
THEMES = {
    "dark": {"bg": "#050e17", "bg2": "#16406e", "box": "#0b1826", "accent": "#96aaff", "text": "#e6e9f0", "icon_bg": "#0b1826", "icon_fg": "#96aaff", "alpha": 0.94, "box_alpha": 1.0},
    "black": {"bg": "#000000", "bg2": "#3a3a3a", "box": "#0e0e0e", "accent": "#96aaff", "text": "#e6e9f0", "icon_bg": "#0e0e0e", "icon_fg": "#96aaff", "alpha": 0.94, "box_alpha": 1.0},
    "light": {"bg": "#eceff5", "bg2": "#b9cdf2", "box": "#ffffff", "accent": "#d43535", "text": "#151a26", "icon_bg": "#ffffff", "icon_fg": "#d43535", "alpha": 1.0, "box_alpha": 1.0, "icon_idle": 0.2},
    "custom": {"bg": "#1a1033", "bg2": "#5a2a8a", "box": "#2a1d4d", "accent": "#b69cff", "text": "#efeaff", "icon_bg": "#2a1d4d", "icon_fg": "#b69cff", "alpha": 0.85, "box_alpha": 0.7},
}
START = {"theme": "light", "looks": {}, "scale": 100, "glass": False, "anim": False, "look": 2}         # look: which starting colours these settings know, see older()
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

    def change(self, q):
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
        return {"theme": t, "v": self.values(), "edited": self.values() != {**REST, **THEMES[t]}, "scale": self.c["scale"], "glass": self.c["glass"], "anim": self.c["anim"]}
