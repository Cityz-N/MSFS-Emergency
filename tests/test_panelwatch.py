"""What "Check my setup" says about a panel that does not open.  python tests/test_panelwatch.py"""
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "companion"))
from panelwatch import PanelWatch  # noqa: E402

bad = []


def check(ok, what):
    print("ok  " if ok else "BAD ", what)
    if not ok:
        bad.append(what)


T = time.time() * 1000
START = [("page loaded", "browser"), ("script read", "x"), ("started", "icon at 16,324")]


def told(*steps, page=1, by="sim", connected=True, watch=None):
    w = watch or PanelWatch()
    w.take({"page": page, "by": by, "steps": [[i + 1, T, a, b] for i, (a, b) in enumerate(steps)]})
    return w, *w.verdict(connected)


def main():
    logging.disable(logging.CRITICAL)
    w = PanelWatch()
    check(w.verdict(False)[0] is None and "Load a flight" in w.verdict(False)[1], "nothing heard, no flight")
    check("has not opened it" in w.verdict(True)[1], "nothing heard, in a flight")
    w.polled()
    check("older version" in w.verdict(True)[1], "an old panel that only asks")
    for name, steps, ok, words in (
            ("not started", START[:2] + [("error", "start: x is undefined")], False, "x is undefined"),
            ("not clicked", START, None, "nobody has clicked"),
            ("only moved", START + [("icon pressed", "20,330"), ("icon moved", "to 40,330")], None, "moved, not clicked"),
            ("opened", START + [("icon pressed", ""), ("card visible", "350x400")], True, "it opened"),
            ("opened, then closed", START + [("card visible", ""), ("card closed", "")], True, "it opened"),
            ("not visible", START + [("icon pressed", ""), ("card NOT visible", "0x0 at 0,0")], False, "0x0 at 0,0"),
            ("not visible at first", START + [("card NOT visible", ""), ("card visible", "")], True, "it opened"),
            ("error later", START + [("icon pressed", ""), ("error", "toggle: boom")], False, "boom")):
        _, got, text = told(*steps)
        check(got is ok and words in text, f"{name}: {text[:70]}")
    w, _, _ = told(*START)
    told(*START, watch=w)
    check(len(w.steps()) == 3, "the same steps sent twice count once")
    told(("page loaded", ""), page=2, watch=w)
    check(len(w.steps()) == 1, "a new flight starts anew")
    told(("error", "in the browser"), by="web", page=3, watch=w)
    check(len(w.steps()) == 1, "the page in the browser does not count as the simulator's")
    w, _, _ = told(*START)
    for i in range(300):
        w.take({"page": 1, "steps": [[i + 10, T, "icon pressed", "x" * 5000]]})
    check(len(w.steps()) == 60 and w.steps()[2][1] == "started" and max(len(m) for _, _, m in w.steps()) == 400, "it stays short, and keeps the beginning")
    for q in ({}, {"page": "x", "steps": []}, {"page": 1, "steps": 5}, {"page": 1, "steps": [None, [1], ["a", 1, 2, 3], [1, 1e30, None, None]]}):
        PanelWatch().take(q)
    check(True, "nonsense does no harm")
    print("all passed" if not bad else f"{len(bad)} BAD")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main())
