"""The keyword fast path for yes / no replies, before anything slower is asked.

Most confirmation turns are a single word ("haan", "sahi hai", "nahi"). Answering those from
a word list costs nothing; only a reply this can't place goes to Jev.
"""

from enum import StrEnum

from hisaab.speech.words import words as split_words


class ReplyKind(StrEnum):
    CONFIRM = "confirm"
    CORRECT = "correct"
    UNCLEAR = "unclear"


_YES = {
    "haan",
    "han",
    "ha",
    "haa",
    "haanji",
    "ji",
    "jee",
    "sahi",
    "theek",
    "thik",
    "bilkul",
    "yes",
    "ok",
    "okay",
    "हाँ",
    "हां",
    "हा",
    "जी",
    "सही",
    "ठीक",
    "बिल्कुल",
    "हाँजी",
    "हांजी",
}
_NO = {
    "nahi",
    "nahin",
    "na",
    "galat",
    "no",
    "नहीं",
    "नही",
    "ना",
    "गलत",
    "ग़लत",
}
# A reply longer than this is not a bare yes or no; it probably carries a correction.
_SHORT = 4


def quick_reply(text: str) -> ReplyKind | None:
    """CONFIRM or CORRECT when the reply is plainly one of them, None when unsure."""
    words = split_words(text)
    if not words or len(words) > _SHORT:
        return None
    yes = any(w in _YES for w in words)
    no = any(w in _NO for w in words)
    if yes and not no:
        return ReplyKind.CONFIRM
    if no and not yes:
        return ReplyKind.CORRECT
    return None


_FILLER = {
    "hello",
    "helo",
    "hallo",
    "hi",
    "namaste",
    "namaskar",
    "haan",
    "han",
    "ha",
    "haa",
    "ji",
    "jee",
    "haanji",
    "boliye",
    "bolo",
    "bol",
    "kaun",
    "kon",
    "hai",
    "ho",
    "achha",
    "acha",
    "हेलो",
    "हैलो",
    "हलो",
    "नमस्ते",
    "नमस्कार",
    "हाँ",
    "हां",
    "जी",
    "बोलिए",
    "बोलो",
    "बोल",
    "कौन",
    "है",
    "अच्छा",
    "हाँजी",
    "हांजी",
}


def is_filler(text: str) -> bool:
    """A pickup greeting or a bare "haan ji, boliye": the person is listening, not answering.

    Only meaningful where we are waiting for content (what they'll pay, the day's work), never
    where a "haan" is the answer we asked for.
    """
    words = split_words(text)
    return 0 < len(words) <= _SHORT and all(w in _FILLER for w in words)


def leading_answer(text: str) -> ReplyKind | None:
    """For a factual yes/no question the first words decide it, however long the reply:
    "हाँ, दो बच्चे स्कूल जाते हैं" is yes, "जी नहीं, अभी छोटे हैं" is no."""
    head = split_words(text)[:2]
    if any(w in _NO for w in head):
        return ReplyKind.CORRECT
    if any(w in _YES for w in head):
        return ReplyKind.CONFIRM
    return quick_reply(text)
