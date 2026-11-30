"""A whole call in text, against the real models and the real store (no audio).

    uv run python scripts/text_call.py                     # scripted worker lines
    uv run python scripts/text_call.py --script haq        # the 90th day, then the board
    uv run python scripts/text_call.py --interactive       # type the worker's lines yourself

Runs exactly what the voice agent runs per turn, then the after-call checks, so it's the
fastest way to see extraction, Jev, the ledger and Claude's verification work together.
"""

import argparse
import asyncio
import os
import time
from datetime import date

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")

from hisaab.agent.aftercall import after_call
from hisaab.agent.call import DailyLogCall
from hisaab.ledger.store import open_store
from hisaab.settings import get_settings
from hisaab.understand.decide import Decider
from hisaab.understand.extract import Extractor
from hisaab.understand.verify import Verifier

SCRIPTS = {
    "log": [
        "Aaj Shadipur mein Raju thekedar ke liye chinai ki, paanch sau bola tha",
        "kuch nahi mila",
        "nahi, chhe sau bola tha",
        "haan sahi hai",
    ],
    "haq": [  # as the speech-to-text writes it: Devanagari
        "आज शादीपुर में उत्तम ठेकेदार के लिए चिनाई की, पाँच सौ बोले थे, कुछ नहीं मिला।",
        "हाँ, सही है।",
        "हाँ, बताइए।",
        "बत्तीस साल।",
        "हाँ, दो बच्चे स्कूल जाते हैं।",
    ],
    "ask": ["मुझे सरकार से क्या मिल सकता है?", "चालीस साल", "नहीं"],
}


async def main(interactive: bool, script: str) -> None:
    settings = get_settings()
    async with open_store(settings.db_path) as store:
        call = DailyLogCall(
            store=store,
            extractor=Extractor(settings),
            decider=Decider(settings),
            phone=settings.demo_phone,
            today=date.today(),
        )
        print(f"AGENT  {(await call.opening()).text}")
        lines = iter(SCRIPTS[script])
        while True:
            text = input("WORKER > ") if interactive else next(lines, None)
            if text is None:
                break
            if not interactive:
                print(f"WORKER {text}")
            started = time.perf_counter()
            reply = await call.hear(text)
            print(f"AGENT  {reply.text}   [{(time.perf_counter() - started) * 1000:.0f} ms]")
            if reply.end_call:
                break
        started = time.perf_counter()
        await after_call(call, Verifier(settings), call_id="text-call")
        print(f"\nafter-call checks done in {(time.perf_counter() - started) * 1000:.0f} ms")
        assert call.worker is not None
        for event in (await store.events(call.worker.id))[-(1 + 2 * len(call.confirmed)) :]:
            print(f"  {event.type:<20} {event.hash[:12]}  {str(event.payload)[:140]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--interactive", action="store_true")
    parser.add_argument("--script", choices=SCRIPTS, default="log")
    args = parser.parse_args()
    asyncio.run(main(args.interactive, args.script))
