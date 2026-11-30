"""The Hisaab web app: the public call demo, partner sign-in, the console, and /internal.

uv run hisaab-api            # http://localhost:8000
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, Form, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from hisaab.api import internal, partner, talk
from hisaab.api.auth import (
    COOKIE,
    SESSION_SECONDS,
    NotSignedInError,
    console_password_set,
    new_session,
    password_ok,
    require_partner_page,
)
from hisaab.ledger.store import open_store
from hisaab.settings import get_settings

HERE = Path(__file__).parent
PAGES = HERE / "pages"


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with open_store(get_settings().db_path) as store:
        app.state.store = store
        yield


app = FastAPI(title="Hisaab", lifespan=lifespan, docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.include_router(internal.router)
app.include_router(partner.router)
app.include_router(talk.router)


@app.exception_handler(NotSignedInError)
async def to_login(request: Request, _: NotSignedInError) -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


@app.middleware("http")
async def security_headers(request: Request, call_next):  # type: ignore[no-untyped-def]
    response: Response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.get("/", include_in_schema=False)
async def talk_page() -> FileResponse:
    return FileResponse(PAGES / "talk.html")


@app.get("/login", include_in_schema=False)
async def login_page() -> FileResponse:
    return FileResponse(PAGES / "login.html")


@app.post("/login", include_in_schema=False)
async def login(request: Request, password: str = Form("")) -> RedirectResponse:
    if not console_password_set():
        return RedirectResponse("/login?unset=1", status_code=303)
    if not password_ok(password):
        return RedirectResponse("/login?wrong=1", status_code=303)
    response = RedirectResponse("/console", status_code=303)
    response.set_cookie(
        COOKIE,
        new_session(),
        max_age=SESSION_SECONDS,
        httponly=True,
        samesite="lax",
        secure=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
    )
    return response


@app.get("/logout", include_in_schema=False)
async def logout() -> RedirectResponse:
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE)
    return response


@app.get("/console", include_in_schema=False, dependencies=[Depends(require_partner_page)])
async def console_page() -> FileResponse:
    return FileResponse(PAGES / "console.html")


@app.get("/health", include_in_schema=False)
async def health() -> dict[str, str]:
    return {"ok": "yes"}


def main() -> None:
    uvicorn.run(
        "hisaab.api.app:app",
        host="127.0.0.1",
        port=8000,
        proxy_headers=True,
        forwarded_allow_ips="*",
    )
