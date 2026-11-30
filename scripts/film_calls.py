"""Record the demo film's four calls through a real agent, both voices, with timings.

    AGENT_NAME=hisaab-film HISAAB_DB_PATH=<film.db> uv run hisaab-agent dev   # one terminal
    AGENT_NAME=hisaab-film HISAAB_DB_PATH=<film.db> \\
        uv run python scripts/film_calls.py <out dir>                         # another

Runs on its own agent name and database, so it never touches the live demo. Mukul's and
Uttam's lines are spoken by Cartesia voices; everything Hisaab says is the real agent. The
worker gives a number that is not on the dial allowlist, so no phone rings: the reminder is
handed to the simulated contractor in a room instead.

Writes 1-day90, 2-remind, 3-contractor and 4-news as .wav (both sides) and .json (timings).
"""

import asyncio
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

import simlib
from simlib import Recorder, converse

from hisaab.ledger.store import open_store
from hisaab.reminder import case
from hisaab.reminder.dispatch import place
from hisaab.settings import get_settings

MUKUL = "910fb75e-1d20-4840-ac63-ac6b26a71bdc"  # Cartesia "Dev", warm Hindi male
UTTAM = "20e68f5c-08e5-42d0-8e9b-6e716fd1ae66"  # Cartesia "Vivek", low and grounded

DAY_90 = [
    "आज शादीपुर में उत्तम ठेकेदार के लिए चिनाई की, पाँच सौ बोले थे, कुछ नहीं मिला।",
    "हाँ, सही है।",
    "हाँ, बताइए।",
    "बत्तीस साल।",
    "हाँ, दो बच्चे स्कूल जाते हैं।",
]
REMIND = [
    "उत्तम को याद दिला दो, पैसे नहीं दिए।",
    "नौ आठ सात छह पाँच, चार तीन दो एक शून्य",  # not on the allowlist: nothing really rings
    "हाँ, कॉल कर दीजिए।",
]
CONTRACTOR = ["हाँ भाई, शनिवार तक दे दूँगा।", "हाँ, सही है।"]
IN_HOURS = datetime(2026, 1, 1, 6, 30, tzinfo=UTC)  # 12:00 IST


def room() -> str:
    return f"hisaab-film-{uuid.uuid4().hex[:6]}"


async def record(
    out: Path, name: str, room_name: str, who: str, lines: list[str], dispatch: str | None
) -> None:
    print(f"\n── {name} ──")
    recorder = Recorder()
    await converse(room_name, who, lines, dispatch_metadata=dispatch, recorder=recorder)
    recorder.save(out / name)


async def main(out: Path) -> None:
    settings = get_settings()
    assert settings.agent_name != "hisaab", "set AGENT_NAME so the live agent isn't used"
    out.mkdir(parents=True, exist_ok=True)
    db = Path(settings.db_path)
    for f in db.parent.glob(db.name + "*"):
        f.unlink()
    subprocess.run([sys.executable, "scripts/seed_demo.py", "--contractor", "Uttam"], check=True)

    simlib.VOICES["worker"] = MUKUL
    simlib.VOICES["contractor"] = UTTAM

    await record(out, "1-day90", room(), "worker", DAY_90, "")
    await asyncio.sleep(6)
    await record(out, "2-remind", room(), "worker", REMIND, "")
    await asyncio.sleep(6)

    async with open_store(settings.db_path) as store:
        worker = await store.worker_by_phone(settings.demo_phone)
        assert worker is not None
        pending = case.pending(await store.events(worker.id))
        assert pending, "no reminder was booked; see the agent log"
        contractor_room = await place(
            settings, store, worker, pending[-1], dial=False, now=IN_HOURS
        )

    await record(out, "3-contractor", contractor_room, "contractor", CONTRACTOR, None)
    await asyncio.sleep(14)  # Claude re-reads the contractor call
    await record(out, "4-news", room(), "worker", [], "")
    print(f"\nrecorded to {out}")


if __name__ == "__main__":
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    asyncio.run(main(Path(sys.argv[1])))
