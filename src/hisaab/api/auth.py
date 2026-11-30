"""Who may call what: partners by a signed session cookie, the agent by a service token.

Deliberately small for the demo (one shared partner password). The session is an expiry time
signed with HMAC-SHA256, so there is no session table and nothing to leak but the secret.
"""

import hashlib
import hmac
import secrets
import time

from fastapi import HTTPException, Request, status

from hisaab.settings import get_settings

COOKIE = "hisaab_session"
SESSION_SECONDS = 12 * 3600
# Without SESSION_SECRET, sessions are signed with a key made at start-up: they work, and end
# when the server restarts.
_PROCESS_SECRET = secrets.token_hex(32)


class NotSignedInError(Exception):
    """Raised for a page request without a session; the app redirects it to /login."""


def _sign(value: str) -> str:
    secret = get_settings().session_secret.get_secret_value() or _PROCESS_SECRET
    return hmac.new(secret.encode(), value.encode(), hashlib.sha256).hexdigest()


def new_session() -> str:
    expires = str(int(time.time()) + SESSION_SECONDS)
    return f"{expires}.{_sign(expires)}"


def valid_session(cookie: str | None) -> bool:
    if not cookie or "." not in cookie:
        return False
    expires, signature = cookie.split(".", 1)
    return (
        hmac.compare_digest(signature, _sign(expires))
        and expires.isdigit()
        and int(expires) > time.time()
    )


def console_password_set() -> bool:
    return bool(get_settings().console_password.get_secret_value())


def password_ok(given: str) -> bool:
    expected = get_settings().console_password.get_secret_value()
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def require_partner(request: Request) -> None:
    """For partner APIs: 401 without a session."""
    if not valid_session(request.cookies.get(COOKIE)):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "sign in first")


def require_partner_page(request: Request) -> None:
    """For partner pages: sends the browser to /login without a session."""
    if not valid_session(request.cookies.get(COOKIE)):
        raise NotSignedInError


def require_service(request: Request) -> None:
    """For /internal: the agent's bearer token, compared in constant time."""
    token = get_settings().service_token.get_secret_value()
    given = request.headers.get("authorization", "").removeprefix("Bearer ")
    if not token or not hmac.compare_digest(given.encode(), token.encode()):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "service token required")
