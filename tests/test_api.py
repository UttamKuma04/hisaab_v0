"""The web app: partner sign-in, the agent's service token, and the agent's remote ledger."""

from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import httpx
import pytest

from hisaab.api.app import app
from hisaab.domain.models import EventType, WorkEntry
from hisaab.ledger.chain import first_broken
from hisaab.ledger.ledger import RemoteLedger
from hisaab.ledger.store import open_store
from hisaab.settings import get_settings

TOKEN = "test-service-token"


@pytest.fixture
async def client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[httpx.AsyncClient]:
    monkeypatch.setenv("SERVICE_TOKEN", TOKEN)
    monkeypatch.setenv("CONSOLE_PASSWORD", "open-sesame")
    monkeypatch.setenv("SESSION_SECRET", "x" * 32)
    get_settings.cache_clear()
    async with open_store(tmp_path / "h.db") as store:
        app.state.store = store
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    get_settings.cache_clear()


async def test_console_needs_the_password(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/workers")).status_code == 401
    page = await client.get("/console")
    assert page.status_code == 303 and page.headers["location"] == "/login"

    wrong = await client.post("/login", data={"password": "nope"})
    assert wrong.headers["location"] == "/login?wrong=1"
    right = await client.post("/login", data={"password": "open-sesame"})
    assert right.headers["location"] == "/console"
    client.cookies.update(right.cookies)
    assert (await client.get("/api/workers")).status_code == 200
    assert (await client.get("/console")).status_code == 200


async def test_internal_needs_the_service_token(client: httpx.AsyncClient) -> None:
    assert (await client.get("/internal/workers")).status_code == 401
    bad = await client.get("/internal/workers", headers={"Authorization": "Bearer wrong"})
    assert bad.status_code == 401


async def test_remote_ledger_round_trip_keeps_the_chain(client: httpx.AsyncClient) -> None:
    client.headers["Authorization"] = f"Bearer {TOKEN}"
    ledger = RemoteLedger(client)
    worker = await ledger.register_worker("+919000000009", "Asha")
    assert (await ledger.worker_by_phone("+919000000009")) == worker
    assert await ledger.worker_by_phone("+910000000000") is None
    entry = WorkEntry.model_validate(
        {"work_date": "2026-11-28", "contractor_name": "Raju", "agreed_rate": 500, "paid_amount": 0}
    )
    saved = await ledger.append(
        worker.id, EventType.ENTRY_CONFIRMED, {"entry": entry.model_dump(mode="json")}
    )
    events = await ledger.events(worker.id)
    assert events[-1].hash == saved.hash
    assert first_broken(events) is None


async def test_public_pages_and_headers(client: httpx.AsyncClient) -> None:
    page = await client.get("/")
    assert page.status_code == 200 and "Talk to Hisaab" in page.text
    assert page.headers["x-frame-options"] == "DENY"
    ledger = (await client.get("/api/talk/ledger")).json()
    assert ledger["worker"] is None and ledger["owing"] == []


async def test_partner_documents_render_for_a_worker(client: httpx.AsyncClient) -> None:
    store = app.state.store
    worker = await store.register_worker("+919000000011", "Asha")
    entry = WorkEntry(
        work_date=date.today(),
        contractor_name="Raju",
        agreed_rate=500,
        paid_amount=0,
        contractor_phone="+919812345678",
    )
    await store.append(
        worker.id, EventType.ENTRY_CONFIRMED, {"entry": entry.model_dump(mode="json")}
    )
    right = await client.post("/login", data={"password": "open-sesame"})
    client.cookies.update(right.cookies)

    detail = (await client.get(f"/api/workers/{worker.id}")).json()
    assert detail["haq"]["days"] == 1 and detail["haq"]["status"] == "building_days"
    casefile = await client.get(f"/api/workers/{worker.id}/casefile", params={"contractor": "Raju"})
    assert casefile.status_code == 200 and "Asha v. Raju" in casefile.text
    packet = await client.get(f"/api/workers/{worker.id}/packet")
    assert packet.status_code == 200
    assert "1 / 90" in packet.text and "Self-certificate" in packet.text


async def test_starts_without_any_keys(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app must come up with no keys at all: pages load, calls say voice isn't set up."""
    for name in (
        "LIVEKIT_URL",
        "LIVEKIT_API_KEY",
        "LIVEKIT_API_SECRET",
        "SESSION_SECRET",
        "CONSOLE_PASSWORD",
    ):
        monkeypatch.setenv(name, "")
    get_settings.cache_clear()
    assert (await client.get("/")).status_code == 200
    ledger = (await client.get("/api/talk/ledger")).json()
    assert ledger["voice_ready"] is False
    start = await client.post("/api/talk/start")
    assert start.status_code == 503 and "not set up" in start.json()["detail"]
    login = await client.post("/login", data={"password": "anything"})
    assert login.headers["location"] == "/login?unset=1"


async def test_sessions_work_without_a_configured_secret(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SESSION_SECRET", "")
    get_settings.cache_clear()
    right = await client.post("/login", data={"password": "open-sesame"})
    client.cookies.update(right.cookies)
    assert (await client.get("/api/workers")).status_code == 200
