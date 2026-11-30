"""Which rupee amounts a transcript actually contains: the guard on extracted numbers.

A language model can invent a figure, so an
amount the model returns is only trusted if the worker can be heard saying it. Amounts the
worker said as digits ("500") or as words ("paanch sau", "पाँच सौ", "dedh hazaar") count.
"""

import re

from hisaab.speech.spoken_numbers import integer_words

_DIGITS = re.compile(r"\d[\d,]*")
_LATIN_UNITS = {
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "paanch": 5,
    "panch": 5,
    "chhe": 6,
    "che": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "bees": 20,
    "pachas": 50,
    "pachaas": 50,
}
_LATIN_SCALES = {"sau": 100, "so": 100, "hazaar": 1000, "hazar": 1000, "hajar": 1000}


def _hindi_words_to_numbers() -> dict[str, int]:
    """Spelt-out Hindi numbers up to a day's plausible wage range, as text -> value."""
    return {integer_words(n, "hi"): n for n in range(0, 20_001)}


_HINDI = _hindi_words_to_numbers()
_HINDI_LONGEST_FIRST = sorted(_HINDI, key=len, reverse=True)


def amounts_heard(text: str) -> set[int]:
    found: set[int] = set()
    for match in _DIGITS.findall(text):
        found.add(int(match.replace(",", "")))
    lowered = text.lower()
    for words in _HINDI_LONGEST_FIRST:
        if words in lowered:
            found.add(_HINDI[words])
    found |= _latin_amounts(lowered)
    if re.search(r"kuch nahi|कुछ नहीं|nahi mila|नहीं मिला|zero|शून्य", lowered):
        found.add(0)
    return found


def _latin_amounts(text: str) -> set[int]:
    """'paanch sau' -> 500, 'do hazaar' -> 2000, 'dedh hazaar' -> 1500, 'dhai sau' -> 250."""
    found: set[int] = set()
    words = re.findall(r"[a-z]+", text)
    fractions = {"dedh": 1.5, "dhai": 2.5, "dhaai": 2.5}
    for i, word in enumerate(words[:-1]):
        scale = _LATIN_SCALES.get(words[i + 1])
        if scale is None:
            continue
        if word in _LATIN_UNITS:
            found.add(_LATIN_UNITS[word] * scale)
        elif word in fractions:
            found.add(int(fractions[word] * scale))
    return found


def unheard(amounts: list[int | None], text: str) -> list[int]:
    """The given amounts that the text does not contain."""
    heard = amounts_heard(text)
    return [a for a in amounts if a is not None and a not in heard]
