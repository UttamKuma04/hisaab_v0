"""Live check of extraction (Sarvam), reply decisions (Jev) and verification (Claude).

uv run python scripts/smoke_understand.py
"""

import asyncio
import time
from datetime import date

from hisaab.domain.models import WorkDraft, WorkEntry
from hisaab.settings import get_settings
from hisaab.speech.readback import readback
from hisaab.understand.decide import Decider
from hisaab.understand.extract import Extractor
from hisaab.understand.verify import Verifier

UTTERANCES = [
    "Aaj Shadipur mein Raju thekedar ke liye chinai ki, paanch sau bola tha, paise nahi mile",
    "आज राजू ठेकेदार के साथ प्लास्टर का काम किया, 600 की दिहाड़ी, 200 मिले",
    "Raju par kitna baaki hai?",
]
REPLIES = ["haan sahi hai", "nahi, chhe sau bola tha", "arre woh baad mein dekhenge"]


async def main() -> None:
    settings = get_settings()
    today = date.today()
    extractor = Extractor(settings)
    for text in UTTERANCES:
        started = time.perf_counter()
        heard = await extractor.hear(text, today)
        print(
            f"{(time.perf_counter() - started) * 1000:5.0f} ms  {heard.intent:<12} "
            f"{heard.draft.model_dump(exclude_none=True)}\n         {text}"
        )

    draft = WorkDraft(contractor_name="Raju", agreed_rate=500, paid_amount=0, place="Shadipur")
    question = readback(draft, today)
    print("\nreadback:", question)
    decider = Decider(settings)
    for reply in REPLIES:
        started = time.perf_counter()
        decision = await decider.reply_kind(question, reply)
        print(
            f"{(time.perf_counter() - started) * 1000:5.0f} ms  {decision.kind:<8} "
            f"{decision.confidence:.2f} {decision.source:<8} {reply}"
        )

    entry = WorkEntry.from_draft(draft.model_copy(update={"agreed_rate": 600}), today)
    transcript = f"Worker: {UTTERANCES[0]}\nAgent: {question}\nWorker: haan sahi hai"
    started = time.perf_counter()
    verdict = await Verifier(settings).check(entry, transcript)
    print(
        f"\nverify {(time.perf_counter() - started) * 1000:5.0f} ms"
        " (record says 600, worker said 500):"
        f"\n  {verdict.model_dump()}"
    )


asyncio.run(main())
