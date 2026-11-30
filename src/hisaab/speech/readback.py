"""Everything the agent says, written by code, never by a model.

Amounts and dates are spelt out in Hindi words here because the voice misreads digits with
Indian grouping. A wrong rupee figure read back to a worker is the worst bug this product can
have, so no model is allowed to produce these sentences.
"""

from datetime import date, timedelta

from hisaab.domain.models import WorkDraft, WorkEntry
from hisaab.ledger.balances import ContractorBalance
from hisaab.speech.spoken_numbers import integer_words

_MONTHS = [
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
]


def rupees(amount: int) -> str:
    return "शून्य रुपये" if amount == 0 else f"{integer_words(amount, 'hi')} रुपये"


def spoken_date(day: date, today: date) -> str:
    if day == today:
        return "आज"
    if day == today - timedelta(days=1):
        return "कल"
    return f"{integer_words(day.day, 'hi')} {_MONTHS[day.month - 1]}"


def what_to_say() -> str:
    return "आज का हिसाब बोलिए: किसके लिए काम किया, कितने रुपये बोले थे, और कितने मिले।"


def greeting(name: str | None) -> str:
    who = f"{name} जी, " if name else ""
    return f"नमस्ते {who}हिसाब में आपका स्वागत है। {what_to_say()}"


def ask_name() -> str:
    return "नमस्ते, हिसाब में आपका स्वागत है। पहले अपना नाम बताइए।"


QUESTIONS: dict[str, str] = {
    "contractor_name": "किस ठेकेदार के लिए काम किया? उनका नाम बताइए।",
    "agreed_rate": "दिन के कितने रुपये बोले थे?",
    "paid_amount": "आज कितने रुपये मिले? कुछ नहीं मिला तो बोलिए, कुछ नहीं।",
}


def question_for(field: str) -> str:
    return QUESTIONS[field]


def readback(draft: WorkDraft, today: date) -> str:
    """The confirmation question for a complete draft."""
    entry = WorkEntry.from_draft(draft, today)
    parts = [f"{spoken_date(entry.work_date, today)}, {entry.contractor_name} ठेकेदार"]
    if entry.place:
        parts.append(entry.place)
    if entry.work:
        parts.append(entry.work)
    parts.append(f"{rupees(entry.agreed_rate)} बोले थे")
    parts.append("कुछ नहीं मिला" if entry.paid_amount == 0 else f"{rupees(entry.paid_amount)} मिले")
    return "। ".join([", ".join(parts), "सही है?"])


def saved(entry: WorkEntry, balance: ContractorBalance | None, then: str = "धन्यवाद।") -> str:
    """Saved, what this contractor owes now, and whatever comes next (thanks, by default)."""
    said = "ठीक है, हिसाब लिख लिया।"
    if balance is None or balance.owed == 0:
        owed = f"{entry.contractor_name} ठेकेदार पर अभी कुछ बाकी नहीं है।"
    else:
        owed = (
            f"{entry.contractor_name} ठेकेदार पर अब तक {rupees(balance.owed)} बाकी हैं, "
            f"{integer_words(balance.days, 'hi')} दिन के काम के।"
        )
    return " ".join(part for part in (said, owed, then) if part)


def balance_answer(balances: list[ContractorBalance]) -> str:
    owing = [b for b in balances if b.owed > 0]
    if not owing:
        return "अभी किसी ठेकेदार पर आपका कुछ बाकी नहीं है।"
    lines = [f"{b.contractor_name} ठेकेदार पर {rupees(b.owed)} बाकी हैं" for b in owing[:3]]
    return "। ".join(lines) + "। आज का हिसाब भी बोलना है तो बोलिए।"


_TRY_AGAIN = {
    "contractor_name": [
        "माफ़ कीजिए, नाम ठीक से सुनाई नहीं दिया। ठेकेदार का बस नाम बोलिए।",
        "एक बार और, धीरे से, ठेकेदार का नाम बोलिए।",
    ],
    "agreed_rate": ["माफ़ कीजिए, रकम सुनाई नहीं दी। दिन के कितने रुपये बोले थे?"],
    "paid_amount": ["माफ़ कीजिए, रकम सुनाई नहीं दी। आज कितने रुपये मिले?"],
}


def try_again(question: str, attempt: int = 1, field: str | None = None) -> str:
    """A re-ask that changes with each attempt, so it never sounds like a stuck recording."""
    if field in _TRY_AGAIN:
        lines = _TRY_AGAIN[field]
        return lines[min(attempt, len(lines)) - 1]
    lead = ["माफ़ कीजिए, ठीक से सुनाई नहीं दिया।", "एक बार फिर, थोड़ा धीरे बोलिए।"]
    return f"{lead[min(attempt, len(lead)) - 1]} {question}".strip()


def correction_prompt() -> str:
    return "ठीक है, जो गलत है वो बताइए।"


def give_up() -> str:
    # Honest: nothing from this attempt was saved.
    return (
        "माफ़ कीजिए, अभी आवाज़ ठीक से नहीं आ रही, इसलिए आज का हिसाब नहीं लिखा। "
        "थोड़ी देर बाद फिर से कॉल कीजिए।"
    )


def welcome_named(name: str) -> str:
    return f"धन्यवाद {name} जी।"
