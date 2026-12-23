"""How a sentence is pronounced, in the signs that the voices know. Either of these does it, with the same result (both use espeak-ng):

    pip install kokoro-onnx
    pip install piper-tts          or ESPEAK=<the folder "piper_tts" of one that is there already>

Only needed by who changes the stories or the lines: the companion and the voice program use the finished lists."""
import importlib.util
import os
import re
import sys
from pathlib import Path

MARK = re.compile(r'(\s*[;:,.!?\u2014\u2026"()\u201c\u201d]+\s*)')
NAMES = {"en-us": "en-us", "en-gb": "en"}
_ready = {}


def _espeak():
    if "espeak" not in _ready:
        there = os.environ.get("ESPEAK") or next((s.submodule_search_locations[0] for n in ("piper_tts", "piper") if (s := importlib.util.find_spec(n)) and s.submodule_search_locations), None)
        if not there:
            raise SystemExit(__doc__)
        sys.path.insert(0, str(there))
        import espeakbridge
        espeakbridge.initialize(str(Path(there) / "espeak-ng-data"))
        _ready["espeak"] = espeakbridge
    return _ready["espeak"]


def phonemize(text, lang):
    if "kokoro" not in _ready:
        _ready["kokoro"] = None
        if importlib.util.find_spec("kokoro_onnx"):
            from kokoro_onnx.tokenizer import Tokenizer
            _ready["kokoro"] = Tokenizer()
    if _ready["kokoro"]:
        return _ready["kokoro"].phonemize(text, lang).strip()
    e, out = _espeak(), ""
    e.set_voice(NAMES[lang])
    for k, part in enumerate(MARK.split(text)):
        if k % 2:
            out += part
        elif part.strip():
            out += " ".join(re.sub(r"\([^)]+\)", "", p).strip() for p, _, _ in e.get_phonemes(part))
    return re.sub("[\u02b2\u0329]", "", out).strip()          # two signs that the voices do not know
