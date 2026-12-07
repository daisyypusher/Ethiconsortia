from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException

from .auth import current_user
from .db import pool

router = APIRouter(prefix="/api", tags=["presence"])

PRESENCE_SQL = """case
    when u.presence_active and u.last_active_at > now() - interval '90 seconds'
        then 'online'
    else 'offline'
end"""


def resolve_presence_status(*, active, last_active_at=None, now=None):
    now = now or datetime.now(timezone.utc)
    recently_active = (
        active and last_active_at is not None
        and last_active_at > now - timedelta(seconds=90)
    )
    return "online" if (active and (last_active_at is None or recently_active)) else "offline"


def notifications_enabled(_status=None):
    return True


async def _current_presence(conn, user_id):
    cur = await conn.execute(
        "select " + PRESENCE_SQL + " as presence_status "
        "from users u where u.user_id = %s",
        (user_id,),
    )
    row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "Profile not found.")
    return {
        "presence_status": row["presence_status"],
        "notifications_enabled": notifications_enabled(row["presence_status"]),
    }


@router.post("/profile/presence/heartbeat")
async def presence_heartbeat(user=Depends(current_user)):
    async with pool.connection() as conn:
        await conn.execute(
            "update users set last_active_at = now(), presence_active = true, "
            "presence_status = 'online', presence_manual = false, presence_expires_at = null, "
            "presence_updated_at = now() where user_id = %s",
            (user["user_id"],),
        )
        return await _current_presence(conn, user["user_id"])


@router.post("/profile/presence/inactive")
async def presence_inactive(user=Depends(current_user)):
    async with pool.connection() as conn:
        await conn.execute(
            "update users set presence_active = false, presence_updated_at = now() where user_id = %s",
            (user["user_id"],),
        )
        return await _current_presence(conn, user["user_id"])
