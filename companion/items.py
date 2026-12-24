"""What firefighters bring out of the cabin instead of a passenger: a phone, a laptop, a suitcase ... with a battery that burns or got too hot.

(words of a story, what it is called, its model). The models: build/cabin_items.py, 1 a bucket with something small in it, 2 a laptop, 3 a suitcase, 4 a backpack,
5 a camera, 6 a scooter, 7 a hair dryer, 8 a power bank."""
import re

ITEMS = (
    (r"suitcase|trolley case", "suitcase", 3),
    (r"backpack|rucksack", "backpack", 4),
    (r"hoverboard", "hoverboard", 4),
    (r"scooter", "scooter", 6),
    (r"hair ?dryer", "hair dryer", 7),
    (r"power bank", "power bank", 8),
    (r"\bvape\b", "vape", 1),
    (r"earphone", "earphone", 1),
    (r"camera (battery|bag)", "camera", 5),
    (r"\blaptop(?! batter)", "laptop", 2),
    (r"\btablet\b(?!s)", "tablet", 2),
    (r"smart ?watch", "watch", 1),
    (r"\bphone\b(?! message)", "phone", 1),
)
NAMES = [name for _, name, _ in ITEMS]
OFTEN = 0.7                             # how often there is something to carry out when the pilot sends them in without a story


def find(cat, text):
    """[name, model] of what a story is about, or None."""
    for words, name, k in ITEMS if cat == "fir" else ():            # elsewhere a phone is only talked about
        if re.search("(?i)" + words, text):
            return [name, 1 if k == 8 and "bucket" in text else k]           # somebody has put it into water already
    return None


def some(rng, sure=False):
    """Anything, or None: there was nothing to carry. sure: the pilot asked for one."""
    if not sure and rng.random() > OFTEN:
        return None
    _, name, k = rng.choice(ITEMS)
    return [name, k]


def one(name):
    return ("an " if name[0] in "aeiou" else "a ") + name
