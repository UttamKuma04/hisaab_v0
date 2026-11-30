from datetime import date

import pytest

from hisaab.domain.models import WorkDraft
from hisaab.speech.amounts import amounts_heard, unheard
from hisaab.speech.readback import readback, rupees
from hisaab.speech.replies import ReplyKind, quick_reply
from hisaab.speech.trades import trade_in

TODAY = date(2026, 11, 28)


@pytest.mark.parametrize(
    ("text", "amount"),
    [
        ("500 bola tha", 500),
        ("1,500 milenge", 1500),
        ("paanch sau ki dihadi", 500),
        ("dedh hazaar mile", 1500),
        ("पाँच सौ बोले थे", 500),
        ("paise nahi mile, kuch nahi mila", 0),
    ],
)
def test_amounts_heard(text: str, amount: int) -> None:
    assert amount in amounts_heard(text)


def test_invented_amount_is_caught() -> None:
    assert unheard([500, 800], "paanch sau bola tha") == [800]


def test_readback_spells_amounts_in_words() -> None:
    draft = WorkDraft(contractor_name="Raju", agreed_rate=500, paid_amount=0, place="Shadipur")
    text = readback(draft, TODAY)
    assert "पाँच सौ रुपये बोले थे" in text
    assert "कुछ नहीं मिला" in text
    assert "500" not in text
    assert text.endswith("सही है?")


def test_rupees_in_indian_system() -> None:
    assert rupees(150000) == "एक लाख पचास हज़ार रुपये"


@pytest.mark.parametrize(
    ("reply", "kind"),
    [
        ("haan", ReplyKind.CONFIRM),
        ("हाँ सही है", ReplyKind.CONFIRM),
        ("nahi", ReplyKind.CORRECT),
        ("galat hai", ReplyKind.CORRECT),
        ("haan nahi pata", None),
        ("nahi chhe sau bola tha bhai kal", None),
    ],
)
def test_quick_reply(reply: str, kind: ReplyKind | None) -> None:
    assert quick_reply(reply) == kind


@pytest.mark.parametrize(
    ("text", "trade"),
    [
        ("Raju ke liye chinai ki", "chinai"),
        ("आज प्लास्टर का काम किया", "plaster"),
        ("site pe helper ka kaam", "helper"),
        ("500 bola tha", None),
    ],
)
def test_trade_in(text: str, trade: str | None) -> None:
    assert trade_in(text) == trade
