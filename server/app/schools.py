import asyncio
from dataclasses import dataclass
from typing import Protocol

import psycopg
from psycopg.rows import dict_row

from .codes import hash_code
from .config import settings
from .db import pool
from .school_integrations import (
    _connection_failure,
    load_active_school_integration,
    lookup_external_record,
    mark_school_integration_unavailable,
)
from .school_api import RestApiError, lookup_rest_record


class CodeRejected(Exception):
    """Unknown, used, expired, inactive, or not for the chosen account type."""


class SchoolVerificationUnavailable(Exception):
    """The selected school's verification service cannot currently be reached."""


@dataclass
class StaffRecord:
    ref: str
    full_name: str
    role: str
    department_id: str | None
    department_name: str | None
    school_id: int | None = None


@dataclass
class StudentRecord:
    ref: str
    full_name: str
    school_id: int


class SchoolVerifier(Protocol):
    async def redeem(self, code: str, role: str | None, consume: bool = True, app_conn=None) -> StaffRecord: ...
    async def verify_student(self, student_id: str) -> StudentRecord: ...


_FIND_CODE = """
select c.code_id, s.employee_no, s.full_name, s.role,
       s.department_id, s.department_name
from public.ethiconsortia_demo_staff_codes c
join public.ethiconsortia_demo_staff s on s.staff_id = c.staff_id
where c.code_hash = %s
  and c.used_at is null
  and c.expires_at > now()
  and s.is_active
"""

_FIND_STUDENT = """
select student_no, full_name, enrollment_status
from public.ethiconsortia_demo_students
where student_no = %s
limit 2
"""


def _normalize_demo_staff_role(value: str) -> str:
    role = str(value or "").strip().casefold()
    return {"administrator": "admin", "admin": "admin",
            "professor": "professor", "supervisor": "supervisor"}.get(role, role)


async def _consume_staff_code(app_conn, school_id: int, code: str) -> None:
    """Consume a school code in the app DB while keeping school records read-only."""
    query = (
        "insert into school_staff_code_redemptions(school_id,code_hash) "
        "values (%s,%s) on conflict do nothing returning school_id"
    )
    params = (school_id, hash_code(code))
    if app_conn is not None:
        cur = await app_conn.execute(query, params)
        if not await cur.fetchone():
            raise CodeRejected()
        return
    async with pool.connection() as conn:
        async with conn.transaction():
            cur = await conn.execute(query, params)
            if not await cur.fetchone():
                raise CodeRejected()


class DbSchoolVerifier:
    """Reference/demo school adapter. Its records stay in the separate demo database."""

    def __init__(self, url: str, school_id: int | None = 1):
        self.url = url
        self.school_id = school_id

    async def redeem(self, code: str, role: str | None, consume: bool = True, app_conn=None) -> StaffRecord:
        if not self.url:
            raise SchoolVerificationUnavailable()
        try:
            conn = await psycopg.AsyncConnection.connect(
                self.url, row_factory=dict_row, autocommit=True, prepare_threshold=None)
        except Exception as exc:
            raise SchoolVerificationUnavailable() from exc
        try:
            try:
                async with conn.transaction():
                    cur = await conn.execute(_FIND_CODE, (hash_code(code),))
                    row = await cur.fetchone()
                    if not row:
                        raise CodeRejected()
                    actual_role = _normalize_demo_staff_role(row["role"])
                    if role is not None and actual_role != str(role).strip().casefold():
                        raise CodeRejected()
                    if actual_role not in {"professor", "admin", "supervisor"}:
                        raise CodeRejected()
                    if consume:
                        await _consume_staff_code(app_conn, self.school_id, code)
            except CodeRejected:
                raise
            except Exception as exc:
                raise SchoolVerificationUnavailable() from exc
        finally:
            await conn.close()
        return StaffRecord(str(row["employee_no"]), row["full_name"], actual_role,
                           row["department_id"], row["department_name"], self.school_id)

    async def verify_student(self, student_id: str) -> StudentRecord:
        if not self.url:
            raise SchoolVerificationUnavailable()
        try:
            conn = await psycopg.AsyncConnection.connect(
                self.url, row_factory=dict_row, autocommit=True, prepare_threshold=None)
        except Exception as exc:
            raise SchoolVerificationUnavailable() from exc
        try:
            try:
                cur = await conn.execute(_FIND_STUDENT, (student_id,))
                rows = await cur.fetchall()
            except psycopg.Error as exc:
                raise SchoolVerificationUnavailable() from exc
            if len(rows) != 1 or str(rows[0]["enrollment_status"]).casefold() not in {"active","enrolled"}:
                raise CodeRejected()
            return StudentRecord(str(rows[0]["student_no"]), rows[0]["full_name"], int(self.school_id or 1))
        finally:
            await conn.close()


def _is_eligible_student_status(status, mapping: dict) -> bool:
    """Match one or more configured eligible enrollment statuses (case-insensitive)."""
    configured = mapping.get("eligible_values", mapping.get("eligible_value", ""))
    if isinstance(configured, str):
        candidates = configured.split(",")
    elif isinstance(configured, (list, tuple, set)):
        candidates = configured
    else:
        candidates = []
    eligible = {str(value).strip().casefold() for value in candidates if str(value).strip()}
    return str(status or "").strip().casefold() in eligible


class ExternalDbSchoolVerifier:
    def __init__(self, school_id: int):
        self.school_id = school_id

    async def _lookup(self, record_type: str, value: str):
        try:
            integration = await load_active_school_integration(self.school_id)
        except Exception as exc:
            raise SchoolVerificationUnavailable() from exc
        try:
            row = await asyncio.to_thread(lookup_external_record, integration, record_type, value)
            return row, integration
        except Exception as exc:
            # Keep provider errors out of user-facing responses and mark this service unavailable.
            error_code, _ = _connection_failure(exc)
            try:
                await mark_school_integration_unavailable(self.school_id, error_code)
            except Exception:
                pass
            raise SchoolVerificationUnavailable() from exc

    async def verify_student(self, student_id: str) -> StudentRecord:
        row, integration = await self._lookup("students", student_id)
        mapping = integration["mapping"]["students"]
        if (not row or row.get("ref") is None or not str(row.get("full_name") or "").strip()
                or not _is_eligible_student_status(row.get("status"), mapping)):
            raise CodeRejected()
        return StudentRecord(str(row["ref"]), str(row["full_name"]), self.school_id)

    async def redeem(self, code: str, role: str | None, consume: bool = True, app_conn=None) -> StaffRecord:
        row, integration = await self._lookup("employees", code)
        mapping = integration["mapping"]["employees"]
        if (not row or row.get("ref") is None or not str(row.get("full_name") or "").strip()
                or str(row.get("active")).casefold() != str(mapping["active_value"]).casefold()):
            raise CodeRejected()
        role_value = str(row.get("role") or "").strip()
        role_values = mapping.get("role_values") or {key: mapping.get(key + "_role_value") for key in ("professor", "admin", "supervisor") if mapping.get(key + "_role_value")}
        actual_role = next(
            (app_role for app_role, school_value in role_values.items()
             if str(school_value).casefold() == role_value.casefold()),
            role_value.casefold(),
        )
        if actual_role not in {"professor", "admin", "supervisor"}:
            raise CodeRejected()
        if role is not None and actual_role != role:
            raise CodeRejected()
        if consume:
            await _consume_staff_code(app_conn, self.school_id, code)
        return StaffRecord(
            str(row["ref"]), str(row["full_name"]), actual_role,
            str(row["department_id"]) if row.get("department_id") is not None else None,
            str(row["department_name"]) if row.get("department_name") is not None else None,
            self.school_id,
        )


class RestApiSchoolVerifier:
    """Configurable REST/JSON school identity verifier."""

    def __init__(self, school_id: int):
        self.school_id = school_id

    async def _lookup(self, record_type: str, identifier: str):
        try:
            integration = await load_active_school_integration(self.school_id)
            if integration.get("connection_method") != "api":
                raise SchoolVerificationUnavailable()
            row = await asyncio.to_thread(lookup_rest_record, integration, record_type, identifier)
            return row, integration
        except SchoolVerificationUnavailable:
            raise
        except RestApiError as exc:
            try:
                await mark_school_integration_unavailable(self.school_id, exc.code)
            except Exception:
                pass
            raise SchoolVerificationUnavailable() from exc
        except Exception as exc:
            try:
                await mark_school_integration_unavailable(self.school_id, "api_unavailable")
            except Exception:
                pass
            raise SchoolVerificationUnavailable() from exc

    async def verify_student(self, student_id: str) -> StudentRecord:
        row, integration = await self._lookup("students", student_id)
        mapping = integration["mapping"]["students"]
        if (not row or row.get("ref") is None or not str(row.get("full_name") or "").strip()
                or not _is_eligible_student_status(row.get("status"), mapping)):
            raise CodeRejected()
        return StudentRecord(str(row["ref"]), str(row["full_name"]), self.school_id)

    async def redeem(self, code: str, role: str | None, consume: bool = True, app_conn=None) -> StaffRecord:
        row, integration = await self._lookup("employees", code)
        mapping = integration["mapping"]["employees"]
        if (not row or row.get("ref") is None or not str(row.get("full_name") or "").strip()
                or str(row.get("active")).casefold() != str(mapping["active_value"]).casefold()):
            raise CodeRejected()
        school_role = str(row.get("role") or "").strip()
        role_values = mapping.get("role_values") or {
            key: mapping.get(key + "_role_value")
            for key in ("professor", "admin", "supervisor")
            if mapping.get(key + "_role_value")
        }
        actual_role = next(
            (app_role for app_role, school_value in role_values.items()
             if str(school_value).casefold() == school_role.casefold()),
            school_role.casefold(),
        )
        if actual_role not in {"professor", "admin", "supervisor"}:
            raise CodeRejected()
        if role is not None and actual_role != str(role).strip().casefold():
            raise CodeRejected()
        return StaffRecord(
            str(row["ref"]), str(row["full_name"]), actual_role,
            str(row["department_id"]) if row.get("department_id") is not None else None,
            str(row["department_name"]) if row.get("department_name") is not None else None,
            self.school_id,
        )


async def get_verifier_for_school(school_id: int) -> SchoolVerifier:
    async with pool.connection() as conn:
        cur = await conn.execute(
            "select s.adapter,s.is_active,s.support_revoked_at,i.health_status,"
            "coalesce(i.health_checked_at > now()-interval '60 seconds',false) "
            "from schools s "
            "join school_registration_requests r on r.school_id=s.school_id "
            "join school_integrations i on i.registration_id=r.registration_id "
            "where s.school_id=%s and r.status='approved' and r.deleted_at is null "
            "and i.status='active' and i.last_test_status='success' and i.schema_mapping is not null "
            "order by i.updated_at desc limit 1", (school_id,))
        row = await cur.fetchone()
    if not row or not row[1] or row[2] is not None:
        raise SchoolVerificationUnavailable()
    if row[3] == "unhealthy" and row[4]:
        raise SchoolVerificationUnavailable()
    if row[3] != "healthy" or not row[4]:
        from .school_integrations import check_school_integration_health
        if not await check_school_integration_health(school_id):
            raise SchoolVerificationUnavailable()
    if row[0] == "demo_db":
        raise SchoolVerificationUnavailable()
    if row[0] == "external_db":
        return ExternalDbSchoolVerifier(school_id)
    if row[0] == "rest_api":
        return RestApiSchoolVerifier(school_id)
    raise SchoolVerificationUnavailable()


def get_verifier(adapter: str, school_id: int | None = 1) -> SchoolVerifier:
    if adapter == "demo_db":
        return DbSchoolVerifier(settings.demo_school_database_url, school_id)
    raise ValueError(f"Unknown school adapter: {adapter}")
