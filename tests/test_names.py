"""Names from short spoken answers."""

import pytest

from hisaab.speech.names import spoken_name


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("भाविस, भाविस सोनी।", "भाविस सोनी"),
        ("भावि सोनी। भावि सोनी।", "भावि सोनी"),
        ("इसकी माता land भाई, Bhavya Soni.", "Bhavya Soni"),
        ("राजू ठेकेदार", "राजू"),
        ("mera naam Mukul hai", "Mukul"),
        ("Uttam ji", "Uttam"),
        ("पाँच सौ", None),
        ("500", None),
        ("मुझे नहीं पता कि उनका पूरा नाम क्या है", None),
    ],
)
def test_spoken_name(said: str, name: str | None) -> None:
    assert spoken_name(said) == name
