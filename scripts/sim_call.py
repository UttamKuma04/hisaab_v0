"""A real-audio daily-log call through LiveKit Cloud with a synthetic worker on the line.

uv run hisaab-agent dev            # in one terminal
uv run python scripts/sim_call.py  # in another (or against the deployed agent)
uv run python scripts/sim_call.py --haq   # the 90th day and the welfare-board questions
uv run python scripts/sim_call.py --name  # amounts first, then a bare unfamiliar name
"""

import argparse
import asyncio
import uuid

from simlib import converse

LINES = [
    "आज शादीपुर में राजू ठेकेदार के लिए चिनाई की, पाँच सौ रुपये बोले थे",
    "कुछ नहीं मिला",
    "हाँ, सही है",
]
NAME_LINES = [
    "मैंने पाँच सौ बोला था, मुझे तीन सौ मिला",
    "भाविस सोनी",
    "हाँ, सही है",
]
HAQ_LINES = [
    "आज शादीपुर में उत्तम ठेकेदार के लिए चिनाई की, पाँच सौ बोले थे, कुछ नहीं मिला",
    "हाँ, सही है",
    "हाँ, बताइए",
    "बत्तीस साल",
    "हाँ, दो बच्चे स्कूल जाते हैं",
]


async def main(lines: list[str]) -> None:
    gaps = await converse(
        f"hisaab-sim-{uuid.uuid4().hex[:6]}", "worker", lines, dispatch_metadata=""
    )
    print(
        f"\nturn gaps ms (end of worker audio -> agent's first sound): "
        f"{[round(g * 1000) for g in gaps]}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--haq", action="store_true")
    parser.add_argument("--name", action="store_true")
    args = parser.parse_args()
    asyncio.run(main(HAQ_LINES if args.haq else NAME_LINES if args.name else LINES))
