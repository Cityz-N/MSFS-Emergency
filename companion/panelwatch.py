"""What the panel in the simulator tells about itself: loaded, started, icon pressed, card shown, errors. For users whose panel does not open:
it goes into the log and into "Check my setup" / "Copy report". Nothing leaves the PC."""
import collections
import logging
import re
import threading
import time

log = logging.getLogger("panel")


def clean(x, n):
    return re.sub(r"\s+", " ", str(x if x is not None else ""))[:n].strip()


class PanelWatch:
    def __init__(self):
        self.lock = threading.Lock()
        self.page, self.first, self.last, self.contact = None, [], collections.deque(maxlen=40), 0.0
        self.known = set()

    def polled(self):
        """The panel in the simulator asked how things are."""
        self.contact = time.time()

    def take(self, q):
        """A few steps from the panel: {"page": when it was loaded, "by": "sim" or "web", "steps": [[number, time in ms, what, more], ...]}"""
        steps = q.get("steps")
        if not isinstance(steps, list) or not isinstance(q.get("page"), (int, float)):
            return False
        web = q.get("by") == "web"
        with self.lock:
            if not web:
                self.contact = time.time()
                if q["page"] != self.page:
                    self.page, self.first, self.known = q["page"], [], set()
                    self.last.clear()
            for s in steps[:40]:
                if not (isinstance(s, list) and len(s) == 4 and isinstance(s[0], int) and isinstance(s[1], (int, float))):
                    continue
                if not web:
                    if s[0] in self.known:
                        continue
                    self.known.add(s[0])
                what, more = clean(s[2], 40), clean(s[3], 400)
                try:
                    at = time.strftime("%H:%M:%S", time.localtime(s[1] / 1000))
                except (ValueError, OverflowError, OSError):
                    at = "?"
                log.info("%s%s %s%s", "browser: " if web else "", at, what, ": " + more if more else "")
                if not web:
                    (self.first if len(self.first) < 20 else self.last).append((at, what, more))
        return True

    def steps(self):
        with self.lock:
            return self.first + list(self.last)

    def lines(self):
        return [f"{at} {what}{': ' + more if more else ''}" for at, what, more in self.steps()]

    def verdict(self, connected):
        """(True, False or None, a sentence): how far did it get?"""
        S = self.steps()
        last = lambda *k: next(((i, m) for i, (_, w, m) in reversed(list(enumerate(S))) if w in k), (-1, ""))
        if not S:
            if self.contact:
                return None, "open in the simulator, but it does not say more: the panel is from an older version. Restart the simulator"
            if not connected:
                return None, "not seen yet. Load a flight, click MSFS Emergency in the toolbar, then check again"
            return None, ("the simulator has not opened it since this program was started. Click MSFS Emergency in the toolbar, then check again. "
                          "If this line stays the same, restart the simulator, and press Copy report when you ask for help")
        err = last("error")[1].split(" at ")[0][:120]                    # the whole of it is in the report
        if last("started")[0] < 0:
            return False, "it was loaded, but did not start" + (f" ({err})" if err else "") + ". Press Copy report and send it to the author"
        shown, gone, press, drag = last("card visible"), last("card NOT visible"), last("icon pressed"), last("icon moved")
        if gone[0] > shown[0]:
            return False, f"the icon was clicked, but the panel cannot be seen ({gone[1]}). Press Copy report and send it to the author"
        if shown[0] >= 0:
            return True, "it opened when the icon was clicked"
        if err:
            return False, f"there was an error ({err}). Press Copy report and send it to the author"
        if press[0] >= 0:
            return None, "the icon was moved, not clicked. Click it without moving the mouse" if drag[0] > press[0] else "the icon was pressed, but the click was not finished. Try it again"
        return None, f"it is there, but nobody has clicked its round icon yet ({last('started')[1]})"
