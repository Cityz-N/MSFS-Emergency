"""Adds words to companion/data/speech.json.gz that nobody has said before, written by hand, and puts the new sentences together from known words.
For small changes to the stories when kokoro-onnx is not installed; make_speech.py does it properly and makes this unnecessary.

    python -X utf8 add_words.py"""
import gzip
import json
import sys
from pathlib import Path

ROOT = next(p for p in Path(__file__).resolve().parents if (p / "companion" / "events.py").is_file())
sys.path.insert(0, str(ROOT / "companion"))
import voices  # noqa: E402

# word: (American, British); one of them if both say it the same way
WORDS = {
    "agrees": ("ɐɡɹˈiːz",), "boat": ("bˈoʊt", "bˈəʊt"), "boats": ("bˈoʊts", "bˈəʊts"), "buoy": ("bˈuːi", "bˈɔɪ"), "certain": ("sˈɜːʔn", "sˈɜːtən"), "circle": ("sˈɜːkəl",), "circles": ("sˈɜːkəlz",),
    "cleanest": ("klˈiːnɪst",), "colleagues": ("kˈɑːliːɡz", "kˈɒliːɡz"), "cones": ("kˈoʊnz", "kˈəʊnz"), "evacuation": ("ɪvˌækjuːˈeɪʃən",), "explaining": ("ɛksplˈeɪnɪŋ", "ɛksplˈeɪnɪŋ"), "families": ("fˈæmɪliz", "fˈamɪliz"),
    "ferry": ("fˈɛɹi",), "filmed": ("fˈɪlmd",), "finally": ("fˈaɪnəli",), "fishing": ("fˈɪʃɪŋ",), "flares": ("flˈɛɹz", "flˈeəz"), "float": ("flˈoʊt", "flˈəʊt"), "forth": ("fˈɔːɹθ", "fˈɔːθ"),
    "grandmother": ("ɡɹˈændmʌðɚ", "ɡɹˈandmʌðə"), "hardest": ("hˈɑːɹdɪst", "hˈɑːdɪst"), "hats": ("hˈæts", "hˈats"), "helicopter": ("hˈɛlɪkˌɑːptɚ", "hˈɛlɪkˌɒptə"), "mast": ("mˈæst", "mˈast"), "mood": ("mˈuːd",),
    "nods": ("nˈɑːdz", "nˈɒdz"), "often": ("ˈɔfən", "ˈɒfən"), "operator": ("ˈɑːpɚɹˌeɪɾɚ", "ˈɒpəɹˌeɪtə"), "paramedic": ("pˌæɹəmˈɛdɪk", "pˌaɹəmˈɛdɪk"), "paramedics": ("pˌæɹəmˈɛdɪks", "pˌaɹəmˈɛdɪks"),
    "picking": ("pˈɪkɪŋ",), "pity": ("pˈɪɾi", "pˈɪti"), "rafts": ("ɹˈæfts", "ɹˈafts"), "repair": ("ɹᵻpˈɛɹ", "ɹɪpˈeə"), "reporter": ("ɹᵻpˈɔːɹɾɚ", "ɹɪpˈɔːtə"), "rotor": ("ɹˈoʊɾɚ", "ɹˈəʊtə"),
    "sailing": ("sˈeɪlɪŋ",), "setting": ("sˈɛɾɪŋ", "sˈɛtɪŋ"), "shore": ("ʃˈɔːɹ", "ʃˈɔː"), "square": ("skwˈɛɹ", "skwˈeə"), "Sunday": ("sˈʌndeɪ",), "swim": ("swˈɪm",), "title": ("tˈaɪɾəl", "tˈaɪtəl"),
    "train": ("tɹˈeɪn",), "windy": ("wˈɪndi",), "yellow": ("jˈɛloʊ", "jˈɛləʊ"),
}


def main():
    file = ROOT / "companion" / "data" / "speech.json.gz"
    d = json.loads(gzip.decompress(file.read_bytes()).decode("utf-8"))
    new = 0
    for w, p in WORDS.items():
        for lang, x in ((voices.US, p[0]), (voices.GB, p[-1])):
            new += w not in d["words"][lang]
            d["words"][lang].setdefault(w, x)
    have = {c for lang in d["say"].values() for x in lang.values() for c in x}
    odd = {c for p in WORDS.values() for x in p for c in x} - have
    if odd:
        sys.exit(f"signs that the voices have never seen: {odd}")
    file.write_bytes(gzip.compress(json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9, mtime=0))
    print(f"{new} words added")


if __name__ == "__main__":
    main()
