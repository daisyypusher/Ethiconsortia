from datetime import datetime, timezone
import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from .moderation import screen
from .rate_limits import enforce_message_rate
from .auth import current_user
from .db import pool
from .presence import PRESENCE_SQL
from .profile import signed_avatar_url

router = APIRouter(prefix="/api", tags=["chat"])

TAGS = {"none": "No tag", "announcement": "Announcement", "question": "Question",
        "emergency": "Emergency", "other": "Other"}


class MuteIn(BaseModel):
    muted: bool


class MentionIn(BaseModel):
    user_id: int = Field(gt=0)
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class SendIn(BaseModel):
    content: str = Field(default="", max_length=4000)
    tag: str = "none"
    tag_label: str | None = Field(default=None, max_length=20)
    attachment_only: bool = False
    mentions: list[MentionIn] = Field(default_factory=list, max_length=20)
    reply_to_message_id: int | None = Field(default=None, gt=0)


def parse_mentions_payload(raw: str | None) -> list[MentionIn]:
    try:
        payload = json.loads(raw or "[]")
        if not isinstance(payload, list) or len(payload) > 20:
            raise ValueError
        return [MentionIn.model_validate(item) for item in payload]
    except (TypeError, ValueError, ValidationError):
        raise HTTPException(400, "The mention data is invalid. Select members from the suggestions.")


def _validate_mention_positions(content: str, mentions: list[MentionIn],
                                member_names: dict[int, str]) -> None:
    previous_end = -1
    for mention in sorted(mentions, key=lambda item: item.start):
        if (mention.end <= mention.start or mention.end > len(content)
                or mention.start < previous_end
                or mention.user_id not in member_names
                or content[mention.start:mention.end] != "@" + member_names[mention.user_id]):
            raise HTTPException(
                400, "A mention is no longer valid. Select a room member from the suggestions."
            )
        previous_end = mention.end


async def _store_mentions(conn, message_id: int, sub_room_id: int, user_id: int,
                          content: str, mentions: list[MentionIn]) -> None:
    if not mentions:
        return
    cur = await conn.execute(
        "select room_id from sub_rooms where sub_room_id = %s "
        "and visibility = 'public' and not is_deleted", (sub_room_id,))
    subroom = await cur.fetchone()
    if not subroom:
        raise HTTPException(404, "No such sub-room.")
    target_ids = list(dict.fromkeys(item.user_id for item in mentions))
    cur = await conn.execute(
        "select u.user_id, coalesce(nullif(u.full_name, ''), u.username) as display_name "
        "from room_members rm join users u on u.user_id = rm.user_id "
        "where rm.room_id = %s and rm.user_id = any(%s) and rm.user_id <> %s "
        "and u.account_deleted_at is null "
        "and not exists (select 1 from room_bans b "
        "where b.room_id = rm.room_id and b.user_id = rm.user_id) "
        "and not exists (select 1 from rooms r join department_bans b "
        "on b.department_id = r.department_id "
        "where r.room_id = rm.room_id and b.user_id = rm.user_id)",
        (subroom["room_id"], target_ids, user_id))
    member_names = {row["user_id"]: row["display_name"] for row in await cur.fetchall()}
    for target_id in list(member_names):
        target_access = await _access(conn, sub_room_id, target_id)
        if not target_access["can_read"]:
            member_names.pop(target_id, None)
    _validate_mention_positions(content, mentions, member_names)
    for mention in mentions:
        await conn.execute(
            "insert into message_mentions "
            "(message_id, user_id, start_index, end_index, mention_text) "
            "values (%s, %s, %s, %s, %s) on conflict do nothing",
            (message_id, mention.user_id, mention.start, mention.end,
             content[mention.start:mention.end]))


async def _load_message_replies(conn, rows, is_dm=False):
    if not rows:
        return rows
    ids = [row["message_id"] for row in rows]
    query = (
        "select m.message_id, m.reply_to_message_id, "
        "coalesce(nullif(u.full_name, ''), u.username) as name, "
        "p.content from dm_messages m left join dm_messages p "
        "on p.message_id = m.reply_to_message_id "
        "left join users u on u.user_id = p.sender_id "
        "where m.message_id = any(%s)"
        if is_dm else
        "select m.message_id, m.reply_to_message_id, "
        "coalesce(nullif(u.full_name, ''), u.username) as name, "
        "p.content from messages m left join messages p "
        "on p.message_id = m.reply_to_message_id "
        "left join users u on u.user_id = p.sender_id "
        "where m.message_id = any(%s)"
    )
    cur = await conn.execute(query, (ids,))
    by_id = {r["message_id"]: r for r in await cur.fetchall()}
    for row in rows:
        reply = by_id.get(row["message_id"])
        row["reply"] = ({"message_id": reply["reply_to_message_id"],
                         "name": reply["name"], "content": reply["content"]}
                        if reply and reply["reply_to_message_id"] else None)
    return rows


async def _load_message_mentions(conn, rows):
    if not rows:
        return rows
    ids = [row["message_id"] for row in rows]
    cur = await conn.execute(
        "select mm.message_id, mm.user_id, mm.start_index, mm.end_index, "
        "mm.mention_text, coalesce(nullif(u.full_name, ''), u.username) as name, u.username "
        "from message_mentions mm join users u on u.user_id = mm.user_id "
        "where mm.message_id = any(%s) order by mm.message_id, mm.start_index",
        (ids,))
    grouped = {}
    for item in await cur.fetchall():
        grouped.setdefault(item["message_id"], []).append({
            "user_id": item["user_id"], "start": item["start_index"],
            "end": item["end_index"], "text": item["mention_text"],
            "name": item["name"], "username": item["username"],
        })
    for row in rows:
        row["mentions"] = grouped.get(row["message_id"], [])
    return rows


class EditIn(BaseModel):
    content: str = Field(min_length=1, max_length=4000)


class TagIn(BaseModel):
    tag: str
    tag_label: str | None = Field(default=None, max_length=20)


def _tag(tag: str, label: str | None):
    if tag not in TAGS:
        raise HTTPException(400, "Unknown tag.")
    if tag == "other":
        label = (label or "").strip()
        if not label:
            raise HTTPException(400, 'The "Other" tag needs a label.')
        return tag, label
    return tag, None


def _tag_text(tag: str, label: str | None) -> str:
    return f"Other: {label}" if tag == "other" and label else TAGS.get(tag, tag)


_SELECT = (
    "select m.message_id, m.sender_id, m.content, m.tag, m.tag_label, m.is_edited, m.is_system, "
    "m.reply_to_message_id, m.forwarded_from_name, m.forwarded_from_message_id, "
    "m.edited_at, m.created_at, u.full_name, u.username, u.role, "
    "not exists (select 1 from messages first_message "
    "where first_message.sub_room_id = m.sub_room_id "
    "and first_message.message_id < m.message_id) as is_first_message, "
    + PRESENCE_SQL + " as presence_status "
    "from messages m join users u on u.user_id = m.sender_id ")


def _msg(r: dict, me: int) -> dict:
    return {
        "message_id": r["message_id"], "sender_id": r["sender_id"],
        "name": r["full_name"] or r["username"], "role": r["role"],
        "presence_status": r.get("presence_status", "online"),
        "content": r["content"], "tag": r["tag"], "tag_label": r["tag_label"],
        "is_edited": r["is_edited"], "is_system": bool(r.get("is_system", False)),
        "created_at": r["created_at"],
        "is_first_message": bool(r.get("is_first_message", False)),
        "mine": r["sender_id"] == me,
        "mentions": r.get("mentions", []),
        "reply_to_message_id": r.get("reply_to_message_id"),
        "reply": r.get("reply"),
        "forwarded_from_name": r.get("forwarded_from_name"),
        "forwarded_from_message_id": r.get("forwarded_from_message_id"),
    }

async def _is_dept_admin(conn, room_id: int, user_id: int) -> bool:
    cur = await conn.execute(
        "select 1 as x from users u join rooms r on r.room_id = %s "
        "where u.user_id = %s and u.role = 'admin' and r.department_id is not null "
        "and (u.school_department_id = r.department_id or exists ("
        "  select 1 from admin_departments ad where ad.user_id = u.user_id "
        "  and ad.department_id = r.department_id)) "
        "and not exists (select 1 from department_bans b where b.department_id = r.department_id "
        "and b.user_id = u.user_id)",
        (room_id, user_id))
    return await cur.fetchone() is not None


async def _member(conn, room_id: int, user_id: int):
    cur = await conn.execute(
        "select rm.room_role, coalesce(rm.can_send_messages, case when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_send_messages is false) then false when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_send_messages is true) then true else coalesce(base.can_send_messages, true) end) as can_send_messages, coalesce(rm.can_forward_messages, case when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_forward_messages is false) then false when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_forward_messages is true) then true else coalesce(base.can_forward_messages, false) end) as can_forward_messages, "
        "coalesce(rm.can_read_history, case when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_read_history is false) then false when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_read_history is true) then true else coalesce(base.can_read_history, true) end) as can_read_history, coalesce(rm.can_manage_members, case when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_manage_members is false) then false when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_manage_members is true) then true else coalesce(base.can_manage_members, false) end) as can_manage_members, "
        "coalesce(rm.can_manage_room_settings, case when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_manage_room_settings is false) then false when exists (select 1 from room_member_roles mr join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null and p.can_manage_room_settings is true) then true else coalesce(base.can_manage_room_settings, false) end) as can_manage_room_settings, u.role as account_role "
        "from room_members rm join users u on u.user_id=rm.user_id "
        "left join room_roles br on br.room_id=rm.room_id and br.system_key=u.role "
        "left join room_role_permissions base on base.room_id=br.room_id and base.role_id=br.role_id "
        "where rm.room_id=%s and rm.user_id=%s",
        (room_id, user_id))
    m = await cur.fetchone()
    dept_admin = await _is_dept_admin(conn, room_id, user_id)
    if not m and not dept_admin:
        raise HTTPException(403, "You are not in this room.")
    if m:
        m["is_member"] = True
        m["is_dept_admin"] = dept_admin
    else:
        m = {"room_role": "admin", "account_role": "admin", "can_send_messages": False,
             "can_read_history": True, "can_manage_members": True, "can_forward_messages": True,
             "can_manage_room_settings": True, "is_member": False, "is_dept_admin": True}
    cur = await conn.execute(
        "select exists (select 1 from room_bans where room_id = %s and user_id = %s) as room_banned, "
        "exists (select 1 from rooms r join department_bans b "
        "on b.department_id = r.department_id where r.room_id = %s and b.user_id = %s) as department_banned, "
        "coalesce((select is_archived from rooms where room_id = %s), false) as is_archived",
        (room_id, user_id, room_id, user_id, room_id))
    bans = await cur.fetchone()
    if bans["department_banned"]:
        raise HTTPException(403, "You are banned from this department.")
    m["is_archived"] = bans["is_archived"]
    return m, bool(bans["room_banned"])


def _perms(m: dict, banned: bool, sr: dict, role_perms=()):
    host = m["room_role"] == "host"
    admin = m["is_dept_admin"] or m.get("account_role") == "admin"
    can_read_role = any(p["can_read"] for p in role_perms)
    can_send_role = any(p["can_send"] for p in role_perms)
    can_upload_role = any(p["can_upload"] for p in role_perms)
    can_read = host or admin or (
        m["is_member"] and m["can_read_history"]
        and (sr["everyone_read"] or can_read_role))
    can_send = not banned and not m["is_archived"] and (host or admin or (
        m["is_member"] and m["can_send_messages"]
        and (sr["everyone_send"] or can_send_role)))
    can_upload = not banned and not m["is_archived"] and (host or admin or (
        can_send and (sr["everyone_upload"] or can_upload_role)))
    return bool(can_read), bool(can_send), bool(can_upload)


async def _role_permissions(conn, room_id: int, sub_room_id: int, user_id: int):
    cur = await conn.execute(
        "select p.can_read, p.can_send, p.can_upload from room_member_roles mr "
        "join sub_room_role_perms p on p.role_id = mr.role_id "
        "where mr.room_id = %s and mr.user_id = %s and p.sub_room_id = %s",
        (room_id, user_id, sub_room_id))
    return await cur.fetchall()




def resolve_role_permission(default_permission, role_permissions, individual_override=None) -> bool:
    if individual_override is not None:
        return bool(individual_override)
    role_permissions = [value for value in (role_permissions or []) if value is not None]
    if False in role_permissions:
        return False
    if True in role_permissions:
        return True
    return bool(default_permission)


def resolve_mute_permission(account_role, role_permissions, default_permission,
                            *, kind, is_admin=False) -> bool:
    if kind == "announcement":
        return False
    if account_role == "admin" or is_admin:
        return True
    return resolve_role_permission(default_permission, role_permissions)


async def _mute_permission(conn, room_id: int, user_id: int, member: dict, kind: str) -> bool:
    if kind == "announcement" or member.get("account_role") == "admin" or member.get("is_dept_admin"):
        return resolve_mute_permission(
            member.get("account_role"), (), False,
            kind=kind, is_admin=bool(member.get("is_dept_admin")))
    cur = await conn.execute(
        "select coalesce((select p.can_mute_subrooms from room_member_roles base_role "
        "join room_roles base_rr on base_rr.room_id=base_role.room_id and base_rr.role_id=base_role.role_id "
        "and base_rr.system_key=u.role join room_role_permissions p on p.room_id=base_rr.room_id "
        "and p.role_id=base_rr.role_id where base_role.room_id=rm.room_id "
        "and base_role.user_id=rm.user_id), false) as default_permission, "
        "coalesce((select array_agg(p.can_mute_subrooms) from room_member_roles mr "
        "join room_roles rr on rr.room_id=mr.room_id and rr.role_id=mr.role_id "
        "join room_role_permissions p on p.room_id=rr.room_id and p.role_id=rr.role_id "
        "where mr.room_id=rm.room_id and mr.user_id=rm.user_id and rr.system_key is null "
        "and p.can_mute_subrooms is not null), ARRAY[]::boolean[]) as role_permissions "
        "from room_members rm join users u on u.user_id = rm.user_id "
        "where rm.room_id = %s and rm.user_id = %s",
        (room_id, user_id))
    row = await cur.fetchone()
    if not row:
        return False
    return resolve_mute_permission(
        member.get("account_role"), row["role_permissions"],
        row["default_permission"], kind=kind)


async def _is_sub_room_muted(conn, sub_room_id: int, user_id: int) -> bool:
    cur = await conn.execute(
        "select exists (select 1 from sub_room_mutes where sub_room_id = %s and user_id = %s) as muted",
        (sub_room_id, user_id))
    return bool((await cur.fetchone())["muted"])


async def _access(conn, sub_room_id: int, user_id: int):
    cur = await conn.execute(
        "select sub_room_id, room_id, name, kind, visibility, everyone_read, everyone_send, everyone_upload "
        "from sub_rooms where sub_room_id = %s and not is_deleted", (sub_room_id,))
    sr = await cur.fetchone()
    if not sr or sr["visibility"] != "public":     # private DMs are handled by the DM router
        raise HTTPException(404, "No such sub-room.")
    m, banned = await _member(conn, sr["room_id"], user_id)
    role_perms = await _role_permissions(conn, sr["room_id"], sub_room_id, user_id)
    can_read, can_send, can_upload = _perms(m, banned, sr, role_perms)
    can_mute = await _mute_permission(conn, sr["room_id"], user_id, m, sr["kind"])
    muted = bool(can_mute and await _is_sub_room_muted(conn, sub_room_id, user_id))
    can_forward = (m["room_role"] == "host" or m.get("is_dept_admin")
                   or m.get("account_role") == "admin"
                   or (m.get("is_member") and m.get("can_forward_messages", False)))
    return {"can_read": can_read, "can_send": can_send, "can_upload": can_upload,
            "can_forward": bool(can_forward and can_send),
            "can_mute": can_mute, "muted": muted, "kind": sr["kind"]}

async def _mention_person(person):
    """A missing or temporarily unavailable avatar must not hide a member name."""
    try:
        avatar_url = await signed_avatar_url(person["avatar_path"])
    except Exception:
        avatar_url = None
    return {
        "user_id": person["user_id"],
        "name": person["name"],
        "username": person["username"],
        "avatar_url": avatar_url,
    }


@router.get("/sub-rooms/{sub_room_id}/mention-members")
async def mention_members(sub_room_id: int, user=Depends(current_user)):
    uid = user["user_id"]
    async with pool.connection() as conn:
        access = await _access(conn, sub_room_id, uid)
        if not access["can_read"] or not access["can_send"]:
            raise HTTPException(403, "You can't mention members in this sub-room.")
        cur = await conn.execute(
            "select u.user_id, coalesce(nullif(u.full_name, ''), u.username) as name, u.username, u.avatar_path "
            "from sub_rooms s join room_members rm on rm.room_id = s.room_id "
            "join users u on u.user_id = rm.user_id "
            "where s.sub_room_id = %s and rm.user_id <> %s and u.account_deleted_at is null "
            "and not exists (select 1 from room_bans b "
            "where b.room_id = rm.room_id and b.user_id = rm.user_id) "
            "and not exists (select 1 from rooms r join department_bans b "
            "on b.department_id = r.department_id "
            "where r.room_id = rm.room_id and b.user_id = rm.user_id) "
            "order by lower(coalesce(nullif(u.full_name, ''), u.username)), lower(u.username)",
            (sub_room_id, uid))
        readable_people = []
        for person in await cur.fetchall():
            target_access = await _access(conn, sub_room_id, person["user_id"])
            if target_access["can_read"]:
                readable_people.append(person)

    # Keep the member names available even if Supabase cannot sign one or more
    # optional avatar URLs. Signing concurrently also avoids serial per-member
    # storage requests delaying the autocomplete response.
    people = await asyncio.gather(*(_mention_person(person) for person in readable_people))
    return {"people": people}


async def _fetch_one(conn, message_id: int):
    cur = await conn.execute(_SELECT + "where m.message_id = %s", (message_id,))
    row = await cur.fetchone()
    if row:
        await _load_message_mentions(conn, [row])
        await _load_message_replies(conn, [row])
    return row


@router.get("/rooms/{room_id}/sub-rooms")
async def sub_rooms(room_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        m, banned = await _member(conn, room_id, user["user_id"])
        cur = await conn.execute(
            "select sub_room_id, name, kind, channel_symbol, emoji, everyone_read, everyone_send, everyone_upload "
            "from sub_rooms where room_id = %s and visibility = 'public' and not is_deleted "
            "order by position, sub_room_id", (room_id,))
        rows = await cur.fetchall()
        manager = (m["room_role"] == "host" or m["is_dept_admin"]
                   or m.get("account_role") == "admin"
                   or m.get("can_manage_room_settings", False))
        role_flags = {}
        if m["is_member"]:
            cur = await conn.execute(
                "select p.sub_room_id, p.can_read, p.can_send, p.can_upload "
                "from room_member_roles mr join sub_room_role_perms p on p.role_id = mr.role_id "
                "where mr.room_id = %s and mr.user_id = %s",
                (room_id, user["user_id"]))
            for p in await cur.fetchall():
                role_flags.setdefault(p["sub_room_id"], []).append(p)
        out = []
        for r in rows:
            can_read, can_send, can_upload = _perms(m, banned, r, role_flags.get(r["sub_room_id"], ()))
            can_mute = await _mute_permission(conn, room_id, user["user_id"], m, r["kind"])
            muted = bool(can_mute and await _is_sub_room_muted(conn, r["sub_room_id"], user["user_id"]))
            item = {"sub_room_id": r["sub_room_id"], "name": r["name"], "kind": r["kind"],
                    "channel_symbol": r["channel_symbol"], "emoji": r["emoji"],
                    "can_read": can_read, "can_send": can_send, "can_upload": can_upload,
                    "can_mute": can_mute, "muted": muted,
                    "can_forward": bool((m["room_role"] == "host" or m.get("is_dept_admin")
                                         or m.get("account_role") == "admin"
                                         or (m.get("is_member") and m.get("can_forward_messages", False)))
                                        and can_send)}
            if manager:
                item.update({"everyone_read": r["everyone_read"], "everyone_send": r["everyone_send"],
                             "everyone_upload": r["everyone_upload"]})
            out.append(item)
        return out

@router.get("/rooms/unread")
async def room_unread(user=Depends(current_user)):
    uid = user["user_id"]
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select s.sub_room_id, s.room_id from sub_rooms s join rooms r on r.room_id = s.room_id "
            "where s.visibility = 'public' and not s.is_deleted and not r.is_archived "
            "and exists (select 1 from room_members rm where rm.room_id = r.room_id and rm.user_id = %s) "
            "and not exists (select 1 from room_bans b where b.room_id = r.room_id and b.user_id = %s) "
            "and not exists (select 1 from department_bans b where b.department_id = r.department_id and b.user_id = %s)",
            (uid, uid, uid))
        subrooms = await cur.fetchall()
        counts = {}
        room_mentions = {}
        subroom_counts = []
        for item in subrooms:
            access = await _access(conn, item["sub_room_id"], uid)
            if not access["can_read"] or access["muted"]:
                continue
            cur = await conn.execute(
                "select count(*) as n from messages m left join room_read_cursors c "
                "on c.sub_room_id = m.sub_room_id and c.user_id = %s "
                "where m.sub_room_id = %s and m.sender_id <> %s "
                "and m.message_id > coalesce(c.last_read_message_id, 0)",
                (uid, item["sub_room_id"], uid))
            n = (await cur.fetchone())["n"]
            cur = await conn.execute(
                "select (select count(*) from message_mentions mm join messages m on m.message_id = mm.message_id "
                "left join room_read_cursors c on c.sub_room_id = m.sub_room_id and c.user_id = %s "
                "where mm.user_id = %s and m.sub_room_id = %s and m.sender_id <> %s "
                "and m.message_id > coalesce(c.last_read_message_id, 0)) + "
                "(select count(*) from message_reply_notifications rn "
                "where rn.target_user_id = %s and rn.source_sub_room_id = %s and rn.read_at is null) as n",
                (uid, uid, item["sub_room_id"], uid, uid, item["sub_room_id"]))
            mentions = (await cur.fetchone())["n"]
            if n or mentions:
                subroom_counts.append({
                    "room_id": item["room_id"], "sub_room_id": item["sub_room_id"],
                    "n": n, "mentions": mentions,
                })
            if n:
                counts[item["room_id"]] = counts.get(item["room_id"], 0) + n
            if mentions:
                room_mentions[item["room_id"]] = room_mentions.get(item["room_id"], 0) + mentions
        cur = await conn.execute("select " + PRESENCE_SQL + " as presence_status from users u where u.user_id = %s", (uid,))
        presence = await cur.fetchone()
    room_ids = counts.keys() | room_mentions.keys()
    return {
        "rooms": [{"room_id": room_id, "n": counts.get(room_id, 0),
                   "mentions": room_mentions.get(room_id, 0)}
                  for room_id in room_ids],
        "subrooms": subroom_counts,
        "presence_status": presence["presence_status"] if presence else "online",
        "notifications_enabled": True,
    }



@router.put("/sub-rooms/{sub_room_id}/mute")
async def set_sub_room_mute(sub_room_id: int, body: MuteIn, user=Depends(current_user)):
    async with pool.connection() as conn:
        access = await _access(conn, sub_room_id, user["user_id"])
        if not access["can_read"]:
            raise HTTPException(403, "You can't mute a sub-room you can't read.")
        if access["kind"] == "announcement":
            raise HTTPException(403, "Announcement sub-rooms can't be muted.")
        if body.muted and not access["can_mute"]:
            raise HTTPException(403, "You don't have permission to mute sub-rooms in this room.")
        if body.muted:
            await conn.execute(
                "insert into sub_room_mutes (user_id, sub_room_id) values (%s, %s) "
                "on conflict do nothing", (user["user_id"], sub_room_id))
        else:
            await conn.execute(
                "delete from sub_room_mutes where user_id = %s and sub_room_id = %s",
                (user["user_id"], sub_room_id))
    return {"sub_room_id": sub_room_id, "muted": body.muted}


@router.get("/sub-rooms/{sub_room_id}/messages")
async def messages(sub_room_id: int, after: int | None = None,
                   since: datetime | None = None, user=Depends(current_user)):
    """No `after`: last 50. With `after`: newer messages, plus older ones edited since `since`."""
    async with pool.connection() as conn:
        a = await _access(conn, sub_room_id, user["user_id"])
        if not a["can_read"]:
            raise HTTPException(403, "You can't read this sub-room.")
        if after is None:
            cur = await conn.execute(
                "select * from (" + _SELECT + " where m.sub_room_id = %s "
                "order by m.message_id desc limit 50) t order by message_id", (sub_room_id,))
        else:
            cur = await conn.execute(
                _SELECT + "where m.sub_room_id = %s and (m.message_id > %s "
                "or (m.is_edited and m.edited_at > %s)) order by m.message_id",
                (sub_room_id, after, since or datetime(1970, 1, 1, tzinfo=timezone.utc)))
        rows = await cur.fetchall()
        await _load_message_mentions(conn, rows)
        await _load_message_replies(conn, rows)
        cur = await conn.execute(
            "select coalesce(max(message_id), 0) as last_id from messages where sub_room_id = %s",
            (sub_room_id,))
        latest_read_id = (await cur.fetchone())["last_id"]
        await conn.execute(
            "update message_reply_notifications set read_at = now() "
            "where target_user_id = %s and source_sub_room_id = %s and read_at is null",
            (user["user_id"], sub_room_id))
        await conn.execute(
            "insert into room_read_cursors (user_id, sub_room_id, last_read_message_id) "
            "values (%s, %s, %s) on conflict (user_id, sub_room_id) do update set "
            "last_read_message_id = greatest(room_read_cursors.last_read_message_id, excluded.last_read_message_id), updated_at = now()",
            (user["user_id"], sub_room_id, latest_read_id))
        cur = await conn.execute("select now() as now")
        now = (await cur.fetchone())["now"]
    return {"messages": [_msg(r, user["user_id"]) for r in rows],
            "now": now, "can_send": a["can_send"], "can_upload": a["can_upload"],
            "can_mute": a["can_mute"], "muted": a["muted"]}


@router.get("/sub-rooms/{sub_room_id}/messages/preview")
async def preview_messages(sub_room_id: int, user=Depends(current_user)):
    """Read the latest messages for client-side preloading without marking them read."""
    async with pool.connection() as conn:
        a = await _access(conn, sub_room_id, user["user_id"])
        if not a["can_read"]:
            raise HTTPException(403, "You can't read this sub-room.")
        cur = await conn.execute(
            "select * from (" + _SELECT + " where m.sub_room_id = %s "
            "order by m.message_id desc limit 50) t order by message_id", (sub_room_id,))
        rows = await cur.fetchall()
        await _load_message_mentions(conn, rows)
        await _load_message_replies(conn, rows)
        cur = await conn.execute("select now() as now")
        now = (await cur.fetchone())["now"]
    return {"messages": [_msg(r, user["user_id"]) for r in rows],
            "now": now, "can_send": a["can_send"], "can_upload": a["can_upload"],
            "can_mute": a["can_mute"], "muted": a["muted"]}


@router.post("/sub-rooms/{sub_room_id}/messages", status_code=201)
async def send(sub_room_id: int, body: SendIn, user=Depends(current_user)):
    content = body.content.strip()
    if not content and not body.attachment_only:
        raise HTTPException(400, "Type something or attach a file.")
    tag, label = _tag(body.tag, body.tag_label)
    async with pool.connection() as conn:
        a = await _access(conn, sub_room_id, user["user_id"])
        if not a["can_send"] or (body.attachment_only and not a["can_upload"]):
            raise HTTPException(403, "You can't post here.")
        if content:
            await screen(conn, user["user_id"], [("", content), ("tag label", label)],
                         sub_room_id=sub_room_id)
        async with conn.transaction():
            a = await _access(conn, sub_room_id, user["user_id"])
            if not a["can_send"] or (body.attachment_only and not a["can_upload"]):
                raise HTTPException(403, "You can't post here.")
            await enforce_message_rate(conn, "room", sub_room_id, user["user_id"])
            original = None
            if body.reply_to_message_id:
                cur = await conn.execute(
                    "select sender_id from messages where message_id = %s and sub_room_id = %s",
                    (body.reply_to_message_id, sub_room_id))
                original = await cur.fetchone()
                if not original:
                    raise HTTPException(400, "The message you're replying to is no longer available here.")
            cur = await conn.execute(
                "insert into messages (sub_room_id, sender_id, content, tag, tag_label, reply_to_message_id) "
                "values (%s, %s, %s, %s, %s, %s) returning message_id",
                (sub_room_id, user["user_id"], content, tag, label, body.reply_to_message_id))
            mid = (await cur.fetchone())["message_id"]
            await _store_mentions(conn, mid, sub_room_id, user["user_id"],
                                  content, body.mentions)
            if original and original["sender_id"] != user["user_id"]:
                await conn.execute(
                    "insert into message_reply_notifications "
                    "(reply_message_id, original_message_id, target_user_id, source_sub_room_id) "
                    "values (%s, %s, %s, %s) on conflict do nothing",
                    (mid, body.reply_to_message_id, original["sender_id"], sub_room_id))
            row = await _fetch_one(conn, mid)
    return _msg(row, user["user_id"])


async def _own_message(conn, message_id: int, user_id: int):
    """Locks the row. Only the sender may change it, and only while allowed to post."""
    cur = await conn.execute(
        "select sub_room_id, sender_id, content, tag, tag_label, is_system from messages "
        "where message_id = %s for update", (message_id,))
    m = await cur.fetchone()
    if not m:
        raise HTTPException(404, "No such message.")
    if m["is_system"]:
        raise HTTPException(403, "System announcements can't be changed.")
    if m["sender_id"] != user_id:
        raise HTTPException(403, "You can only change your own messages.")
    a = await _access(conn, m["sub_room_id"], user_id)
    if not a["can_send"]:
        raise HTTPException(403, "You can't change messages here.")
    return m


async def _assert_message_edit_access(conn, message_id: int, user_id: int):
    """Authorize an edit before moderation can create warnings or alerts."""
    cur = await conn.execute(
        "select sub_room_id, sender_id, is_system from messages where message_id = %s",
        (message_id,))
    message = await cur.fetchone()
    if not message:
        raise HTTPException(404, "No such message.")
    if message["is_system"]:
        raise HTTPException(403, "System announcements can't be changed.")
    if message["sender_id"] != user_id:
        raise HTTPException(403, "You can only change your own messages.")
    access = await _access(conn, message["sub_room_id"], user_id)
    if not access["can_send"]:
        raise HTTPException(403, "You can't change messages here.")
    return message


@router.patch("/messages/{message_id}")
async def edit_message(message_id: int, body: EditIn, user=Depends(current_user)):
    new = body.content.strip()
    if not new:
        raise HTTPException(400, "Message can't be empty.")
    async with pool.connection() as conn:
        message = await _assert_message_edit_access(conn, message_id, user["user_id"])
        await screen(conn, user["user_id"], [("", new)],
                     sub_room_id=message["sub_room_id"])
        async with conn.transaction():
            m = await _own_message(conn, message_id, user["user_id"])
            if new != m["content"]:
                await conn.execute(
                    "insert into message_edits (message_id, old_content, new_content) "
                    "values (%s, %s, %s)", (message_id, m["content"], new))
                await conn.execute(
                    "delete from message_mentions where message_id = %s", (message_id,))
                await conn.execute(
                    "update messages set content = %s, is_edited = true, edited_at = now() "
                    "where message_id = %s", (new, message_id))
            row = await _fetch_one(conn, message_id)
    return _msg(row, user["user_id"])


@router.patch("/messages/{message_id}/tag")
async def retag_message(message_id: int, body: TagIn, user=Depends(current_user)):
    tag, label = _tag(body.tag, body.tag_label)
    async with pool.connection() as conn:
        message = await _assert_message_edit_access(conn, message_id, user["user_id"])
        if label:
            await screen(conn, user["user_id"], [("tag label", label)],
                         sub_room_id=message["sub_room_id"])
        async with conn.transaction():
            m = await _own_message(conn, message_id, user["user_id"])
            if (tag, label) != (m["tag"], m["tag_label"]):
                await conn.execute(
                    "insert into message_tag_edits (message_id, old_tag, old_label, new_tag, new_label) "
                    "values (%s, %s, %s, %s, %s)",
                    (message_id, m["tag"], m["tag_label"], tag, label))
                await conn.execute(
                    "update messages set tag = %s, tag_label = %s, is_edited = true, "
                    "edited_at = now() where message_id = %s", (tag, label, message_id))
            row = await _fetch_one(conn, message_id)
    return _msg(row, user["user_id"])


@router.get("/messages/{message_id}/history")
async def history(message_id: int, user=Depends(current_user)):
    """Edit history is visible to everyone who can read the sub-room."""
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select sub_room_id from messages where message_id = %s", (message_id,))
        m = await cur.fetchone()
        if not m:
            raise HTTPException(404, "No such message.")
        a = await _access(conn, m["sub_room_id"], user["user_id"])
        if not a["can_read"]:
            raise HTTPException(403, "You can't read this sub-room.")
        cur = await conn.execute(
            "select old_content, new_content, edited_at from message_edits "
            "where message_id = %s", (message_id,))
        texts = await cur.fetchall()
        cur = await conn.execute(
            "select old_tag, old_label, new_tag, new_label, edited_at from message_tag_edits "
            "where message_id = %s", (message_id,))
        tags = await cur.fetchall()
    events = [{"kind": "text", "at": r["edited_at"],
               "old": r["old_content"], "new": r["new_content"]} for r in texts]
    events += [{"kind": "tag", "at": r["edited_at"],
                "old": _tag_text(r["old_tag"], r["old_label"]),
                "new": _tag_text(r["new_tag"], r["new_label"])} for r in tags]
    events.sort(key=lambda e: e["at"])
    return events
