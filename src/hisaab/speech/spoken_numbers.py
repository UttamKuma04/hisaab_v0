"""Numbers as the words the voice should say, in the Indian system (lakh, crore).

The voice misreads digits with Indian grouping ("2,00,000" came out near "twenty thousand",
"1,35,000" near "135k"), and reads words correctly. So every
figure is spelt out just before synthesis; the caption and the number guard keep the digits.
"""

import re
from decimal import Decimal, InvalidOperation
from typing import Literal

NumberLanguage = Literal["en", "hi"]

_EN_SMALL = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_EN_TENS = ["_", "_", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_HI_0_TO_99 = [
    "शून्य",
    "एक",
    "दो",
    "तीन",
    "चार",
    "पाँच",
    "छह",
    "सात",
    "आठ",
    "नौ",
    "दस",
    "ग्यारह",
    "बारह",
    "तेरह",
    "चौदह",
    "पंद्रह",
    "सोलह",
    "सत्रह",
    "अठारह",
    "उन्नीस",
    "बीस",
    "इक्कीस",
    "बाईस",
    "तेईस",
    "चौबीस",
    "पच्चीस",
    "छब्बीस",
    "सत्ताईस",
    "अट्ठाईस",
    "उनतीस",
    "तीस",
    "इकतीस",
    "बत्तीस",
    "तैंतीस",
    "चौंतीस",
    "पैंतीस",
    "छत्तीस",
    "सैंतीस",
    "अड़तीस",
    "उनतालीस",
    "चालीस",
    "इकतालीस",
    "बयालीस",
    "तैंतालीस",
    "चवालीस",
    "पैंतालीस",
    "छियालीस",
    "सैंतालीस",
    "अड़तालीस",
    "उनचास",
    "पचास",
    "इक्यावन",
    "बावन",
    "तिरपन",
    "चौवन",
    "पचपन",
    "छप्पन",
    "सत्तावन",
    "अट्ठावन",
    "उनसठ",
    "साठ",
    "इकसठ",
    "बासठ",
    "तिरसठ",
    "चौंसठ",
    "पैंसठ",
    "छियासठ",
    "सड़सठ",
    "अड़सठ",
    "उनहत्तर",
    "सत्तर",
    "इकहत्तर",
    "बहत्तर",
    "तिहत्तर",
    "चौहत्तर",
    "पचहत्तर",
    "छिहत्तर",
    "सतहत्तर",
    "अठहत्तर",
    "उन्यासी",
    "अस्सी",
    "इक्यासी",
    "बयासी",
    "तिरासी",
    "चौरासी",
    "पचासी",
    "छियासी",
    "सत्तासी",
    "अट्ठासी",
    "नवासी",
    "नब्बे",
    "इक्यानवे",
    "बानवे",
    "तिरानवे",
    "चौरानवे",
    "पचानवे",
    "छियानवे",
    "सत्तानवे",
    "अट्ठानवे",
    "निन्यानवे",
]

# Indian place values, largest first: crore, lakh, thousand, hundred.
_PLACES: tuple[tuple[int, str, str], ...] = (
    (10_000_000, "crore", "करोड़"),
    (100_000, "lakh", "लाख"),
    (1_000, "thousand", "हज़ार"),
    (100, "hundred", "सौ"),
)
# Spoken multipliers a reply may already use: "1.35 lakh", "65 hazaar", "135k", "2L".
SCALES: dict[str, int] = {
    **dict.fromkeys(["k", "thousand", "hazaar", "hazar", "हज़ार", "हजार"], 1_000),
    **dict.fromkeys(["l", "lakh", "lakhs", "lac", "लाख"], 100_000),
    **dict.fromkeys(["cr", "crore", "crores", "करोड़", "करोड़"], 10_000_000),
}
_DIGITS = r"\d+(?:,\d{2,3})*(?:\.\d+)?"
_SCALE_WORDS = "|".join(sorted(SCALES, key=len, reverse=True))
# A number, optionally followed by a multiplier. Digits glued to letters or inside a code
# ("KHE-BS-01", "v2") are left alone; a letter after a multiplier means it was a word ("5 kids").
NUMBER = re.compile(
    rf"(?<![\w.])(?<!\w-)({_DIGITS})(?:\s*({_SCALE_WORDS})(?![A-Za-z]))?(?![\w])",
    re.IGNORECASE,
)


def integer_words(number: int, language: NumberLanguage) -> str:
    if number < 100:
        return _below_hundred(number, language)
    for value, english, hindi in _PLACES:
        if number >= value:
            head, rest = divmod(number, value)
            words = f"{integer_words(head, language)} {english if language == 'en' else hindi}"
            return words if rest == 0 else f"{words} {integer_words(rest, language)}"
    raise AssertionError(number)


def decimal_words(value: Decimal, language: NumberLanguage) -> str:
    """32.5 -> "thirty-two point five", "साढ़े बत्तीस"; 3.6 -> "तीन दशमलव छह"."""
    whole = int(value)
    fraction = str(value.normalize()).partition(".")[2]
    if language == "hi" and fraction == "5" and whole >= 1:
        return {1: "डेढ़", 2: "ढाई"}.get(whole, f"साढ़े {integer_words(whole, 'hi')}")
    point = "point" if language == "en" else "दशमलव"
    digits = " ".join(_below_hundred(int(digit), language) for digit in fraction)
    return f"{integer_words(whole, language)} {point} {digits}"


def number_words(text: str, scale: str | None, language: NumberLanguage) -> str:
    """One written figure ("2,00,000", "32.5", "1.35" with "lakh") as words."""
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation:
        return text
    if scale:
        value *= SCALES[scale.lower()]
    if value == value.to_integral_value():
        return integer_words(int(value), language)
    return decimal_words(value, language)


def spell_numbers(text: str, language: NumberLanguage) -> str:
    return NUMBER.sub(lambda m: number_words(m.group(1), m.group(2), language), text)


def _below_hundred(number: int, language: NumberLanguage) -> str:
    if language == "hi":
        return _HI_0_TO_99[number]
    if number < 20:
        return _EN_SMALL[number]
    tens, ones = divmod(number, 10)
    return _EN_TENS[tens] if ones == 0 else f"{_EN_TENS[tens]}-{_EN_SMALL[ones]}"
