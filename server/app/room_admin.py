import base64
import binascii
import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from psycopg.errors import UniqueViolation

from .auth import current_user
from .db import pool
from .moderation import notify_ban_admins

router = APIRouter(prefix="/api", tags=["room administration"])


class RoomUpdateIn(BaseModel):
    room_name: str | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None, max_length=200)
    logo: str | None = Field(default=None, max_length=700_000)


class DepartmentIn(BaseModel):
    department_id: str = Field(min_length=1, max_length=100)


class RoleIn(BaseModel):
    role_name: str = Field(min_length=1, max_length=30)


class RoleAssignmentIn(BaseModel):
    role_ids: list[int] = Field(default_factory=list, max_length=100)


class RoleMembersIn(BaseModel):
    user_ids: list[int] = Field(default_factory=list, max_length=200)


class MemberPermsIn(BaseModel):
    can_send_messages: bool | None = None
    can_read_history: bool | None = None
    can_manage_members: bool | None = None
    can_manage_room_settings: bool | None = None
    can_forward_messages: bool | None = None


class RolePermissionsIn(BaseModel):
    can_send_messages: bool | None = None
    can_read_history: bool | None = None
    can_manage_members: bool | None = None
    can_manage_room_settings: bool | None = None
    can_mute_subrooms: bool | None = None
    can_forward_messages: bool | None = None




class RolePermIn(BaseModel):
    role_id: int
    can_read: bool = False
    can_send: bool = False
    can_upload: bool = False


class SubRoomPermsIn(BaseModel):
    everyone_read: bool
    everyone_send: bool
    everyone_upload: bool
    roles: list[RolePermIn] = Field(default_factory=list, max_length=100)


class SubRoomIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=50)
    kind: str = "text"


class SubRoomRenameIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=50)


async def _department_admin(conn, user_id: int, department_id: str | None) -> bool:
    if not department_id:
        return False
    cur = await conn.execute(
        "select 1 as ok from users u where u.user_id = %s and u.role in ('admin','supervisor') "
        "and (u.school_department_id = %s or (u.role = 'admin' and exists ("
        "  select 1 from admin_departments ad "
        "  where ad.user_id = u.user_id and ad.department_id = %s))) "
        "and exists (select 1 from rooms r where r.department_id = %s "
        "and r.school_id is not distinct from u.school_id) "
        "and not exists (select 1 from department_bans b where b.user_id = u.user_id "
        "and b.department_id = %s)",
        (user_id, department_id, department_id, department_id, department_id),
    )
    return await cur.fetchone() is not None


def _can_manage_members(member: dict | None, admin: bool) -> bool:
    # Room administrators bypass stored permissions; other members use their assigned flag.
    return bool(admin or (member and member["can_manage_members"]))


def _can_manage_room_settings(member: dict | None, admin: bool) -> bool:
    return bool(admin or (member and (member["room_role"] == "host" or member["can_manage_room_settings"])))


async def _room_gate(conn, room_id: int, user_id: int, *, manager: bool = False,
                     host_or_admin: bool = False, room_settings: bool = False):
    cur = await conn.execute(
        "select room_id, room_name, description, host_id, invite_code, department_id, "
        "department_name, logo, is_archived, archived_at from rooms where room_id = %s",
        (room_id,),
    )
    room = await cur.fetchone()
    if not room:
        raise HTTPException(404, "No such room.")
    if room["department_id"]:
        cur = await conn.execute(
            "select 1 from department_bans where department_id = %s and user_id = %s",
            (room["department_id"], user_id))
        if await cur.fetchone():
            raise HTTPException(403, "You are banned from this department.")
    cur = await conn.execute(
        "select rm.room_role, coalesce(rm.can_manage_members, case when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_manage_members is false) then false when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_manage_members is true) then true else coalesce(base.can_manage_members, false) end) as can_manage_members, "
        "coalesce(rm.can_manage_room_settings, case when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_manage_room_settings is false) then false when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_manage_room_settings is true) then true else coalesce(base.can_manage_room_settings, false) end) as can_manage_room_settings, u.role as account_role "
        "from room_members rm join users u on u.user_id=rm.user_id "
        "left join room_roles br on br.room_id=rm.room_id and br.system_key=u.role "
        "left join room_role_permissions base on base.room_id=br.room_id and base.role_id=br.role_id "
        "where rm.room_id=%s and rm.user_id=%s", (room_id, user_id))
    member = await cur.fetchone()
    department_admin = await _department_admin(conn, user_id, room["department_id"])
    admin = bool(department_admin)
    host = bool(member and member["room_role"] == "host")
    # Hosts and verified administrators bypass room permission restrictions.
    can_manage = _can_manage_members(member, admin)
    can_manage_settings = _can_manage_room_settings(member, admin)
    if not member and not admin:
        raise HTTPException(403, "You are not in this room.")
    if host_or_admin and not (admin or host):
        raise HTTPException(403, "Only the host or a department administrator can do that.")
    if room_settings and not can_manage_settings:
        raise HTTPException(403, "You need the Manage Room Settings permission.")
    if manager and not can_manage:
        raise HTTPException(403, "You can't manage members in this room.")
    return room, member, {"admin": admin, "host": host, "manage": can_manage, "settings": can_manage_settings}


def _check_logo(data_url: str | None):
    if data_url is None:
        return
    match = re.fullmatch(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/]+={0,2})", data_url)
    if not match:
        raise HTTPException(400, "Choose a PNG, JPEG, or WebP room image.")
    try:
        data = base64.b64decode(match.group(2), validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "The room image could not be read.")
    if not data or len(data) > 512 * 1024:
        raise HTTPException(413, "Room images must be 512 KB or smaller.")
    mime = match.group(1)
    valid = (
        mime == "png" and data.startswith(b"\x89PNG\r\n\x1a\n")
        or mime == "jpeg" and data.startswith(b"\xff\xd8\xff")
        or mime == "webp" and len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    )
    if not valid:
        raise HTTPException(400, "The image contents do not match its file type.")


@router.get("/rooms/archived")
async def archived_rooms(user=Depends(current_user)):
    uid = user["user_id"]
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select r.room_id, r.room_name, r.description, "
            "case when r.host_id = %s then r.invite_code else null end as invite_code, r.department_id, "
            "r.department_name, r.logo, r.archived_at, "
            "coalesce(rm.room_role, 'member') as room_role "
            "from rooms r left join room_members rm on rm.room_id = r.room_id and rm.user_id = %s "
            "where r.is_archived and (r.host_id = %s or (%s = 'admin' "
            "and r.department_id is not null and r.department_id <> '' and (rm.user_id is not null "
            "or exists (select 1 from admin_departments ad where ad.user_id = %s "
            "and ad.department_id = r.department_id) or exists (select 1 from users u "
            "where u.user_id = %s and u.school_department_id = r.department_id)))) "
            "and not exists (select 1 from department_bans b where b.department_id = r.department_id "
            "and b.user_id = %s) order by r.archived_at desc nulls last, r.room_id",
            (uid, uid, uid, user["role"], uid, uid, uid),
        )
        rows = await cur.fetchall()
    return rows


@router.get("/rooms/{room_id}/settings")
async def room_settings(room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        room, _, v = await _room_gate(conn, room_id, user["user_id"])
        if not v["settings"]:
            raise HTTPException(403, "You need the Manage Room Settings permission.")
        result = {k: room[k] for k in (
            "room_id", "room_name", "description", "department_id",
            "department_name", "logo", "is_archived", "archived_at")}
        result["invite_code"] = room["invite_code"] if v["host"] else None
        result["is_department_admin"] = v["admin"]
        result["can_manage_settings"] = v["settings"]
        result["can_archive"] = v["admin"] or v["host"]
        return result


@router.patch("/rooms/{room_id}")
async def update_room(room_id: int, body: RoomUpdateIn, user=Depends(current_user)):
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(400, "There are no room changes to save.")
    if "room_name" in fields:
        fields["room_name"] = (fields["room_name"] or "").strip()
        if not fields["room_name"]:
            raise HTTPException(400, "Room name is required.")
    if "description" in fields:
        fields["description"] = (fields["description"] or "").strip()
    if "logo" in fields:
        _check_logo(fields["logo"])
    allowed = {"room_name", "description", "logo"}
    if set(fields) - allowed:
        raise HTTPException(400, "Unsupported room setting.")
    async with pool.connection() as conn:
        _, _, v = await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        cur = await conn.execute(
            "update rooms set "
            "room_name = case when %s then %s else room_name end, "
            "description = case when %s then %s else description end, "
            "logo = case when %s then %s else logo end "
            "where room_id = %s "
            "returning room_id, room_name, description, invite_code, department_id, "
            "department_name, logo, is_archived, archived_at",
            (
                "room_name" in fields, fields.get("room_name"),
                "description" in fields, fields.get("description"),
                "logo" in fields, fields.get("logo"),
                room_id,
            ),
        )
        row = await cur.fetchone()
        if not v["host"]:
            row["invite_code"] = None
        row["is_department_admin"] = v["admin"]
        row["can_manage_settings"] = v["settings"]
        row["can_archive"] = v["admin"] or v["host"]
        return row


@router.post("/rooms/{room_id}/archive")
async def archive_room(room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        await _room_gate(conn, room_id, user["user_id"], host_or_admin=True)
        cur = await conn.execute(
            "update rooms set is_archived = true, archived_at = now() "
            "where room_id = %s returning room_id, is_archived, archived_at", (room_id,))
        return await cur.fetchone()


@router.post("/rooms/{room_id}/restore")
async def restore_room(room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        await _room_gate(conn, room_id, user["user_id"], host_or_admin=True)
        cur = await conn.execute(
            "update rooms set is_archived = false, archived_at = null "
            "where room_id = %s returning room_id, is_archived, archived_at", (room_id,))
        return await cur.fetchone()


@router.delete("/rooms/{room_id}", status_code=204)
async def delete_room(room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        room, _, v = await _room_gate(conn, room_id, user["user_id"])
        is_department = bool(room["department_id"])
        allowed = (v["admin"] and is_department and room["is_archived"])
        allowed = allowed or (v["host"] and not is_department)
        if not allowed:
            raise HTTPException(403, "Only a personal-room host or a department administrator can permanently delete an archived room.")
        await conn.execute("delete from rooms where room_id = %s", (room_id,))


@router.delete("/rooms/{room_id}/membership", status_code=204)
async def leave_room(room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select room_role from room_members where room_id = %s and user_id = %s",
            (room_id, user["user_id"]))
        member = await cur.fetchone()
        if not member:
            raise HTTPException(404, "You are not a member of this room.")
        if member["room_role"] == "host":
            raise HTTPException(403, "Assign a new host before leaving this room.")
        await conn.execute(
            "delete from room_members where room_id = %s and user_id = %s",
            (room_id, user["user_id"]))


@router.get("/departments")
async def departments(user=Depends(current_user)):
    async with pool.connection() as conn:
        if user["role"] != "admin":
            cur = await conn.execute(
                "select school_department_id as department_id, school_department_name as department_name, "
                "false as joined from users where user_id = %s and school_department_id is not null",
                (user["user_id"],))
            return await cur.fetchall()
        cur = await conn.execute(
            "select r.department_id, max(r.department_name) as department_name, "
            "exists (select 1 from admin_departments ad where ad.user_id = %s "
            "and ad.department_id = r.department_id) as joined "
            "from rooms r where r.department_id is not null and r.department_id <> '' "
            "and (r.department_id = (select school_department_id from users where user_id = %s) "
            "or exists (select 1 from admin_departments ad where ad.user_id = %s "
            "and ad.department_id = r.department_id) "
            "or exists (select 1 from room_members rm where rm.room_id = r.room_id and rm.user_id = %s)) "
            "and r.school_id is not distinct from (select school_id from users where user_id = %s) "
            "and not exists (select 1 from department_bans b where b.department_id = r.department_id "
            "and b.user_id = %s) group by r.department_id order by max(r.department_name), r.department_id",
            (user["user_id"], user["user_id"], user["user_id"], user["user_id"], user["user_id"], user["user_id"]))
        return await cur.fetchall()


@router.post("/departments/join", status_code=201)
async def join_department(body: DepartmentIn, user=Depends(current_user)):
    department_id = body.department_id.strip().upper()
    if user["role"] != "admin":
        raise HTTPException(403, "Only administrators can join additional departments.")
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select max(department_name) as department_name, count(*) as room_count "
            "from rooms where department_id = %s and school_id is not distinct from "
            "(select school_id from users where user_id = %s)", (department_id, user["user_id"]))
        info = await cur.fetchone()
        if not info["room_count"]:
            raise HTTPException(404, "No rooms were found for that department ID.")
        cur = await conn.execute(
            "select 1 from department_bans where department_id = %s and user_id = %s",
            (department_id, user["user_id"]))
        if await cur.fetchone():
            raise HTTPException(403, "You are banned from this department.")
        await conn.execute(
            "insert into admin_departments (user_id, department_id) values (%s, %s) "
            "on conflict do nothing", (user["user_id"], department_id))
    return {"department_id": department_id, "department_name": info["department_name"],
            "room_count": info["room_count"], "joined": True}


@router.delete("/departments/{department_id}/membership", status_code=204)
async def leave_department(department_id: str, user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Only administrators can leave additional departments.")
    async with pool.connection() as conn:
        await conn.execute(
            "delete from admin_departments where user_id = %s and department_id = %s",
            (user["user_id"], department_id.strip().upper()))


@router.get("/departments/{department_id}/people")
async def department_people(department_id: str, user=Depends(current_user)):
    department_id = department_id.strip().upper()
    async with pool.connection() as conn:
        if not await _department_admin(conn, user["user_id"], department_id):
            raise HTTPException(403, "Only an administrator of this department can manage its members.")
        cur = await conn.execute(
            "select u.user_id, coalesce(nullif(u.full_name, ''), u.username) as name, "
            "u.username, u.role, exists (select 1 from department_bans b "
            "where b.department_id = %s and b.user_id = u.user_id) as is_banned "
            "from users u where u.role in ('admin','supervisor','professor') and u.user_id <> %s "
            "and u.school_id is not distinct from (select school_id from users where user_id = %s) "
            "and (exists (select 1 from rooms r join room_members rm on rm.room_id = r.room_id "
            "where r.department_id = %s and rm.user_id = u.user_id) "
            "or exists (select 1 from admin_departments ad where ad.department_id = %s "
            "and ad.user_id = u.user_id) "
            "or exists (select 1 from department_bans b where b.department_id = %s and b.user_id = u.user_id)) "
            "order by u.role, lower(coalesce(nullif(u.full_name, ''), u.username))",
            (department_id, user["user_id"], user["user_id"], department_id, department_id, department_id))
        return {"department_id": department_id, "people": await cur.fetchall()}


async def _require_department_admin(conn, department_id: str, user_id: int):
    if not await _department_admin(conn, user_id, department_id):
        raise HTTPException(403, "Only an administrator of this department can do that.")


@router.post("/departments/{department_id}/people/{target_id}/ban", status_code=204)
async def ban_department_member(department_id: str, target_id: int, user=Depends(current_user)):
    department_id = department_id.strip().upper()
    if target_id == user["user_id"]:
        raise HTTPException(400, "You can't ban yourself from the department.")
    async with pool.connection() as conn:
        await _require_department_admin(conn, department_id, user["user_id"])
        cur = await conn.execute(
            "insert into department_bans (department_id, user_id, banned_by) values (%s, %s, %s) "
            "on conflict (department_id, user_id) do nothing returning user_id",
            (department_id, target_id, user["user_id"]))
        if await cur.fetchone():
            await notify_ban_admins(conn, target_id, department_id=department_id)


@router.post("/departments/{department_id}/people/{target_id}/unban", status_code=204)
async def unban_department_member(department_id: str, target_id: int, user=Depends(current_user)):
    department_id = department_id.strip().upper()
    async with pool.connection() as conn:
        await _require_department_admin(conn, department_id, user["user_id"])
        await conn.execute(
            "delete from department_bans where department_id = %s and user_id = %s",
            (department_id, target_id))


@router.delete("/departments/{department_id}/people/{target_id}", status_code=204)
async def kick_department_member(department_id: str, target_id: int, user=Depends(current_user)):
    department_id = department_id.strip().upper()
    if target_id == user["user_id"]:
        raise HTTPException(400, "You can't remove yourself from the department this way.")
    async with pool.connection() as conn:
        await _require_department_admin(conn, department_id, user["user_id"])
        async with conn.transaction():
            await conn.execute(
                "update rooms set host_id = null where department_id = %s and host_id = %s",
                (department_id, target_id))
            await conn.execute(
                "delete from room_members rm using rooms r where rm.room_id = r.room_id "
                "and r.department_id = %s and rm.user_id = %s", (department_id, target_id))
            await conn.execute(
                "delete from admin_departments where department_id = %s and user_id = %s",
                (department_id, target_id))


@router.post("/rooms/{room_id}/sub-rooms", status_code=201)
async def create_sub_room(room_id: int, body: SubRoomIn, user=Depends(current_user)):
    name = body.name.strip()
    kind = body.kind.strip().lower()
    if not name:
        raise HTTPException(400, "Sub-room name is required.")
    if kind not in ("text", "announcement"):
        raise HTTPException(400, "Choose a text or announcement sub-room.")
    async with pool.connection() as conn:
        await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        cur = await conn.execute(
            "select coalesce(max(position), -1) + 1 as position from sub_rooms "
            "where room_id = %s and visibility = 'public'", (room_id,))
        position = (await cur.fetchone())["position"]
        cur = await conn.execute(
            "insert into sub_rooms (room_id, name, kind, position, everyone_send) "
            "values (%s, %s, %s, %s, %s) returning sub_room_id, name, kind, position, "
            "everyone_read, everyone_send, everyone_upload",
            (room_id, name, kind, position, kind != "announcement"))
        return await cur.fetchone()


@router.patch("/rooms/{room_id}/sub-rooms/{sub_room_id}")
async def rename_sub_room(room_id: int, sub_room_id: int, body: SubRoomRenameIn,
                          user=Depends(current_user)):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Sub-room name is required.")
    async with pool.connection() as conn:
        await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        cur = await conn.execute(
            "update sub_rooms set name = %s "
            "where room_id = %s and sub_room_id = %s and visibility = 'public' and not is_deleted "
            "returning sub_room_id, name, kind, position, everyone_read, everyone_send, everyone_upload",
            (name, room_id, sub_room_id))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "No such sub-room.")
        return row


@router.delete("/rooms/{room_id}/sub-rooms/{sub_room_id}", status_code=204)
async def delete_sub_room(room_id: int, sub_room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        room, _, _ = await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        cur = await conn.execute(
            "select sub_room_id from sub_rooms where room_id = %s and sub_room_id = %s "
            "and visibility = 'public' and not is_deleted", (room_id, sub_room_id))
        if not await cur.fetchone():
            raise HTTPException(404, "No such sub-room.")
        if room["department_id"]:
            await conn.execute(
                "update sub_rooms set is_deleted = true, deleted_at = now(), deleted_by = %s "
                "where sub_room_id = %s", (user["user_id"], sub_room_id))
        else:
            await conn.execute("delete from sub_rooms where sub_room_id = %s", (sub_room_id,))


@router.get("/rooms/{room_id}/sub-rooms/{sub_room_id}/permissions")
async def get_sub_room_permissions(room_id: int, sub_room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        cur = await conn.execute(
            "select everyone_read, everyone_send, everyone_upload from sub_rooms "
            "where room_id = %s and sub_room_id = %s and visibility = 'public' and not is_deleted",
            (room_id, sub_room_id))
        base = await cur.fetchone()
        if not base:
            raise HTTPException(404, "No such sub-room.")
        cur = await conn.execute(
            "select rr.role_id, rr.role_name, coalesce(p.can_read, false) as can_read, "
            "coalesce(p.can_send, false) as can_send, coalesce(p.can_upload, false) as can_upload "
            "from room_roles rr left join sub_room_role_perms p on p.role_id = rr.role_id "
            "and p.sub_room_id = %s where rr.room_id = %s order by lower(rr.role_name)",
            (sub_room_id, room_id))
        return {**base, "roles": await cur.fetchall()}


@router.put("/rooms/{room_id}/sub-rooms/{sub_room_id}/permissions")
async def set_sub_room_permissions(room_id: int, sub_room_id: int, body: SubRoomPermsIn,
                                   user=Depends(current_user)):
    async with pool.connection() as conn:
        await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        cur = await conn.execute(
            "select 1 from sub_rooms where room_id = %s and sub_room_id = %s "
            "and visibility = 'public' and not is_deleted", (room_id, sub_room_id))
        if not await cur.fetchone():
            raise HTTPException(404, "No such sub-room.")
        role_ids = list(dict.fromkeys(p.role_id for p in body.roles))
        if role_ids:
            cur = await conn.execute(
                "select count(*) as n from room_roles where room_id = %s and role_id = any(%s)",
                (room_id, role_ids))
            if (await cur.fetchone())["n"] != len(role_ids):
                raise HTTPException(400, "One or more roles do not belong to this room.")
        async with conn.transaction():
            await conn.execute(
                "update sub_rooms set everyone_read = %s, everyone_send = %s, everyone_upload = %s "
                "where room_id = %s and sub_room_id = %s",
                (body.everyone_read, body.everyone_send, body.everyone_upload, room_id, sub_room_id))
            await conn.execute("delete from sub_room_role_perms where sub_room_id = %s", (sub_room_id,))
            for p in body.roles:
                await conn.execute(
                    "insert into sub_room_role_perms (sub_room_id, role_id, can_read, can_send, can_upload) "
                    "values (%s, %s, %s, %s, %s)",
                    (sub_room_id, p.role_id, p.can_read, p.can_send, p.can_upload))
    return await get_sub_room_permissions(room_id, sub_room_id, user)



@router.get("/rooms/{room_id}/roles")
async def room_roles(room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        cur = await conn.execute(
            "select rr.role_id, rr.role_name, rr.system_key, (rr.system_key is not null) as is_system, "
            "p.can_send_messages, p.can_read_history, p.can_manage_members, "
            "p.can_manage_room_settings, p.can_mute_subrooms, p.can_forward_messages, "
            "case when rr.system_key is not null then "
            "(select count(*) from room_members rm join users u on u.user_id=rm.user_id "
            "where rm.room_id=rr.room_id and u.role=rr.system_key) "
            "else (select count(distinct mr.user_id) from room_member_roles mr "
            "where mr.room_id=rr.room_id and mr.role_id=rr.role_id) end as member_count "
            "from room_roles rr left join room_role_permissions p "
            "on p.room_id = rr.room_id and p.role_id = rr.role_id "
            "where rr.room_id = %s order by case rr.system_key when 'student' then 0 "
            "when 'professor' then 1 else 2 end, lower(rr.role_name)",
            (room_id,))
        return await cur.fetchall()


@router.put("/rooms/{room_id}/roles/{role_id}/permissions")
async def set_role_permissions(room_id: int, role_id: int, body: RolePermissionsIn,
                               user=Depends(current_user)):
    fields = body.model_dump()
    async with pool.connection() as conn:
        _, _, v = await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        if not (v["host"] or v["admin"]):
            raise HTTPException(403, "Only the host or an administrator can change role permissions.")
        cur = await conn.execute(
            "select system_key from room_roles where room_id = %s and role_id = %s",
            (room_id, role_id))
        role = await cur.fetchone()
        if not role:
            raise HTTPException(404, "No such role.")
        if role["system_key"] is not None and any(value is None for value in fields.values()):
            raise HTTPException(400, "Protected roles must have explicit permissions.")
        await conn.execute(
            "insert into room_role_permissions "
            "(room_id, role_id, can_send_messages, can_read_history, can_manage_members, "
            "can_manage_room_settings, can_mute_subrooms, can_forward_messages) "
            "values (%s, %s, %s, %s, %s, %s, %s, %s) "
            "on conflict (room_id, role_id) do update set "
            "can_send_messages=excluded.can_send_messages, "
            "can_read_history=excluded.can_read_history, "
            "can_manage_members=excluded.can_manage_members, "
            "can_manage_room_settings=excluded.can_manage_room_settings, "
            "can_mute_subrooms=excluded.can_mute_subrooms, "
            "can_forward_messages=excluded.can_forward_messages",
            (room_id, role_id, fields["can_send_messages"], fields["can_read_history"],
             fields["can_manage_members"], fields["can_manage_room_settings"],
             fields["can_mute_subrooms"], fields["can_forward_messages"]))
        return {"role_id": role_id, **fields}


@router.patch("/rooms/{room_id}/roles/{role_id}")
async def rename_role(room_id: int, role_id: int, body: RoleIn,
                      user=Depends(current_user)):
    name = body.role_name.strip()
    if not name:
        raise HTTPException(400, "Role name is required.")
    async with pool.connection() as conn:
        _, _, v = await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        if not (v["host"] or v["admin"]):
            raise HTTPException(403, "Only the host or an administrator can rename roles.")
        cur = await conn.execute(
            "select system_key from room_roles where room_id = %s and role_id = %s",
            (room_id, role_id))
        role = await cur.fetchone()
        if not role:
            raise HTTPException(404, "No such role.")
        if role["system_key"] is not None:
            raise HTTPException(403, "Student and Professor are protected system roles.")
        try:
            cur = await conn.execute(
                "update room_roles set role_name = %s where room_id = %s and role_id = %s "
                "returning role_id, role_name", (name, room_id, role_id))
            return await cur.fetchone()
        except UniqueViolation:
            raise HTTPException(409, "A role with that name already exists.")


@router.post("/rooms/{room_id}/roles", status_code=201)
async def create_role(room_id: int, body: RoleIn, user=Depends(current_user)):
    name = body.role_name.strip()
    if not name:
        raise HTTPException(400, "Role name is required.")
    async with pool.connection() as conn:
        _, _, v = await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        if not (v["host"] or v["admin"]):
            raise HTTPException(403, "Only the host or an administrator can manage roles.")
        try:
            cur = await conn.execute(
                "insert into room_roles (room_id, role_name) values (%s, %s) "
                "returning role_id, role_name", (room_id, name))
            return await cur.fetchone()
        except UniqueViolation:
            raise HTTPException(409, "A role with that name already exists.")


@router.delete("/rooms/{room_id}/roles/{role_id}", status_code=204)
async def delete_role(room_id: int, role_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        _, _, v = await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        if not (v["host"] or v["admin"]):
            raise HTTPException(403, "Only the host or an administrator can manage roles.")
        cur = await conn.execute(
            "delete from room_roles where room_id = %s and role_id = %s "
            "and system_key is null returning role_id",
            (room_id, role_id))
        if not await cur.fetchone():
            cur = await conn.execute(
                "select 1 from room_roles where room_id = %s and role_id = %s "
                "and system_key is not null", (room_id, role_id))
            if await cur.fetchone():
                raise HTTPException(403, "Student and Professor are protected system roles.")
            raise HTTPException(404, "No such role.")


@router.put("/rooms/{room_id}/members/{target_id}/roles")
async def assign_roles(room_id: int, target_id: int, body: RoleAssignmentIn,
                       user=Depends(current_user)):
    role_ids = list(dict.fromkeys(body.role_ids))
    async with pool.connection() as conn:
        _, _, v = await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        if not (v["host"] or v["admin"]):
            raise HTTPException(403, "Only the host or an administrator can manage role assignments.")
        cur = await conn.execute(
            "select rm.room_role, rm.can_manage_room_settings, u.role "
            "from room_members rm join users u on u.user_id = rm.user_id "
            "where rm.room_id = %s and rm.user_id = %s", (room_id, target_id))
        target = await cur.fetchone()
        if not target:
            raise HTTPException(404, "That person isn't in this room.")
        if target["room_role"] == "host":
            raise HTTPException(400, "Custom roles can't be assigned to the room host.")
        if role_ids:
            cur = await conn.execute(
                "select count(*) as n from room_roles where room_id = %s and role_id = any(%s) "
                "and system_key is null",
                (room_id, role_ids))
            if (await cur.fetchone())["n"] != len(role_ids):
                raise HTTPException(400, "System roles are automatic; only regular roles can be assigned manually.")
        async with conn.transaction():
            await conn.execute(
                "delete from room_member_roles where room_id = %s and user_id = %s "
                "and role_id in (select role_id from room_roles where room_id = %s and system_key is null)",
                (room_id, target_id, room_id))
            for role_id in role_ids:
                await conn.execute(
                    "insert into room_member_roles (room_id, user_id, role_id) values (%s, %s, %s)",
                    (room_id, target_id, role_id))
    return {"user_id": target_id, "role_ids": role_ids}


@router.put("/rooms/{room_id}/roles/{role_id}/members")
async def add_role_members(room_id: int, role_id: int, body: RoleMembersIn,
                           user=Depends(current_user)):
    user_ids = list(dict.fromkeys(body.user_ids))
    if not user_ids:
        raise HTTPException(400, "Select at least one room member.")
    async with pool.connection() as conn:
        _, _, v = await _room_gate(conn, room_id, user["user_id"], room_settings=True)
        if not (v["host"] or v["admin"]):
            raise HTTPException(403, "Only the host or an administrator can assign roles.")
        cur = await conn.execute(
            "select system_key from room_roles where room_id = %s and role_id = %s",
            (room_id, role_id))
        role = await cur.fetchone()
        if not role:
            raise HTTPException(404, "No such role.")
        if role["system_key"] is not None:
            raise HTTPException(400, "Student and Professor roles are assigned automatically.")
        cur = await conn.execute(
            "select count(*) as n from room_members where room_id = %s and user_id = any(%s)",
            (room_id, user_ids))
        if (await cur.fetchone())["n"] != len(user_ids):
            raise HTTPException(404, "One or more selected people are not members of this room.")
        cur = await conn.execute(
            "select count(*) as n from room_members rm join users u on u.user_id=rm.user_id "
            "where rm.room_id = %s and rm.user_id = any(%s) "
            "and (rm.room_role = 'host' or u.role in ('admin','supervisor'))", (room_id, user_ids))
        if (await cur.fetchone())["n"]:
            raise HTTPException(400, "Custom roles can't be assigned to hosts or administrators.")
        async with conn.transaction():
            for user_id in user_ids:
                await conn.execute(
                    "insert into room_member_roles (room_id, user_id, role_id) "
                    "values (%s, %s, %s) on conflict do nothing",
                    (room_id, user_id, role_id))
    return {"role_id": role_id, "user_ids": user_ids, "added": len(user_ids)}


@router.get("/rooms/{room_id}/members/{target_id}/permissions")
async def get_member_permissions(room_id: int, target_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        _, _, v = await _room_gate(conn, room_id, user["user_id"], manager=True)
        cur = await conn.execute(
            "select can_send_messages, can_read_history, can_manage_members, can_manage_room_settings, "
            "can_forward_messages from room_members where room_id = %s and user_id = %s", (room_id, target_id))
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "That person isn't in this room.")
        cur = await conn.execute(
            "select rr.role_id, rr.role_name from room_member_roles mr "
            "join room_roles rr on rr.role_id = mr.role_id "
            "where mr.room_id = %s and mr.user_id = %s order by lower(rr.role_name)",
            (room_id, target_id))
        return {**row, "roles": await cur.fetchall(), "can_manage": v["manage"]}


@router.put("/rooms/{room_id}/members/{target_id}/permissions")
async def set_member_permissions(room_id: int, target_id: int, body: MemberPermsIn,
                                 user=Depends(current_user)):
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        raise HTTPException(400, "Choose at least one permission to update.")
    async with pool.connection() as conn:
        _, _, v = await _room_gate(conn, room_id, user["user_id"], manager=True)
        cur = await conn.execute(
            "select rm.room_role, rm.can_manage_room_settings, u.role "
            "from room_members rm join users u on u.user_id = rm.user_id "
            "where rm.room_id = %s and rm.user_id = %s", (room_id, target_id))
        target = await cur.fetchone()
        if not target:
            raise HTTPException(404, "That person isn't in this room.")
        if target["room_role"] == "host" and not v["admin"]:
            raise HTTPException(403, "Only a department administrator can change the host's permissions.")
        if target["role"] == "admin":
            raise HTTPException(400, "Administrators bypass room restrictions and can't have individual permission overrides.")
        if ("can_manage_room_settings" in fields
                and fields["can_manage_room_settings"] != target["can_manage_room_settings"]
                and not (v["admin"] or v["host"])):
            raise HTTPException(403, "Only the host or a department administrator can change Manage Room Settings.")
        allowed = {"can_send_messages", "can_read_history", "can_manage_members", "can_manage_room_settings", "can_forward_messages"}
        if set(fields) - allowed:
            raise HTTPException(400, "Unsupported member permission.")
        cur = await conn.execute(
            "update room_members set "
            "can_send_messages = case when %s then %s else can_send_messages end, "
            "can_read_history = case when %s then %s else can_read_history end, "
            "can_manage_members = case when %s then %s else can_manage_members end, "
            "can_manage_room_settings = case when %s then %s else can_manage_room_settings end, "
            "can_forward_messages = case when %s then %s else can_forward_messages end "
            "where room_id = %s and user_id = %s "
            "returning can_send_messages, can_read_history, can_manage_members, can_manage_room_settings, can_forward_messages",
            ("can_send_messages" in fields, fields.get("can_send_messages"),
             "can_read_history" in fields, fields.get("can_read_history"),
             "can_manage_members" in fields, fields.get("can_manage_members"),
             "can_manage_room_settings" in fields, fields.get("can_manage_room_settings"),
             "can_forward_messages" in fields, fields.get("can_forward_messages"),
             room_id, target_id))
        return await cur.fetchone()


@router.get("/rooms/{room_id}/deleted-sub-rooms")
async def deleted_sub_rooms(room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        room, _, _ = await _room_gate(conn, room_id, user["user_id"])
        if not await _department_admin(conn, user["user_id"], room["department_id"]):
            raise HTTPException(403, "Only a department administrator can view deleted sub-rooms.")
        cur = await conn.execute(
            "select s.sub_room_id, s.name, s.deleted_at, s.deleted_by, "
            "coalesce(nullif(u.full_name, ''), u.username) as deleted_by_name "
            "from sub_rooms s left join users u on u.user_id = s.deleted_by "
            "where s.room_id = %s and s.visibility = 'public' and s.is_deleted "
            "order by s.deleted_at desc nulls last", (room_id,))
        return await cur.fetchall()


@router.get("/sub-rooms/{sub_room_id}/deleted-messages")
async def deleted_sub_room_messages(sub_room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select room_id from sub_rooms where sub_room_id = %s and is_deleted "
            "and visibility = 'public'", (sub_room_id,))
        sr = await cur.fetchone()
        if not sr:
            raise HTTPException(404, "No deleted sub-room with that ID.")
        cur = await conn.execute(
            "select department_id from rooms where room_id = %s", (sr["room_id"],))
        room = await cur.fetchone()
        if not room or not await _department_admin(conn, user["user_id"], room["department_id"]):
            raise HTTPException(403, "Only a department administrator can read deleted sub-rooms.")
        cur = await conn.execute(
            "select m.message_id, m.sender_id, coalesce(nullif(u.full_name, ''), u.username) as sender, "
            "m.content, m.tag, m.tag_label, m.is_edited, m.created_at "
            "from messages m join users u on u.user_id = m.sender_id "
            "where m.sub_room_id = %s order by m.created_at, m.message_id", (sub_room_id,))
        return await cur.fetchall()
