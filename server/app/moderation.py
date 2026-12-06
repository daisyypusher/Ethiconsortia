import html
import re

from fastapi import HTTPException

MAX_WARNINGS = 3

BAD_WORDS = [
    "fuck", "shit", "bitch", "asshole", "bastard", "cunt", "damn", "piss", "crap",
    "dick", "cock", "pussy", "motherfucker", "fucker", "bullshit", "ass", "slut",
    "whore", "nigger", "nigga", "faggot", "retard", "idiot", "moron",
    "putangina", "putang ina", "gago", "tangina", "bobo", "ulol", "tarantado",
    "leche", "puta", "bwisit", "inutil", "siraulo", "pakyu", "hayop", "tanga",
]
SUSPICIOUS = [
    "kill you", "kill myself", "suicide", "bomb", "shoot", "stab", "rape",
    "overdose", "leak the exam", "exam answers",
]



async def notify_ban_admins(conn, target_id, *, room_id=None, department_id=None):
    """Email admins who monitor the room/department under the legacy TK scope."""
    import asyncio

    from .config import settings
    from .mailer import send_mail

    if not settings.mail_script_url or not settings.mail_script_token:
        print("ban notification email skipped: mail service is not configured")
        return

    cur = await conn.execute(
        "select coalesce(nullif(full_name, ''), username) as display_name, username "
        "from users where user_id = %s", (target_id,))
    member = await cur.fetchone()
    if not member:
        return

    if room_id is not None:
        cur = await conn.execute(
            "select room_name from rooms where room_id = %s", (room_id,))
        room = await cur.fetchone()
        if not room:
            return
        scope_name = room["room_name"]
        reason = f"Reached {MAX_WARNINGS} moderation warnings in this room."
        scope_label = "Room"
        cur = await conn.execute(
            "select distinct u.email from users u join rooms r on r.room_id = %s "
            "where u.role = 'admin' and nullif(trim(u.email), '') is not null and (u.presence_status <> 'dnd' or u.presence_expires_at <= now()) and ("
            "r.host_id = u.user_id "
            "or r.department_id in (select department_id from admin_departments "
            "where user_id = u.user_id) "
            "or r.department_id in (select r2.department_id from rooms r2 "
            "join room_members rm2 on rm2.room_id = r2.room_id "
            "where rm2.user_id = u.user_id and r2.department_id is not null))",
            (room_id,))
        recipients = [row["email"] for row in await cur.fetchall()]
        subject = f"Room ban issued: {member['username']} in {scope_name}"
    elif department_id is not None:
        cur = await conn.execute(
            "select distinct u.email from users u "
            "where u.role = 'admin' and nullif(trim(u.email), '') is not null and (u.presence_status <> 'dnd' or u.presence_expires_at <= now()) and ("
            "exists (select 1 from admin_departments ad where ad.user_id = u.user_id "
            "and ad.department_id = %s) "
            "or exists (select 1 from rooms r join room_members rm on rm.room_id = r.room_id "
            "where r.department_id = %s and rm.user_id = u.user_id) "
            "or exists (select 1 from rooms r where r.department_id = %s "
            "and r.host_id = u.user_id))",
            (department_id, department_id, department_id))
        recipients = [row["email"] for row in await cur.fetchall()]
        cur = await conn.execute(
            "select max(department_name) as department_name from rooms where department_id = %s",
            (department_id,))
        dept = await cur.fetchone()
        scope_name = (dept["department_name"] if dept else None) or department_id
        reason = "A department administrator issued a department ban."
        scope_label = "Department"
        subject = f"Department ban issued: {member['username']} in {scope_name}"
    else:
        return

    if not recipients:
        print(f"ban notification email skipped: no scoped admins for {scope_name}")
        return

    clean_username = " ".join(member["username"].splitlines())
    display_name = html.escape(member["display_name"])
    username = html.escape(clean_username)
    safe_scope = html.escape(scope_name)
    safe_reason = html.escape(reason)
    subject = " ".join(subject.splitlines())
    body = (
        "<html><body><h2>Member banned</h2>"
        f"<p><strong>Member:</strong> {display_name} (@{username})</p>"
        f"<p><strong>{scope_label}:</strong> {safe_scope}</p>"
        f"<p><strong>Reason:</strong> {safe_reason}</p>"
        "<p>This is an automated Ethiconsortia moderation notice.</p>"
        "</body></html>"
    )
    await asyncio.gather(*(
        send_mail(recipient, subject, body)
        for recipient in dict.fromkeys(recipients)
    ))

def _censor(text, words):
    out, hit = text, False
    for w in sorted(words, key=len, reverse=True):      # "putang ina" before "puta"
        pat = re.compile(r"(?<!\w)" + re.escape(w) + r"(?!\w)", re.IGNORECASE)
        if pat.search(out):
            hit = True
            out = pat.sub(lambda m: "*" * len(m.group()), out)
    return out, hit


def _suspicious(text):
    return any(re.search(r"\b" + re.escape(w) + r"\b", text, re.IGNORECASE)
               for w in SUSPICIOUS)


async def screen(conn, user_id, texts, *, sub_room_id=None, thread_id=None):
    """texts = [(label, text)]. Clean: returns. Bad: logs it, never posts, raises."""
    if sub_room_id:
        cur = await conn.execute(
            "select room_id from sub_rooms where sub_room_id = %s", (sub_room_id,))
    else:
        cur = await conn.execute(
            "select room_id from dm_threads where thread_id = %s", (thread_id,))
    room_id = (await cur.fetchone())["room_id"]

    cur = await conn.execute(
        "select word from filtered_words where room_id is null or room_id = %s", (room_id,))
    words = set(BAD_WORDS) | {r["word"].lower() for r in await cur.fetchall()}

    first, filtered, suspicious = None, False, False
    for label, text in texts:
        if not text:
            continue
        censored, f = _censor(text, words)
        s = _suspicious(text)
        if (f or s) and first is None:
            first = (label, text, censored)
        filtered, suspicious = filtered or f, suspicious or s
    if first is None:
        return

    if not sub_room_id:
        # The TK moderation-alert pipeline is room/sub-room based. Web DMs use
        # the same content filter, but do not create room warnings or room bans.
        raise HTTPException(400, "Message not sent: inappropriate content.")

    label, text, censored = first
    pre = f"[{label}] " if label else ""
    await conn.execute(
        "insert into flagged_messages "
        "(user_id, sub_room_id, thread_id, original, censored, category) "
        "values (%s, %s, %s, %s, %s, %s)",
        (user_id, sub_room_id, thread_id, pre + text, pre + censored,
         "suspicious" if suspicious else "filtered"))

    if not filtered:
        raise HTTPException(
            400, "Message not sent. A host or administrator may follow up with you.")

    cur = await conn.execute(          # host of a room with no department can't be punished
        "select 1 as x from rooms where room_id = %s and host_id = %s "
        "and (department_id is null or department_id = '')", (room_id, user_id))
    if await cur.fetchone():
        raise HTTPException(400, "Message not sent: inappropriate language.")

    cur = await conn.execute(
        "insert into room_warnings (room_id, user_id, warn_count) values (%s, %s, 1) "
        "on conflict (room_id, user_id) "
        "do update set warn_count = room_warnings.warn_count + 1 returning warn_count",
        (room_id, user_id))
    n = (await cur.fetchone())["warn_count"]
    if n >= MAX_WARNINGS:
        cur = await conn.execute(
            "insert into room_bans (room_id, user_id) values (%s, %s) "
            "on conflict do nothing returning room_id", (room_id, user_id))
        if await cur.fetchone():
            await notify_ban_admins(conn, user_id, room_id=room_id)
        raise HTTPException(
            403, "You are banned from this room after 3 warnings. Contact an administrator.")
    raise HTTPException(
        400, f"Warning {n}/{MAX_WARNINGS}: inappropriate language, message not sent. "
             f"{MAX_WARNINGS - n} left before a room ban. The host and admins were notified.")