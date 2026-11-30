"""What the agent says about the welfare board. Written by code, like every other line.

Numbers are spelt in Hindi words; benefit amounts come from haq/board.py, never from a model.
"""

import re

from hisaab.haq.board import Board
from hisaab.haq.progress import Standing
from hisaab.speech.spoken_numbers import integer_words
from hisaab.speech.words import words

# Asked in so many words, these mean the board even if the model heard something else.
_WELFARE_WORDS = re.compile(
    r"labou?r card|लेबर कार्ड|मजदूर कार्ड|मज़दूर कार्ड|yojana|yojna|योजना|sarkar|sarkaar|सरकार"
    r"|board|बोर्ड|पंजीकरण|registration|रजिस्ट्रेशन|pension|पेंशन",
    re.IGNORECASE,
)
_LATIN_AGES = {
    "bees": 20, "pachchis": 25, "pachees": 25, "tees": 30, "paintis": 35, "chalis": 40,
    "chaalis": 40, "paintalis": 45, "pachas": 50, "pachaas": 50, "pachpan": 55, "saath": 60,
}  # fmt: skip
_AGE_WORDS = {integer_words(n, "hi"): n for n in range(14, 91)} | _LATIN_AGES


def asks_about_welfare(text: str) -> bool:
    return bool(_WELFARE_WORDS.search(text))


def spoken_age(text: str) -> int | None:
    """An age in years from a short reply ("चालीस साल", "40", "chalis"); None if unsure."""
    # whole words: "बत्तीस" (32) contains "तीस" (30)
    found = {_AGE_WORDS[w] for w in words(text.lower()) if w in _AGE_WORDS}
    found |= {int(d) for d in re.findall(r"\d+", text) if 14 <= int(d) <= 90}
    return found.pop() if len(found) == 1 else None


def _n(number: int) -> str:
    return integer_words(number, "hi")


def ask_age() -> str:
    return "लेबर कार्ड के लिए दो बातें पूछनी हैं। आपकी उम्र कितने साल है?"


def ask_children() -> str:
    return "क्या आपके बच्चे स्कूल या कॉलेज में पढ़ते हैं? हाँ या नहीं बोलिए।"


def offer(board: Board) -> str:
    return (
        f"बधाई हो! पिछले बारह महीनों में आपके {_n(board.min_days)} दिन के काम का हिसाब पूरा हो गया। "
        "अब आप लेबर कार्ड बनवा सकते हैं। सरकार से क्या मिल सकता है, जानना है? हाँ या नहीं बोलिए।"
    )


def progress(standing: Standing) -> str:
    """One short line after a saved entry; empty once registered."""
    if standing.profile.registered:
        return ""
    if standing.has_days:
        return f"लेबर कार्ड के लिए आपके {_n(standing.days)} दिन के काम का हिसाब है, यह काफ़ी है।"
    return (
        f"लेबर कार्ड के लिए {_n(standing.needed)} में से {_n(standing.days)} दिन हो गए, "
        f"{_n(standing.remaining)} दिन और।"
    )


def answer(standing: Standing) -> str:
    """Where the worker stands, what to take, and what the card would bring them."""
    board = standing.board
    benefits = "; ".join(b.name_hi for b in standing.benefits()[:3])
    match standing.status:
        case "registered":
            return (
                f"आपका कार्ड बना हुआ है। हर साल नवीनीकरण के लिए भी {_n(board.min_days)} दिन का काम "
                f"चाहिए, वो हिसाब हम रखते हैं। कार्ड पर मिल सकता है: {benefits}। धन्यवाद।"
            )
        case "not_eligible_age":
            return (
                f"माफ़ कीजिए, बोर्ड में {_n(board.min_age)} से {_n(board.max_age)} साल की उम्र में ही "
                "पंजीकरण होता है। आपका रोज़ का हिसाब हम रखते रहेंगे। धन्यवाद।"
            )
        case "building_days":
            return (
                f"पिछले बारह महीनों में आपके {_n(standing.days)} दिन के काम का हिसाब है। "
                f"लेबर कार्ड के लिए {_n(standing.needed)} दिन चाहिए, {_n(standing.remaining)} दिन और। "
                f"रोज़ हिसाब बोलते रहिए, पूरे होते ही हम बताएँगे। कार्ड बनने पर मिल सकता है: {benefits}। "
                "धन्यवाद।"
            )
        case _:
            return (
                f"आप दिल्ली निर्माण मज़दूर कल्याण बोर्ड में पंजीकरण करा सकते हैं, फ़ीस {_n(board.first_fee)} "
                f"रुपये। {_n(standing.days)} दिन के काम का प्रमाण आपके रोज़ के हिसाब से तैयार है, उस पर "
                "बस आपके दस्तख़त होंगे। साथ ले जाइए: उम्र का सबूत, और दिल्ली के पते का सबूत, जैसे आधार। "
                f"कार्ड बनने पर मिल सकता है: {benefits}। आपकी फ़ाइल तैयार है। धन्यवाद।"
            )


def maybe_later() -> str:
    return "ठीक है। जब जानना हो, कॉल करके बोलिए, लेबर कार्ड। धन्यवाद।"
