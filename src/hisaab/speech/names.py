"""A person's name from a short spoken answer, without a model.

When the agent has just asked "which contractor?", the reply is a name. Names are exactly
what a language model is worst at ("भाविस सोनी" comes back as nothing), so the answer to a
name question is read here: drop the filler, and when the caller repeats or corrects
themselves ("भाविस, भाविस सोनी", "...land भाई, Bhavya Soni") the last clean phrase wins.
"""

import re

from hisaab.speech.spoken_numbers import integer_words
from hisaab.speech.words import words

_FILLER = {
    "mera", "meraa", "naam", "nam", "hai", "hain", "ji", "jee", "unka", "unke", "uska", "ka",
    "ke", "ki", "thekedar", "thekedaar", "contractor", "saab", "sahab", "sir", "bhai", "wala",
    "मेरा", "नाम", "है", "हैं", "जी", "उनका", "उनके", "उसका", "का", "के", "की", "ठेकेदार",
    "साहब", "सर", "भाई", "वाला", "वो", "वह",
}  # fmt: skip
_NUMBER_WORDS = {integer_words(n, "hi") for n in range(0, 101)} | {
    "सौ", "हज़ार", "हजार", "sau", "hazaar", "hazar", "rupaye", "rupees", "रुपये", "रुपए",
    "nahi", "नहीं", "kuch", "कुछ",
}  # fmt: skip
_MAX_WORDS = 3
_CLAUSE = re.compile(r"[,।.!?;]+")


def spoken_name(text: str) -> str | None:
    """The name in a short reply, or None if no clause of it looks like a name."""
    for clause in reversed([c for c in _CLAUSE.split(text) if c.strip()]):
        if any(ch.isdigit() for ch in clause):
            continue
        name = [w for w in words(clause) if w.lower() not in _FILLER]
        if not 1 <= len(name) <= _MAX_WORDS or any(w.lower() in _NUMBER_WORDS for w in name):
            continue
        return " ".join(w.capitalize() if w.isascii() else w for w in name)
    return None
