"""Jev (TypeSafe) for the closed questions the keyword fast path can't settle.

The question is the output field's description (Jev judges the material it is given), and an
answer below the confidence bar is no answer.
"""

import logging
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.models.typesafe import TypeSafeModel
from pydantic_ai.providers.typesafe import TypeSafeProvider

from hisaab.settings import Settings
from hisaab.speech.replies import ReplyKind, quick_reply

logger = logging.getLogger(__name__)


class ReplyGuess(BaseModel):
    reply: Literal["confirm", "correct", "unclear"] = Field(
        description=(
            "The assistant read something back or asked permission, and asked if it is right "
            "or whether to go ahead. Is the reply a confirmation (yes, right, ok, go ahead), a "
            "correction or refusal (no, don't, or a different amount, name, date or place), or "
            "unclear (unrelated or inaudible)?"
        )
    )


@dataclass(frozen=True)
class ReplyDecision:
    kind: ReplyKind
    confidence: float
    source: Literal["keywords", "jev", "fallback"]


class Decider:
    def __init__(self, settings: Settings) -> None:
        self._bar = settings.jev_confidence_bar
        self._model: TypeSafeModel | None = None
        key = settings.typesafe_api_key.get_secret_value()
        if key:
            self._model = TypeSafeModel(settings.jev_model, provider=TypeSafeProvider(api_key=key))

    async def reply_kind(
        self, readback: str, reply: str, bar: float | None = None
    ) -> ReplyDecision:
        """`bar` raises the confidence Jev needs, for answers that permit something."""
        quick = quick_reply(reply)
        if quick is not None:
            return ReplyDecision(quick, 1.0, "keywords")
        if self._model is None:
            return ReplyDecision(ReplyKind.UNCLEAR, 0.0, "fallback")
        try:
            result = await Agent(self._model, output_type=ReplyGuess).run(
                f"Assistant: {readback}\nCaller: {reply}"
            )
        except Exception as error:  # any Jev failure means we ask again, never guess
            logger.warning("jev_failed", extra={"error": f"{type(error).__name__}: {error}"})
            return ReplyDecision(ReplyKind.UNCLEAR, 0.0, "fallback")
        details = result.response.provider_details or {}
        confidence = float((details.get("confidence") or {}).get("reply", 0.0))
        needed = self._bar if bar is None else bar
        kind = ReplyKind(result.output.reply) if confidence >= needed else ReplyKind.UNCLEAR
        return ReplyDecision(kind, confidence, "jev")
