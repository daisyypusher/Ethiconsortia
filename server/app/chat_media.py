
import asyncio
import uuid
from urllib.parse import quote

from .storage_http import StorageHTTPError, storage_request
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .auth import current_user
from .chat import (
    MentionIn, _access, _member, _load_message_mentions, _msg, _store_mentions, _tag,
    parse_mentions_payload, _load_message_replies,
)
from .config import settings
from .db import pool
from .dm import _thread
from .moderation import screen
from .rate_limits import enforce_message_rate
from .profile import signed_avatar_url
router = APIRouter(prefix="/api", tags=["chat media"])

IMAGE_LIMIT = 10 * 1024 * 1024
VIDEO_LIMIT = 50 * 1024 * 1024
MESSAGE_FILE_LIMIT = 5
MESSAGE_TOTAL_LIMIT = 100 * 1024 * 1024
SIGNED_URL_SECONDS = 60 * 60

ALLOWED_TYPES = {
    "image/jpeg": IMAGE_LIMIT,
    "image/png": IMAGE_LIMIT,
    "image/webp": IMAGE_LIMIT,
    "image/gif": IMAGE_LIMIT,
    "video/mp4": VIDEO_LIMIT,
    "video/webm": VIDEO_LIMIT,
}


class ReactionIn(BaseModel):
    emoji: str = Field(min_length=1, max_length=16)


def _storage_config():
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise HTTPException(503, "Chat file storage is not configured.")
    return (
        settings.supabase_url.rstrip("/"),
        settings.supabase_service_role_key,
        settings.chat_storage_bucket,
    )


def _check_message_total_size(current_size: int, additional_size: int):
    if current_size + additional_size > MESSAGE_TOTAL_LIMIT:
        raise HTTPException(413, "Combined attachments must be 100 MB or smaller.")


def _check_file(data: bytes, content_type: str):
    if content_type not in ALLOWED_TYPES:
        raise HTTPException(415, "That file type is not supported.")
    if not data:
        raise HTTPException(400, "The selected file is empty.")
    if len(data) > ALLOWED_TYPES[content_type]:
        limit = ALLOWED_TYPES[content_type] // (1024 * 1024)
        raise HTTPException(413, f"This file exceeds the {limit} MB limit.")

    # Check file signatures rather than trusting the browser's MIME header.
    valid = False
    if content_type == "image/jpeg":
        valid = data.startswith(b"\xff\xd8\xff")
    elif content_type == "image/png":
        valid = data.startswith(b"\x89PNG\r\n\x1a\n")
    elif content_type == "image/gif":
        valid = data.startswith((b"GIF87a", b"GIF89a"))
    elif content_type == "image/webp":
        valid = len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    elif content_type == "video/mp4":
        valid = len(data) >= 12 and data[4:8] == b"ftyp"
    elif content_type == "video/webm":
        valid = data.startswith(b"\x1a\x45\xdf\xa3")

    if not valid:
        raise HTTPException(415, "The file contents do not match the selected file type.")


def _safe_filename(name: str) -> str:
    # Keep only the final filename component and remove control/path characters.
    name = (name or "upload").replace("\\", "/").split("/")[-1]
    cleaned = "".join(
        c for c in name
        if c.isalnum() or c in " ._-()"
    ).strip(" .")
    return (cleaned or "upload")[:180]


def _moderation_filename(name: str) -> str:
    return _safe_filename(name).translate(str.maketrans("_-.", "   "))


async def _storage_upload(path: str, data: bytes, content_type: str):
    base, key, bucket = _storage_config()
    url = f"{base}/storage/v1/object/{quote(bucket)}/{quote(path, safe='/')}"
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
        "Content-Type": content_type,
        "x-upsert": "false",
    }
    try:
        response = await storage_request(
            "POST", url, headers=headers, data=data, timeout=60
        )
        if response.status_code not in (200, 201):
            raise HTTPException(502, "Storage could not save this file.")
    except StorageHTTPError:
        raise HTTPException(502, "Storage is temporarily unavailable.")


async def _storage_download(path: str) -> bytes:
    base, key, bucket = _storage_config()
    url = f"{base}/storage/v1/object/{quote(bucket)}/{quote(path, safe='/')}"
    headers = {"Authorization": f"Bearer {key}", "apikey": key}
    try:
        response = await storage_request("GET", url, headers=headers, timeout=60)
        if response.status_code != 200:
            raise HTTPException(502, "Storage could not read a forwarded attachment.")
        return response.content
    except StorageHTTPError:
        raise HTTPException(502, "Storage is temporarily unavailable.")


async def _storage_delete(path: str):
    base, key, bucket = _storage_config()
    url = f"{base}/storage/v1/object/{quote(bucket)}/{quote(path, safe='/')}"
    headers = {"Authorization": f"Bearer {key}", "apikey": key}
    try:
        await storage_request("DELETE", url, headers=headers, timeout=20)
    except StorageHTTPError:
        pass


async def _signed_url(path: str) -> str:
    base, key, bucket = _storage_config()
    url = (
        f"{base}/storage/v1/object/sign/"
        f"{quote(bucket)}/{quote(path, safe='/')}"
    )
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
        "Content-Type": "application/json",
    }
    try:
        response = await storage_request(
            "POST", url, headers=headers,
            json_body={"expiresIn": SIGNED_URL_SECONDS}, timeout=20,
        )
        if response.status_code not in (200, 201):
            raise HTTPException(502, "Could not create a private file link.")
        result = response.json()
        signed = result.get("signedURL") or result.get("signedUrl")
        if not signed:
            raise HTTPException(502, "Storage returned an invalid file link.")
        if signed.startswith("/"):
            return f"{base}/storage/v1{signed}"
        return signed
    except StorageHTTPError:
        raise HTTPException(502, "Storage is temporarily unavailable.")


async def _upload_for_message(
    *,
    message_id: int,
    user_id: int,
    file: UploadFile,
    is_dm: bool,
    parent_id: int,
):
    content_type = (file.content_type or "").lower().split(";")[0].strip()
    if content_type not in ALLOWED_TYPES:
        raise HTTPException(415, "Only JPG, PNG, WEBP, GIF, MP4, and WebM files are allowed.")

    safe_name = _safe_filename(file.filename or "upload")
    moderation_name = _moderation_filename(safe_name)
    parent_column = "thread_id" if is_dm else "sub_room_id"
    folder = "dms" if is_dm else "rooms"
    message_lookup_sql = (
        "select thread_id, sender_id from dm_messages where message_id = %s"
        if is_dm else
        "select sub_room_id, sender_id from messages where message_id = %s"
    )
    message_lock_sql = (
        "select thread_id, sender_id from dm_messages where message_id = %s for update"
        if is_dm else
        "select sub_room_id, sender_id from messages where message_id = %s for update"
    )
    attachment_count_sql = (
        "select count(*) as n, coalesce(sum(file_size), 0) as total_size "
        "from dm_message_attachments where message_id = %s"
        if is_dm else
        "select count(*) as n, coalesce(sum(file_size), 0) as total_size "
        "from message_attachments where message_id = %s"
    )
    attachment_insert_sql = (
        "insert into dm_message_attachments "
        "(message_id, uploader_id, original_name, storage_path, mime_type, file_size) "
        "values (%s, %s, %s, %s, %s, %s) returning attachment_id, created_at"
        if is_dm else
        "insert into message_attachments "
        "(message_id, uploader_id, original_name, storage_path, mime_type, file_size) "
        "values (%s, %s, %s, %s, %s, %s) returning attachment_id, created_at"
    )

    # Authorize before reading file bytes or sending anything to object storage.
    async with pool.connection() as conn:
        cur = await conn.execute(message_lookup_sql, (message_id,))
        message = await cur.fetchone()
        if not message or message[parent_column] != parent_id:
            raise HTTPException(404, "No such message.")
        if message["sender_id"] != user_id:
            raise HTTPException(403, "You can only attach files to your own messages.")

        access = (
            await _thread(conn, parent_id, user_id)
            if is_dm
            else await _access(conn, parent_id, user_id)
        )
        if not access["can_send"] or not access["can_upload"]:
            raise HTTPException(403, "You can't attach files in this conversation.")

        if is_dm:
            await screen(conn, user_id, [("file name", moderation_name)], thread_id=parent_id)
        else:
            await screen(conn, user_id, [("file name", moderation_name)], sub_room_id=parent_id)

    data = await file.read(ALLOWED_TYPES[content_type] + 1)
    _check_file(data, content_type)
    path = f"{folder}/{parent_id}/{message_id}/{uuid.uuid4().hex}"
    await _storage_upload(path, data, content_type)

    try:
        # Lock the message row while checking limits and inserting. This makes
        # the five-file and 100 MB caps hold even for concurrent upload requests.
        async with pool.connection() as conn:
            async with conn.transaction():
                cur = await conn.execute(message_lock_sql, (message_id,))
                message = await cur.fetchone()
                if not message or message[parent_column] != parent_id:
                    raise HTTPException(404, "No such message.")
                if message["sender_id"] != user_id:
                    raise HTTPException(403, "You can only attach files to your own messages.")

                access = (
                    await _thread(conn, parent_id, user_id)
                    if is_dm
                    else await _access(conn, parent_id, user_id)
                )
                if not access["can_send"] or not access["can_upload"]:
                    raise HTTPException(403, "You can't attach files in this conversation.")

                cur = await conn.execute(attachment_count_sql, (message_id,))
                stats = await cur.fetchone()
                if stats["n"] >= MESSAGE_FILE_LIMIT:
                    raise HTTPException(400, "A message can have at most 5 attachments.")
                _check_message_total_size(int(stats["total_size"] or 0), len(data))

                cur = await conn.execute(
                    attachment_insert_sql,
                    (message_id, user_id, safe_name, path, content_type, len(data)),
                )
                row = await cur.fetchone()
    except Exception:
        await _storage_delete(path)
        raise

    return {
        "attachment_id": row["attachment_id"],
        "message_id": message_id,
        "original_name": safe_name,
        "mime_type": content_type,
        "file_size": len(data),
        "created_at": row["created_at"],
    }

async def _create_message_with_files(
    *,
    parent_id: int,
    user_id: int,
    files: list[UploadFile],
    content: str,
    tag: str,
    tag_label: str | None,
    is_dm: bool,
    mentions: list[MentionIn] | None = None,
    reply_to_message_id: int | None = None,
):
    content = (content or "").strip()

    if len(content) > 4000:
        raise HTTPException(400, "Message is too long.")

    if not files or len(files) > MESSAGE_FILE_LIMIT:
        raise HTTPException(400, "Select between 1 and 5 files.")

    if not content and not files:
        raise HTTPException(400, "Type something or attach a file.")

    tag, label = _tag(tag, tag_label)

    folder = "dms" if is_dm else "rooms"
    attachment_insert_sql = (
        "insert into dm_message_attachments "
        "(message_id, uploader_id, original_name, storage_path, mime_type, file_size) "
        "values (%s, %s, %s, %s, %s, %s)"
        if is_dm else
        "insert into message_attachments "
        "(message_id, uploader_id, original_name, storage_path, mime_type, file_size) "
        "values (%s, %s, %s, %s, %s, %s)"
    )
    message_select_sql = (
        "select m.message_id, m.sender_id, m.content, m.tag, m.tag_label, "
        "m.is_edited, m.edited_at, m.created_at, m.reply_to_message_id, "
        "m.forwarded_from_name, m.forwarded_from_message_id, u.full_name, u.username, u.role "
        "from dm_messages m join users u on u.user_id = m.sender_id "
        "where m.message_id = %s"
        if is_dm else
        "select m.message_id, m.sender_id, m.content, m.tag, m.tag_label, "
        "m.is_edited, m.edited_at, m.created_at, m.reply_to_message_id, "
        "m.forwarded_from_name, m.forwarded_from_message_id, u.full_name, u.username, u.role "
        "from messages m join users u on u.user_id = m.sender_id "
        "where m.message_id = %s"
    )

    safe_names = [_safe_filename(file.filename or "upload") for file in files]
    moderation_texts = [("", content), ("tag label", label)]
    moderation_texts.extend(
        ("file name", _moderation_filename(name))
        for name in safe_names
    )

    # Check permissions and moderate message text, tag labels, and every filename
    # before any file is uploaded. This mirrors the legacy TK moderation path.
    async with pool.connection() as conn:
        access = (
            await _thread(conn, parent_id, user_id)
            if is_dm
            else await _access(conn, parent_id, user_id)
        )

        if not access["can_send"] or not access["can_upload"]:
            raise HTTPException(403, "You can't send messages here.")

        if any(text for _, text in moderation_texts):
            if is_dm:
                await screen(conn, user_id, moderation_texts, thread_id=parent_id)
            else:
                await screen(conn, user_id, moderation_texts, sub_room_id=parent_id)

    uploaded_paths = []
    attachment_data = []
    total_size = 0

    # Upload every file before creating the message.
    try:
        for file, safe_name in zip(files, safe_names):
            content_type = (
                (file.content_type or "").lower().split(";")[0].strip()
            )

            if content_type not in ALLOWED_TYPES:
                raise HTTPException(
                    415,
                    "Only JPG, PNG, WEBP, GIF, MP4, and WebM files are allowed.",
                )

            data = await file.read(ALLOWED_TYPES[content_type] + 1)
            _check_file(data, content_type)
            total_size += len(data)
            _check_message_total_size(0, total_size)

            path = f"{folder}/{parent_id}/{uuid.uuid4().hex}"

            uploaded_paths.append(path)
            await _storage_upload(path, data, content_type)

            attachment_data.append({
                "name": safe_name,
                "path": path,
                "type": content_type,
                "size": len(data),
            })

    except Exception:
        for path in uploaded_paths:
            await _storage_delete(path)
        raise

    # Only create the message after every file has uploaded successfully.
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                # Check permissions again before committing the message.
                access = (
                    await _thread(conn, parent_id, user_id)
                    if is_dm
                    else await _access(conn, parent_id, user_id)
                )

                if not access["can_send"] or not access["can_upload"]:
                    raise HTTPException(
                        403, "You can't send messages here."
                    )

                await enforce_message_rate(
                    conn, "dm" if is_dm else "room", parent_id, user_id
                )
                original = None
                if reply_to_message_id:
                    source_message_query = (
                        "select sender_id from dm_messages where message_id = %s and thread_id = %s"
                        if is_dm else
                        "select sender_id from messages where message_id = %s and sub_room_id = %s"
                    )
                    cur = await conn.execute(
                        source_message_query, (reply_to_message_id, parent_id)
                    )
                    original = await cur.fetchone()
                    if not original:
                        raise HTTPException(400, "The message you're replying to is no longer available here.")

                if is_dm:
                    cur = await conn.execute(
                        "insert into dm_messages "
                        "(thread_id, sender_id, content, tag, tag_label, reply_to_message_id) "
                        "values (%s, %s, %s, %s, %s, %s) "
                        "returning message_id",
                        (parent_id, user_id, content, tag, label, reply_to_message_id),
                    )
                else:
                    cur = await conn.execute(
                        "insert into messages "
                        "(sub_room_id, sender_id, content, tag, tag_label, reply_to_message_id) "
                        "values (%s, %s, %s, %s, %s, %s) "
                        "returning message_id",
                        (parent_id, user_id, content, tag, label, reply_to_message_id),
                    )

                message_id = (await cur.fetchone())["message_id"]

                if not is_dm and mentions:
                    await _store_mentions(
                        conn, message_id, parent_id, user_id, content, mentions
                    )
                if original and original["sender_id"] != user_id:
                        notification_insert_query = (
                            "insert into dm_reply_notifications "
                            "(reply_message_id, original_message_id, target_user_id, source_thread_id) "
                            "values (%s, %s, %s, %s) on conflict do nothing"
                            if is_dm else
                            "insert into message_reply_notifications "
                            "(reply_message_id, original_message_id, target_user_id, source_sub_room_id) "
                            "values (%s, %s, %s, %s) on conflict do nothing"
                        )
                        await conn.execute(
                            notification_insert_query,
                            (message_id, reply_to_message_id, original["sender_id"], parent_id)
                        )

                for attachment in attachment_data:
                    await conn.execute(
                        attachment_insert_sql,
                        (
                            message_id,
                            user_id,
                            attachment["name"],
                            attachment["path"],
                            attachment["type"],
                            attachment["size"],
                        ),
                    )

                cur = await conn.execute(message_select_sql, (message_id,))
                message = await cur.fetchone()
                if not is_dm:
                    await _load_message_mentions(conn, [message])
                await _load_message_replies(conn, [message], is_dm)

        return _msg(message, user_id)

    except Exception:
        # Remove uploaded objects if the database operation fails.
        for path in uploaded_paths:
            await _storage_delete(path)
        raise



class ForwardDestination(BaseModel):
    kind: str
    id: int = Field(gt=0)


class ForwardIn(BaseModel):
    source_kind: str
    message_id: int = Field(gt=0)
    destinations: list[ForwardDestination] = Field(min_length=1, max_length=20)


@router.post("/messages/forward", status_code=201)
async def forward_message(body: ForwardIn, user=Depends(current_user)):
    uid = user["user_id"]
    if body.source_kind not in {"room", "dm"}:
        raise HTTPException(400, "Unknown source conversation.")
    async with pool.connection() as conn:
        source_parent = "sub_room_id" if body.source_kind == "room" else "thread_id"
        source_message_query = (
            "select m.*, coalesce(nullif(u.full_name, ''), u.username) as sender_name "
            "from messages m join users u on u.user_id=m.sender_id where m.message_id=%s"
            if body.source_kind == "room" else
            "select m.*, coalesce(nullif(u.full_name, ''), u.username) as sender_name "
            "from dm_messages m join users u on u.user_id=m.sender_id where m.message_id=%s"
        )
        source_attachment_query = (
            "select original_name, storage_path, mime_type, file_size "
            "from message_attachments where message_id=%s order by attachment_id"
            if body.source_kind == "room" else
            "select original_name, storage_path, mime_type, file_size "
            "from dm_message_attachments where message_id=%s order by attachment_id"
        )
        cur = await conn.execute(source_message_query, (body.message_id,))
        source = await cur.fetchone()
        if not source:
            raise HTTPException(404, "No such message.")
        if body.source_kind == "room":
            source_access = await _access(conn, source[source_parent], uid)
            if not source_access["can_read"]:
                raise HTTPException(403, "You can't view this message.")
        else:
            source_access = await _thread(conn, source[source_parent], uid)
            if source_access.get("admin_view"):
                raise HTTPException(403, "Only conversation participants can forward direct messages.")
        cur = await conn.execute(source_attachment_query, (body.message_id,))
        attachments = await cur.fetchall()
        if len(attachments) > MESSAGE_FILE_LIMIT:
            raise HTTPException(400, "This message has too many attachments to forward.")

        validated = []
        for destination in body.destinations:
            if destination.kind == "room":
                cur = await conn.execute(
                    "select room_id from sub_rooms where sub_room_id = %s and visibility = 'public' and not is_deleted",
                    (destination.id,))
                destination_room = await cur.fetchone()
                if not destination_room:
                    raise HTTPException(404, "That destination no longer exists.")
                cur = await conn.execute(
                    "select 1 from room_members where room_id = %s and user_id = %s",
                    (destination_room["room_id"], uid))
                if not await cur.fetchone():
                    raise HTTPException(403, "You can only forward to rooms you're a member of.")
                access = await _access(conn, destination.id, uid)
                if (not access["can_send"] or not access.get("can_forward")
                        or (attachments and not access["can_upload"])):
                    raise HTTPException(403, "You need Send Messages and Forward Messages permission, plus upload access when forwarding files.")
                validated.append((destination, "room"))
            elif destination.kind == "dm":
                access = await _thread(conn, destination.id, uid)
                member, _ = await _member(conn, access["thread"]["room_id"], uid)
                allowed = (member.get("room_role") == "host" or member.get("is_dept_admin")
                           or member.get("account_role") == "admin"
                           or member.get("can_forward_messages", False))
                if (not access["can_send"] or not allowed
                        or (attachments and not access["can_upload"])):
                    raise HTTPException(403, "You need send and forward permission, plus upload access when forwarding files.")
                validated.append((destination, "dm"))
            else:
                raise HTTPException(400, "Unsupported forwarding destination.")

        # Screen the original text once for each destination before creating any copy.
        forward_moderation = [("", source["content"])]
        forward_moderation.extend(
            ("file name", _moderation_filename(item["original_name"]))
            for item in attachments
        )
        for destination, kind in validated:
            if any(value for _, value in forward_moderation):
                if kind == "dm":
                    await screen(conn, uid, forward_moderation, thread_id=destination.id)
                else:
                    await screen(conn, uid, forward_moderation, sub_room_id=destination.id)

    uploaded_paths = []
    copied = []
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                for destination, kind in validated:
                    parent_id = destination.id
                    is_dm = kind == "dm"
                    dest_table = "dm_messages" if is_dm else "messages"
                    parent_column = "thread_id" if is_dm else "sub_room_id"
                    dest_attachment_table = "dm_message_attachments" if is_dm else "message_attachments"
                    folder = "dms" if is_dm else "rooms"
                    if not is_dm:
                        cur = await conn.execute(
                            "select room_id from sub_rooms where sub_room_id = %s and visibility = 'public' and not is_deleted",
                            (parent_id,))
                        destination_room = await cur.fetchone()
                        if not destination_room:
                            raise HTTPException(404, "That destination no longer exists.")
                        cur = await conn.execute(
                            "select 1 from room_members where room_id = %s and user_id = %s",
                            (destination_room["room_id"], uid))
                        if not await cur.fetchone():
                            raise HTTPException(403, "You can only forward to rooms you're a member of.")
                    access = await _thread(conn, parent_id, uid) if is_dm else await _access(conn, parent_id, uid)
                    if (not access["can_send"] or (not is_dm and not access.get("can_forward"))
                            or (attachments and not access["can_upload"])):
                        raise HTTPException(403, "Forwarding permission changed. Refresh and try again.")
                    if is_dm:
                        member, _ = await _member(conn, access["thread"]["room_id"], uid)
                        if not (member.get("room_role") == "host" or member.get("is_dept_admin")
                                or member.get("account_role") == "admin" or member.get("can_forward_messages", False)):
                            raise HTTPException(403, "You no longer have permission to forward here.")
                    await enforce_message_rate(conn, "dm" if is_dm else "room", parent_id, uid)
                    destination_message_insert_query = (
                        "insert into dm_messages "
                        "(thread_id, sender_id, content, tag, tag_label, forwarded_from_name, forwarded_from_message_id) "
                        "values (%s, %s, %s, 'none', null, %s, %s) returning message_id"
                        if is_dm else
                        "insert into messages "
                        "(sub_room_id, sender_id, content, tag, tag_label, forwarded_from_name, forwarded_from_message_id) "
                        "values (%s, %s, %s, 'none', null, %s, %s) returning message_id"
                    )
                    cur = await conn.execute(
                        destination_message_insert_query,
                        (parent_id, uid, source["content"], source.get("forwarded_from_name") or source["sender_name"], body.message_id)
                    )
                    new_id = (await cur.fetchone())["message_id"]
                    copied_total = 0
                    for attachment in attachments:
                        data = await _storage_download(attachment["storage_path"])
                        _check_file(data, attachment["mime_type"])
                        copied_total += len(data)
                        _check_message_total_size(0, copied_total)
                        new_path = f"{folder}/{parent_id}/{uuid.uuid4().hex}"
                        uploaded_paths.append(new_path)
                        await _storage_upload(new_path, data, attachment["mime_type"])
                        attachment_insert_query = (
                            "insert into dm_message_attachments "
                            "(message_id, uploader_id, original_name, storage_path, mime_type, file_size) "
                            "values (%s, %s, %s, %s, %s, %s)"
                            if is_dm else
                            "insert into message_attachments "
                            "(message_id, uploader_id, original_name, storage_path, mime_type, file_size) "
                            "values (%s, %s, %s, %s, %s, %s)"
                        )
                        await conn.execute(
                            attachment_insert_query,
                            (new_id, uid, attachment["original_name"], new_path,
                             attachment["mime_type"], len(data))
                        )
                    copied.append({"kind": kind, "id": parent_id, "message_id": new_id})
        return {"forwarded": copied}
    except Exception:
        for path in uploaded_paths:
            await _storage_delete(path)
        raise


@router.post("/sub-rooms/{sub_room_id}/messages-with-attachments", status_code=201)
async def create_room_message_with_attachments(
    sub_room_id: int,
    content: str = Form(""),
    tag: str = Form("none"),
    tag_label: str | None = Form(None),
    mentions: str = Form("[]"),
    reply_to_message_id: int | None = Form(None),
    files: list[UploadFile] = File(...),
    user=Depends(current_user),
):
    return await _create_message_with_files(
        parent_id=sub_room_id,
        user_id=user["user_id"],
        files=files,
        content=content,
        tag=tag,
        tag_label=tag_label,
        is_dm=False,
        mentions=parse_mentions_payload(mentions),
        reply_to_message_id=reply_to_message_id,
    )


@router.post("/dms/{thread_id}/messages-with-attachments", status_code=201)
async def create_dm_message_with_attachments(
    thread_id: int,
    content: str = Form(""),
    tag: str = Form("none"),
    tag_label: str | None = Form(None),
    reply_to_message_id: int | None = Form(None),
    files: list[UploadFile] = File(...),
    user=Depends(current_user),
):
    return await _create_message_with_files(
        parent_id=thread_id,
        user_id=user["user_id"],
        files=files,
        content=content,
        tag=tag,
        tag_label=tag_label,
        is_dm=True,
        reply_to_message_id=reply_to_message_id,
    )

@router.post("/sub-rooms/{sub_room_id}/messages/{message_id}/attachments", status_code=201)
async def upload_room_attachment(
    sub_room_id: int,
    message_id: int,
    file: UploadFile = File(...),
    user=Depends(current_user),
):
    return await _upload_for_message(
        message_id=message_id,
        user_id=user["user_id"],
        file=file,
        is_dm=False,
        parent_id=sub_room_id,
    )


@router.post("/dms/{thread_id}/messages/{message_id}/attachments", status_code=201)
async def upload_dm_attachment(
    thread_id: int,
    message_id: int,
    file: UploadFile = File(...),
    user=Depends(current_user),
):
    return await _upload_for_message(
        message_id=message_id,
        user_id=user["user_id"],
        file=file,
        is_dm=True,
        parent_id=thread_id,
    )


@router.get("/attachments/{attachment_id}/url")
async def attachment_url(attachment_id: int, user=Depends(current_user)):
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select a.storage_path, a.message_id, m.sub_room_id, "
            "'room' as kind from message_attachments a "
            "join messages m on m.message_id = a.message_id "
            "where a.attachment_id = %s "
            "union all "
            "select a.storage_path, a.message_id, m.thread_id, "
            "'dm' as kind from dm_message_attachments a "
            "join dm_messages m on m.message_id = a.message_id "
            "where a.attachment_id = %s",
            (attachment_id, attachment_id),
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "No such attachment.")

        if row["kind"] == "room":
            access = await _access(conn, row["sub_room_id"], user["user_id"])
            if not access["can_read"]:
                raise HTTPException(403, "You can't view this attachment.")
        else:
            await _thread(conn, row["sub_room_id"], user["user_id"])

    return {"url": await _signed_url(row["storage_path"]),
            "expires_in": SIGNED_URL_SECONDS}


async def _reaction_access(conn, message_id: int, user_id: int, is_dm: bool):
    if is_dm:
        cur = await conn.execute(
            "select thread_id from dm_messages where message_id = %s", (message_id,)
        )
        row = await cur.fetchone()
        if not row:
            raise HTTPException(404, "No such message.")
        access = await _thread(conn, row["thread_id"], user_id)
        if not access["can_send"]:
            raise HTTPException(403, "You can't react in this conversation.")
        return "dm_message_reactions"

    cur = await conn.execute(
        "select sub_room_id from messages where message_id = %s", (message_id,)
    )
    row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "No such message.")
    access = await _access(conn, row["sub_room_id"], user_id)
    if not access["can_read"]:
        raise HTTPException(403, "You can't view this message.")
    if not access["can_send"]:
        raise HTTPException(403, "You can't react in this sub-room.")
    return "message_reactions"


async def _set_reaction(message_id: int, body: ReactionIn, user, is_dm: bool):
    async with pool.connection() as conn:
        async with conn.transaction():
            # Serialize toggles on one message so concurrent clicks cannot race
            # into duplicate rows or an incorrect final on/off state.
            if is_dm:
                message_lock_sql = "select message_id from dm_messages where message_id = %s for update"
                reaction_exists_sql = (
                    "select 1 from dm_message_reactions "
                    "where message_id = %s and user_id = %s and emoji = %s"
                )
                reaction_delete_sql = (
                    "delete from dm_message_reactions "
                    "where message_id = %s and user_id = %s and emoji = %s"
                )
                reaction_insert_sql = (
                    "insert into dm_message_reactions (message_id, user_id, emoji) "
                    "values (%s, %s, %s)"
                )
            else:
                message_lock_sql = "select message_id from messages where message_id = %s for update"
                reaction_exists_sql = (
                    "select 1 from message_reactions "
                    "where message_id = %s and user_id = %s and emoji = %s"
                )
                reaction_delete_sql = (
                    "delete from message_reactions "
                    "where message_id = %s and user_id = %s and emoji = %s"
                )
                reaction_insert_sql = (
                    "insert into message_reactions (message_id, user_id, emoji) "
                    "values (%s, %s, %s)"
                )

            cur = await conn.execute(message_lock_sql, (message_id,))
            if not await cur.fetchone():
                raise HTTPException(404, "No such message.")
            await _reaction_access(conn, message_id, user["user_id"], is_dm)
            cur = await conn.execute(
                reaction_exists_sql,
                (message_id, user["user_id"], body.emoji),
            )
            exists = await cur.fetchone()
            if exists:
                await conn.execute(
                    reaction_delete_sql,
                    (message_id, user["user_id"], body.emoji),
                )
                added = False
            else:
                await conn.execute(
                    reaction_insert_sql,
                    (message_id, user["user_id"], body.emoji),
                )
                added = True
    return {"message_id": message_id, "emoji": body.emoji, "added": added}


@router.post("/messages/{message_id}/reactions")
async def react_room(message_id: int, body: ReactionIn, user=Depends(current_user)):
    return await _set_reaction(message_id, body, user, False)


@router.post("/dm-messages/{message_id}/reactions")
async def react_dm(message_id: int, body: ReactionIn, user=Depends(current_user)):
    return await _set_reaction(message_id, body, user, True)

def _group_reaction_rows(rows, user_id: int):
    grouped = {}
    for row in rows:
        emoji = row["emoji"]
        reaction = grouped.setdefault(emoji, {
            "emoji": emoji,
            "count": 0,
            "mine": False,
            "reactors": [],
        })
        mine = row["user_id"] == user_id
        reaction["count"] += 1
        reaction["mine"] = reaction["mine"] or mine
        reaction["reactors"].append({
            "name": row["full_name"] or row["username"] or "Unknown member",
            "avatar_path": row["avatar_path"],
            "mine": mine,
        })
    return list(grouped.values())


async def _message_extras(message_id: int, user_id: int, is_dm: bool):
    async with pool.connection() as conn:
        if is_dm:
            cur = await conn.execute(
                "select thread_id from dm_messages where message_id = %s",
                (message_id,),
            )
            parent = await cur.fetchone()
            if not parent:
                raise HTTPException(404, "No such message.")
            await _thread(conn, parent["thread_id"], user_id)
            attachment_query = (
                "select attachment_id, original_name, mime_type, file_size, created_at "
                "from dm_message_attachments where message_id = %s order by attachment_id"
            )
            reaction_query = (
                "select r.emoji, r.user_id, u.full_name, u.username, u.avatar_path "
                "from dm_message_reactions r join users u on u.user_id = r.user_id "
                "where r.message_id = %s "
                "order by r.emoji, lower(coalesce(u.full_name, u.username)), r.user_id"
            )
        else:
            cur = await conn.execute(
                "select sub_room_id from messages where message_id = %s",
                (message_id,),
            )
            parent = await cur.fetchone()
            if not parent:
                raise HTTPException(404, "No such message.")
            access = await _access(conn, parent["sub_room_id"], user_id)
            if not access["can_read"]:
                raise HTTPException(403, "You can't view this message.")
            attachment_query = (
                "select attachment_id, original_name, mime_type, file_size, created_at "
                "from message_attachments where message_id = %s order by attachment_id"
            )
            reaction_query = (
                "select r.emoji, r.user_id, u.full_name, u.username, u.avatar_path "
                "from message_reactions r join users u on u.user_id = r.user_id "
                "where r.message_id = %s "
                "order by r.emoji, lower(coalesce(u.full_name, u.username)), r.user_id"
            )

        cur = await conn.execute(attachment_query, (message_id,))
        attachments = await cur.fetchall()

        cur = await conn.execute(reaction_query, (message_id,))
        reactions = _group_reaction_rows(await cur.fetchall(), user_id)
        avatar_paths = {
            reactor["avatar_path"]
            for reaction in reactions
            for reactor in reaction["reactors"]
            if reactor.get("avatar_path")
        }

        async def resolve_avatar(path: str):
            try:
                return path, await signed_avatar_url(path)
            except HTTPException:
                return path, None

        avatar_urls = dict(await asyncio.gather(
            *(resolve_avatar(path) for path in avatar_paths)
        ))
        for reaction in reactions:
            for reactor in reaction["reactors"]:
                avatar_path = reactor.pop("avatar_path", None)
                reactor["avatar_url"] = avatar_urls.get(avatar_path) if avatar_path else None

    return {
        "attachments": [
            {
                "attachment_id": a["attachment_id"],
                "original_name": a["original_name"],
                "mime_type": a["mime_type"],
                "file_size": a["file_size"],
                "created_at": a["created_at"],
            }
            for a in attachments
        ],
        "reactions": reactions,
    }


@router.get("/messages/{message_id}/extras")
async def room_message_extras(message_id: int, user=Depends(current_user)):
    return await _message_extras(message_id, user["user_id"], False)


@router.get("/dm-messages/{message_id}/extras")
async def dm_message_extras(message_id: int, user=Depends(current_user)):
    return await _message_extras(message_id, user["user_id"], True)
