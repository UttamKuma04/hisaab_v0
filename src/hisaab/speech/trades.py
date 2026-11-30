"""The kind of work, found by word list when the model leaves it out.

Trades on a site are a small, closed vocabulary, so a lookup is more reliable than asking the
model (which kept dropping "chinai" even with an example in the prompt).
"""

import re

from hisaab.speech.words import DEVANAGARI_WORD

# canonical name -> words a worker may say for it (Roman and Devanagari)
TRADES: dict[str, tuple[str, ...]] = {
    "chinai": ("chinai", "chunai", "चिनाई", "चुनाई", "masonry"),
    "plaster": ("plaster", "plastar", "प्लास्टर", "पलस्तर"),
    "painting": ("painting", "paint", "putty", "पेंटिंग", "पेंट", "पुट्टी"),
    "tile": ("tile", "tiles", "tiling", "टाइल"),
    "sariya": ("sariya", "saria", "bar bending", "सरिया"),
    "shuttering": ("shuttering", "centring", "centering", "शटरिंग"),
    "helper": ("helper", "beldari", "beldar", "हेल्पर", "बेलदारी", "बेलदार"),
    "mazdoori": ("mazdoori", "majdoori", "labour", "मज़दूरी", "मजदूरी"),
    "electrician": ("bijli", "wiring", "electrician", "बिजली", "वायरिंग"),
    "plumbing": ("plumbing", "plumber", "प्लंबिंग", "पाइप"),
    "loading": ("loading", "unloading", "palledari", "लोडिंग", "पल्लेदारी"),
}
_PATTERNS = [
    (name, re.compile("|".join(rf"(?<![{DEVANAGARI_WORD}]){re.escape(w)}" for w in words), re.I))
    for name, words in TRADES.items()
]


def trade_in(text: str) -> str | None:
    for name, pattern in _PATTERNS:
        if pattern.search(text):
            return name
    return None
