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
import events  # noqa: E402
import items  # noqa: E402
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
        m = re.match(r"^- (?:\{\w+\} )?(.+?) > ", line)               # an answer: said by the captain
        if m:
            out.append(m[1].strip().rstrip(".") + ("" if m[1].strip()[-1] in "!?" else "."))
        m = re.match(r"^\[[xfr]_\w+\].*;([^;]+)$", line)
        if m:
            out += [t.strip() for t in m[1].split(" | ")]
    for n in ast.walk(ast.parse((ROOT / "companion" / "events.py").read_text(encoding="utf-8"))):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and re.fullmatch(r"[A-Z][^\n;<>]*\s[^\n;<>]*[.!?]", n.value):
            out.append(n.value)
    out += [*notams.samples(), "I've got the real NOTAMs for LFPG."]
    return list(dict.fromkeys(out))


def main():
    say, words = {}, {}
    fixed, changing = [], []
    ds = [events.Director(seed=s) for s in range(4)]
    for d in ds:
        d.plan = PLAN
    for x in texts():
        if "{" in x:
            changing += [d.fill(x, {**d.words(), **d.numbers({}), "what": "chest pain", "near": "LFPG", "until": f"{(len(changing) + 7 * i) % 24:02d}{5 * (len(changing) + i) % 60:02d}Z", "found": runway.NAMES[(len(changing) + i) % len(runway.NAMES)], "thing": items.NAMES[(len(changing) + i) % len(items.NAMES)]}) for i, d in enumerate(ds)]
        for s in re.split(r"(?<=[.!?])\s+", x):
            if "{" not in s:
                fixed += voices.sentences(s)
    fixed = list(dict.fromkeys(fixed))
    more = [s for x in dict.fromkeys(changing) for s in voices.sentences(x) if s not in set(fixed)]
    extra = [voices.number(n) for n in range(0, 1000)] + voices.NATO + "left right man woman year old hundred thousand point percent".split() + [f for v in events.FIRS.values() for f in v.split(",")] + items.NAMES + runway.NAMES + [v["name"] for k in places.load().values() for v in k]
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
        for w in {w for s in fixed + more for w in re.findall(r"[^\s]+", s)}:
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
