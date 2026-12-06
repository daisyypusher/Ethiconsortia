from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .auth import current_user
from .db import pool

router = APIRouter(prefix="/api", tags=["presence"])

PRESENCE_SQL = """case
    when u.presence_expires_at is not null and u.presence_expires_at <= now()
        then case when u.presence_active and u.last_active_at > now() - interval '90 seconds'
                  then 'online' else 'offline' end
    when u.presence_manual then u.presence_status
    when u.presence_active and u.last_active_at > now() - interval '90 seconds' then 'online'
    else 'offline'
end"""


class PresenceIn(BaseModel):
    status: Literal["online", "idle", "dnd", "offline"]
    expires_in: int | None = Field(default=None)


def resolve_presence_status(status, expires_at, *, manual, active, now=None):
    now = now or datetime.now(timezone.utc)
    if expires_at is not None and expires_at <= now:
        return "online" if active else "offline"
    if manual:
        return status
    return "online" if active else "offline"


def notifications_enabled(status):
    return status != "dnd"


async def _current_presence(conn, user_id):
    cur = await conn.execute(
        "select " + PRESENCE_SQL + " as presence_status, presence_expires_at "
        "from users u where u.user_id = %s",
        (user_id,),
    )
    row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "Profile not found.")
    return {
        "presence_status": row["presence_status"],
        "presence_expires_at": row["presence_expires_at"],
        "notifications_enabled": notifications_enabled(row["presence_status"]),
    }


@router.patch("/profile/presence")
async def update_presence(body: PresenceIn, user=Depends(current_user)):
    allowed = (900, 3600, 86400, 259200, 604800)
    if body.expires_in is not None and body.expires_in not in allowed:
        raise HTTPException(400, "Choose a supported status duration.")
    async with pool.connection() as conn:
        await conn.execute(
            "update users set presence_status = %s, "
            "presence_expires_at = case when %s is null then null "
            "else now() + make_interval(secs => %s) end, "
            "presence_manual = true, presence_active = true, "
            "presence_updated_at = now(), last_active_at = now() "
            "where user_id = %s",
            (body.status, body.expires_in, body.expires_in, user["user_id"]),
        )
        return await _current_presence(conn, user["user_id"])


@router.post("/profile/presence/heartbeat")
async def presence_heartbeat(user=Depends(current_user)):
    async with pool.connection() as conn:
        await conn.execute(
            "update users set last_active_at = now(), presence_active = true, "
            "presence_status = case when presence_expires_at is not null and presence_expires_at <= now() "
            "then 'online' else presence_status end, "
            "presence_manual = case when presence_expires_at is not null and presence_expires_at <= now() "
            "then false else presence_manual end, "
            "presence_expires_at = case when presence_expires_at is not null and presence_expires_at <= now() "
            "then null else presence_expires_at end where user_id = %s",
            (user["user_id"],),
        )
        return await _current_presence(conn, user["user_id"])


@router.post("/profile/presence/inactive")
async def presence_inactive(user=Depends(current_user)):
    async with pool.connection() as conn:
        await conn.execute(
            "update users set presence_active = false where user_id = %s",
            (user["user_id"],),
        )
        return await _current_presence(conn, user["user_id"])
