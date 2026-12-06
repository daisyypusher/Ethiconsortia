import time
import uuid
from urllib.parse import quote

from .storage_http import StorageHTTPError, storage_request
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator

from .auth import current_user
from .config import settings
from .db import pool
from .presence import PRESENCE_SQL

router = APIRouter(prefix="/api", tags=["profile"])

AVATAR_LIMIT = 2 * 1024 * 1024
SIGNED_URL_SECONDS = 60 * 60
_URL_CACHE: dict[str, tuple[float, str]] = {}


class ProfileIn(BaseModel):
    model_config = {"extra": "forbid"}
    bio: str | None = Field(default=None, max_length=160)


class RecentReactionIn(BaseModel):
    model_config = {"extra": "forbid"}
    emoji: str = Field(min_length=1, max_length=16)

    @field_validator("emoji")
    @classmethod
    def emoji_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Emoji can't be empty.")
        return value

class EmojiUsageIn(BaseModel):
    model_config = {"extra": "forbid"}
    emoji: str = Field(min_length=1, max_length=16)

    @field_validator("emoji")
    @classmethod
    def emoji_must_not_be_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Emoji can't be empty.")
        return value


def _clean_recent_emojis(values) -> list[str]:
    result = []
    for value in values or []:
        if (isinstance(value, str) and value.strip() and len(value) <= 16
                and value not in result):
            result.append(value)
        if len(result) == 3:
            break
    return result


def _prepend_recent_emoji(emoji: str, recent) -> list[str]:
    return [emoji] + [
        value for value in _clean_recent_emojis(recent) if value != emoji
    ][:2]


def _storage_config():
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise HTTPException(503, "Profile photo storage is not configured.")
    return (
        settings.supabase_url.rstrip("/"),
        settings.supabase_service_role_key,
        settings.chat_storage_bucket,
    )


async def signed_avatar_url(path: str | None) -> str | None:
    if not path:
        return None
    cached = _URL_CACHE.get(path)
    if cached and cached[0] > time.monotonic():
        return cached[1]

    base, key, bucket = _storage_config()
    url = f"{base}/storage/v1/object/sign/{quote(bucket)}/{quote(path, safe='/')}"
    headers = {"Authorization": f"Bearer {key}", "apikey": key,
               "Content-Type": "application/json"}
    try:
        response = await storage_request(
            "POST", url, headers=headers,
            json_body={"expiresIn": SIGNED_URL_SECONDS}, timeout=20,
        )
        if response.status_code not in (200, 201):
            raise HTTPException(502, "Could not create a private profile photo link.")
        result = response.json()
        signed = result.get("signedURL") or result.get("signedUrl")
        if not signed:
            raise HTTPException(502, "Storage returned an invalid profile photo link.")
        if signed.startswith("/"):
            signed = f"{base}/storage/v1{signed}"
    except StorageHTTPError:
        raise HTTPException(502, "Profile photo storage is temporarily unavailable.")
    _URL_CACHE[path] = (time.monotonic() + SIGNED_URL_SECONDS - 60, signed)
    return signed


async def _profile(user_id: int) -> dict:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select user_id, full_name, username, bio, avatar_path, presence_expires_at, "
            + PRESENCE_SQL + " as presence_status "
            "from users u where user_id = %s", (user_id,))
        row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "Profile not found.")
    return {
        "user_id": row["user_id"],
        "full_name": row["full_name"] or "",
        "username": row["username"],
        "bio": row["bio"] or "",
        "avatar_url": await signed_avatar_url(row["avatar_path"]),
        "presence_status": row["presence_status"],
        "presence_expires_at": row["presence_expires_at"],
    }


async def _delete_storage_object(path: str | None):
    if not path:
        return
    base, key, bucket = _storage_config()
    url = f"{base}/storage/v1/object/{quote(bucket)}/{quote(path, safe='/')}"
    try:
        await storage_request(
            "DELETE", url,
            headers={"Authorization": f"Bearer {key}", "apikey": key}, timeout=20,
        )
    except StorageHTTPError:
        pass
    _URL_CACHE.pop(path, None)


@router.get("/profile")
async def get_profile(user=Depends(current_user)):
    return await _profile(user["user_id"])


@router.get("/profile/recent-reactions")
async def get_recent_reactions(user=Depends(current_user)):
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select recent_emojis from user_reaction_preferences where user_id = %s",
            (user["user_id"],))
        row = await cur.fetchone()
    return {"recent_emojis": _clean_recent_emojis(row["recent_emojis"] if row else [])}


@router.post("/profile/recent-reactions")
async def save_recent_reaction(body: RecentReactionIn, user=Depends(current_user)):
    async with pool.connection() as conn:
        async with conn.transaction():
            # Lock the owning user row so first-time preference creation is race-safe.
            cur = await conn.execute(
                "select user_id from users where user_id = %s "
                "and account_deleted_at is null for update",
                (user["user_id"],))
            if not await cur.fetchone():
                raise HTTPException(404, "Profile not found.")
            cur = await conn.execute(
                "select recent_emojis from user_reaction_preferences where user_id = %s",
                (user["user_id"],))
            row = await cur.fetchone()
            recent = _prepend_recent_emoji(
                body.emoji, row["recent_emojis"] if row else [])
            await conn.execute(
                "insert into user_reaction_preferences (user_id, recent_emojis) "
                "values (%s, %s) on conflict (user_id) do update set "
                "recent_emojis = excluded.recent_emojis, updated_at = now()",
                (user["user_id"], recent))
    return {"recent_emojis": recent}


@router.get("/profile/emoji-usage")
async def get_emoji_usage(user=Depends(current_user)):
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select emoji from user_emoji_usage where user_id = %s "
            "order by usage_count desc, last_used_at desc, emoji limit 48",
            (user["user_id"],))
        rows = await cur.fetchall()
    return {"frequent_emojis": [row["emoji"] for row in rows]}


@router.post("/profile/emoji-usage")
async def save_emoji_usage(body: EmojiUsageIn, user=Depends(current_user)):
    async with pool.connection() as conn:
        cur = await conn.execute(
            "insert into user_emoji_usage (user_id, emoji, usage_count, last_used_at) "
            "select user_id, %s, 1, now() from users "
            "where user_id = %s and account_deleted_at is null "
            "on conflict (user_id, emoji) do update set "
            "usage_count = least(user_emoji_usage.usage_count + 1, 1000000), "
            "last_used_at = now() returning emoji",
            (body.emoji, user["user_id"]))
        if not await cur.fetchone():
            raise HTTPException(404, "Profile not found.")
        cur = await conn.execute(
            "select emoji from user_emoji_usage where user_id = %s "
            "order by usage_count desc, last_used_at desc, emoji limit 48",
            (user["user_id"],))
        rows = await cur.fetchall()
    return {"frequent_emojis": [row["emoji"] for row in rows]}


@router.patch("/profile")
async def update_profile(body: ProfileIn, user=Depends(current_user)):
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        return await _profile(user["user_id"])
    bio = (fields["bio"] or "").strip()
    async with pool.connection() as conn:
        await conn.execute(
            "update users set bio = %s where user_id = %s",
            (bio, user["user_id"]))
    return await _profile(user["user_id"])


@router.post("/profile/avatar")
async def upload_avatar(file: UploadFile = File(...), user=Depends(current_user)):
    content_type = (file.content_type or "").lower().split(";")[0].strip()
    extensions = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
    if content_type not in extensions:
        raise HTTPException(415, "Choose a JPEG, PNG, or WebP profile photo.")
    data = await file.read(AVATAR_LIMIT + 1)
    if not data:
        raise HTTPException(400, "The selected profile photo is empty.")
    if len(data) > AVATAR_LIMIT:
        raise HTTPException(413, "Profile photos must be 2 MB or smaller.")
    valid = (
        content_type == "image/jpeg" and data.startswith(b"\xff\xd8\xff")
        or content_type == "image/png" and data.startswith(b"\x89PNG\r\n\x1a\n")
        or content_type == "image/webp" and len(data) >= 12
        and data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    )
    if not valid:
        raise HTTPException(415, "The image contents do not match the selected file type.")

    base, key, bucket = _storage_config()
    path = f"avatars/{user['user_id']}/{uuid.uuid4().hex}.{extensions[content_type]}"
    url = f"{base}/storage/v1/object/{quote(bucket)}/{quote(path, safe='/')}"
    headers = {"Authorization": f"Bearer {key}", "apikey": key,
               "Content-Type": content_type, "x-upsert": "false"}
    try:
        response = await storage_request(
            "POST", url, headers=headers, data=data, timeout=30
        )
        if response.status_code not in (200, 201):
            raise HTTPException(502, "Storage could not save this profile photo.")
    except StorageHTTPError:
        raise HTTPException(502, "Profile photo storage is temporarily unavailable.")

    old_path = None
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                cur = await conn.execute(
                    "select avatar_path from users where user_id = %s for update",
                    (user["user_id"],))
                row = await cur.fetchone()
                if not row:
                    raise HTTPException(404, "Profile not found.")
                old_path = row["avatar_path"]
                await conn.execute(
                    "update users set avatar_path = %s where user_id = %s",
                    (path, user["user_id"]))
    except Exception:
        await _delete_storage_object(path)
        raise
    if old_path and old_path != path:
        await _delete_storage_object(old_path)
    return await _profile(user["user_id"])


@router.delete("/profile/avatar")
async def remove_avatar(user=Depends(current_user)):
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(
                "select avatar_path from users where user_id = %s for update",
                (user["user_id"],))
            row = await cur.fetchone()
            if not row:
                raise HTTPException(404, "Profile not found.")
            old_path = row["avatar_path"]
            await conn.execute(
                "update users set avatar_path = null where user_id = %s",
                (user["user_id"],))
    if old_path:
        await _delete_storage_object(old_path)
    return await _profile(user["user_id"])
