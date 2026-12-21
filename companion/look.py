"""The panel's colours: four themes that can be edited, or whatever Clearway is using (read only)."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

COLOURS = ("bg", "bg2", "box", "accent", "text", "icon_bg", "icon_fg")
NUMBERS = {"alpha": (0.05, 1.0), "box_alpha": (0.05, 1.0), "icon_idle": (0.05, 1.0), "grad_dir": (0, 360), "grad_size": (0, 100)}
REST = {"grad": False, "grad_dir": 160, "grad_size": 100, "icon_idle": 0.12}
THEMES = {
    "dark": {"bg": "#050e17", "bg2": "#16406e", "box": "#0b1826", "accent": "#96aaff", "text": "#e6e9f0", "icon_bg": "#0b1826", "icon_fg": "#96aaff", "alpha": 0.94, "box_alpha": 1.0},
    "black": {"bg": "#000000", "bg2": "#3a3a3a", "box": "#0e0e0e", "accent": "#96aaff", "text": "#e6e9f0", "icon_bg": "#0e0e0e", "icon_fg": "#96aaff", "alpha": 0.94, "box_alpha": 1.0},
    "light": {"bg": "#eceff5", "bg2": "#b9cdf2", "box": "#ffffff", "accent": "#3553d4", "text": "#151a26", "icon_bg": "#ffffff", "icon_fg": "#3553d4", "alpha": 0.97, "box_alpha": 1.0},
    "custom": {"bg": "#1a1033", "bg2": "#5a2a8a", "box": "#2a1d4d", "accent": "#b69cff", "text": "#efeaff", "icon_bg": "#2a1d4d", "icon_fg": "#b69cff", "alpha": 0.85, "box_alpha": 0.7},
}
# Clearway's own starting colours, where they differ from the ones above
CLEARWAY = {"dark": {"icon_fg": "#5b9bd5", "alpha": 0.75, "box_alpha": 0.5}, "black": {"icon_fg": "#cfcfcf", "alpha": 0.75, "box_alpha": 0.5},
            "light": {"bg": "#e4e8f0", "box": "#eff1f5", "icon_bg": "#eff1f5", "icon_fg": "#3d7bbf", "alpha": 0.9, "box_alpha": 0.5}, "custom": {"alpha": 0.6, "box_alpha": 0.5}}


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


class Look:
    def __init__(self, config, clearway=None):
        self.c = config
        self.path = Path(clearway) if clearway else Path(os.environ.get("APPDATA", ".")) / "Clearway" / "config.json"
        self.seen, self.other, self.extra = None, None, {}
        config.setdefault("looks", {})
        config.setdefault("scale", 100)
        config.setdefault("glass", False)
        config.setdefault("anim", True)

    def clearway(self):
        """Clearway's current colours, or None without Clearway."""
        try:
            t = self.path.stat().st_mtime_ns
            if t != self.seen:
                d = json.loads(self.path.read_text(encoding="utf-8"))
                theme = d.get("theme") if d.get("theme") in THEMES else "dark"
                self.extra = {"glass": bool(d.get("panel_glass")), "anim": bool(d.get("panel_animations", True))}
                self.other = {**REST, **THEMES[theme], **CLEARWAY[theme], **clean((d.get("theme_colors") or {}).get(theme))}
                self.seen = t
        except FileNotFoundError:
            self.seen = self.other = None
        except (OSError, ValueError, AttributeError):
            pass                                # being written right now: keep the last one
        return self.other

    def theme(self):
        t = self.c.get("theme")
        if t == "clearway":
            return t if self.clearway() else "dark"
        return t if t in THEMES else "dark"

    def values(self):
        t = self.theme()
        return dict(self.clearway()) if t == "clearway" else {**REST, **THEMES[t], **clean(self.c["looks"].get(t))}

    def change(self, q):
        if q.get("copy") and self.clearway():
            self.c["looks"]["custom"], self.c["theme"] = dict(self.clearway()), "custom"
            self.c.update(self.extra)
        if q.get("theme") in (*THEMES, "clearway"):
            self.c["theme"] = q["theme"]
        t = self.theme()
        if q.get("reset"):
            self.c["looks"].pop(t, None)
        if q.get("set") and t in THEMES:
            self.c["looks"][t] = {**clean(self.c["looks"].get(t)), **clean(q["set"])}
        for k in ("glass", "anim"):
            if isinstance(q.get(k), bool):
                self.c[k] = q[k]
        if isinstance(q.get("scale"), (int, float)):
            self.c["scale"] = int(max(70, min(160, q["scale"])))

    def snapshot(self):
        t = self.theme()
        return {"theme": t, "v": self.values(), "edited": bool(self.c["looks"].get(t)), "clearway": bool(self.clearway()), "scale": self.c["scale"],
                **(self.extra if t == "clearway" else {"glass": self.c["glass"], "anim": self.c["anim"]})}
