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

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",")],
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/health")
async def health():
    async with pool.connection() as conn:
        cur = await conn.execute("select count(*) as users from users")
        row = await cur.fetchone()
    return {"status": "ok", "users": row["users"]}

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