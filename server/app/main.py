import hmac
from pathlib import Path
from fastapi.staticfiles import StaticFiles
from .auth import router as auth_router
from .rooms import router as rooms_router
from .chat import router as chat_router
from .dm import router as dm_router
from .alerts import router as alerts_router
from .people import router as people_router
from .room_admin import router as room_admin_router
from .chat_media import router as chat_media_router
from .profile import router as profile_router
from .presence import router as presence_router
from .school_onboarding import router as school_onboarding_router
from .school_integrations import router as school_integrations_router
from .manager import router as manager_router
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from .config import settings
from .db import pool
from .migrations import run_migrations


@asynccontextmanager
async def lifespan(app: FastAPI):
    await pool.open(wait=True, timeout=30)
    await run_migrations()
    yield
    await pool.close()


app = FastAPI(title="Ethiconsortia API", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None, telemetry={"logs": False})

class _RequestBodyTooLarge(Exception):
    pass


class SecurityMiddleware:
    """Bound API request bodies and add defensive response headers."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        is_api = path.startswith("/api/")
        max_body = 1024 * 1024
        if path == "/api/profile/avatar":
            max_body = 3 * 1024 * 1024
        elif path.endswith("/messages-with-attachments"):
            max_body = 105 * 1024 * 1024
        elif path.endswith("/attachments"):
            max_body = 55 * 1024 * 1024

        received = 0
        response_started = False

        async def secure_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                headers = list(message.get("headers", []))
                security_headers = (
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    (b"strict-transport-security", b"max-age=31536000"),
                    (b"x-permitted-cross-domain-policies", b"none"),
                    (b"cross-origin-resource-policy", b"same-origin"),
                )
                existing = {key.lower() for key, _ in headers}
                for key, value in security_headers:
                    if key not in existing:
                        headers.append((key, value))
                if is_api:
                    headers = [
                        (key, value) for key, value in headers
                        if key.lower() not in (b"cache-control", b"pragma")
                    ]
                    headers.extend((
                        (b"cache-control", b"no-store"),
                        (b"pragma", b"no-cache"),
                    ))
                message["headers"] = headers
            await send(message)

        if path != "/health":
            headers_in = {key.lower(): value for key, value in scope.get("headers", [])}
            supplied_secret = headers_in.get(b"x-ethiconsortia-proxy-token", b"")
            try:
                supplied_secret = supplied_secret.decode("ascii")
            except UnicodeDecodeError:
                supplied_secret = ""
            if not settings.api_proxy_secret or not hmac.compare_digest(
                supplied_secret, settings.api_proxy_secret
            ):
                response = JSONResponse(
                    {"detail": "Requests must pass through the trusted application gateway."},
                    status_code=403,
                )
                await response(scope, receive, secure_send)
                return

        if is_api:
            headers_in = {key.lower(): value for key, value in scope.get("headers", [])}
            method = scope.get("method", "GET").upper()
            if method not in ("GET", "HEAD", "OPTIONS"):
                raw_origin = headers_in.get(b"origin")
                origin = raw_origin.decode("latin-1").rstrip("/") if raw_origin else ""
                allowed_origins = {
                    value.strip().rstrip("/")
                    for value in settings.cors_origins.split(",")
                    if value.strip() and value.strip() != "*"
                }
                app_origin = settings.app_url.strip().rstrip("/")
                if app_origin.startswith(("http://", "https://")):
                    allowed_origins.add(app_origin)
                # The production Vercel domain is explicitly trusted even if a
                # local-development CORS value is accidentally left configured.
                allowed_origins.add("https://ethiconsortia.vercel.app")
                if not origin or origin not in allowed_origins:
                    response = JSONResponse(
                        {"detail": "Untrusted request origin."}, status_code=403
                    )
                    await response(scope, receive, secure_send)
                    return

            content_length = headers_in.get(b"content-length")
            if content_length:
                try:
                    if int(content_length) > max_body:
                        response = JSONResponse(
                            {"detail": "Request body too large."}, status_code=413
                        )
                        await response(scope, receive, secure_send)
                        return
                except ValueError:
                    pass

        async def limited_receive():
            nonlocal received
            message = await receive()
            if is_api and message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > max_body:
                    raise _RequestBodyTooLarge()
            return message

        try:
            await self.app(scope, limited_receive if is_api else receive, secure_send)
        except _RequestBodyTooLarge:
            if response_started:
                return
            response = JSONResponse({"detail": "Request body too large."}, status_code=413)
            await response(scope, receive, secure_send)


app.add_middleware(SecurityMiddleware)


@app.get("/health")
async def health():
    async with pool.connection() as conn:
        await conn.execute("select 1")
    return {"status": "ok"}

WEB = Path(__file__).resolve().parents[2] / "web"
app.include_router(auth_router)
app.include_router(rooms_router)
app.include_router(chat_router)
app.include_router(dm_router)
app.include_router(alerts_router)
app.include_router(people_router)
app.include_router(room_admin_router)
app.include_router(chat_media_router)
app.include_router(profile_router)
app.include_router(presence_router)
app.include_router(school_onboarding_router)
app.include_router(school_integrations_router)
app.include_router(manager_router)
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")