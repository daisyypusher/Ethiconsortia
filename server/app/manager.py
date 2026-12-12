import asyncio
import hashlib
import html
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from .auth import EMAIL_RE, _consume_login_attempt, _login_bucket
from .config import settings
from .db import pool
from .mailer import send_mail
from .school_integrations import check_school_integration_health, issue_setup_access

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
        raise HTTPException(403, "Only the Leader Manager can perform this action.")
    return manager


class BootstrapLeaderIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=254)
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=12, max_length=128)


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


def _bootstrap_secret_matches(candidate: str) -> bool:
    configured = settings.initial_manager_bootstrap_secret
    return bool(
        configured
        and len(configured) >= 32
        and secrets.compare_digest(candidate, configured)
    )


@router.post("/bootstrap/initial", status_code=201)
async def bootstrap_initial_leader(
    body: BootstrapLeaderIn,
    request: Request,
    bootstrap_secret: str = Header(default="", alias="X-Initial-Manager-Bootstrap-Secret"),
):
    configured_secret = settings.initial_manager_bootstrap_secret
    if not configured_secret or len(configured_secret) < 32:
        raise HTTPException(503, "Initial Leader setup is not configured.")

    client_host = request.client.host if request.client else "unknown"
    async with pool.connection() as conn:
        if await _consume_login_attempt(conn, "manager-bootstrap:" + client_host):
            raise HTTPException(
                429,
                "Too many setup attempts. Wait 15 minutes before trying again.",
                headers={"Retry-After": "900"},
            )

    if not _bootstrap_secret_matches(bootstrap_secret):
        raise HTTPException(401, "The setup secret is incorrect.")

    full_name = body.full_name.strip()
    email = body.email.strip().lower()
    username = body.username.strip()
    if len(full_name) < 2 or not EMAIL_RE.fullmatch(email) or len(username) < 3 or any(
        char.isspace() for char in username
    ):
        raise HTTPException(400, "Enter a valid name, email, and username.")

    password_hash = await asyncio.to_thread(ph.hash, body.password)
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                await conn.execute(
                    "select pg_advisory_xact_lock(hashtext('platform-manager-bootstrap'))"
                )
                if await _one(conn, "select manager_id from platform_managers limit 1"):
                    raise HTTPException(410, "Initial Leader setup has already been completed.")
                if not await _one(
                    conn,
                    "select singleton from platform_manager_settings where singleton=true for update",
                ):
                    raise HTTPException(503, "Platform Manager settings are not initialized.")

                await conn.execute(
                    "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    ("global-username:" + username,),
                )
                if (
                    await _one(conn, "select 1 from users where username=%s", (username,))
                    or await _one(conn, "select 1 from platform_managers where username=%s", (username,))
                ):
                    raise HTTPException(409, "That username is already in use.")
                if (
                    await _one(conn, "select 1 from users where lower(email)=lower(%s)", (email,))
                    or await _one(conn, "select 1 from platform_managers where lower(email)=lower(%s)", (email,))
                ):
                    raise HTTPException(409, "That email is already in use.")

                created = await _one(
                    conn,
                    "insert into platform_managers(full_name,email,username,password_hash,manager_role,status,"
                    "email_verified_at) values (%s,%s,%s,%s,'leader','active',now()) returning manager_id",
                    (full_name, email, username, password_hash),
                )
                await conn.execute(
                    "update platform_manager_settings set leader_manager_id=%s,backup_manager_id=null,"
                    "updated_at=now() where singleton=true",
                    (created[0],),
                )
                await _audit(
                    conn,
                    created[0],
                    "leadership.initialized",
                    "manager",
                    created[0],
                    {"setup_method": "one_time_web_bootstrap"},
                )
    except UniqueViolation:
        raise HTTPException(409, "That email or username is already in use.")

    return {"ok": True, "manager_id": created[0]}



@router.post("/auth/login")
async def manager_login(body: LoginIn, tasks: BackgroundTasks):
    identifier = body.identifier.strip()
    error = None
    challenge = None
    email = None
    async with pool.connection() as conn:
        rate_limited = await _consume_login_attempt(conn, identifier)
        if rate_limited:
            error = HTTPException(
                429,
                "Too many sign-in attempts. Wait 15 minutes before trying again.",
                headers={"Retry-After": "900"},
            )
        else:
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
                error = HTTPException(401, "Invalid Manager credentials.")
            else:
                await conn.execute(
                    "delete from auth_rate_limits where bucket_hash = %s",
                    (_login_bucket(identifier),),
                )
                recent = await _one(
                    conn, "select created_at from platform_manager_login_challenges "
                    "where manager_id = %s and used_at is null and created_at > now() - interval '30 seconds' "
                    "order by created_at desc limit 1", (row[0],)
                )
                if recent:
                    error = HTTPException(
                        429, "A verification code was just sent. Wait 30 seconds before trying again."
                    )
                else:
                    await conn.execute(
                        "update platform_manager_login_challenges set used_at=now() "
                        "where manager_id=%s and used_at is null", (row[0],)
                    )
                    code = f"{secrets.randbelow(1_000_000):06d}"
                    challenge = await _one(
                        conn,
                        "insert into platform_manager_login_challenges(manager_id, code_hash, expires_at) "
                        "values (%s,%s,now() + interval '5 minutes') returning challenge_id",
                        (row[0], _hash(code)),
                    )
                    email = row[2]
    if error:
        raise error
    tasks.add_task(
        send_mail, email, "Your Ethiconsortia Manager sign-in code",
        f"<p>Your Manager sign-in code is:</p><p style='font-size:28px;font-weight:600;letter-spacing:8px'>{code}</p>"
        "<p>This code expires in 5 minutes. If you did not request it, ignore this email.</p>",
    )
    return {"challenge_id": challenge[0], "email_hint": email[:2] + "•••" + email[email.find("@"):],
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


@router.post("/auth/logout", status_code=204)
async def manager_logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        async with pool.connection() as conn:
            await conn.execute("delete from platform_manager_sessions where token_hash=%s", (_hash(token),))
    response.delete_cookie(COOKIE, path="/")


@router.get("/auth/me")
async def manager_me(manager=Depends(current_manager)):
    return manager


@router.get("/dashboard")
async def dashboard(manager=Depends(current_manager)):
    async with pool.connection() as conn:
        counts = await _one(
            conn,
            "select count(*) filter(where status='pending'), "
            "count(*) filter(where status='reviewing'), "
            "count(*) filter(where status='approved'), "
            "count(*) filter(where status='declined') from school_registration_requests where deleted_at is null",
        )
        active = await _one(conn, "select count(*) from platform_managers where status='active'")
        leader, backup = await _settings(conn)
    return {"manager": manager, "school_applications": {
        "pending": counts[0], "reviewing": counts[1], "approved": counts[2], "declined": counts[3]},
        "active_managers": active[0], "is_leader": manager["manager_role"] == "leader",
        "has_backup": backup is not None}


SCHOOL_APPLICATION_STATUSES = {"pending", "reviewing", "approved", "declined"}


def _normalize_school_application_status(status: str | None) -> str | None:
    if status is None:
        return None
    normalized = status.strip().lower()
    if not normalized:
        return None
    if normalized not in SCHOOL_APPLICATION_STATUSES:
        raise HTTPException(400, "Choose a valid school application status.")
    return normalized


def _build_school_application_list_query(
    status: str | None, search: str, limit: int, offset: int
) -> tuple[str, tuple]:
    filters = ["deleted_at is null"]
    params = []
    if status is not None:
        filters.append("status = %s")
        params.append(status)
    if search:
        filters.append("(school_name ilike %s or school_type_other ilike %s or contact_email ilike %s or city ilike %s)")
        pattern = f"%{search}%"
        params.extend((pattern, pattern, pattern, pattern))

    query = (
        "select registration_id, school_name, school_type, school_type_other, country, region, city, website, "
        "contact_name, contact_role, contact_email, contact_phone, database_type, database_version, "
        "integration_notes, status, created_at, updated_at, reviewed_at, decline_reason "
        "from school_registration_requests"
    )
    if filters:
        query += " where " + " and ".join(filters)
    query += (
        " order by case status when 'pending' then 0 when 'reviewing' then 1 else 2 end, created_at desc "
        "limit %s offset %s"
    )
    params.extend((limit, offset))
    return query, tuple(params)


def _build_deleted_school_application_list_query(search: str, limit: int, offset: int) -> tuple[str, tuple]:
    filters = ["r.deleted_at is not null"]
    params = []
    if search:
        filters.append("(r.school_name ilike %s or r.school_type_other ilike %s or r.contact_email ilike %s or r.city ilike %s)")
        pattern = f"%{search}%"
        params.extend((pattern, pattern, pattern, pattern))
    query = (
        "select r.registration_id, r.school_name, r.school_type, r.school_type_other, "
        "r.country, r.region, r.city, r.status, r.created_at, r.deleted_at, r.school_id, "
        "m.full_name from school_registration_requests r "
        "left join platform_managers m on m.manager_id = r.deleted_by"
        " where " + " and ".join(filters) +
        " order by r.deleted_at desc, r.registration_id desc limit %s offset %s"
    )
    params.extend((limit, offset))
    return query, tuple(params)


@router.get("/schools")
async def list_school_applications(status: str | None = None, q: str = "", limit: int = 100,
                                   offset: int = 0, manager=Depends(current_manager)):
    status = _normalize_school_application_status(status)
    limit = min(max(limit, 1), 100)
    offset = max(offset, 0)
    query, params = _build_school_application_list_query(status, q.strip(), limit, offset)
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=tuple_row) as cur:
            await cur.execute(query, params)
            rows = await cur.fetchall()
    fields = ("registration_id","school_name","school_type","school_type_other","country","region","city","website",
              "contact_name","contact_role","contact_email","contact_phone","database_type","database_version",
              "integration_notes","status","created_at","updated_at","reviewed_at","decline_reason")
    return {"items":[dict(zip(fields, row)) for row in rows]}


@router.delete("/schools/{registration_id}")
async def delete_school_application(registration_id: int, manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(
                conn,
                "select school_name,status from school_registration_requests "
                "where registration_id=%s and deleted_at is null for update",
                (registration_id,),
            )
            if not row:
                raise HTTPException(404, "School application not found.")
            await conn.execute(
                "update school_registration_requests set deleted_at=now(),deleted_by=%s,updated_at=now() "
                "where registration_id=%s and deleted_at is null",
                (manager["manager_id"], registration_id),
            )
            await conn.execute(
                "update school_integration_setup_access set revoked_at=now() "
                "where registration_id=%s and revoked_at is null",
                (registration_id,),
            )
            await _audit(
                conn, manager["manager_id"], "school_application.deleted",
                "school_registration", registration_id,
                {"school_name": row[0], "status": row[1], "deletion_type": "soft"},
            )
    return {"ok": True, "deleted": True}


@router.get("/schools/deleted")
async def list_deleted_school_applications(q: str = "", limit: int = 100, offset: int = 0,
                                           manager=Depends(current_manager)):
    _leader(manager)
    query, params = _build_deleted_school_application_list_query(
        q.strip(), min(max(limit, 1), 100), max(offset, 0)
    )
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=tuple_row) as cur:
            await cur.execute(query, params)
            rows = await cur.fetchall()
    fields = ("registration_id", "school_name", "school_type", "school_type_other",
              "country", "region", "city", "status", "created_at", "deleted_at",
              "school_id", "deleted_by_name")
    return {"items": [dict(zip(fields, row)) for row in rows]}


@router.post("/schools/{registration_id}/restore")
async def restore_school_application(registration_id: int, manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(
                conn,
                "select school_name,status,school_id from school_registration_requests "
                "where registration_id=%s and deleted_at is not null for update",
                (registration_id,),
            )
            if not row:
                raise HTTPException(404, "Deleted school application not found.")
            await conn.execute(
                "update school_registration_requests set deleted_at=null,deleted_by=null,updated_at=now() "
                "where registration_id=%s and deleted_at is not null",
                (registration_id,),
            )
            await _audit(
                conn, manager["manager_id"], "school_application.restored",
                "school_registration", registration_id,
                {"school_name": row[0], "status": row[1], "school_id": row[2],
                 "setup_access_reissued": False},
            )
    return {"ok": True, "restored": True, "setup_access_reissued": False}


@router.delete("/schools/{registration_id}/permanent")
async def permanently_delete_school_application(registration_id: int, manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(
                conn,
                "select school_name,status,school_id from school_registration_requests "
                "where registration_id=%s and deleted_at is not null for update",
                (registration_id,),
            )
            if not row:
                raise HTTPException(404, "Deleted school application not found.")
            school_name, status, school_id = row
            await _audit(
                conn, manager["manager_id"], "school_application.permanently_deleted",
                "school_registration", registration_id,
                {"school_name": school_name, "status": status, "school_id": school_id,
                 "school_identity_preserved": school_id is not None,
                 "configured_integration_preserved": school_id is not None},
            )
            # The integration row is detached by the migration's ON DELETE SET NULL
            # relationship. The school identity and user/room references remain intact.
            await conn.execute(
                "delete from school_registration_requests where registration_id=%s and deleted_at is not null",
                (registration_id,),
            )
    return {"ok": True, "permanently_deleted": True, "school_preserved": school_id is not None}


@router.get("/schools/{registration_id}")
async def school_application(registration_id: int, manager=Depends(current_manager)):
    async with pool.connection() as conn:
        row = await _one(
            conn,
            "select registration_id, school_name, school_type, school_type_other, country, region, city, website, "
            "contact_name, contact_role, contact_email, contact_phone, database_type, database_version, "
            "integration_notes, status, created_at, updated_at, reviewed_by, reviewed_at, decline_reason "
            "from school_registration_requests where registration_id=%s and deleted_at is null",
            (registration_id,),
        )
    if not row:
        raise HTTPException(404, "School application not found.")
    fields = ("registration_id","school_name","school_type","school_type_other","country","region","city","website",
              "contact_name","contact_role","contact_email","contact_phone","database_type","database_version",
              "integration_notes","status","created_at","updated_at","reviewed_by","reviewed_at","decline_reason")
    return dict(zip(fields, row))


@router.patch("/schools/{registration_id}/decision")
async def decide_school_application(registration_id: int, body: SchoolDecisionIn,
                                    tasks: BackgroundTasks, manager=Depends(current_manager)):
    reason = body.decline_reason.strip()
    if body.status == "declined" and not reason:
        raise HTTPException(400, "Provide a reason when declining a school application.")
    setup_token = None
    contact_email = None
    school_name = None
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(conn,
                "select status,school_id,school_name,contact_email from school_registration_requests "
                "where registration_id=%s and deleted_at is null for update", (registration_id,))
            if not row:
                raise HTTPException(404, "School application not found.")
            school_id = row[1]
            if body.status == "approved":
                if school_id is None:
                    created = await _one(
                        conn,
                        "insert into schools(name,adapter,is_active) values (%s,'external_db',false) returning school_id",
                        (row[2],),
                    )
                    school_id = created[0]
                    await conn.execute(
                        "update school_registration_requests set school_id=%s where registration_id=%s",
                        (school_id, registration_id),
                    )
                setup_token = await issue_setup_access(conn, registration_id)
                contact_email, school_name = row[3], row[2]
            elif body.status == "declined":
                await conn.execute(
                    "update school_integration_setup_access set revoked_at=now() where registration_id=%s",
                    (registration_id,),
                )
            await conn.execute(
                "update school_registration_requests set status=%s, reviewed_by=%s, reviewed_at=now(), "
                "decline_reason=%s, updated_at=now() where registration_id=%s",
                (body.status, manager["manager_id"], reason if body.status == "declined" else "", registration_id),
            )
            await _audit(conn, manager["manager_id"], f"school_application.{body.status}",
                         "school_registration", registration_id,
                         {"previous_status":row[0], "new_status":body.status, "decline_reason":reason})
    if setup_token:
        link = settings.app_url.rstrip("/") + "/school-integration-setup.html#token=" + setup_token
        tasks.add_task(
            send_mail, contact_email, "Set up your Ethiconsortia school integration",
            f"<p>{html.escape(school_name)} has been approved to continue onboarding.</p>"
            f'<p><a href="{html.escape(link, quote=True)}">Configure your school database connection</a></p>'
            "<p>This secure setup link expires in 14 days. Use a dedicated read-only database account. "
            "Your records remain in your school's database.</p>",
        )
    return {"ok": True, "status": body.status, "setup_email_sent": bool(setup_token)}


@router.get("/schools/{registration_id}/integration")
async def school_integration_status(registration_id: int, manager=Depends(current_manager)):
    async with pool.connection() as conn:
        row = await _one(
            conn,
            "select i.status,i.connection_method,i.database_engine,i.host,i.port,i.database_name,"
            "i.schema_name,i.last_test_status,i.last_tested_at,i.last_error_code,"
            "case when i.schema_mapping is null then false else true end,"
            "case when s.support_revoked_at is null then false else true end,"
            "i.health_status,i.health_checked_at "
            "from school_registration_requests r "
            "left join schools s on s.school_id=r.school_id "
            "left join school_integrations i on i.registration_id=r.registration_id "
            "where r.registration_id=%s and r.deleted_at is null", (registration_id,),
        )
    if not row:
        raise HTTPException(404, "School application not found.")
    return {"configured": row[0] is not None, "status": row[0], "connection_method": row[1],
            "database_engine": row[2], "host": row[3], "port": row[4], "database_name": row[5],
            "schema_name": row[6], "last_test_status": row[7], "last_tested_at": row[8],
            "last_error_code": row[9], "mapping_complete": bool(row[10]),
            "support_revoked": bool(row[11]), "health_status": row[12],
            "health_checked_at": row[13]}


@router.post("/schools/{registration_id}/revoke")
async def revoke_school_support(registration_id: int, manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(
                conn,
                "select r.school_name,r.status,r.school_id,s.support_revoked_at "
                "from school_registration_requests r join schools s on s.school_id=r.school_id "
                "where r.registration_id=%s and r.deleted_at is null for update of r,s",
                (registration_id,),
            )
            if not row:
                raise HTTPException(404, "School application not found.")
            if row[1] != "approved" or row[2] is None:
                raise HTTPException(409, "Only an approved school can be revoked.")
            if row[3] is not None:
                raise HTTPException(409, "This school is already revoked.")
            await conn.execute(
                "update schools set support_revoked_at=now(),support_revoked_by=%s where school_id=%s",
                (manager["manager_id"], row[2]),
            )
            await conn.execute(
                "update school_integration_setup_access set revoked_at=now() "
                "where registration_id=%s and revoked_at is null",
                (registration_id,),
            )
            await _audit(conn, manager["manager_id"], "school.support_revoked",
                         "school_registration", registration_id, {"school_name": row[0]})
    return {"ok": True, "revoked": True}


@router.post("/schools/{registration_id}/reinstate")
async def reinstate_school_support(registration_id: int, manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        row = await _one(
            conn,
            "select r.status,r.school_id,r.deleted_at,s.support_revoked_at "
            "from school_registration_requests r left join schools s on s.school_id=r.school_id "
            "where r.registration_id=%s",
            (registration_id,),
        )
    if not row or row[2] is not None:
        raise HTTPException(404, "School application not found.")
    if row[0] != "approved" or row[1] is None or row[3] is None:
        raise HTTPException(409, "This approved school is not currently revoked.")
    if not await check_school_integration_health(row[1], include_revoked=True):
        raise HTTPException(409, "The school cannot be reinstated until its verified integration passes a live connection-health check.")
    async with pool.connection() as conn:
        async with conn.transaction():
            current = await _one(
                conn,
                "select s.support_revoked_at,i.status,i.last_test_status,i.schema_mapping,"
                "i.health_status,i.health_checked_at "
                "from schools s join school_registration_requests r on r.school_id=s.school_id "
                "join school_integrations i on i.registration_id=r.registration_id "
                "where r.registration_id=%s for update of s,i",
                (registration_id,),
            )
            if not current or current[0] is None:
                raise HTTPException(409, "This school is no longer revoked.")
            if (current[1] != "active" or current[2] != "success" or not current[3]
                    or current[4] != "healthy" or current[5] is None):
                raise HTTPException(409, "The school integration is not ready to be reinstated.")
            await conn.execute(
                "update schools set support_revoked_at=null,support_revoked_by=null where school_id=%s",
                (row[1],),
            )
            await _audit(conn, manager["manager_id"], "school.support_reinstated",
                         "school_registration", registration_id, {"school_id": row[1]})
    return {"ok": True, "reinstated": True}


@router.post("/schools/{registration_id}/integration-access/resend")
async def resend_school_integration_access(registration_id: int, tasks: BackgroundTasks,
                                           manager=Depends(current_manager)):
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(conn,
                "select school_name,contact_email,status,school_id,deleted_at from school_registration_requests "
                "where registration_id=%s for update", (registration_id,))
            if not row or row[4] is not None:
                raise HTTPException(404, "School application not found.")
            if row[2] != "approved" or row[3] is None:
                raise HTTPException(409, "Approve the school application before sending its setup link.")
            token = await issue_setup_access(conn, registration_id)
            await _audit(conn, manager["manager_id"], "school_integration.setup_link_resent",
                         "school_registration", registration_id)
    link = settings.app_url.rstrip("/") + "/school-integration-setup.html#token=" + token
    tasks.add_task(
        send_mail, row[1], "Your Ethiconsortia school integration setup link",
        f"<p>Continue configuring {html.escape(row[0])}.</p>"
        f'<p><a href="{html.escape(link, quote=True)}">Open secure integration setup</a></p>'
        "<p>This link expires in 14 days. Previous setup links are no longer valid.</p>",
    )
    return {"ok": True}


@router.post("/schools/{registration_id}/integration/activate")
async def activate_school_integration(registration_id: int, manager=Depends(current_manager)):
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(
                conn,
                "select i.school_id,i.status,i.last_test_status,i.read_only_confirmed,i.schema_mapping,i.connection_method "
                "from school_integrations i join school_registration_requests r using(registration_id) "
                "where i.registration_id=%s and r.deleted_at is null for update of i",
                (registration_id,),
            )
            if not row:
                raise HTTPException(404, "School integration setup not found.")
            if row[1] != "pending_review" or row[2] != "success" or not row[3] or not row[4]:
                raise HTTPException(409, "The school must pass its connection test and complete both identity mappings before activation.")
            await conn.execute(
                "update school_integrations set status='active',activated_by=%s,activated_at=now(),updated_at=now() "
                "where registration_id=%s",
                (manager["manager_id"], registration_id),
            )
            adapter = "rest_api" if row[5] == "api" else "external_db"
            await conn.execute(
                "update schools set adapter=%s,is_active=true where school_id=%s",
                (adapter, row[0]),
            )
            await _audit(conn, manager["manager_id"], "school_integration.activated",
                         "school_registration", registration_id,
                         {"school_id":row[0]})
    return {"ok": True, "status": "active"}


@router.get("/audit")
async def audit_history(limit: int = 100, offset: int = 0, manager=Depends(current_manager)):
    limit = min(max(limit, 1), 200)
    offset = max(offset, 0)
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=tuple_row) as cur:
            await cur.execute(
                "select a.audit_id, a.actor_manager_id, coalesce(m.full_name,'Former Manager'), "
                "a.action, a.entity_type, a.entity_id, a.details, a.created_at "
                "from platform_audit_log a left join platform_managers m on m.manager_id=a.actor_manager_id "
                "order by a.created_at desc limit %s offset %s", (limit, offset))
            rows = await cur.fetchall()
    fields = ("audit_id","actor_manager_id","actor_name","action","entity_type","entity_id","details","created_at")
    return {"items":[dict(zip(fields,row)) for row in rows]}


@router.get("/accounts")
async def manager_accounts(manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=tuple_row) as cur:
            await cur.execute(
                "select m.manager_id,m.full_name,m.email,m.username,m.manager_role,m.status,m.created_at,m.last_seen_at,"
                "s.backup_manager_id from platform_managers m cross join platform_manager_settings s "
                "where s.singleton=true order by case m.manager_role when 'leader' then 0 else 1 end,m.full_name")
            rows = await cur.fetchall()
        async with conn.cursor(row_factory=tuple_row) as cur:
            await cur.execute(
                "select invitation_id,email,full_name,expires_at,created_at from platform_manager_invitations "
                "where accepted_at is null and revoked_at is null and expires_at>now() order by created_at desc")
            invitations = await cur.fetchall()
    return {"items":[{"manager_id":r[0],"full_name":r[1],"email":r[2],"username":r[3],"manager_role":r[4],
                      "status":r[5],"created_at":r[6],"last_seen_at":r[7],"is_backup":r[8]==r[0]} for r in rows],
            "invitations":[{"invitation_id":r[0],"email":r[1],"full_name":r[2],"expires_at":r[3],"created_at":r[4]}
                           for r in invitations]}


@router.post("/invitations", status_code=201)
async def create_invitation(body: InvitationIn, tasks: BackgroundTasks,
                            manager=Depends(current_manager)):
    _leader(manager)
    email = body.email.strip().lower()
    full_name = body.full_name.strip()
    if "@" not in email:
        raise HTTPException(400, "Enter a valid email address.")
    token = secrets.token_urlsafe(40)
    async with pool.connection() as conn:
        async with conn.transaction():
            existing = await _one(conn, "select 1 from platform_managers where lower(email)=lower(%s)", (email,))
            if existing:
                raise HTTPException(409, "A Manager account already uses this email.")
            await conn.execute("update platform_manager_invitations set revoked_at=now() where lower(email)=lower(%s) "
                               "and accepted_at is null and revoked_at is null and expires_at<=now()", (email,))
            pending = await _one(conn,
                "select invitation_id from platform_manager_invitations where lower(email)=lower(%s) "
                "and accepted_at is null and revoked_at is null and expires_at>now()",
                (email,))
            if pending:
                raise HTTPException(409, "An active invitation already exists for this email.")
            row = await _one(conn,
                "insert into platform_manager_invitations(email,full_name,token_hash,invited_by,expires_at) "
                "values (%s,%s,%s,%s,now()+interval '24 hours') returning invitation_id",
                (email,full_name,_hash(token),manager["manager_id"]))
            await _audit(conn,manager["manager_id"],"manager.invitation_created","manager_invitation",
                         row[0],{"email":email})
    link = settings.app_url.rstrip("/") + "/manager-invitation.html#token=" + token
    tasks.add_task(send_mail,email,"You're invited to manage Ethiconsortia",
        f"<p>Hello {html.escape(full_name)},</p><p>You've been invited to join the Ethiconsortia platform management team.</p>"
        f'<p><a href="{html.escape(link, quote=True)}">Accept Manager invitation</a></p>'
        "<p>This invitation expires in 24 hours and can only be used once.</p>")
    return {"invitation_id":row[0],"status":"sent","expires_in_hours":24}


@router.post("/invitations/{invitation_id}/resend")
async def resend_invitation(invitation_id: int, tasks: BackgroundTasks,
                            manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(conn,
                "select email,full_name from platform_manager_invitations where invitation_id=%s "
                "and accepted_at is null and revoked_at is null for update",(invitation_id,))
            if not row:
                raise HTTPException(404,"Pending invitation not found.")
            await conn.execute("update platform_manager_invitations set revoked_at=now() where invitation_id=%s",
                               (invitation_id,))
            token=secrets.token_urlsafe(40)
            newrow=await _one(conn,
                "insert into platform_manager_invitations(email,full_name,token_hash,invited_by,expires_at) "
                "values (%s,%s,%s,%s,now()+interval '24 hours') returning invitation_id",
                (row[0],row[1],_hash(token),manager["manager_id"]))
            await _audit(conn,manager["manager_id"],"manager.invitation_resent","manager_invitation",
                         newrow[0],{"email":row[0],"replaced_invitation_id":invitation_id})
    link=settings.app_url.rstrip("/")+"/manager-invitation.html#token="+token
    tasks.add_task(send_mail,row[0],"Your Ethiconsortia Manager invitation",
        f'<p><a href="{html.escape(link,quote=True)}">Accept Manager invitation</a></p>'
        "<p>This new invitation expires in 24 hours. The previous link is no longer valid.</p>")
    return {"ok":True,"invitation_id":newrow[0]}


@router.delete("/invitations/{invitation_id}",status_code=204)
async def revoke_invitation(invitation_id:int,manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.transaction():
            cur=await conn.execute(
                "update platform_manager_invitations set revoked_at=now() where invitation_id=%s "
                "and accepted_at is null and revoked_at is null",(invitation_id,))
            if cur.rowcount==0:
                raise HTTPException(404,"Pending invitation not found.")
            await _audit(conn,manager["manager_id"],"manager.invitation_revoked","manager_invitation",invitation_id)


@router.get("/invitations/preview")
async def invitation_preview(token:str):
    async with pool.connection() as conn:
        row=await _one(conn,
            "select email,full_name,expires_at from platform_manager_invitations "
            "where token_hash=%s and accepted_at is null and revoked_at is null and expires_at>now()",
            (_hash(token),))
    if not row:
        raise HTTPException(400,"This invitation is invalid, expired, or already used.")
    return {"email":row[0],"full_name":row[1],"expires_at":row[2]}


@router.post("/invitations/accept",status_code=201)
async def accept_invitation(body:AcceptInvitationIn):
    pw_hash=await asyncio.to_thread(ph.hash,body.password)
    token_hash=_hash(body.token)
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s,0))",
                                   ("global-username:"+body.username,))
                invitation=await _one(conn,
                    "select invitation_id,email,full_name,invited_by from platform_manager_invitations "
                    "where token_hash=%s and accepted_at is null and revoked_at is null and expires_at>now() "
                    "for update",(token_hash,))
                if not invitation:
                    raise HTTPException(400,"This invitation is invalid, expired, or already used.")
                if await _one(conn,"select 1 from users where username=%s",(body.username,)) or await _one(
                    conn,"select 1 from platform_managers where username=%s",(body.username,)):
                    raise HTTPException(409,"That username is already in use.")
                if await _one(conn,"select 1 from platform_managers where lower(email)=lower(%s)",(invitation[1],)):
                    raise HTTPException(409,"A Manager account already uses this email.")
                created=await _one(conn,
                    "insert into platform_managers(full_name,email,username,password_hash,manager_role,status,"
                    "email_verified_at,created_by) values (%s,%s,%s,%s,'manager','active',now(),%s) returning manager_id",
                    (invitation[2],invitation[1],body.username,pw_hash,invitation[3]))
                await conn.execute("update platform_manager_invitations set accepted_at=now() where invitation_id=%s",
                                   (invitation[0],))
                await _audit(conn,created[0],"manager.account_created","manager",created[0],
                             {"email":invitation[1],"invited_by":invitation[3]})
                await _audit(conn,invitation[3],"manager.invitation_accepted","manager_invitation",invitation[0],
                             {"manager_id":created[0]})
    except UniqueViolation:
        raise HTTPException(409,"That username is already in use.")
    return {"ok":True,"manager_id":created[0]}


@router.patch("/accounts/{manager_id}/status")
async def update_manager_status(manager_id:int,body:ManagerStatusIn,manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.transaction():
            target=await _one(conn,
                "select manager_role,status from platform_managers where manager_id=%s for update",(manager_id,))
            if not target:
                raise HTTPException(404,"Manager account not found.")
            if target[0]=="leader" and body.status=="deactivated":
                raise HTTPException(409,"Transfer the Leader position before deactivating the Leader account.")
            await conn.execute("update platform_managers set status=%s,updated_at=now() where manager_id=%s",
                               (body.status,manager_id))
            if body.status=="deactivated":
                await conn.execute("delete from platform_manager_sessions where manager_id=%s",(manager_id,))
                await conn.execute("update platform_manager_settings set backup_manager_id=null,updated_at=now() "
                                   "where backup_manager_id=%s",(manager_id,))
            await _audit(conn,manager["manager_id"],"manager.account_"+body.status,"manager",manager_id)


@router.put("/leadership/backup")
async def set_backup_manager(body:BackupIn,manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.transaction():
            if body.manager_id is not None:
                target=await _one(conn,
                    "select manager_role,status from platform_managers where manager_id=%s for update",
                    (body.manager_id,))
                if not target or target[0]=="leader" or target[1]!="active":
                    raise HTTPException(400,"Choose another active Manager as the backup Leader.")
            await conn.execute(
                "update platform_manager_settings set backup_manager_id=%s,updated_at=now() where singleton=true",
                (body.manager_id,))
            await _audit(conn,manager["manager_id"],"leadership.backup_changed","manager",
                         body.manager_id,{"backup_manager_id":body.manager_id})
    return {"ok":True,"backup_manager_id":body.manager_id}


@router.post("/leadership/transfer")
async def transfer_leadership(body:TransferIn,manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.transaction():
            target=await _one(conn,
                "select status,manager_role from platform_managers where manager_id=%s for update",
                (body.manager_id,))
            if not target or target[0]!="active" or body.manager_id==manager["manager_id"]:
                raise HTTPException(400,"Choose another active Manager.")
            await conn.execute("select pg_advisory_xact_lock(hashtext('platform-manager-leadership'))")
            await conn.execute("update platform_managers set manager_role='manager',updated_at=now() "
                               "where manager_id=%s",(manager["manager_id"],))
            await conn.execute("update platform_managers set manager_role='leader',updated_at=now() "
                               "where manager_id=%s",(body.manager_id,))
            await conn.execute("update platform_manager_settings set leader_manager_id=%s,"
                               "backup_manager_id=case when backup_manager_id=%s then null else backup_manager_id end,"
                               "updated_at=now() where singleton=true",(body.manager_id,body.manager_id))
            await _audit(conn,manager["manager_id"],"leadership.transferred","manager",body.manager_id,
                         {"previous_leader_id":manager["manager_id"]})
    return {"ok":True,"leader_manager_id":body.manager_id}


@router.post("/leadership/recovery")
async def request_leader_recovery(tasks:BackgroundTasks,manager=Depends(current_manager)):
    async with pool.connection() as conn:
        async with conn.transaction():
            leader,backup=await _settings(conn)
            if backup!=manager["manager_id"] or not leader:
                raise HTTPException(403,"Only the designated backup Leader can request succession.")
            leader_record=await _one(conn,"select email,full_name,status from platform_managers where manager_id=%s",
                                     (leader,))
            if not leader_record:
                raise HTTPException(409,"The current Leader record is unavailable.")
            existing=await _one(conn,"select succession_id from platform_leader_succession_requests where status='pending'")
            if existing:
                raise HTTPException(409,"A leadership recovery request is already pending.")
            wait_hours=SUCCESSION_HOURS if leader_record[2]=="active" else 0
            request_row=await _one(conn,
                "insert into platform_leader_succession_requests(outgoing_leader_id,backup_manager_id,effective_at) "
                "values (%s,%s,now()+make_interval(hours => %s)) returning succession_id",
                (leader,manager["manager_id"],wait_hours))
            await _audit(conn,manager["manager_id"],"leadership.recovery_requested","manager",leader,
                         {"succession_id":request_row[0],"effective_in_hours":wait_hours})
    if leader_record[2]=="active":
        tasks.add_task(send_mail,leader_record[0],"Ethiconsortia leadership recovery requested",
            "<p>A designated backup Leader has requested to take over platform leadership.</p>"
            "<p>The transfer is scheduled in 48 hours. If this is unexpected, sign in and cancel the request from the Manager Dashboard.</p>")
    return {"ok":True,"succession_id":request_row[0],"effective_in_hours":wait_hours}


@router.post("/leadership/recovery/cancel")
async def cancel_leader_recovery(manager=Depends(current_manager)):
    _leader(manager)
    async with pool.connection() as conn:
        async with conn.transaction():
            cur=await conn.execute(
                "update platform_leader_succession_requests set status='cancelled' "
                "where status='pending' and outgoing_leader_id=%s",(manager["manager_id"],))
            if cur.rowcount==0:
                raise HTTPException(404,"No pending recovery request.")
            await _audit(conn,manager["manager_id"],"leadership.recovery_cancelled","manager",manager["manager_id"])


@router.post("/leadership/recovery/complete")
async def complete_leader_recovery(manager=Depends(current_manager)):
    async with pool.connection() as conn:
        async with conn.transaction():
            leader,backup=await _settings(conn)
            if backup!=manager["manager_id"]:
                raise HTTPException(403,"Only the designated backup Leader can complete succession.")
            req=await _one(conn,
                "select succession_id,outgoing_leader_id from platform_leader_succession_requests "
                "where status='pending' and backup_manager_id=%s and effective_at<=now() for update",
                (manager["manager_id"],))
            if not req:
                raise HTTPException(409,"There is no eligible recovery request. The 48-hour waiting period must finish first.")
            await conn.execute("select pg_advisory_xact_lock(hashtext('platform-manager-leadership'))")
            await conn.execute("update platform_managers set manager_role='manager',updated_at=now() where manager_id=%s",
                               (req[1],))
            await conn.execute("update platform_managers set manager_role='leader',updated_at=now() where manager_id=%s",
                               (manager["manager_id"],))
            await conn.execute("update platform_manager_settings set leader_manager_id=%s,backup_manager_id=null,"
                               "updated_at=now() where singleton=true",(manager["manager_id"],))
            await conn.execute("update platform_leader_succession_requests set status='completed',completed_at=now() "
                               "where succession_id=%s",(req[0],))
            await _audit(conn,manager["manager_id"],"leadership.recovered","manager",manager["manager_id"],
                         {"previous_leader_id":req[1],"succession_id":req[0]})
    return {"ok":True,"leader_manager_id":manager["manager_id"]}


@router.get("/leadership/recovery")
async def leader_recovery_status(manager=Depends(current_manager)):
    async with pool.connection() as conn:
        row=await _one(conn,
            "select succession_id,outgoing_leader_id,backup_manager_id,status,created_at,effective_at "
            "from platform_leader_succession_requests where status='pending' order by created_at desc limit 1")
        leader,backup=await _settings(conn)
    if manager["manager_role"]!="leader" and backup!=manager["manager_id"]:
        raise HTTPException(403,"Not authorized.")
    return {"request":dict(zip(("succession_id","outgoing_leader_id","backup_manager_id","status","created_at","effective_at"),row))
            if row else None}


@router.get("/health")
async def manager_health():
    return {"status":"ok"}

class DatabaseIntegrationDecisionIn(BaseModel):
    status: str = Field(pattern=r"^(under_review|needs_information|approved_for_evaluation|declined|implementation_planned|implemented)$")
    reviewer_notes: str = Field(default="", max_length=3000)


DATABASE_INTEGRATION_REVIEW_STATUSES = {
    "submitted", "under_review", "needs_information", "approved_for_evaluation",
    "declined", "implementation_planned", "implemented",
}


@router.get("/database-integration-requests")
async def list_database_integration_requests(
    status: str | None = None, q: str = "", limit: int = 100, offset: int = 0,
    manager=Depends(current_manager),
):
    normalized = status.strip().lower() if status else ""
    if normalized and normalized not in DATABASE_INTEGRATION_REVIEW_STATUSES:
        raise HTTPException(400, "Choose a valid database integration request status.")
    filters = ["r.deleted_at is null"]
    params = []
    if normalized:
        filters.append("d.review_status=%s")
        params.append(normalized)
    if q.strip():
        filters.append("(r.school_name ilike %s or d.engine_name ilike %s or r.contact_email ilike %s)")
        pattern = f"%{q.strip()}%"
        params.extend((pattern, pattern, pattern, pattern))
    query = (
        "select d.request_id,d.registration_id,r.school_name,d.engine_name,d.engine_version,"
        "d.assessment_status,d.review_status,d.created_at,r.city,r.country "
        "from school_database_integration_requests d "
        "join school_registration_requests r using(registration_id)"
    )
    if filters:
        query += " where " + " and ".join(filters)
    query += (
        " order by case d.review_status when 'submitted' then 0 when 'under_review' then 1 "
        "when 'needs_information' then 2 else 3 end, d.created_at desc limit %s offset %s"
    )
    params.extend((min(max(limit, 1), 100), max(offset, 0)))
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=tuple_row) as cur:
            await cur.execute(query, tuple(params))
            rows = await cur.fetchall()
    fields = (
        "request_id", "registration_id", "school_name", "engine_name", "engine_version",
        "assessment_status", "review_status", "created_at", "city", "country",
    )
    return {"items": [dict(zip(fields, row)) for row in rows]}


@router.get("/database-integration-requests/{request_id}")
async def database_integration_request(request_id: int, manager=Depends(current_manager)):
    async with pool.connection() as conn:
        row = await _one(
            conn,
            "select d.request_id,d.registration_id,r.school_name,r.school_type,r.school_type_other,r.country,r.region,r.city,"
            "r.contact_name,r.contact_role,r.contact_email,r.contact_phone,d.engine_name,d.engine_version,"
            "d.hosting_model,d.api_available,d.documentation_url,d.technical_notes,d.assessment_status,"
            "d.assessment_result,d.review_status,d.reviewed_by,d.reviewed_at,d.reviewer_notes,d.created_at "
            "from school_database_integration_requests d "
            "join school_registration_requests r using(registration_id) "
            "where d.request_id=%s and r.deleted_at is null",
            (request_id,),
        )
    if not row:
        raise HTTPException(404, "Database integration request not found.")
    fields = (
        "request_id", "registration_id", "school_name", "school_type", "school_type_other", "country", "region", "city",
        "contact_name", "contact_role", "contact_email", "contact_phone", "engine_name", "engine_version",
        "hosting_model", "api_available", "documentation_url", "technical_notes", "assessment_status",
        "assessment_result", "review_status", "reviewed_by", "reviewed_at", "reviewer_notes", "created_at",
    )
    return dict(zip(fields, row))


@router.patch("/database-integration-requests/{request_id}/decision")
async def decide_database_integration_request(
    request_id: int, body: DatabaseIntegrationDecisionIn, tasks: BackgroundTasks,
    manager=Depends(current_manager),
):
    notes = body.reviewer_notes.strip()
    if body.status in {"needs_information", "declined"} and not notes:
        raise HTTPException(400, "Add a note explaining the information needed or the reason for declining.")
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(
                conn,
                "select d.review_status,d.engine_name,d.registration_id,r.contact_email,r.school_name "
                "from school_database_integration_requests d join school_registration_requests r using(registration_id) "
                "where d.request_id=%s and r.deleted_at is null for update of d",
                (request_id,),
            )
            if not row:
                raise HTTPException(404, "Database integration request not found.")
            await conn.execute(
                "update school_database_integration_requests set review_status=%s,reviewed_by=%s,"
                "reviewed_at=now(),reviewer_notes=%s,updated_at=now() where request_id=%s",
                (body.status, manager["manager_id"], notes, request_id),
            )
            await _audit(
                conn, manager["manager_id"], "school_database_integration_request.reviewed",
                "school_database_integration_request", request_id,
                {"registration_id": row[2], "engine_name": row[1],
                 "previous_status": row[0], "new_status": body.status},
            )
    tasks.add_task(
        send_mail, row[3], "Update on your Ethiconsortia database integration request",
        f"<p>Hello,</p><p>There is an update to database integration request #{request_id} "
        f"for {html.escape(row[4])} ({html.escape(row[1])}).</p>"
        f"<p>New status: <strong>{html.escape(body.status.replace('_', ' ').title())}</strong></p>"
        + (f"<p>{html.escape(notes)}</p>" if notes else "")
        + ("<p>Approval authorizes further technical evaluation only. It does not grant database access "
           "or activate a connection.</p>" if body.status == "approved_for_evaluation" else ""),
    )
    return {"ok": True, "status": body.status}
