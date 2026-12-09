import asyncio
import hashlib
import html
import secrets
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from .auth import _one as _user_one
from .config import settings
from .db import pool
from .mailer import send_mail

router = APIRouter(prefix="/api/manager", tags=["platform management"])
ph = PasswordHasher()
DUMMY_HASH = ph.hash("not-a-real-manager-password")
COOKIE = "manager_session"
SESSION_HOURS = 12
OTP_MINUTES = 5
OTP_RESEND_SECONDS = 30
INVITATION_HOURS = 24
SUCCESSION_HOURS = 48


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def _one(conn, sql, params=()):
    async with conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(sql, params)
        return await cur.fetchone()


async def _audit(conn, actor_id, action, entity_type, entity_id=None, details=None):
    await conn.execute(
        "insert into platform_audit_log(actor_manager_id, action, entity_type, entity_id, details) "
        "values (%s,%s,%s,%s,%s)",
        (actor_id, action, entity_type, str(entity_id) if entity_id is not None else None,
         Jsonb(details or {})),
    )


async def _settings(conn):
    row = await _one(
        conn, "select leader_manager_id, backup_manager_id from platform_manager_settings "
        "where singleton = true"
    )
    return row or (None, None)


async def current_manager(request: Request):
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Manager sign-in required.")
    async with pool.connection() as conn:
        row = await _one(
            conn,
            "update platform_manager_sessions s set expires_at = now() + interval '12 hours' "
            "from platform_managers m where s.token_hash = %s and s.expires_at > now() "
            "and m.manager_id = s.manager_id and m.status = 'active' "
            "returning m.manager_id, m.full_name, m.username, m.email, m.manager_role, m.status",
            (_hash(token),),
        )
        if row:
            await conn.execute(
                "update platform_managers set last_seen_at = now() where manager_id = %s",
                (row[0],),
            )
    if not row:
        raise HTTPException(401, "Manager session expired or access was deactivated.")
    return {
        "manager_id": row[0], "full_name": row[1], "username": row[2],
        "email": row[3], "manager_role": row[4], "status": row[5],
    }


def _leader(manager):
    if manager["manager_role"] != "leader":
        raise HTTPException(403, "Only the Leader can manage Manager accounts.")
    return manager


class LoginIn(BaseModel):
    identifier: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


class VerifyLoginIn(BaseModel):
    challenge_id: int
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class InvitationIn(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    full_name: str = Field(min_length=2, max_length=120)


class AcceptInvitationIn(BaseModel):
    token: str = Field(min_length=32, max_length=200)
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8, max_length=128)


class SchoolDecisionIn(BaseModel):
    status: str = Field(pattern=r"^(reviewing|approved|declined)$")
    decline_reason: str = Field(default="", max_length=2000)


class ManagerStatusIn(BaseModel):
    status: str = Field(pattern=r"^(active|deactivated)$")


class BackupIn(BaseModel):
    manager_id: int | None = None


class TransferIn(BaseModel):
    manager_id: int


@router.post("/auth/login")
async def manager_login(body: LoginIn, tasks: BackgroundTasks):
    identifier = body.identifier.strip()
    async with pool.connection() as conn:
        row = await _one(
            conn,
            "select manager_id, full_name, email, password_hash, status "
            "from platform_managers where (lower(email) = lower(%s) or username = %s) "
            "order by manager_id limit 1",
            (identifier, identifier),
        )
        try:
            await asyncio.to_thread(ph.verify, row[3] if row else DUMMY_HASH, body.password)
            valid = bool(row and row[4] == "active")
        except (VerificationError, InvalidHashError):
            valid = False
        if not valid:
            raise HTTPException(401, "Invalid Manager credentials.")
        recent = await _one(
            conn, "select created_at from platform_manager_login_challenges "
            "where manager_id = %s and used_at is null and created_at > now() - interval '30 seconds' "
            "order by created_at desc limit 1", (row[0],)
        )
        if recent:
            raise HTTPException(429, "A verification code was just sent. Wait 30 seconds before trying again.")
        await conn.execute("update platform_manager_login_challenges set used_at=now() where manager_id=%s and used_at is null", (row[0],))
        code = f"{secrets.randbelow(1_000_000):06d}"
        challenge = await _one(
            conn,
            "insert into platform_manager_login_challenges(manager_id, code_hash, expires_at) "
            "values (%s,%s,now() + interval '5 minutes') returning challenge_id",
            (row[0], _hash(code)),
        )
    tasks.add_task(
        send_mail, row[2], "Your Ethiconsortia Manager sign-in code",
        f"<p>Your Manager sign-in code is:</p><p style='font-size:28px;font-weight:600;letter-spacing:8px'>{code}</p>"
        "<p>This code expires in 5 minutes. If you did not request it, ignore this email.</p>",
    )
    return {"challenge_id": challenge[0], "email_hint": row[2][:2] + "•••" + row[2][row[2].find("@"):],
            "expires_in_seconds": OTP_MINUTES * 60}


@router.post("/auth/verify")
async def verify_manager_login(body: VerifyLoginIn, response: Response):
    invalid = False
    token = None
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(
                conn,
                "select c.challenge_id, c.manager_id, c.code_hash, c.attempts, m.status "
                "from platform_manager_login_challenges c join platform_managers m on m.manager_id=c.manager_id "
                "where c.challenge_id=%s and c.used_at is null and c.expires_at>now() for update of c,m",
                (body.challenge_id,),
            )
            if not row or row[4] != "active" or row[3] >= 8 or not secrets.compare_digest(row[2], _hash(body.code)):
                if row:
                    await conn.execute(
                        "update platform_manager_login_challenges set attempts=attempts+1 where challenge_id=%s",
                        (body.challenge_id,),
                    )
                invalid = True
            else:
                await conn.execute(
                    "update platform_manager_login_challenges set used_at=now() where manager_id=%s and used_at is null",
                    (row[1],),
                )
                token = secrets.token_urlsafe(32)
                await conn.execute(
                    "insert into platform_manager_sessions(manager_id,token_hash,expires_at) "
                    "values (%s,%s,now()+interval '12 hours')",
                    (row[1], _hash(token)),
                )
                await _audit(conn, row[1], "manager.signed_in", "manager", row[1])
    if invalid:
        raise HTTPException(400, "The verification code is invalid or expired.")
    response.set_cookie(COOKIE, token, max_age=SESSION_HOURS * 3600, httponly=True,
                        secure=settings.cookie_secure, samesite="lax", path="/")
    return {"ok": True}



