import hashlib

from fastapi import HTTPException


_MESSAGE_TABLES = {
    "room": ("messages", "sub_room_id"),
    "dm": ("dm_messages", "thread_id"),
}
MESSAGE_LIMIT = 10
MESSAGE_WINDOW_SECONDS = 10


async def consume_counter(conn, bucket: str, limit: int, window_seconds: int, detail: str) -> str:
    """Consume a persistent fixed-window counter. The caller's DB connection is autocommit."""
    bucket_hash = hashlib.sha256(bucket.encode("utf-8")).hexdigest()
    cur = await conn.execute(
        "insert into auth_rate_limits (bucket_hash, window_started_at, attempts, updated_at) "
        "values (%s, now(), 1, now()) "
        "on conflict (bucket_hash) do update set "
        "attempts = case when auth_rate_limits.window_started_at <= "
        "now() - make_interval(secs => %s) then 1 "
        "else auth_rate_limits.attempts + 1 end, "
        "window_started_at = case when auth_rate_limits.window_started_at <= "
        "now() - make_interval(secs => %s) then now() "
        "else auth_rate_limits.window_started_at end, updated_at = now() "
        "returning attempts",
        (bucket_hash, window_seconds, window_seconds),
    )
    row = await cur.fetchone()
    if row and row["attempts"] > limit:
        raise HTTPException(
            429,
            detail,
            headers={"Retry-After": str(window_seconds)},
        )
    return bucket_hash


async def clear_counter(conn, bucket_hash: str):
    await conn.execute(
        "delete from auth_rate_limits where bucket_hash = %s",
        (bucket_hash,),
    )


async def enforce_message_rate(conn, conversation_type: str, conversation_id: int, user_id: int):
    """Must be called inside a transaction; the advisory lock makes the count+insert atomic."""
    if conversation_type not in _MESSAGE_TABLES:
        raise ValueError("Unsupported message conversation type.")
    table, parent_column = _MESSAGE_TABLES[conversation_type]
    lock_key = f"ethiconsortia-message-rate:{conversation_type}:{conversation_id}:{user_id}"
    await conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (lock_key,))
    cur = await conn.execute(
        f"select count(*) as n from {table} "
        f"where {parent_column} = %s and sender_id = %s "
        "and created_at > now() - make_interval(secs => %s)",
        (conversation_id, user_id, MESSAGE_WINDOW_SECONDS),
    )
    row = await cur.fetchone()
    if row and row["n"] >= MESSAGE_LIMIT:
        raise HTTPException(
            429,
            "You're sending messages too quickly. Wait a few seconds and try again.",
            headers={"Retry-After": str(MESSAGE_WINDOW_SECONDS)},
        )
