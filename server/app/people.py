from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from .auth import current_user
from .chat import _member
from .db import pool
from .profile import signed_avatar_url
from .presence import PRESENCE_SQL

router = APIRouter(prefix="/api/rooms", tags=["people"])
class HostIn(BaseModel):
    user_id: int

_ORDER = ("case when rm.room_role = 'host' then 0 when u.role = 'admin' then 1 "
          "when u.role = 'supervisor' then 2 when u.role = 'professor' then 3 else 4 end")


async def _viewer(conn, room_id: int, user_id: int):
    m, _ = await _member(conn, room_id, user_id)
    admin = bool(m["is_dept_admin"])
    return {"admin": admin, "host": m["room_role"] == "host",
            "manage": admin or bool(m["is_member"] and m["can_manage_members"]),
            "settings": admin or bool(m["is_member"] and (m["room_role"] == "host" or m.get("can_manage_room_settings", False)))}


def _can_kick(v, target_sys_role, target_room_role, is_me):
    if is_me:
        return False
    if target_room_role == "host":
        return v["admin"]          # only an admin removes a host, and must pick a new one
    return v["admin"] or (v["manage"] and target_sys_role not in ("admin", "supervisor"))


@router.get("/{room_id}/people")
async def people(room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        v = await _viewer(conn, room_id, user["user_id"])
        cur = await conn.execute(
            "select u.user_id, u.full_name, u.username, u.role, u.school_department_name, u.bio, u.avatar_path, "
            "rm.room_role, rm.joined_at, rm.can_send_messages, rm.can_read_history, "
            "rm.can_manage_members, rm.can_manage_room_settings, "
            "effective.can_send_messages as effective_can_send_messages, "
            "effective.can_read_history as effective_can_read_history, "
            "effective.can_manage_members as effective_can_manage_members, "
            "effective.can_manage_room_settings as effective_can_manage_room_settings, "
            + PRESENCE_SQL + " as presence_status, "
            "coalesce((select json_agg(json_build_object("
            "'role_id', rr.role_id, 'role_name', rr.role_name) order by lower(rr.role_name)) "
            "from room_member_roles mr join room_roles rr on rr.role_id = mr.role_id "
            "where mr.room_id = rm.room_id and mr.user_id = rm.user_id), '[]'::json) as custom_roles, "
            "coalesce(w.warn_count, 0) as warnings, "
            "exists (select 1 from room_bans b where b.room_id = rm.room_id "
            "        and b.user_id = u.user_id) as banned "
            "from room_members rm join users u on u.user_id = rm.user_id "
            "left join room_warnings w on w.room_id = rm.room_id and w.user_id = u.user_id "
            "left join room_roles base_role on base_role.room_id=rm.room_id and base_role.system_key=u.role "
            "left join room_role_permissions base on base.room_id=base_role.room_id and base.role_id=base_role.role_id "
            "left join lateral (select "
            "bool_or(p.can_send_messages is false) as deny_send, bool_or(p.can_send_messages is true) as allow_send, "
            "bool_or(p.can_read_history is false) as deny_history, bool_or(p.can_read_history is true) as allow_history, "
            "bool_or(p.can_manage_members is false) as deny_members, bool_or(p.can_manage_members is true) as allow_members, "
            "bool_or(p.can_manage_room_settings is false) as deny_settings, bool_or(p.can_manage_room_settings is true) as allow_settings "
            "from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id "
            "join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id "
            "where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null) role_permissions on true "
            "left join lateral (select "
            "coalesce(rm.can_send_messages, case when coalesce(role_permissions.deny_send,false) then false "
            "when coalesce(role_permissions.allow_send,false) then true else coalesce(base.can_send_messages,true) end) as can_send_messages, "
            "coalesce(rm.can_read_history, case when coalesce(role_permissions.deny_history,false) then false "
            "when coalesce(role_permissions.allow_history,false) then true else coalesce(base.can_read_history,true) end) as can_read_history, "
            "coalesce(rm.can_manage_members, case when coalesce(role_permissions.deny_members,false) then false "
            "when coalesce(role_permissions.allow_members,false) then true else coalesce(base.can_manage_members,false) end) as can_manage_members, "
            "coalesce(rm.can_manage_room_settings, case when coalesce(role_permissions.deny_settings,false) then false "
            "when coalesce(role_permissions.allow_settings,false) then true else coalesce(base.can_manage_room_settings,false) end) as can_manage_room_settings) effective on true "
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
        can_edit_permissions = v["manage"] and r["role"] != "admin" and (
            r["room_role"] != "host" or v["admin"])
        item = {
            "user_id": r["user_id"], "name": r["full_name"] or r["username"],
            "username": r["username"],
            "bio": r["bio"] or "", "avatar_url": await signed_avatar_url(r["avatar_path"]),
            "role": r["role"], "room_role": r["room_role"],
            "presence_status": r["presence_status"],
            "banned": r["banned"], "me": me,
            "can_kick": _can_kick(v, r["role"], r["room_role"], me),
            "can_unban": bool(r["banned"] and (v["admin"] or v["host"])),
            "permissions": {"can_send_messages": r["effective_can_send_messages"],
                            "can_read_history": r["effective_can_read_history"],
                            "can_manage_members": r["effective_can_manage_members"],
                            "can_manage_room_settings": r["effective_can_manage_room_settings"]},
            "custom_roles": r["custom_roles"] or [],
            "can_edit_permissions": can_edit_permissions,
            "can_edit_room_settings_permission": v["admin"] or v["host"],
            "can_assign_roles": (v["admin"] or v["host"]) and r["room_role"] != "host",
        }
        if v["admin"]:             # member details are for admins only
            item["info"] = {"username": r["username"],
                            "department": r["school_department_name"],
                            "joined_at": r["joined_at"], "warnings": r["warnings"]}
        out.append(item)
    return {"people": out, "no_host": bool(no_host), "can_assign": v["admin"], "can_manage_roles": v["admin"] or v["host"]}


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
                "update room_members set room_role = 'member', can_manage_members = false, can_manage_room_settings = false "
                "where room_id = %s and room_role = 'host'", (room_id,))
            await conn.execute(      # new host gets full permissions
                "update room_members set room_role = 'host', can_send_messages = true, "
                "can_read_history = true, can_manage_members = true, can_manage_room_settings = true "
                "where room_id = %s and user_id = %s", (room_id, body.user_id))
            await conn.execute(
                "update rooms set host_id = %s where room_id = %s", (body.user_id, room_id))
