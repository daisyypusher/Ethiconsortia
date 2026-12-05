import time
import uuid
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from .auth import current_user
from .config import settings
from .db import pool

router = APIRouter(prefix="/api", tags=["profile"])

AVATAR_LIMIT = 2 * 1024 * 1024
SIGNED_URL_SECONDS = 60 * 60
_URL_CACHE: dict[str, tuple[float, str]] = {}


class ProfileIn(BaseModel):
    full_name: str | None = Field(default=None, max_length=100)
    bio: str | None = Field(default=None, max_length=160)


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
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                url, headers=headers, json={"expiresIn": SIGNED_URL_SECONDS})
        if response.status_code not in (200, 201):
            raise HTTPException(502, "Could not create a private profile photo link.")
        result = response.json()
        signed = result.get("signedURL") or result.get("signedUrl")
        if not signed:
            raise HTTPException(502, "Storage returned an invalid profile photo link.")
        if signed.startswith("/"):
            signed = f"{base}/storage/v1{signed}"
    except httpx.HTTPError:
        raise HTTPException(502, "Profile photo storage is temporarily unavailable.")
    _URL_CACHE[path] = (time.monotonic() + SIGNED_URL_SECONDS - 60, signed)
    return signed


async def _profile(user_id: int) -> dict:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select user_id, full_name, username, bio, avatar_path "
            "from users where user_id = %s", (user_id,))
        row = await cur.fetchone()
    if not row:
        raise HTTPException(404, "Profile not found.")
    return {
        "user_id": row["user_id"],
        "full_name": row["full_name"] or "",
        "username": row["username"],
        "bio": row["bio"] or "",
        "avatar_url": await signed_avatar_url(row["avatar_path"]),
    }


async def _delete_storage_object(path: str | None):
    if not path:
        return
    base, key, bucket = _storage_config()
    url = f"{base}/storage/v1/object/{quote(bucket)}/{quote(path, safe='/')}"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            await client.delete(url, headers={"Authorization": f"Bearer {key}", "apikey": key})
    except httpx.HTTPError:
        pass
    _URL_CACHE.pop(path, None)


@router.get("/profile")
async def get_profile(user=Depends(current_user)):
    return await _profile(user["user_id"])


@router.patch("/profile")
async def update_profile(body: ProfileIn, user=Depends(current_user)):
    fields = body.model_dump(exclude_unset=True)
    if not fields:
        return await _profile(user["user_id"])
    updates = {}
    if "full_name" in fields:
        name = (fields["full_name"] or "").strip()
        if not name:
            raise HTTPException(400, "Display name can't be empty.")
        updates["full_name"] = name
    if "bio" in fields:
        updates["bio"] = (fields["bio"] or "").strip()
    columns = list(updates)
    assignments = ", ".join(f"{column} = %s" for column in columns)
    async with pool.connection() as conn:
        await conn.execute(
            f"update users set {assignments} where user_id = %s",
            (*[updates[column] for column in columns], user["user_id"]))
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
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(url, content=data, headers=headers)
        if response.status_code not in (200, 201):
            raise HTTPException(502, "Storage could not save this profile photo.")
    except httpx.HTTPError:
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
