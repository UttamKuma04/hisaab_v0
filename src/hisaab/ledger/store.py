"""The event store: workers plus an append-only, hash-chained event log in SQLite.

SQLite keeps local development to one file; the schema is plain SQL so it moves to Postgres
unchanged in shape. Nothing here updates or deletes an event.
"""

import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from hisaab.domain.models import Event, EventType, Worker
from hisaab.ledger.chain import GENESIS, event_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS workers (
    id TEXT PRIMARY KEY,
    phone TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    language TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    worker_id TEXT NOT NULL REFERENCES workers(id),
    type TEXT NOT NULL,
    payload TEXT NOT NULL,
    created_at TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS events_by_worker ON events(worker_id, seq);
CREATE TRIGGER IF NOT EXISTS events_append_only_update BEFORE UPDATE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_append_only_delete BEFORE DELETE ON events
BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
"""


class Store:
    def __init__(self, db: aiosqlite.Connection) -> None:
        self._db = db

    # --- workers ---------------------------------------------------------

    async def worker_by_phone(self, phone: str) -> Worker | None:
        row = await self._one(
            "SELECT id, phone, name, language FROM workers WHERE phone = ?", phone
        )
        return Worker(id=row[0], phone=row[1], name=row[2], language=row[3]) if row else None

    async def worker(self, worker_id: str) -> Worker | None:
        row = await self._one(
            "SELECT id, phone, name, language FROM workers WHERE id = ?", worker_id
        )
        return Worker(id=row[0], phone=row[1], name=row[2], language=row[3]) if row else None

    async def workers(self) -> list[Worker]:
        async with self._db.execute("SELECT id, phone, name, language FROM workers") as cur:
            rows = await cur.fetchall()
        return [Worker(id=r[0], phone=r[1], name=r[2], language=r[3]) for r in rows]

    async def register_worker(self, phone: str, name: str, language: str = "hi") -> Worker:
        worker = Worker(id=uuid.uuid4().hex[:12], phone=phone, name=name, language=language)
        await self._db.execute(
            "INSERT INTO workers (id, phone, name, language) VALUES (?, ?, ?, ?)",
            (worker.id, worker.phone, worker.name, worker.language),
        )
        await self.append(
            worker.id, EventType.WORKER_REGISTERED, {"name": name, "language": language}
        )
        return worker

    # --- events ----------------------------------------------------------

    async def append(
        self,
        worker_id: str,
        event_type: EventType,
        payload: dict[str, Any],
        at: datetime | None = None,
    ) -> Event:
        """Add one event to the end of the worker's chain, in a single transaction."""
        created_at = at or datetime.now(UTC)
        payload = json.loads(json.dumps(payload, default=str))  # store exactly what we hash
        await self._db.execute("BEGIN IMMEDIATE")
        try:
            last = await self._one(
                "SELECT hash FROM events WHERE worker_id = ? ORDER BY seq DESC LIMIT 1", worker_id
            )
            prev = last[0] if last else GENESIS
            digest = event_hash(prev, worker_id, event_type, payload, created_at)
            cur = await self._db.execute(
                "INSERT INTO events (worker_id, type, payload, created_at, prev_hash, hash)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (
                    worker_id,
                    event_type,
                    json.dumps(payload, ensure_ascii=False),
                    created_at.isoformat(),
                    prev,
                    digest,
                ),
            )
            await self._db.commit()
        except BaseException:
            await self._db.rollback()
            raise
        return Event(
            seq=cur.lastrowid or 0,
            worker_id=worker_id,
            type=event_type,
            payload=payload,
            created_at=created_at,
            prev_hash=prev,
            hash=digest,
        )

    async def events(self, worker_id: str) -> list[Event]:
        async with self._db.execute(
            "SELECT seq, worker_id, type, payload, created_at, prev_hash, hash"
            " FROM events WHERE worker_id = ? ORDER BY seq",
            (worker_id,),
        ) as cur:
            rows = await cur.fetchall()
        return [
            Event(
                seq=r[0],
                worker_id=r[1],
                type=EventType(r[2]),
                payload=json.loads(r[3]),
                created_at=datetime.fromisoformat(r[4]),
                prev_hash=r[5],
                hash=r[6],
            )
            for r in rows
        ]

    async def _one(self, sql: str, *params: Any) -> Any:
        async with self._db.execute(sql, params) as cur:
            return await cur.fetchone()


@asynccontextmanager
async def open_store(path: Path) -> AsyncIterator[Store]:
    path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(path, isolation_level=None) as db:
        await db.execute("PRAGMA journal_mode=WAL")
        await db.execute("PRAGMA busy_timeout=5000")
        await db.executescript(SCHEMA)
        yield Store(db)
