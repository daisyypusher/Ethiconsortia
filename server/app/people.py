from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from .auth import current_user
from .chat import _is_dept_admin
from .db import pool

router = APIRouter(prefix="/api/rooms", tags=["people"])
class HostIn(BaseModel):
    user_id: int

_ORDER = ("case when rm.room_role = 'host' then 0 when u.role = 'admin' then 1 "
          "when u.role = 'professor' then 2 else 3 end")


async def _viewer(conn, room_id: int, user_id: int):
    cur = await conn.execute(
        "select room_role, can_manage_members from room_members "
        "where room_id = %s and user_id = %s", (room_id, user_id))
    m = await cur.fetchone()
    admin = await _is_dept_admin(conn, room_id, user_id)
    if not m and not admin:
        raise HTTPException(403, "You are not in this room.")
    return {"admin": admin,
            "host": bool(m and m["room_role"] == "host"),
            "manage": admin or bool(m and m["can_manage_members"])}


def _can_kick(v, target_sys_role, target_room_role, is_me):
    if is_me:
        return False
    if target_room_role == "host":
        return v["admin"]          # only an admin removes a host, and must pick a new one
    return v["admin"] or (v["manage"] and target_sys_role != "admin")


@router.get("/{room_id}/people")
async def people(room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        v = await _viewer(conn, room_id, user["user_id"])
        cur = await conn.execute(
            "select u.user_id, u.full_name, u.username, u.role, u.school_department_name, "
            "rm.room_role, rm.joined_at, coalesce(w.warn_count, 0) as warnings, "
            "exists (select 1 from room_bans b where b.room_id = rm.room_id "
            "        and b.user_id = u.user_id) as banned "
            "from room_members rm join users u on u.user_id = rm.user_id "
            "left join room_warnings w on w.room_id = rm.room_id and w.user_id = u.user_id "
            "where rm.room_id = %s order by " + _ORDER +
            ", lower(coalesce(nullif(u.full_name, ''), u.username))", (room_id,))
        rows = await cur.fetchall()
        cur = await conn.execute(
            "select not exists (select 1 from room_members "
            "where room_id = %s and room_role = 'host') as nh", (room_id,))
        no_host = (await cur.fetchone())["nh"]
    out = []
    for r in rows:
        me = r["user_id"] == user["user_id"]
        item = {
            "user_id": r["user_id"], "name": r["full_name"] or r["username"],
            "role": r["role"], "room_role": r["room_role"],
            "banned": r["banned"], "me": me,
            "can_kick": _can_kick(v, r["role"], r["room_role"], me),
            "can_unban": bool(r["banned"] and (v["admin"] or v["host"])),
        }
        if v["admin"]:             # member details are for admins only
            item["info"] = {"username": r["username"],
                            "department": r["school_department_name"],
                            "joined_at": r["joined_at"], "warnings": r["warnings"]}
        out.append(item)
    return {"people": out, "no_host": bool(no_host), "can_assign": v["admin"]}


@router.delete("/{room_id}/members/{target_id}")
async def kick(room_id: int, target_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        v = await _viewer(conn, room_id, user["user_id"])
        cur = await conn.execute(
            "select rm.room_role, u.role from room_members rm "
            "join users u on u.user_id = rm.user_id "
            "where rm.room_id = %s and rm.user_id = %s", (room_id, target_id))
        t = await cur.fetchone()
        if not t:
            raise HTTPException(404, "That person isn't in this room.")
        if not _can_kick(v, t["role"], t["room_role"], target_id == user["user_id"]):
            raise HTTPException(403, "You can't remove that person.")
        was_host = t["room_role"] == "host"
        async with conn.transaction():
            await conn.execute(
                "delete from room_members where room_id = %s and user_id = %s",
                (room_id, target_id))
            if was_host:
                await conn.execute(
                    "update rooms set host_id = null where room_id = %s", (room_id,))
    return {"was_host": was_host}


@router.post("/{room_id}/members/{target_id}/unban", status_code=204)
async def unban(room_id: int, target_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        v = await _viewer(conn, room_id, user["user_id"])
        if not (v["admin"] or v["host"]):
            raise HTTPException(403, "Only the host or an admin can unban.")
        async with conn.transaction():
            await conn.execute(
                "delete from room_bans where room_id = %s and user_id = %s",
                (room_id, target_id))
            await conn.execute(
                "delete from room_warnings where room_id = %s and user_id = %s",
                (room_id, target_id))

@router.post("/{room_id}/host", status_code=204)
async def assign_host(room_id: int, body: HostIn, user=Depends(current_user)):
    async with pool.connection() as conn:
        v = await _viewer(conn, room_id, user["user_id"])
        if not v["admin"]:
            raise HTTPException(403, "Only a department admin can assign the host.")
        cur = await conn.execute(
            "select u.role, exists (select 1 from room_bans b where b.room_id = rm.room_id "
            "and b.user_id = rm.user_id) as banned "
            "from room_members rm join users u on u.user_id = rm.user_id "
            "where rm.room_id = %s and rm.user_id = %s", (room_id, body.user_id))
        t = await cur.fetchone()
        if not t:
            raise HTTPException(404, "That person isn't in this room.")
        if t["role"] == "admin":
            raise HTTPException(400, "Admins can't be hosts.")
        if t["banned"]:
            raise HTTPException(400, "Unban them first.")
        async with conn.transaction():
            await conn.execute(      # old host becomes a plain member
                "update room_members set room_role = 'member', can_manage_members = false "
                "where room_id = %s and room_role = 'host'", (room_id,))
            await conn.execute(      # new host gets full permissions
                "update room_members set room_role = 'host', can_send_messages = true, "
                "can_read_history = true, can_manage_members = true "
                "where room_id = %s and user_id = %s", (room_id, body.user_id))
            await conn.execute(
                "update rooms set host_id = %s where room_id = %s", (body.user_id, room_id))