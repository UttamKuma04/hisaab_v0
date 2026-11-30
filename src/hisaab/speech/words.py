"""Splitting spoken Hindi/Hinglish into words.

Devanagari vowel signs are combining marks that `\\w` doesn't match, so the block is added by
hand, minus the danda (। U+0964, ॥ U+0965): Sarvam ends sentences with it, and a word list
looking for "हाँ" must match "हाँ।".
"""

import re

DEVANAGARI_WORD = r"\w\u0900-\u0963\u0966-\u097F"
WORD = re.compile(rf"[{DEVANAGARI_WORD}]+")


def words(text: str) -> list[str]:
    return [w.lower() for w in WORD.findall(text)]
