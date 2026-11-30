"""What the contractor's reply means, during the reminder call.

The same split as the daily log: Sarvam classifies and fills fields live, code guards the
amount and the date, and Claude re-reads the whole call afterwards (understand/verify.py).
"""

import json
import logging
from datetime import date
from typing import Any

from pydantic import ValidationError

from hisaab.domain.models import ContractorResponse, ResponseKind
from hisaab.settings import Settings
from hisaab.speech.amounts import unheard
from hisaab.speech.days import spoken_day
from hisaab.understand.extract import sarvam_client

logger = logging.getLogger(__name__)

MAX_TOKENS = 300
SYSTEM = """A contractor in India was just told, on a recorded phone call, that a worker's
wages are unpaid, and asked when they will pay. Classify the contractor's reply. The reply is
Hindi or Hinglish. Today is {today} ({weekday}). The amount owed is {owed} rupees.

Call the respond tool exactly once:
- promise: they say they will pay ("Saturday ko de dunga", "agle hafte", "5 tarikh tak",
  "haan de denge"). promised_date as YYYY-MM-DD if they named a day ("kal" = tomorrow,
  "parson" = day after tomorrow, a weekday = its next occurrence), else null. amount only if
  they named a figure, else null.
- says_paid: they claim the worker was already paid.
- dispute: they disagree with the days, the rate or the amount; put their reason in reason.
- refuses: they won't pay and give no reason.
- threat: they threaten, abuse or intimidate the worker or the caller.
- clarify: they ask what this is about, who is calling, or to repeat ("kya bol rahe ho?",
  "kaun bol raha hai?", "samjha nahi", "phir se bolo", "kaunsa Mukul?").
- off_topic: they say something unrelated (small talk, jokes, "khana kha liya?").
- unclear: only if the words make no sense or are cut off.
reason is a short English summary of what they said, for any kind."""

RESPOND_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "respond",
        "description": "Record what the contractor answered.",
        "parameters": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": [k.value for k in ResponseKind]},
                "promised_date": {"type": ["string", "null"], "description": "YYYY-MM-DD"},
                "amount": {"type": ["integer", "null"]},
                "reason": {"type": ["string", "null"]},
            },
            "required": ["kind"],
        },
    },
}

_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class ResponseReader:
    def __init__(self, settings: Settings) -> None:
        self._client = sarvam_client(settings)
        self._model = settings.extract_model

    async def hear(self, text: str, today: date, owed: int) -> ContractorResponse:
        prompt = SYSTEM.format(
            today=today.isoformat(), weekday=_WEEKDAYS[today.weekday()], owed=owed
        )
        completion = await self._client.chat.completions.create(
            model=self._model,
            messages=[{"role": "system", "content": prompt}, {"role": "user", "content": text}],
            tools=[RESPOND_TOOL],  # type: ignore[list-item]
            tool_choice="required",
            max_tokens=MAX_TOKENS,
            temperature=0,
        )
        response = parse_response(completion.choices[0].message.tool_calls)
        return guarded(response, text, today)


def parse_response(tool_calls: Any) -> ContractorResponse:
    if not tool_calls:
        return ContractorResponse(kind=ResponseKind.UNCLEAR)
    try:
        return ContractorResponse.model_validate(json.loads(tool_calls[0].function.arguments))
    except (json.JSONDecodeError, ValidationError) as error:
        logger.warning("respond_bad_tool_call", extra={"error": str(error)})
        return ContractorResponse(kind=ResponseKind.UNCLEAR)


def guarded(response: ContractorResponse, text: str, today: date) -> ContractorResponse:
    """Resolve a spoken day in code, and drop an amount the contractor can't be heard saying.
    Whether the date is usable (not past, not too far) is the call script's question: it has
    to tell the contractor why it is asking again."""
    update: dict[str, Any] = {}
    if response.amount is not None and unheard([response.amount], text):
        update["amount"] = None
    if response.kind is ResponseKind.PROMISE and (named := spoken_day(text, today)):
        update["promised_date"] = named
    return response.model_copy(update=update) if update else response
