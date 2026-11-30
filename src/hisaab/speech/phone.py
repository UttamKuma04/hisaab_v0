"""Indian mobile numbers: heard as digits, read back one digit at a time."""

from hisaab.speech.spoken_numbers import integer_words
from hisaab.speech.words import words as split_words

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
# Digits as people say them one by one: "nau aath saat...", "नौ आठ सात..."
_DIGIT_WORDS = {
    **dict.fromkeys(["शून्य", "ज़ीरो", "जीरो", "zero", "shunya", "sunya"], "0"),
    **dict.fromkeys(["एक", "ek"], "1"),
    **dict.fromkeys(["दो", "do"], "2"),
    **dict.fromkeys(["तीन", "teen", "tin"], "3"),
    **dict.fromkeys(["चार", "char", "chaar"], "4"),
    **dict.fromkeys(["पाँच", "पांच", "paanch", "panch"], "5"),
    **dict.fromkeys(["छह", "छः", "छे", "छै", "chhe", "che", "chhah"], "6"),
    **dict.fromkeys(["सात", "saat", "sat"], "7"),
    **dict.fromkeys(["आठ", "aath", "ath"], "8"),
    **dict.fromkeys(["नौ", "nau", "no"], "9"),
}


def _spoken_digits(text: str) -> str:
    """Digits and digit words in order; other words are ignored ("mera number hai ...")."""
    out = []
    for token in split_words(text.translate(_DEVANAGARI_DIGITS)):
        if token.isdigit():
            out.append(token)
        elif token in _DIGIT_WORDS:
            out.append(_DIGIT_WORDS[token])
    return "".join(out)


def parse_mobile(text: str) -> str | None:
    """'98765 43210', '+91 98765-43210', '०९८७६५४३२१०', 'नौ आठ सात छह पाँच ...' ->
    '+919876543210'; else None."""
    digits = _spoken_digits(text)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    return None


def spoken_mobile(phone: str) -> str:
    """The ten digits as Hindi words, in groups of five, the way people say a number."""
    digits = phone.removeprefix("+91")
    words = [integer_words(int(d), "hi") for d in digits]
    return f"{' '.join(words[:5])}, {' '.join(words[5:])}"
