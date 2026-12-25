"""Is there a newer version to download? Asked once when the program starts: only the public list of releases on GitHub is read, nothing is sent and nothing is downloaded."""
from __future__ import annotations

import json
import logging
import re
import threading
import urllib.request

log = logging.getLogger("updates")
LIST = "https://api.github.com/repos/Cityz-N/MSFS-Emergency/releases?per_page=30"
PAGE = "https://github.com/Cityz-N/MSFS-Emergency/releases"


def number(text):
    """(4, 1, 0) for "v4.1" or "4.1.0", None for everything else, such as the release that holds the voices."""
    m = re.fullmatch(r"v?\.?\s*(\d+)\.(\d+)(?:\.(\d+))?", (text or "").strip(), re.I)
    return tuple(int(x or 0) for x in m.groups()) if m else None


def newest(rows):
    """The highest version in GitHub's list, without drafts and trial versions. None: there is none."""
    found = [n for r in rows if isinstance(r, dict) and not r.get("draft") and not r.get("prerelease") for n in [number(r.get("tag_name")) or number(r.get("name"))] if n]
    return max(found, default=None)


class Updates:
    def __init__(self, version, url=LIST):
        self.mine, self.url, self.new, self.done, self.told = version, url, None, threading.Event(), None     # new: "4.1.0" if there is one; told: called with it when it is found late

    def look(self):
        """In the background. Without internet nothing happens."""
        def work():
            try:
                req = urllib.request.Request(self.url, headers={"User-Agent": "MSFS-Emergency", "Accept": "application/vnd.github+json"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    top = newest(json.loads(r.read(4_000_000)))
                if top and top > (number(self.mine) or (0,)):
                    self.new = "%d.%d.%d" % top
                    log.info("version %s can be downloaded", self.new)
            except Exception as ex:                             # no internet, too many questions, another answer than expected
                log.info("no news about versions: %s", type(ex).__name__)
            self.done.set()
            if self.new and self.told:
                self.told()
        threading.Thread(target=work, daemon=True).start()

    def text(self):
        return f"Version {self.new} is available, you have {self.mine}. Click here to get it."
