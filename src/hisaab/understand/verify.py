"""After the call: Claude checks every confirmed entry against the whole conversation.

Off the live path on purpose (Claude's first token is ~1 s; the live turn can't afford it).
A mismatch never edits the record: it adds an `entry.needs_review` event, so the original,
what the worker confirmed, and why it was flagged all stay in the chain.
"""

import logging
from datetime import date
from typing import Literal

from anthropic import AsyncAnthropic
from pydantic import BaseModel, Field

from hisaab.domain.models import ContractorResponse, WorkEntry
from hisaab.settings import Settings

logger = logging.getLogger(__name__)

MAX_TOKENS = 4000

SYSTEM = """You audit wage records for daily-wage workers in India. A voice assistant spoke
with a worker in Hindi or Hinglish, extracted a day's work, read it back, and the worker
confirmed it. Check the confirmed record against the full transcript.

Judge only what the transcript supports. A field is wrong if the worker said something
different, including in a later correction; a field the worker never mentioned is fine when
it is empty. Amounts are rupees. Be strict about amounts, dates and the contractor's name:
these records may be used to recover unpaid wages."""


class FieldIssue(BaseModel):
    field: Literal[
        "work_date",
        "contractor_name",
        "agreed_rate",
        "paid_amount",
        "place",
        "work",
    ]
    recorded: str
    heard: str = Field(description="What the transcript actually supports for this field.")


class Verdict(BaseModel):
    status: Literal["verified", "needs_review"]
    issues: list[FieldIssue]
    note: str = Field(description="One sentence for a caseworker, in English.")


RESPONSE_SYSTEM = """You audit recorded reminder calls. A voice assistant phoned a contractor
in India on behalf of a daily-wage worker, said the worker's wages were unpaid, and asked when
the contractor would pay. Read the whole transcript and say what the contractor actually
committed to, judged only from the contractor's own words. Today is {today}.

kind: promise (will pay), says_paid (claims already paid), dispute (disagrees with days, rate
or amount), refuses, threat (threatens or abuses), or unclear. A promise is confirmed only if
the contractor said yes when the assistant read the date and amount back. matches_record is
false if the recorded response gets the kind, date, amount or confirmation wrong."""


class ResponseVerdict(BaseModel):
    kind: Literal["promise", "dispute", "says_paid", "refuses", "threat", "unclear"]
    promised_date: str | None = Field(description="YYYY-MM-DD, or null if no day was given.")
    amount: int | None
    confirmed_by_contractor: bool
    matches_record: bool
    note: str = Field(description="One sentence for a caseworker, in English.")


class Verifier:
    def __init__(self, settings: Settings) -> None:
        self._client = AsyncAnthropic(api_key=settings.anthropic_api_key.get_secret_value())
        self._model = settings.verify_model

    async def check(self, entry: WorkEntry, transcript: str) -> Verdict:
        response = await self._client.messages.parse(
            model=self._model,
            max_tokens=MAX_TOKENS,
            system=SYSTEM,
            output_config={"effort": "low"},
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"<transcript>\n{transcript}\n</transcript>\n\n"
                        f"<confirmed_record>\n{entry.model_dump_json()}\n</confirmed_record>"
                    ),
                }
            ],
            output_format=Verdict,
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            logger.warning("verify_no_verdict", extra={"stop_reason": response.stop_reason})
            return Verdict(
                status="needs_review",
                issues=[],
                note=f"Automatic check gave no verdict ({response.stop_reason}); review by hand.",
            )
        return response.parsed_output

    async def check_response(
        self, recorded: ContractorResponse, transcript: str, today: date
    ) -> ResponseVerdict | None:
        """Claude's own reading of the contractor's answer; None if it gave no verdict."""
        response = await self._client.messages.parse(
            model=self._model,
            max_tokens=MAX_TOKENS,
            system=RESPONSE_SYSTEM.format(today=today.isoformat()),
            output_config={"effort": "low"},
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"<transcript>\n{transcript}\n</transcript>\n\n"
                        f"<recorded_response>\n{recorded.model_dump_json()}\n</recorded_response>"
                    ),
                }
            ],
            output_format=ResponseVerdict,
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            logger.warning("verify_no_verdict", extra={"stop_reason": response.stop_reason})
            return None
        return response.parsed_output
