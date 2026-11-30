"""Spoken days resolved by code: "kal", "parson", "shanivar", "5 tarikh".

A promise date is evidence, so it can't depend on a model's calendar arithmetic (a model
resolved "agle shanivar", said on a Saturday, to a date five weeks out). When the words name a
day we can resolve, our date wins; when they don't, the model's date stands and the readback
checks it.
"""

import re
from datetime import date, timedelta

from hisaab.speech.words import words as split_words

_WEEKDAYS: dict[str, int] = {
    **dict.fromkeys(["somvar", "सोमवार", "monday"], 0),
    **dict.fromkeys(["mangalvar", "mangalwar", "मंगलवार", "tuesday"], 1),
    **dict.fromkeys(["budhvar", "budhwar", "बुधवार", "wednesday"], 2),
    **dict.fromkeys(["guruvar", "guruwar", "गुरुवार", "brihaspativar", "thursday"], 3),
    **dict.fromkeys(["shukravar", "shukrawar", "शुक्रवार", "friday"], 4),
    **dict.fromkeys(["shanivar", "shaniwar", "शनिवार", "saturday"], 5),
    **dict.fromkeys(["ravivar", "raviwar", "रविवार", "itvar", "इतवार", "sunday"], 6),
}
_TOMORROW = {"kal", "कल", "tomorrow"}
_DAY_AFTER = {"parson", "parso", "परसों", "परसो"}
_TODAY = {"aaj", "आज", "today"}
_DATE_OF_MONTH = re.compile(r"(\d{1,2})\s*(?:tarikh|tareekh|तारीख|तारीख़|date)")
_MONTHS: dict[str, int] = {
    **{
        m: i
        for i, m in enumerate(
            [
                "january",
                "february",
                "march",
                "april",
                "may",
                "june",
                "july",
                "august",
                "september",
                "october",
                "november",
                "december",
            ],
            start=1,
        )
    },
    **{
        m: i
        for i, m in enumerate(
            [
                "जनवरी",
                "फ़रवरी",
                "मार्च",
                "अप्रैल",
                "मई",
                "जून",
                "जुलाई",
                "अगस्त",
                "सितंबर",
                "अक्टूबर",
                "नवंबर",
                "दिसंबर",
            ],
            start=1,
        )
    },
    "फरवरी": 2,
    "सितम्बर": 9,
    "नवम्बर": 11,
    "दिसम्बर": 12,
}
_DAY_MONTH = re.compile(rf"(\d{{1,2}})\s*({'|'.join(_MONTHS)})")


def spoken_day(text: str, today: date) -> date | None:
    """The future day the words name, or None if they name none (or several)."""
    lowered = text.lower()
    if m := _DAY_MONTH.search(lowered):
        # "11 December" means the next 11 December; a past one is past (the script says so)
        return _day_of_month(int(m.group(1)), _MONTHS[m.group(2)], today)
    if m := _DATE_OF_MONTH.search(lowered):
        return _next_date_of_month(int(m.group(1)), today)
    words = set(split_words(lowered))
    found = {
        *(today for w in words if w in _TODAY),
        *(today + timedelta(days=1) for w in words if w in _TOMORROW),
        *(today + timedelta(days=2) for w in words if w in _DAY_AFTER),
        *(_next_weekday(_WEEKDAYS[w], today) for w in words if w in _WEEKDAYS),
    }
    return found.pop() if len(found) == 1 else None


def _next_weekday(weekday: int, today: date) -> date:
    """The next such weekday after today ("shanivar" said on a Saturday is next Saturday)."""
    ahead = (weekday - today.weekday()) % 7 or 7
    return today + timedelta(days=ahead)


def _next_date_of_month(day: int, today: date) -> date | None:
    for month_offset in (0, 1):
        year, month = today.year, today.month + month_offset
        if month > 12:
            year, month = year + 1, 1
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate >= today:
            return candidate
    return None


def _day_of_month(day: int, month: int, today: date) -> date | None:
    """This year's date if it is still ahead or within the last month, else next year's."""
    try:
        this_year = date(today.year, month, day)
    except ValueError:
        return None
    if this_year >= today - timedelta(days=31):
        return this_year  # a recent past date stays past, so the contractor hears it has passed
    try:
        return date(today.year + 1, month, day)
    except ValueError:
        return None
