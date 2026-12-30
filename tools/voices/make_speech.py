"""Works out how every sentence is pronounced: companion/data/speech.json.gz. Run it again after changing stories or conversations.

    python -X utf8 make_speech.py          needs one of the programs named in pronounce.py

Only needed by who changes the stories: the companion and the voice program use the finished list."""
import ast
import collections
import gzip
import json
import re
import sys
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "companion" / "events.py").is_file())
sys.path.insert(0, str(ROOT / "companion"))
import ascent  # noqa: E402
import events  # noqa: E402
import items  # noqa: E402
import missiles  # noqa: E402
import notams  # noqa: E402
import places  # noqa: E402
import pronounce  # noqa: E402
import runway  # noqa: E402
import voices  # noqa: E402

PLAN = {"origin": "LFPG", "dest": "EGLL", "alt": "EDDF", "callsign": "AFR1234", "pax": 180, "engines": 4}


def texts():
    out = []
    for x in events.read():
        out.append(x["text"])
        out.append(x["title"] + ".")
    for line in events.TALK.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(?::\S+ (?:[\w:.-]+ )?|~(?:better|same|worse) )[A-Z][\w /-]*?(?: \([^)]*\))?: (.+)$", line)
        if m:
            out += [events.wording(t) for t in m[1].split(" | ")]
        m = re.match(r"^- (?:\{\w+\} )?(.+?) > ", line)               # an answer: said by the captain, unless he has a phrase for it
        if m and m[1].strip() not in events.PHRASES:
            out.append(m[1].strip().rstrip(".") + ("" if m[1].strip()[-1] in "!?" else "."))
        m = re.match(r"^\[[xfr]_\w+\].*;([^;]+)$", line)
        if m:
            out += [t.strip() for t in m[1].split(" | ")]
    for n in ast.walk(ast.parse((ROOT / "companion" / "events.py").read_text(encoding="utf-8"))):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"[A-Z][^\n;<>]*\s[^\n;<>]*[.!?]", n.value):
            out.append(n.value)
    out += [re.sub(r"\{me\}, (\w)", lambda m: m[1].upper(), t).replace("{me}", "our flight").replace("{pos}", "ahead of us") for v in events.PHRASES.values() for t in v]
    out += [*notams.samples(), "I've got the real NOTAMs for LFPG.", *missiles.SHUT]
    for end in ("forward", "rear"):
        out.extend(x["text"].replace("{stair_end}", end) for x in events.read() if "{stair_end}" in x["text"])
    out.extend(["Outages on both sides, between 330 and 1110 metres from the threshold.",
                "No failure reported for the threshold or runway end lights.",
                "Partial edge-light outage reported. Exact extent unknown."])
    return list(dict.fromkeys(out))


def main():
    say, words = {}, {}
    fixed, changing = [], []
    ds = [events.Director(seed=s) for s in range(4)]
    for d in ds:
        d.plan = PLAN
    # Include the variants selected by the incident state, not just the static dialogue templates.
    for i, d in enumerate(ds):
        d.last = "c" if i % 2 else "d"
        d.ac = {"lat": 49, "lon": 2, "ground": False, "gs": 230}
        d.plan = dict(PLAN, landing_runway="27R", dest_pos=(51, 0) if i else None)
        for story in d.all:
            if story["tree"] not in ("ramp_contact", "strike_one", "strike_slot", "strike_shut", "strike_route", "missiles", "dronehit", "crosswait"):
                continue
            a = dict(tree=story["tree"], id=story["id"], words=d.words(), age=i*900)
            if a["tree"] == "ramp_contact":
                a["place"] = "p" if i else "g"
                a["words"].setdefault("eng", 1)
                a["words"].setdefault("side", "left")
            d.prepare_story(a)
            if a["tree"] == "strike_shut":
                d.closure_times(a)
            changing.extend(t for t in a["words"].values() if isinstance(t, str) and " " in t)
    for x in texts():
        if "{" in x:
            changing += [d.fill(x, {**d.words(), **d.numbers({}), "what": "chest pain", "litres": 50, "group": 8, "delay": 45, "suspects": "one suspect" if i == 0 else "three suspects", "damage": "the broken crew seat", "crewstatus": "A third crew member is also off duty." if i else "Only those two are affected.", "doors": i % 2, "layout": i % 2, "near": "LFPG", "turnout": ("Turn left, direct ALSAN, 288 miles. That takes you out of the area.", "Turn right, heading 320. That's the shortest way out.", "Go straight ahead, direct VELOX, 111 miles. That takes you out of the area.", "Turn away from it, please.")[i % 4], "offer": ("The best airport outside the area is KTPA, 356 miles from you, or there's KMCO, 363 miles from you.", "I'll look for an airport for you. You're not halfway yet, so you could also go back to LFPG, 1,250 miles.")[i % 2], "until": f"{(len(changing) + 7 * i) % 24:02d}{5 * (len(changing) + i) % 60:02d}Z", "found": runway.NAMES[(len(changing) + i) % len(runway.NAMES)], "thing": items.NAMES[(len(changing) + i) % len(items.NAMES)]}) for i, d in enumerate(ds)]
        for s in re.split(r"(?<=[.!?])\s+", x):
            if "{" not in s:
                fixed += voices.sentences(s)
    changing = [x for x in changing if "{" not in x]
    fixed = list(dict.fromkeys(fixed))
    more = [s for x in dict.fromkeys(changing) for s in voices.sentences(x) if s not in set(fixed)]
    extra = [voices.number(n) for n in range(0, 1000)] + voices.NATO + "left right man woman year old hundred thousand point percent".split() + [f for v in events.FIRS.values() for f in v.split(",")] + items.NAMES + runway.NAMES + [v["name"] for k in places.load().values() for v in k] + [s[0] for s in ascent.SITES] + [z[0] for z in missiles.ZONES] + ["north north-east east south-east south south-west west north-west", "miles away, at your o'clock", "miles to the north", "about 10 miles to the north-west of us", "just to the south-east of us"]
    for lang in (voices.US, voices.GB):
        say[lang], votes = {}, collections.defaultdict(collections.Counter)
        for i, s in enumerate(fixed + more + extra):
            p = pronounce.phonemize(s, lang)
            if i < len(fixed):
                say[lang][s] = p
            a, b = s.split(), p.split()
            if len(a) == len(b):                # one spoken word for each written one: learn it
                for u, v in zip(a, b):
                    u, v = re.sub(r"^\W+|\W+$", "", u), v.strip(" .,!?;:\u2014\u2026\"()")
                    if u and v:
                        votes[u][v] += 1
        for w in {w for s in fixed + more + extra for w in re.findall(r"[^\s]+", s)}:
            w = re.sub(r"^\W+|\W+$", "", w)
            if w and w not in votes:
                votes[w][pronounce.phonemize(w, lang)] += 1
        words[lang] = {w: c.most_common(1)[0][0] for w, c in sorted(votes.items())}
    data = gzip.compress(json.dumps({"say": say, "words": words}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9, mtime=0)
    (ROOT / "companion" / "data" / "speech.json.gz").write_bytes(data)
    print(f"{len(fixed)} sentences, {len(words[voices.US])} words, {len(data) / 1000:.0f} kB")
    book, bad = voices.Book(), collections.Counter()
    for x in dict.fromkeys(changing):
        for s in voices.sentences(x):
            book.one(s, voices.US)
    print("words without a pronunciation:", sorted(book.unknown)[:20])


if __name__ == "__main__":
    main()
