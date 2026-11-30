"""The per-worker hash chain that makes the record tamper-evident.

Each event's hash covers the previous event's hash, so changing or deleting any past event
breaks every hash after it. Canonical JSON (sorted keys, no spaces) keeps the hash stable.
"""

import hashlib
import json
from collections.abc import Iterable
from datetime import datetime
from typing import Any

from hisaab.domain.models import Event

GENESIS = "0" * 64


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def event_hash(
    prev_hash: str, worker_id: str, event_type: str, payload: dict[str, Any], created_at: datetime
) -> str:
    body = canonical(
        {
            "prev": prev_hash,
            "worker": worker_id,
            "type": event_type,
            "payload": payload,
            "at": created_at.isoformat(),
        }
    )
    return hashlib.sha256(body.encode()).hexdigest()


def first_broken(events: Iterable[Event]) -> int | None:
    """The sequence number of the first event whose hash doesn't hold, or None if all hold."""
    prev = GENESIS
    for event in events:
        expected = event_hash(prev, event.worker_id, event.type, event.payload, event.created_at)
        if event.prev_hash != prev or event.hash != expected:
            return event.seq
        prev = event.hash
    return None
