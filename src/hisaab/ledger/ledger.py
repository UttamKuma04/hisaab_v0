"""The ledger as the rest of the code sees it, wherever it is kept.

`Ledger` is the six operations the calls, the dispatcher and the after-call work need. Two
implementations: `Store` (SQLite, in this process: tests, local runs, and the API server
itself) and `RemoteLedger` (the API over HTTPS: the deployed agent, which never holds the
database or its credentials).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Protocol

import httpx

from hisaab.domain.models import Event, EventType, Worker
from hisaab.ledger.store import open_store
from hisaab.settings import Settings


class Ledger(Protocol):
    async def worker_by_phone(self, phone: str) -> Worker | None: ...

    async def worker(self, worker_id: str) -> Worker | None: ...

    async def workers(self) -> list[Worker]: ...

    async def register_worker(self, phone: str, name: str, language: str = "hi") -> Worker: ...

    async def append(
        self,
        worker_id: str,
        event_type: EventType,
        payload: dict[str, Any],
        at: datetime | None = None,
    ) -> Event: ...

    async def events(self, worker_id: str) -> list[Event]: ...


class RemoteLedger:
    """The ledger behind the API's /internal routes, authorised by the service token."""

    def __init__(self, client: httpx.AsyncClient) -> None:
        self._http = client

    async def worker_by_phone(self, phone: str) -> Worker | None:
        response = await self._http.get("/internal/workers/by-phone", params={"phone": phone})
        return None if response.status_code == 404 else _worker(response)

    async def worker(self, worker_id: str) -> Worker | None:
        response = await self._http.get(f"/internal/workers/{worker_id}")
        return None if response.status_code == 404 else _worker(response)

    async def workers(self) -> list[Worker]:
        response = await self._http.get("/internal/workers")
        response.raise_for_status()
        return [Worker.model_validate(w) for w in response.json()]

    async def register_worker(self, phone: str, name: str, language: str = "hi") -> Worker:
        response = await self._http.post(
            "/internal/workers", json={"phone": phone, "name": name, "language": language}
        )
        return _worker(response)

    async def append(
        self,
        worker_id: str,
        event_type: EventType,
        payload: dict[str, Any],
        at: datetime | None = None,
    ) -> Event:
        if at is not None:
            raise ValueError("the server stamps the time of remote events")
        response = await self._http.post(
            f"/internal/workers/{worker_id}/events",
            json={"type": event_type.value, "payload": payload},
        )
        response.raise_for_status()
        return Event.model_validate(response.json())

    async def events(self, worker_id: str) -> list[Event]:
        response = await self._http.get(f"/internal/workers/{worker_id}/events")
        response.raise_for_status()
        return [Event.model_validate(e) for e in response.json()]


def _worker(response: httpx.Response) -> Worker:
    response.raise_for_status()
    return Worker.model_validate(response.json())


@asynccontextmanager
async def open_ledger(settings: Settings) -> AsyncIterator[Ledger]:
    """The API's ledger when `API_URL` is set (deployed agent), else the local SQLite file."""
    if settings.api_url:
        token = settings.service_token.get_secret_value()
        async with httpx.AsyncClient(
            base_url=settings.api_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=10,
        ) as client:
            yield RemoteLedger(client)
    else:
        async with open_store(settings.db_path) as store:
            yield store
