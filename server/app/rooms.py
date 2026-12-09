import secrets

from fastapi import APIRouter, Depends, HTTPException
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from .auth import current_user
from .db import pool
from .room_admin import _check_logo
from .rate_limits import consume_counter

router = APIRouter(prefix="/api/rooms", tags=["rooms"])
ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"   # no I, L, O, 0, 1


class RoomIn(BaseModel):
    room_name: str = Field(min_length=1, max_length=50)
    description: str = Field(default="", max_length=200)
    department_id: str | None = Field(default=None, max_length=100)
    logo: str | None = Field(default=None, max_length=700_000)


class JoinIn(BaseModel):
    code: str = Field(min_length=8, max_length=20)


def _code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


def _shape(row: dict, role: str) -> dict:
    return {
        "room_id": row["room_id"],
        "room_name": row["room_name"],
        "description": row["description"],
        "department_id": row.get("department_id"),
        "department_name": row.get("department_name"),
        "logo": row.get("logo"),
        "is_archived": row.get("is_archived", False),
        "room_role": role,
        # only the host sees the invite code
        "invite_code": row["invite_code"] if role == "host" else None,
    }


@router.get("")
async def my_rooms(user=Depends(current_user)):
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select r.room_id, r.room_name, r.description, r.invite_code, r.department_id, "
            "r.department_name, r.logo, r.is_archived, coalesce(m.room_role, 'admin') as room_role "
            "from rooms r left join room_members m "
            "on m.room_id = r.room_id and m.user_id = %(me)s "
            "where not r.is_archived and not exists (select 1 from department_bans b "
            "  where b.department_id = r.department_id and b.user_id = %(me)s) "
            "and (m.user_id is not null or exists ("
            "  select 1 from users u where u.user_id = %(me)s and u.role in ('admin','supervisor') "
            "  and r.school_id is not distinct from u.school_id "
            "  and r.department_id is not null and (u.school_department_id = r.department_id "
            "    or (u.role = 'admin' and exists (select 1 from admin_departments ad where ad.user_id = u.user_id "
            "      and ad.department_id = r.department_id))))) "
            "order by r.created_at", {"me": user["user_id"]})
        rows = await cur.fetchall()
    return [_shape(r, r["room_role"]) for r in rows]


@router.post("", status_code=201)
async def create_room(body: RoomIn, user=Depends(current_user)):
    name = body.room_name.strip()
    if not name:
        raise HTTPException(400, "Room name is required.")
    _check_logo(body.logo)
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select role, school_id, school_department_id, school_department_name from users "
            "where user_id = %s", (user["user_id"],))
        profile = await cur.fetchone()
        requested = (body.department_id or "").strip().upper()
        department_id = (requested or None) if "department_id" in body.model_fields_set else profile["school_department_id"]
        department_name = (profile["school_department_name"]
                           if department_id and department_id == profile["school_department_id"] else None)
        if department_id and department_id != profile["school_department_id"]:
            if profile["role"] != "admin":
                raise HTTPException(403, "Only a department administrator can create a room in another department.")
            cur = await conn.execute(
                "select 1 from admin_departments where user_id = %s and department_id = %s",
                (user["user_id"], department_id))
            if not await cur.fetchone():
                raise HTTPException(403, "Join that department before creating a room there.")
            cur = await conn.execute(
                "select max(department_name) as department_name from rooms where department_id = %s "
                "and school_id is not distinct from %s",
                (department_id, profile["school_id"]))
            department_name = (await cur.fetchone())["department_name"]
        if department_id and not department_name:
            cur = await conn.execute(
                "select max(department_name) as department_name from rooms where department_id = %s "
                "and school_id is not distinct from %s",
                (department_id, profile["school_id"]))
            department_name = (await cur.fetchone())["department_name"]

        for _ in range(5):
            try:
                async with conn.transaction():
                    cur = await conn.execute(
                        "insert into rooms (room_name, description, host_id, invite_code, school_id, "
                        "department_id, department_name, logo) values (%s, %s, %s, %s, %s, %s, %s, %s) "
                        "returning room_id, room_name, description, invite_code, department_id, "
                        "department_name, logo, is_archived",
                        (name, body.description.strip(), user["user_id"], _code(), profile["school_id"], department_id,
                         department_name, body.logo))
                    room = await cur.fetchone()
                    await conn.execute(
                        "insert into room_members (room_id, user_id, room_role, can_manage_members) "
                        "values (%s, %s, 'host', true)", (room["room_id"], user["user_id"]))
                    await conn.execute(
                        "insert into room_roles (room_id, role_name, system_key) values "
                        "(%s, 'Student', 'student'), (%s, 'Professor', 'professor')",
                        (room["room_id"], room["room_id"]))
                    await conn.execute(
                        "insert into room_role_permissions "
                        "(room_id, role_id, can_send_messages, can_read_history, can_manage_members, "
                        "can_manage_room_settings, can_mute_subrooms) "
                        "select room_id, role_id, true, true, (system_key = 'professor'), false, false "
                        "from room_roles where room_id = %s and system_key is not null",
                        (room["room_id"],))
                    await conn.execute(
                        "insert into room_member_roles (room_id, user_id, role_id) "
                        "select rr.room_id, %s, rr.role_id from room_roles rr "
                        "where rr.room_id = %s and rr.system_key = %s "
                        "on conflict do nothing",
                        (user["user_id"], room["room_id"], profile["role"]))
                    await conn.execute(
                        "insert into sub_rooms (room_id, name, kind, position, everyone_send) values "
                        "(%s, 'General', 'text', 0, true), "
                        "(%s, 'Announcements', 'announcement', 1, false)",
                        (room["room_id"], room["room_id"]))
                return _shape(room, "host")
            except UniqueViolation:
                continue
    raise HTTPException(500, "Could not make an invite code. Try again.")


@router.post("/join")
async def join_room(body: JoinIn, user=Depends(current_user)):
    code = "".join(ch for ch in body.code.upper() if ch.isalnum())
    if len(code) != 8:
        raise HTTPException(400, "Enter a valid 8-character room invite code.")
    async with pool.connection() as conn:
        await consume_counter(
            conn,
            f"room-join:{user['user_id']}",
            20,
            600,
            "Too many room invite attempts. Please try again in 10 minutes.",
        )
        cur = await conn.execute(
            "select room_id, room_name, description, invite_code, school_id, department_id, "
            "department_name, logo, is_archived from rooms where invite_code = %s", (code,))
        room = await cur.fetchone()
        if not room or room["is_archived"]:
            raise HTTPException(404, "No room has that code.")
        cur = await conn.execute("select school_id from users where user_id = %s", (user["user_id"],))
        profile = await cur.fetchone()
        if room["school_id"] is not None and profile["school_id"] is not None and room["school_id"] != profile["school_id"]:
            raise HTTPException(403, "This room belongs to another school.")
        cur = await conn.execute(
            "select 1 as banned from room_bans where room_id = %s and user_id = %s",
            (room["room_id"], user["user_id"]))
        if await cur.fetchone():
            raise HTTPException(403, "You are banned from this room.")
        cur = await conn.execute(
            "select 1 as banned from department_bans where department_id = %s and user_id = %s",
            (room["department_id"], user["user_id"]))
        if room["department_id"] and await cur.fetchone():
            raise HTTPException(403, "You are banned from this department.")
        async with conn.transaction():
            cur = await conn.execute(
                "insert into room_members (room_id, user_id) values (%s, %s) "
                "on conflict do nothing returning user_id",
                (room["room_id"], user["user_id"]))
            first_membership = await cur.fetchone() is not None

            if user["role"] in ("student", "professor"):
                await conn.execute(
                    "delete from room_member_roles where room_id = %s and user_id = %s "
                    "and role_id in (select role_id from room_roles where room_id = %s and system_key is not null)",
                    (room["room_id"], user["user_id"], room["room_id"]))
                await conn.execute(
                    "insert into room_member_roles (room_id, user_id, role_id) "
                    "select rr.room_id, %s, rr.role_id from room_roles rr "
                    "where rr.room_id = %s and rr.system_key = %s on conflict do nothing",
                    (user["user_id"], room["room_id"], user["role"]))

            if user["role"] == "admin" and room["department_id"]:
                await conn.execute(
                    "insert into admin_departments (user_id, department_id) values (%s, %s) "
                    "on conflict do nothing", (user["user_id"], room["department_id"]))

            cur = await conn.execute(
                "select room_role from room_members where room_id = %s and user_id = %s",
                (room["room_id"], user["user_id"]))
            role = (await cur.fetchone())["room_role"]

            if first_membership:
                cur = await conn.execute(
                    "select sub_room_id from sub_rooms where room_id = %s "
                    "and visibility = 'public' and not is_deleted "
                    "order by case when name = 'General' and kind = 'text' then 0 "
                    "when kind = 'text' then 1 else 2 end, position, sub_room_id limit 1",
                    (room["room_id"],))
                target = await cur.fetchone()
                if target:
                    cur = await conn.execute(
                        "insert into room_join_announcements (room_id, user_id) "
                        "values (%s, %s) on conflict do nothing returning user_id",
                        (room["room_id"], user["user_id"]))
                    first_ever_join = await cur.fetchone() is not None
                    if first_ever_join:
                        cur = await conn.execute(
                            "select coalesce(nullif(full_name, ''), username) as display_name "
                            "from users where user_id = %s", (user["user_id"],))
                        display_name = (await cur.fetchone())["display_name"]
                        await conn.execute(
                            "insert into messages "
                            "(sub_room_id, sender_id, content, tag, is_system) "
                            "values (%s, %s, %s, 'none', true)",
                            (target["sub_room_id"], user["user_id"],
                             f"{display_name} joined the room."))
    return _shape(room, role)
