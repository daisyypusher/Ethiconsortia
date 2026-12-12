import asyncio
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from psycopg.errors import UniqueViolation
from psycopg.rows import tuple_row
from pydantic import BaseModel, Field

from .config import settings
from .db import pool
from .mailer import send_mail
from .schools import CodeRejected, SchoolVerificationUnavailable, get_verifier_for_school

router = APIRouter(prefix="/api/auth", tags=["auth"])
ph = PasswordHasher()
DUMMY_HASH = ph.hash("not-a-real-password")   # makes unknown usernames take the same time
COOKIE = "session"
ROLES = {"student", "professor", "admin", "supervisor"}
SCHOOL_ADAPTER = "demo_db"


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")



def password_policy_errors(password: str) -> list[str]:
    """Return the registration password requirements that are not satisfied."""
    errors = []
    if len(password) < 8:
        errors.append("at least 8 characters")
    if not re.search(r"[A-Z]", password):
        errors.append("one uppercase letter")
    if not re.search(r"[a-z]", password):
        errors.append("one lowercase letter")
    if not re.search(r"\d", password):
        errors.append("one number")
    if not re.search(r"[^A-Za-z0-9]", password):
        errors.append("one symbol")
    return errors


class RegisterIn(BaseModel):
    full_name: str = Field(default="", max_length=100)
    username: str = Field(min_length=3, max_length=50)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=128)
    role: str = Field(max_length=20)
    code: str | None = Field(default=None, max_length=100)
    verification_token: str | None = Field(default=None, min_length=32, max_length=200)
    school_id: int | None = Field(default=None, ge=1)
    student_id: str | None = Field(default=None, max_length=128)




class EmailVerificationSendIn(BaseModel):
    email: str = Field(min_length=5, max_length=254)


class EmailVerificationConfirmIn(BaseModel):
    challenge_id: int
    code: str = Field(min_length=6, max_length=6, pattern=r"^[0-9]{6}$")




class StaffPreviewIn(BaseModel):
    school_id: int = Field(ge=1)
    code: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=5, max_length=254)
    verification_token: str = Field(min_length=32, max_length=200)


class StudentPreviewIn(BaseModel):
    school_id: int = Field(ge=1)
    student_id: str = Field(min_length=1, max_length=128)
    email: str = Field(min_length=5, max_length=254)
    verification_token: str = Field(min_length=32, max_length=200)


class ForgotIn(BaseModel):
    email: str = Field(max_length=254)


class ResetIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=1, max_length=128)


class ChangeInstitutionIn(BaseModel):
    school_id: int = Field(ge=1)
    student_id: str | None = Field(default=None, max_length=128)
    code: str | None = Field(default=None, max_length=100)


class DeleteAccountIn(BaseModel):
    password: str = Field(min_length=8, max_length=128)
    confirmation: str = Field(min_length=6, max_length=6)


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _one(conn, sql, params=()):
    async with conn.cursor(row_factory=tuple_row) as cur:
        await cur.execute(sql, params)
        return await cur.fetchone()


LOGIN_ATTEMPT_LIMIT = 20
LOGIN_WINDOW_SECONDS = 15 * 60
_LOGIN_GC_BUCKET = _h("rate-limit-maintenance:login")


def _login_bucket(username: str) -> str:
    # Normalize throttle buckets so changing letter case cannot evade the attempt limit.
    # Account lookup itself remains case-sensitive.
    return _h(f"login:{username.strip().casefold()}")


async def _consume_login_attempt(conn, username: str):
    bucket = _login_bucket(username)
    row = await _one(
        conn,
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
        (bucket, LOGIN_WINDOW_SECONDS, LOGIN_WINDOW_SECONDS),
    )

    # Periodically prune stale username hashes so random login names cannot
    # grow the throttle table indefinitely.
    gc = await _one(
        conn,
        "insert into auth_rate_limits (bucket_hash, window_started_at, attempts, updated_at) "
        "values (%s, now(), 1, now()) "
        "on conflict (bucket_hash) do update set "
        "attempts = case when auth_rate_limits.updated_at <= now() - interval '1 day' "
        "then 1 else auth_rate_limits.attempts + 1 end, "
        "window_started_at = case when auth_rate_limits.updated_at <= now() - interval '1 day' "
        "then now() else auth_rate_limits.window_started_at end, updated_at = now() "
        "returning attempts",
        (_LOGIN_GC_BUCKET,),
    )
    if gc and gc[0] % 100 == 0:
        await conn.execute(
            "delete from auth_rate_limits where updated_at < now() - interval '1 day' "
            "and bucket_hash <> %s",
            (_LOGIN_GC_BUCKET,),
        )
    return bool(row and row[0] > LOGIN_ATTEMPT_LIMIT)


async def _start_session(conn, response: Response, user_id: int):
    token = secrets.token_urlsafe(32)
    await conn.execute(
        "insert into sessions (token_hash, user_id, expires_at) "
        "values (%s, %s, now() + make_interval(days => %s))",
        (_h(token), user_id, settings.session_days))
    response.set_cookie(
        COOKIE, token, max_age=settings.session_days * 86400,
        httponly=True, samesite="lax", secure=settings.cookie_secure, path="/")


@router.post("/staff/preview")
async def preview_staff_code(body: StaffPreviewIn):
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Enter a valid email.")
    async with pool.connection() as conn:
        if await _consume_login_attempt(conn, "staff-preview:" + str(body.school_id) + ":" + body.code.strip()):
            raise HTTPException(429, "Too many verification attempts. Try again later.")
        verified = await _one(conn,
            "select challenge_id from email_verification_challenges where lower(email)=%s "
            "and verification_token_hash=%s and verified_at is not null and consumed_at is null "
            "and expires_at>now()", (email, _h(body.verification_token)))
        if not verified:
            raise HTTPException(401, "Verify your email before checking a school access code.")
    try:
        verifier = await get_verifier_for_school(body.school_id)
        staff = await verifier.redeem(body.code.strip(), None, consume=False)
    except SchoolVerificationUnavailable:
        raise HTTPException(503, "School verification is temporarily unavailable. This school's identity verification service is currently unavailable. You cannot create an account using this school right now. Please try again later.")
    except CodeRejected:
        raise HTTPException(400, "That employee identifier isn't valid.")
    if staff.role not in {"professor", "admin", "supervisor"}:
        raise HTTPException(400, "That school-issued code isn't valid.")
    return {
        "full_name": staff.full_name,
        "role": staff.role,
        "department": staff.department_name,
        "school_id": staff.school_id,
    }


@router.post("/student/preview")
async def preview_student_id(body: StudentPreviewIn):
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Enter a valid email.")
    async with pool.connection() as conn:
        if await _consume_login_attempt(conn, "student-preview:" + str(body.school_id) + ":" + body.student_id.strip()):
            raise HTTPException(429, "Too many verification attempts. Try again later.")
        verified = await _one(conn,
            "select challenge_id from email_verification_challenges where lower(email)=%s "
            "and verification_token_hash=%s and verified_at is not null and consumed_at is null "
            "and expires_at>now()", (email, _h(body.verification_token)))
        if not verified:
            raise HTTPException(401, "Verify your email before checking your student ID.")
    try:
        verifier = await get_verifier_for_school(body.school_id)
        student = await verifier.verify_student(body.student_id.strip())
    except SchoolVerificationUnavailable:
        raise HTTPException(503, "School verification is temporarily unavailable. This school's identity verification service is currently unavailable. You cannot create an account using this school right now. Please try again later.")
    except CodeRejected:
        raise HTTPException(400, "That student ID could not be verified as currently enrolled.")
    return {"full_name": student.full_name, "student_id": student.ref, "school_id": student.school_id}


@router.post("/email/send")
async def send_email_verification(body: EmailVerificationSendIn, tasks: BackgroundTasks):
    email = body.email.strip().lower()
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(400, "Enter a valid email.")
    error = None
    challenge = None
    code = None
    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute(
                "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
                ("email-verification:" + email,),
            )
            if await _one(conn, "select 1 from users where lower(email)=%s", (email,)):
                error = HTTPException(409, "That email is already used.")
            else:
                count = await _one(
                    conn,
                    "select count(*) from email_verification_challenges "
                    "where lower(email)=lower(%s) and sent_at>now()-interval '24 hours'",
                    (email,),
                )
                recent = await _one(
                    conn,
                    "select sent_at from email_verification_challenges "
                    "where lower(email)=lower(%s) order by sent_at desc limit 1",
                    (email,),
                )
                if count and count[0] >= 5:
                    error = HTTPException(429, "Too many verification emails. Try again tomorrow.",
                                          headers={"Retry-After": "86400"})
                elif recent and recent[0] > datetime.now(timezone.utc) - timedelta(seconds=30):
                    error = HTTPException(429, "Wait 30 seconds before requesting another code.",
                                          headers={"Retry-After": "30"})
                else:
                    await conn.execute(
                        "update email_verification_challenges set consumed_at=now() "
                        "where lower(email)=lower(%s) and consumed_at is null",
                        (email,),
                    )
                    code = f"{secrets.randbelow(1_000_000):06d}"
                    challenge = await _one(
                        conn,
                        "insert into email_verification_challenges(email,code_hash,expires_at,sent_at) "
                        "values (%s,%s,now()+interval '5 minutes',now()) returning challenge_id",
                        (email, _h(code)),
                    )
    if error:
        raise error
    tasks.add_task(
        send_mail, email, "Verify your Ethiconsortia email",
        f"<p>Your six-digit verification code is:</p><p style='font-size:28px;font-weight:600;letter-spacing:8px'>{code}</p>"
        "<p>This code expires in 5 minutes. If you did not request it, ignore this email.</p>",
    )
    return {"challenge_id": challenge[0], "expires_in_seconds": 300, "resend_after_seconds": 30}


@router.post("/email/confirm")
async def confirm_email_verification(body: EmailVerificationConfirmIn):
    invalid = False
    token = None
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(
                conn,
                "select challenge_id,code_hash,attempts from email_verification_challenges "
                "where challenge_id=%s and consumed_at is null and verified_at is null "
                "and expires_at>now() for update",
                (body.challenge_id,),
            )
            if not row or row[2] >= 8 or not secrets.compare_digest(row[1], _h(body.code)):
                if row:
                    await conn.execute(
                        "update email_verification_challenges set attempts=attempts+1 where challenge_id=%s",
                        (body.challenge_id,),
                    )
                invalid = True
            else:
                token = secrets.token_urlsafe(40)
                await conn.execute(
                    "update email_verification_challenges set verified_at=now(),expires_at=now()+interval '15 minutes',"
                    "verification_token_hash=%s where challenge_id=%s",
                    (_h(token), body.challenge_id),
                )
    if invalid:
        raise HTTPException(400, "The verification code is invalid or expired.")
    return {"verified": True, "verification_token": token, "expires_in_seconds": 900}


@router.post("/register", status_code=201)
async def register(body: RegisterIn, response: Response):
    requested_role = body.role.strip().lower()
    username = body.username.strip()
    email = body.email.strip().lower()
    school_id = body.school_id
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Enter a valid email.")
    if requested_role not in {"student", "staff"}:
        raise HTTPException(400, "Choose Student or Staff.")
    password_errors = password_policy_errors(body.password)
    if password_errors:
        raise HTTPException(400, "Password must include " + ", ".join(password_errors) + ".")
    if not school_id:
        raise HTTPException(400, "Choose your school.")
    try:
        verifier = await get_verifier_for_school(school_id)
    except SchoolVerificationUnavailable:
        raise HTTPException(503, "School verification is temporarily unavailable. This school's identity verification service is currently unavailable. You cannot create an account using this school right now. Please try again later.")
    except CodeRejected:
        raise HTTPException(503, "School verification is temporarily unavailable. This school's identity verification service is currently unavailable. You cannot create an account using this school right now. Please try again later.")
    code = (body.code or "").strip()
    if requested_role == "staff" and not code:
        raise HTTPException(400, "Enter your school's configured employee identifier.")
    if requested_role == "student" and (not body.student_id or not body.student_id.strip()):
        raise HTTPException(400, "Enter your student ID.")
    if requested_role == "student" and code:
        raise HTTPException(400, "Choose the student account type.")
    staff = None
    student = None
    role = "student" if requested_role == "student" else ""
    full_name = ""

    pw_hash = await asyncio.to_thread(ph.hash, body.password)
    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))",
                                   ("global-username:" + username,))
                if await _one(conn, "select 1 from users where username = %s", (username,)):
                    raise HTTPException(409, "That username is taken.")
                if await _one(conn, "select 1 from users where lower(email) = %s", (email,)):
                    raise HTTPException(409, "That email is already used.")
                if not body.verification_token:
                    raise HTTPException(400, "Verify your email before creating an account.")
                verified_email = await _one(
                    conn,
                    "select challenge_id from email_verification_challenges "
                    "where lower(email)=lower(%s) and verification_token_hash=%s "
                    "and verified_at is not null and consumed_at is null and expires_at>now() for update",
                    (email, _h(body.verification_token)),
                )
                if not verified_email:
                    raise HTTPException(400, "Your email verification has expired. Verify it again.")
                if code:
                    try:
                        staff = await verifier.redeem(code, None, consume=False)
                    except SchoolVerificationUnavailable:
                        raise HTTPException(503, "School verification is temporarily unavailable. This school's identity verification service is currently unavailable. You cannot create an account using this school right now. Please try again later.")
                    except CodeRejected:
                        raise HTTPException(400, "That employee identifier isn't valid.")
                    role = staff.role
                    if role not in {"professor", "admin", "supervisor"}:
                        raise HTTPException(400, "That employee identifier isn't valid.")
                    full_name = staff.full_name
                else:
                    try:
                        student = await verifier.verify_student(body.student_id.strip())
                    except SchoolVerificationUnavailable:
                        raise HTTPException(503, "School verification is temporarily unavailable. This school's identity verification service is currently unavailable. You cannot create an account using this school right now. Please try again later.")
                    except CodeRejected:
                        raise HTTPException(400, "That student identifier could not be verified as currently enrolled.")
                    role = "student"
                    full_name = student.full_name
                row = await _one(
                    conn,
                    "insert into users (full_name, username, email, password_hash, role, school_id, "
                    "school_staff_ref, school_identity_type, school_department_id, school_department_name, email_verified_at) "
                    "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now()) returning user_id",
                    (full_name, username, email, pw_hash, role, school_id,
                     staff.ref if staff else student.ref,
                     "employee" if staff else "student",
                     staff.department_id if staff else None,
                     staff.department_name if staff else None))
                user_id = row[0]
                await conn.execute(
                    "update email_verification_challenges set consumed_at=now() where challenge_id=%s",
                    (verified_email[0],),
                )
                await _start_session(conn, response, user_id)
                if staff:
                    try:
                        await verifier.redeem(code, role, consume=True, app_conn=conn)
                    except SchoolVerificationUnavailable:
                        raise HTTPException(503, "School verification is temporarily unavailable. This school's identity verification service is currently unavailable. You cannot create an account using this school right now. Please try again later.")
                    except CodeRejected:
                        raise HTTPException(400, "That employee identifier isn't valid.")
    except UniqueViolation as exc:
        constraint = getattr(getattr(exc, "diag", None), "constraint_name", None)
        if constraint == "users_school_identity_unique":
            raise HTTPException(409, "This school identity is already linked to an Ethiconsortia account.")
        raise HTTPException(409, "That username is taken.")
    return {"user_id": user_id, "full_name": full_name, "role": role, "school_id": school_id}


@router.post("/login")
async def login(body: LoginIn, response: Response):
    username = body.username.strip()
    error = None
    result = None
    async with pool.connection() as conn:
        row = await _one(
            conn,
            "select user_id, full_name, role, password_hash from users "
            "where username = %s and account_deleted_at is null", (username,))
        rate_limited = await _consume_login_attempt(conn, username)
        if rate_limited:
            error = HTTPException(
                429,
                "Too many sign-in attempts. Please wait 15 minutes before trying again.",
                headers={"Retry-After": str(LOGIN_WINDOW_SECONDS)},
            )
        else:
            try:
                await asyncio.to_thread(ph.verify, row[3] if row else DUMMY_HASH, body.password)
                ok = row is not None
            except (VerificationError, InvalidHashError):
                ok = False
            if not ok:
                error = HTTPException(401, "Wrong username or password.")
            else:
                await conn.execute(
                    "delete from auth_rate_limits where bucket_hash = %s",
                    (_login_bucket(username),),
                )
                await _start_session(conn, response, row[0])
                result = {"user_id": row[0], "full_name": row[1], "role": row[2]}
    # Exit the connection context normally so failed-attempt counters commit.
    if error:
        raise error
    return result

async def _session_user(request: Request):
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Not signed in.")
    async with pool.connection() as conn:
        row = await _one(
            conn,
            "update sessions s set expires_at = now() + make_interval(days => %s) "
            "from users u where s.token_hash = %s and s.expires_at > now() "
            "and u.user_id = s.user_id and u.account_deleted_at is null "
            "returning u.user_id,u.full_name,u.username,u.role,u.school_id,u.school_department_id,"
            "case when u.school_id is null then true else exists ("
            "select 1 from schools sc "
            "join school_registration_requests r on r.school_id=sc.school_id "
            "join school_integrations i on i.registration_id=r.registration_id "
            "where sc.school_id=u.school_id and sc.is_active=true and sc.support_revoked_at is null "
            "and r.status='approved' and r.deleted_at is null "
            "and i.status='active' and i.last_test_status='success' and i.schema_mapping is not null"
            ") end",
            (settings.session_days, _h(token)))
    if not row:
        raise HTTPException(401, "Session expired.")
    return {
        "user_id": row[0], "full_name": row[1], "username": row[2], "role": row[3],
        "school_id": row[4], "school_department_id": row[5],
        "needs_institution_change": bool(row[4] is not None and not row[6]),
    }


async def current_user_for_institution_change(request: Request):
    return await _session_user(request)


async def current_user(request: Request):
    user = await _session_user(request)
    if user["needs_institution_change"]:
        raise HTTPException(
            403,
            detail={
                "code": "institution_change_required",
                "message": "Your institution is no longer supported. Change your institution in Settings to continue.",
            },
        )
    return user


@router.get("/me")
async def me(user=Depends(current_user_for_institution_change)):
    return user


@router.get("/institution-options")
async def institution_options(user=Depends(current_user_for_institution_change)):
    from .school_onboarding import available_schools
    return await available_schools()


@router.post("/change-institution")
async def change_institution(body: ChangeInstitutionIn, user=Depends(current_user_for_institution_change)):
    if body.school_id == user["school_id"]:
        raise HTTPException(400, "Choose a different supported institution.")
    if user["role"] == "student":
        if not body.student_id or body.code:
            raise HTTPException(400, "Enter the student ID issued by your new institution.")
    else:
        if not body.code or body.student_id:
            raise HTTPException(400, "Enter the school-issued staff code for your new institution.")

    from .school_integrations import check_school_integration_health
    if not await check_school_integration_health(body.school_id):
        raise HTTPException(503, "The selected institution's connection is temporarily unavailable. Try again shortly.")
    try:
        verifier = await get_verifier_for_school(body.school_id)
        if user["role"] == "student":
            identity = await verifier.verify_student(body.student_id.strip())
            identity_ref = identity.ref
            identity_type = "student"
            department_id = department_name = None
        else:
            identity = await verifier.redeem(body.code.strip(), user["role"], consume=False)
            identity_ref = identity.ref
            identity_type = "employee"
            department_id = identity.department_id
            department_name = identity.department_name
    except SchoolVerificationUnavailable:
        raise HTTPException(503, "The selected institution's identity service is temporarily unavailable. Try again shortly.")
    except CodeRejected:
        raise HTTPException(400, "That school identity could not be verified.")

    try:
        async with pool.connection() as conn:
            async with conn.transaction():
                locked = await _one(
                    conn,
                    "select school_id,school_department_id from users "
                    "where user_id=%s and account_deleted_at is null for update",
                    (user["user_id"],),
                )
                if not locked:
                    raise HTTPException(401, "This account is no longer active.")
                old_school_id, old_department_id = locked
                eligible = await _one(
                    conn,
                    "select 1 from schools s "
                    "join school_registration_requests r on r.school_id=s.school_id "
                    "join school_integrations i on i.registration_id=r.registration_id "
                    "where s.school_id=%s and s.is_active=true and s.support_revoked_at is null "
                    "and r.status='approved' and r.deleted_at is null "
                    "and i.status='active' and i.last_test_status='success' "
                    "and i.schema_mapping is not null and i.health_status='healthy' "
                    "and i.health_checked_at>now()-interval '60 seconds'",
                    (body.school_id,),
                )
                if not eligible:
                    raise HTTPException(409, "That institution is no longer available. Refresh the list and try again.")

                if old_school_id is not None:
                    async with conn.cursor(row_factory=tuple_row) as cur:
                        await cur.execute(
                            "select room_id from rooms where host_id=%s and (school_id=%s or (school_id is null and department_id=%s)) order by room_id",
                            (user["user_id"], old_school_id, old_department_id),
                        )
                        hosted_rooms = await cur.fetchall()
                    for (room_id,) in hosted_rooms:
                        successor = await _one(
                            conn,
                            "select rm.user_id from room_members rm "
                            "join users u on u.user_id=rm.user_id "
                            "where rm.room_id=%s and rm.user_id<>%s and u.school_id=%s "
                            "and u.account_deleted_at is null and u.role<>'admin' "
                            "and not exists (select 1 from room_bans b where b.room_id=rm.room_id and b.user_id=rm.user_id) "
                            "and not exists (select 1 from rooms r join department_bans b "
                            "on b.department_id=r.department_id where r.room_id=rm.room_id and b.user_id=rm.user_id) "
                            "order by rm.joined_at,rm.user_id limit 1",
                            (room_id, user["user_id"], old_school_id),
                        )
                        if successor:
                            await conn.execute(
                                "update room_members set room_role='host',can_send_messages=true,"
                                "can_read_history=true,can_manage_members=true,"
                                "can_manage_room_settings=true,can_forward_messages=true "
                                "where room_id=%s and user_id=%s",
                                (room_id, successor[0]),
                            )
                            await conn.execute("update rooms set host_id=%s where room_id=%s", (successor[0], room_id))
                        else:
                            await conn.execute("update rooms set host_id=null where room_id=%s", (room_id,))
                    await conn.execute(
                        "delete from room_members rm using rooms r "
                        "where rm.room_id=r.room_id and rm.user_id=%s "
                        "and (r.school_id=%s or (r.school_id is null and r.department_id=%s))",
                        (user["user_id"], old_school_id, old_department_id),
                    )
                    await conn.execute(
                        "delete from room_join_announcements a using rooms r "
                        "where a.room_id=r.room_id and a.user_id=%s "
                        "and (r.school_id=%s or (r.school_id is null and r.department_id=%s))",
                        (user["user_id"], old_school_id, old_department_id),
                    )
                    await conn.execute(
                        "delete from admin_departments where user_id=%s",
                        (user["user_id"],),
                    )

                if user["role"] != "student":
                    await verifier.redeem(body.code.strip(), user["role"], consume=True, app_conn=conn)
                await conn.execute(
                    "update users set school_id=%s,school_staff_ref=%s,school_identity_type=%s,"
                    "school_department_id=%s,school_department_name=%s where user_id=%s",
                    (body.school_id, identity_ref, identity_type, department_id, department_name, user["user_id"]),
                )
    except UniqueViolation as exc:
        constraint = getattr(getattr(exc, "diag", None), "constraint_name", None)
        if constraint == "users_school_identity_unique":
            raise HTTPException(409, "That school identity is already linked to another Ethiconsortia account.")
        raise HTTPException(409, "The institution change could not be completed.")
    return {"ok": True, "school_id": body.school_id}


@router.post("/delete-account", status_code=204)
async def delete_account(body: DeleteAccountIn, response: Response,
                         user=Depends(current_user)):
    if body.confirmation != "DELETE":
        raise HTTPException(400, "Type DELETE exactly to confirm account deletion.")

    uid = user["user_id"]
    async with pool.connection() as conn:
        async with conn.transaction():
            # Lock the active account before verifying its current password,
            # so a concurrent password change cannot race the deletion.
            locked = await _one(
                conn,
                "select password_hash, role from users where user_id = %s "
                "and account_deleted_at is null for update",
                (uid,),
            )
            if not locked:
                raise HTTPException(401, "This account is no longer active.")
            try:
                await asyncio.to_thread(ph.verify, locked[0], body.password)
            except (VerificationError, InvalidHashError):
                raise HTTPException(400, "Your current password is incorrect.")

            # Replace the credential with a fresh, unknown secret. The user row is
            # intentionally retained so existing messages, DMs and media keep
            # their original registered identity and attribution.
            retired_hash = await asyncio.to_thread(ph.hash, secrets.token_urlsafe(48))

            if locked[1] == "admin":
                other_admin = await _one(
                    conn,
                    "select count(*) from users where role = 'admin' "
                    "and account_deleted_at is null and user_id <> %s",
                    (uid,),
                )
                if not other_admin or other_admin[0] < 1:
                    raise HTTPException(
                        409,
                        "You are the last active administrator. Assign another active administrator before deleting this account.",
                    )

            # Every hosted room must have an eligible successor. Department
            # admins cannot be hosts; the oldest active, unbanned non-admin
            # member is selected, matching the room's existing host rules.
            async with conn.cursor(row_factory=tuple_row) as cur:
                await cur.execute(
                    "select room_id, room_name from rooms where host_id = %s "
                    "order by room_id",
                    (uid,),
                )
                hosted_rooms = await cur.fetchall()

            for room_id, room_name in hosted_rooms:
                successor = await _one(
                    conn,
                    "select rm.user_id from room_members rm "
                    "join users u on u.user_id = rm.user_id "
                    "where rm.room_id = %s and rm.user_id <> %s "
                    "and u.account_deleted_at is null and u.role <> 'admin' "
                    "and not exists (select 1 from room_bans b "
                    "where b.room_id = rm.room_id and b.user_id = rm.user_id) "
                    "order by rm.joined_at, rm.user_id limit 1",
                    (room_id, uid),
                )
                if not successor:
                    raise HTTPException(
                        409,
                        f"Room '{room_name}' has no eligible active member to become host. Assign a host before deleting your account.",
                    )
                new_host_id = successor[0]
                await conn.execute(
                    "update room_members set room_role = 'member', "
                    "can_manage_members = false "
                    "where room_id = %s and user_id = %s",
                    (room_id, uid),
                )
                await conn.execute(
                    "update room_members set room_role = 'host', "
                    "can_send_messages = true, can_read_history = true, "
                    "can_manage_members = true "
                    "where room_id = %s and user_id = %s",
                    (room_id, new_host_id),
                )
                await conn.execute(
                    "update rooms set host_id = %s where room_id = %s",
                    (new_host_id, room_id),
                )

            # Remove active memberships and administrative assignments, not
            # authored content or conversation participants.
            await conn.execute("delete from room_members where user_id = %s", (uid,))
            await conn.execute("delete from room_join_announcements where user_id = %s", (uid,))
            await conn.execute("delete from admin_departments where user_id = %s", (uid,))
            await conn.execute("delete from password_resets where user_id = %s", (uid,))
            await conn.execute("delete from sessions where user_id = %s", (uid,))
            await conn.execute(
                "update users set account_deleted_at = now(), password_hash = %s, "
                "email = null, bio = '', school_staff_ref = null, school_identity_type = null, "
                "school_department_id = null, school_department_name = null "
                "where user_id = %s",
                (retired_hash, uid),
            )

    response.delete_cookie(COOKIE, path="/")


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE)
    if token:
        async with pool.connection() as conn:
            await conn.execute("delete from sessions where token_hash = %s", (_h(token),))
    response.delete_cookie(COOKIE, path="/")

@router.post("/forgot")
async def forgot(body: ForgotIn, tasks: BackgroundTasks):
    email = body.email.strip().lower()
    token = None
    async with pool.connection() as conn:
        async with conn.transaction():
            # Serialize reset requests for this account so parallel requests
            # cannot bypass the one-link-per-minute email throttle.
            u = await _one(
                conn,
                "select user_id from users where lower(email) = %s "
                "and account_deleted_at is null for update",
                (email,),
            )
            if u:
                recent = await _one(
                    conn, "select 1 from password_resets where user_id = %s "
                    "and created_at > now() - interval '1 minute'", (u[0],))
                if not recent:
                    token = secrets.token_urlsafe(32)
                    await conn.execute(
                        "insert into password_resets (user_id, token_hash, expires_at) "
                        "values (%s, %s, now() + make_interval(mins => %s))",
                        (u[0], _h(token), settings.reset_minutes))
    if token:
        link = f"{settings.app_url}/reset.html#t={token}"
        tasks.add_task(
            send_mail, email, "Reset your Ethiconsortia password",
            f"<p>Choose a new password. This link works for {settings.reset_minutes} minutes.</p>"
            f'<p><a href="{link}">Reset password</a></p>'
            "<p>Didn't ask for this? Ignore this email.</p>")
    return {"ok": True}      # same answer whether the email exists or not


@router.post("/reset", status_code=204)
async def reset(body: ResetIn):
    pw_hash = await asyncio.to_thread(ph.hash, body.password)
    async with pool.connection() as conn:
        async with conn.transaction():
            row = await _one(
                conn, "select pr.reset_id, pr.user_id from password_resets pr "
                "join users u on u.user_id = pr.user_id "
                "where pr.token_hash = %s and pr.used_at is null "
                "and pr.expires_at > now() and u.account_deleted_at is null "
                "for update of pr, u", (_h(body.token),))
            if not row:
                raise HTTPException(400, "This link is invalid or expired. Ask for a new one.")
            await conn.execute(      # burns this link and any other open ones
                "update password_resets set used_at = now() "
                "where user_id = %s and used_at is null", (row[1],))
            await conn.execute(
                "update users set password_hash = %s where user_id = %s", (pw_hash, row[1]))
            await conn.execute("delete from sessions where user_id = %s", (row[1],))