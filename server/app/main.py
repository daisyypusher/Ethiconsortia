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


app = FastAPI(title="Ethiconsortia API", lifespan=lifespan, telemetry={"logs": False})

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

        headers_in = {key.lower(): value for key, value in scope.get("headers", [])}
        content_length = headers_in.get(b"content-length")
        if is_api and content_length:
            try:
                if int(content_length) > max_body:
                    response = JSONResponse({"detail": "Request body too large."}, status_code=413)
                    await response(scope, receive, self._secure_send(send, path))
                    return
            except ValueError:
                pass

        received = 0
        response_started = False

        async def secure_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                response_headers = list(message.get("headers", []))
                security_headers = (
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    (b"strict-transport-security", b"max-age=31536000"),
                    (b"x-permitted-cross-domain-policies", b"none"),
                )
                existing = {key.lower() for key, _ in response_headers}
                for key, value in security_headers:
                    if key not in existing:
                        response_headers.append((key, value))
                if is_api:
                    response_headers = [
                        (key, value) for key, value in response_headers
                        if key.lower() not in (b"cache-control", b"pragma")
                    ]
                    response_headers.extend((
                        (b"cache-control", b"no-store"),
                        (b"pragma", b"no-cache"),
                    ))
                message["headers"] = response_headers
            await send(message)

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

    @staticmethod
    def _secure_send(send, path):
        async def wrapped(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                security_headers = (
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
                    (b"strict-transport-security", b"max-age=31536000"),
                    (b"x-permitted-cross-domain-policies", b"none"),
                )
                existing = {key.lower() for key, _ in headers}
                for key, value in security_headers:
                    if key not in existing:
                        headers.append((key, value))
                if path.startswith("/api/"):
                    headers = [(key, value) for key, value in headers
                               if key.lower() not in (b"cache-control", b"pragma")]
                    headers.extend(((b"cache-control", b"no-store"),
                                    (b"pragma", b"no-cache")))
                message["headers"] = headers
            await send(message)
        return wrapped


app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)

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
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")