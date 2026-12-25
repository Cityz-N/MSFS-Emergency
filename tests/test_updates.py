"""Is there a newer version? Against a pretend list, no internet.
    python tests/test_updates.py"""
import http.server, json, sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "companion"))
import updates  # noqa: E402
FAILS = []


def check(ok, text):
    print(("  ok    " if ok else "  FAIL  ") + text)
    if not ok:
        FAILS.append(text)


n = updates.number
check([n(x) for x in ("v4.1.0", "4.1", "V4.0.0", "voices-1", "", None, "4.1.0-beta", "4")] == [(4, 1, 0), (4, 1, 0), (4, 0, 0), None, None, None, None, None], "version numbers are read, other names are not taken for one")
ANSWER = []


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(ANSWER).encode())

    def log_message(self, *a):
        pass


srv = http.server.HTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()


def ask(rows, mine="4.0.0", url=None):
    ANSWER[:] = rows
    u, told = updates.Updates(mine, url or f"http://127.0.0.1:{srv.server_port}/"), []
    u.told = lambda: told.append(u.new)
    u.look()
    u.done.wait(8)
    time.sleep(0.1)
    return u.new, told


r = lambda tag, **k: {"tag_name": tag, "name": "", **k}
check(ask([r("voices-1"), r("v4.10.0"), r("v4.9.0"), r("v4.0.0")]) == ("4.10.0", ["4.10.0"]), "the highest version counts, not the last one in the list")
check(ask([r("voices-1"), r("v4.0.0"), r("v3.9.1")]) == (None, []), "the same version, older ones and the voices are no news")
check(ask([r("v5.0.0", draft=True), r("v4.5.0", prerelease=True)]) == (None, []), "nor are drafts and trial versions")
check(ask([{"tag_name": "release", "name": "4.2"}])[0] == "4.2.0", "a version in the release's name counts too")
check(ask([], url="http://127.0.0.1:9/") == (None, []), "without internet: silence")
check(ask({"message": "rate limit"} and [7, "x"]) == (None, []), "an unexpected answer: silence")
print(f"\n{len(FAILS)} failed" if FAILS else "\nall passed")
sys.exit(bool(FAILS))
