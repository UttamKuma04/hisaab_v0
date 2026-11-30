"""Every sentence of the reminder, to the worker and to the contractor. Written by code.

The opening line to the contractor names who is calling and says the call is recorded. It is
fixed here and the call script always speaks it first; nothing can remove it.
"""

from datetime import date, datetime, timedelta

from hisaab.domain.models import ContractorResponse, ReminderRequest, ResponseKind
from hisaab.reminder.case import News
from hisaab.reminder.policy import within_window
from hisaab.speech.phone import spoken_mobile
from hisaab.speech.readback import rupees, spoken_date
from hisaab.speech.spoken_numbers import integer_words

_WEEKDAYS = ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"]


def future_date(day: date, today: date) -> str:
    if day == today:
        return "आज"
    if day == today + timedelta(days=1):
        return "कल"
    return f"{_WEEKDAYS[day.weekday()]}, {spoken_date(day, today)}"


# --- to the worker ---------------------------------------------------------


def which_contractor() -> str:
    return "किस ठेकेदार को याद दिलाना है? उनका नाम बताइए।"


def nobody_owes() -> str:
    return "अभी किसी ठेकेदार पर आपका कुछ बाकी नहीं है, तो याद दिलाने की ज़रूरत नहीं। धन्यवाद।"


def no_calls_left(name: str) -> str:
    return (
        f"{name} जी को पहले ही दो बार याद दिलाया जा चुका है, अब और कॉल नहीं करेंगे। "
        "आपका पूरा हिसाब रिकॉर्ड में है। धन्यवाद।"
    )


def ask_number(name: str) -> str:
    return f"{name} जी का मोबाइल नंबर बोलिए।"


def bad_number() -> str:
    return "नंबर पूरा नहीं आया। दस अंकों का मोबाइल नंबर एक बार फिर बोलिए।"


def consent(request: ReminderRequest) -> str:
    """Exactly what will happen, so the worker's yes is informed."""
    return (
        f"मैं {request.contractor_name} जी को {spoken_mobile(request.contractor_phone)} पर कॉल "
        f"करके बताऊँगी कि आपके {integer_words(request.days, 'hi')} दिन के "
        f"{rupees(request.owed)} बाकी हैं, और पूछूँगी कि कब तक देंगे। उन्हें आपका नाम बताया "
        "जाएगा, और कॉल रिकॉर्ड होगी। कॉल करूँ?"
    )


def booked(name: str, now: datetime) -> str:
    when = "थोड़ी देर में" if within_window(now) else "सुबह दस बजे के बाद"
    return (
        f"ठीक है, {when} {name} जी को कॉल कर दूँगी। "
        "जो जवाब मिलेगा, अगली बार कॉल करने पर बता दूँगी। धन्यवाद।"
    )


def declined() -> str:
    return "ठीक है, कॉल नहीं करूँगी। धन्यवाद।"


def news_line(item: News, today: date) -> str:
    name = item.contractor_name
    r = item.response
    if item.kind == "no_reply":
        return f"{name} जी ने कॉल उठाई, पर कोई जवाब नहीं दिया।"
    if r is None:
        return f"{name} जी ने याद दिलाने वाली कॉल नहीं उठाई।"
    match r.kind:
        case ResponseKind.PROMISE:
            when = f"{future_date(r.promised_date, today)} तक " if r.promised_date else ""
            amount = rupees(r.amount) if r.amount else "पैसे"
            return f"{name} जी ने कहा है कि वे {when}{amount} देंगे। उनकी बात रिकॉर्ड है।"
        case ResponseKind.SAYS_PAID:
            return f"{name} जी कहते हैं कि वे पैसे दे चुके हैं। उनकी बात रिकॉर्ड है।"
        case ResponseKind.DISPUTE | ResponseKind.REFUSES:
            return f"{name} जी ने हिसाब नहीं माना। उनकी बात रिकॉर्ड है।"
        case ResponseKind.THREAT:
            return f"{name} जी से बात ठीक नहीं रही। हमारी टीम आपसे बात करेगी। आप ध्यान रखिए।"
        case ResponseKind.UNCLEAR | ResponseKind.CLARIFY | ResponseKind.OFF_TOPIC:
            return f"{name} जी से साफ़ जवाब नहीं मिला।"


# --- to the contractor -------------------------------------------------------


def contractor_opening(request: ReminderRequest, worker_name: str, today: date) -> str:
    """Who is calling and that it is recorded, before anything else. Never shortened."""
    return (
        f"नमस्ते {request.contractor_name} जी। मैं हिसाब की तरफ़ से बोल रही हूँ, "
        f"{worker_name} जी के काम के बारे में। यह कॉल रिकॉर्ड हो रही है। "
        f"{worker_name} जी ने आपके लिए {spoken_date(request.first_day, today)} से "
        f"{spoken_date(request.last_day, today)} तक {integer_words(request.days, 'hi')} दिन "
        f"काम किया। उनके {rupees(request.owed)} बाकी हैं। {when_will_you_pay()}"
    )


def when_will_you_pay() -> str:
    return "आप ये पैसे कब तक देंगे?"


def ask_when() -> str:
    return "किस तारीख तक देंगे?"


def date_has_passed() -> str:
    return "वह तारीख तो निकल चुकी है। आगे की किस तारीख तक देंगे?"


def date_too_far() -> str:
    return "यह तो बहुत आगे की तारीख है। तीन महीने के अंदर किस तारीख तक देंगे?"


def promise_readback(response: ContractorResponse, today: date) -> str:
    assert response.promised_date is not None and response.amount is not None
    return (
        f"तो आप {future_date(response.promised_date, today)} तक {rupees(response.amount)} "
        "देंगे, सही है?"
    )


def promise_noted(worker_name: str) -> str:
    return f"धन्यवाद। मैं {worker_name} जी को बता दूँगी।"


def disagreement_noted(worker_name: str) -> str:
    return f"ठीक है, आपकी बात रिकॉर्ड हो गई है। मैं {worker_name} जी को बता दूँगी। धन्यवाद।"


def ask_again_when() -> str:
    return "ठीक है। तो आप कब तक और कितने देंगे?"


def contractor_try_again(question: str) -> str:
    return f"माफ़ कीजिए, ठीक से सुनाई नहीं दिया। {question}"


def explain_again(request: ReminderRequest, worker_name: str) -> str:
    """For "kya bol rahe ho?": who we are and what is owed, in one breath, then the question."""
    return (
        f"मैं हिसाब से बोल रही हूँ। {worker_name} जी ने आपके लिए "
        f"{integer_words(request.days, 'hi')} दिन काम किया था, उनके {rupees(request.owed)} "
        f"बाकी हैं। {when_will_you_pay()}"
    )


def back_to_topic(worker_name: str, question: str) -> str:
    return f"जी, मैं सिर्फ़ {worker_name} जी के पैसों के बारे में पूछ रही हूँ। {question}"


def goodbye() -> str:
    return "धन्यवाद।"
