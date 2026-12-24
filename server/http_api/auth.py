"""Optional password authentication for browser sessions and API clients."""

import asyncio
import hashlib
import hmac
import logging
import secrets
import time
from aiohttp import web
from .common import respond_json

log = logging.getLogger("h3.auth")

COOKIE_NAME = "h3_session"
SESSION_TTL = 7 * 24 * 3600
_KEY_DOMAIN = b"minimax-h3-studio-auth-v1"
_PUBLIC_API_PATHS = frozenset({"/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout", "/api/health"})


def _signing_key(password: str) -> bytes:
    return hmac.digest(_KEY_DOMAIN, password.encode("utf-8"), "sha256")


def issue_token(password: str, *, ttl: int = SESSION_TTL, now: int | None = None) -> str:
    exp = int(time.time() if now is None else now) + ttl
    nonce = secrets.token_hex(16)
    payload = f"{exp}.{nonce}"
    sig = hmac.new(_signing_key(password), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_token(token: str | None, password: str, *, now: int | None = None) -> bool:
    if not token or not password:
        return False
    parts = token.split(".")
    if len(parts) != 3:
        return False
    exp_raw, nonce, sig = parts
    try:
        exp = int(exp_raw)
    except ValueError:
        return False
    current = int(time.time() if now is None else now)
    if exp < current:
        return False
    payload = f"{exp_raw}.{nonce}"
    expected = hmac.new(_signing_key(password), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected)


def _bearer_token(request: web.Request) -> str | None:
    header = request.headers.get("Authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() == "bearer" and value:
        return value.strip()
    return None


def is_authenticated(request: web.Request) -> bool:
    password = request.app["settings"].auth_password
    if not password:
        return True
    bearer = _bearer_token(request)
    if bearer and (hmac.compare_digest(bearer, password) or verify_token(bearer, password)):
        return True
    cookie = request.cookies.get(COOKIE_NAME)
    return verify_token(cookie, password)


def _is_secure_request(request: web.Request) -> bool:
    if request.secure:
        return True
    forwarded = request.headers.get("X-Forwarded-Proto", "")
    first = forwarded.split(",", 1)[0].strip().lower()
    return first == "https"


def _requires_auth(path: str) -> bool:
    if path in _PUBLIC_API_PATHS:
        return False
    return (
        path == "/api"
        or path.startswith("/api/")
        or path == "/files"
        or path.startswith("/files/")
        or path == "/ca.crt"
    )


@web.middleware
async def auth_middleware(request: web.Request, handler):
    if request.app["settings"].auth_password and _requires_auth(request.path):
        if not is_authenticated(request):
            return web.json_response(
                {"success": False, "message": "Authentication required.", "auth_required": True},
                status=401,
                headers={"Cache-Control": "no-store"},
            )
    return await handler(request)


async def status(request: web.Request):
    enabled = bool(request.app["settings"].auth_password)
    return respond_json(
        {"enabled": enabled, "authenticated": is_authenticated(request)},
        headers={"Cache-Control": "no-store"},
    )


async def login(request: web.Request):
    expected = request.app["settings"].auth_password
    if not expected:
        return respond_json(
            {"enabled": False, "authenticated": True},
            headers={"Cache-Control": "no-store"},
        )
    password = ""
    if request.content_type == "application/json":
        try:
            body = await request.json()
        except Exception:
            body = {}
        if isinstance(body, dict):
            password = str(body.get("password") or "")
    else:
        post = await request.post()
        password = str(post.get("password") or "")

    if not hmac.compare_digest(password, expected):
        log.warning("Rejected login attempt from %s", request.remote)
        await asyncio.sleep(0.35)
        return web.json_response(
            {"success": False, "message": "Incorrect password.", "auth_required": True},
            status=401,
            headers={"Cache-Control": "no-store"},
        )

    token = issue_token(expected)
    response = respond_json(
        {"enabled": True, "authenticated": True},
        headers={"Cache-Control": "no-store"},
    )
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=SESSION_TTL,
        httponly=True,
        samesite="Lax",
        secure=_is_secure_request(request),
        path="/",
    )
    log.info("Authenticated browser session from %s", request.remote)
    return response


async def logout(request: web.Request):
    response = respond_json(
        {"authenticated": False},
        headers={"Cache-Control": "no-store"},
    )
    response.del_cookie(COOKIE_NAME, path="/")
    return response
