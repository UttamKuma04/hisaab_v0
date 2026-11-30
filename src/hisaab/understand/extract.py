"""From one spoken sentence to a structured day of work, during the call.

`sarvam-105b-conversations` does this because it answers in about 170 ms from India; Claude
checks the result after the call (verify.py). The model only fills fields: every
amount it returns is then checked against the transcript (speech/amounts.py), and everything
the agent says is written by code (speech/readback.py).
"""

import json
import logging
from datetime import date
from enum import StrEnum
from typing import Any

from openai import AsyncOpenAI
from pydantic import BaseModel, ValidationError

from hisaab.domain.models import WorkDraft
from hisaab.settings import Settings

logger = logging.getLogger(__name__)

MAX_TOKENS = 300


class Intent(StrEnum):
    LOG_WORK = "log_work"
    ASK_BALANCE = "ask_balance"
    REMIND = "remind"
    WELFARE = "welfare"
    OTHER = "other"


class Heard(BaseModel):
    intent: Intent
    draft: WorkDraft


SYSTEM = """You turn what a daily-wage worker in India says on a phone call into fields.
The worker speaks Hindi, Hinglish, Bhojpuri-flavoured Hindi or Bengali. Today is {today}.

Call the record tool exactly once. Rules:
- intent: log_work if they describe work, wages or payment; ask_balance if they ask how much
  is owed or pending ("kitna baaki", "kitne paise baaki"); remind if they ask us to call or
  remind a contractor about their money ("Raju ko yaad dilao", "Raju ko phone karo",
  "thekedar se paise ke liye bolo"), with contractor_name if said; welfare if they ask about
  a labour card, the construction workers' board, government schemes or benefits, or how
  many days of work they have ("labour card kaise banega", "sarkar se kya milega", "kitne
  din ho gaye"); otherwise other.
- Only fill a field the worker actually said in this message. Never guess. Leave it null.
- agreed_rate is the day's wage that was promised ("500 bola tha", "paanch sau ki dihadi").
- paid_amount is what they received for that day. "paise nahi mile" / "kuch nahi mila" means 0.
- Amounts are whole rupees as integers: "paanch sau" = 500, "dedh hazaar" = 1500.
- work_date as YYYY-MM-DD: "aaj" = today, "kal" = yesterday when talking about past work.
- contractor_name is the person's name without "thekedar" / "ji" (e.g. "Raju").
- place is the locality or site; work is the kind of work, as the worker said it ("chinai ki"
  -> "chinai"; also plaster, painting, helper, tile, sariya, mazdoori).
- Write contractor_name, place and work in Roman letters even if the worker spoke in
  Devanagari or Bengali script: "राजू" -> "Raju", "प्लास्टर" -> "plaster".

Example: "Aaj Shadipur mein Raju thekedar ke liye chinai ki, paanch sau bola tha"
-> intent log_work, work_date {today}, place "Shadipur", contractor_name "Raju",
   work "chinai", agreed_rate 500, paid_amount null (not said).
{context}"""

RECORD_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "record",
        "description": "Record what the worker said about their day's work.",
        "parameters": {
            "type": "object",
            "properties": {
                "intent": {"type": "string", "enum": [i.value for i in Intent]},
                "work_date": {"type": ["string", "null"], "description": "YYYY-MM-DD"},
                "place": {"type": ["string", "null"]},
                "work": {
                    "type": ["string", "null"],
                    "description": "Kind of work done: chinai, plaster, painting, helper...",
                },
                "contractor_name": {"type": ["string", "null"]},
                "contractor_phone": {"type": ["string", "null"]},
                "agreed_rate": {"type": ["integer", "null"]},
                "paid_amount": {"type": ["integer", "null"]},
            },
            "required": ["intent"],
        },
    },
}


def sarvam_client(settings: Settings) -> AsyncOpenAI:
    """Sarvam's chat API speaks the OpenAI shape; it authenticates by its own header."""
    key = settings.sarvam_api_key.get_secret_value()
    return AsyncOpenAI(
        base_url=settings.sarvam_llm_base_url,
        api_key=key,
        default_headers={"api-subscription-key": key},
    )


class Extractor:
    def __init__(self, settings: Settings) -> None:
        self._client = sarvam_client(settings)
        self._model = settings.extract_model

    async def hear(
        self, text: str, today: date, draft: WorkDraft | None = None, asked: str | None = None
    ) -> Heard:
        context = ""
        if draft is not None and draft.model_dump(exclude_none=True):
            context = (
                "\nThe worker is correcting or completing this record; return only the fields "
                f"this message changes or adds: {draft.model_dump_json(exclude_none=True)}"
            )
        if asked:
            context += (
                f"\nThe assistant just asked: {asked}\nA short reply answers that question: a "
                "bare name is the contractor_name, a bare amount is the amount asked for."
            )
        response = await self._client.chat.completions.create(
            model=self._model,
            messages=[
                {
                    "role": "system",
                    "content": SYSTEM.format(today=today.isoformat(), context=context),
                },
                {"role": "user", "content": text},
            ],
            tools=[RECORD_TOOL],  # type: ignore[list-item]
            tool_choice="required",
            max_tokens=MAX_TOKENS,
            temperature=0,
        )
        return parse_record(response.choices[0].message.tool_calls, text)


def parse_record(tool_calls: Any, text: str) -> Heard:
    """The tool call as a Heard; an unreadable or missing call is OTHER with an empty draft."""
    if not tool_calls:
        logger.warning("extract_no_tool_call", extra={"text": text})
        return Heard(intent=Intent.OTHER, draft=WorkDraft())
    try:
        args = json.loads(tool_calls[0].function.arguments)
        intent = Intent(args.pop("intent", Intent.OTHER))
        return Heard(intent=intent, draft=WorkDraft.model_validate(args))
    except (json.JSONDecodeError, ValueError, ValidationError) as error:
        logger.warning("extract_bad_tool_call", extra={"error": str(error)})
        return Heard(intent=Intent.OTHER, draft=WorkDraft())
