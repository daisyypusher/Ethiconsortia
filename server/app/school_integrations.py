import asyncio
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import ssl
import tempfile

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, HTTPException
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import MetaData, Table, create_engine, func, inspect, select, text
from sqlalchemy.engine import URL

from .codes import hash_code
from .config import settings
from .db import pool
from .school_api import RestApiError, decrypt_api_credentials, encrypt_api_credentials, test_api_connection, validate_api_base_url
from urllib.parse import urlsplit

router = APIRouter(prefix="/api/school-integrations", tags=["school integrations"])
IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]{0,62}$")
ENGINES = {"postgresql", "mysql", "sqlserver", "oracle"}


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def _fetch_tuple(conn, query: str, params=()):
    """Fetch one positional row regardless of the pool's default row factory."""
    async with conn.cursor(row_factory=tuple_row) as cursor:
        await cursor.execute(query, params)
        return await cursor.fetchone()


def _fernet() -> Fernet:
    key = settings.school_integration_encryption_key.strip()
    if not key:
        raise HTTPException(503, "School integration storage is not configured yet. Ask the platform team to finish the secure setup.")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise HTTPException(503, "School integration storage is unavailable. The platform encryption key is invalid.")


async def issue_setup_access(conn, registration_id: int) -> str:
    token = secrets.token_urlsafe(48)
    await conn.execute(
        "insert into school_integration_setup_access(registration_id, token_hash, expires_at) "
        "values (%s,%s,now()+interval '14 days') "
        "on conflict (registration_id) do update set token_hash=excluded.token_hash, "
        "expires_at=excluded.expires_at, revoked_at=null, created_at=now(), last_used_at=null",
        (registration_id, _hash(token)),
    )
    return token


async def _authorized_setup(conn, token: str, lock: bool = False):
    if not token or len(token) < 40 or len(token) > 160:
        raise HTTPException(401, "This school setup link is invalid or expired.")
    suffix = " for update" if lock else ""
    result = await _fetch_tuple(
        conn,
        "select a.registration_id, r.school_id, r.school_name, r.contact_email, r.status "
        "from school_integration_setup_access a "
        "join school_registration_requests r using(registration_id) "
        "join schools s on s.school_id=r.school_id "
        "where a.token_hash=%s and a.revoked_at is null and a.expires_at>now() "
        "and r.deleted_at is null and s.support_revoked_at is null" + suffix,
        (_hash(token),),
    )
    if not result or result[4] != "approved" or result[1] is None:
        raise HTTPException(401, "This school setup link is invalid, expired, or no longer available.")
    await conn.execute(
        "update school_integration_setup_access set last_used_at=now() where registration_id=%s",
        (result[0],),
    )
    return result


def _validate_public_host(host: str) -> None:
    value = host.strip().rstrip(".")
    if not value or len(value) > 253 or value.lower() in {"localhost", "localhost.localdomain"}:
        raise ValueError("Use a publicly reachable database hostname. Private school networks are not available through direct connection.")
    try:
        addresses = [ipaddress.ip_address(value.strip("[]"))]
    except ValueError:
        try:
            addresses = [ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(value, None, type=socket.SOCK_STREAM)]
        except (OSError, ValueError):
            raise ValueError("The database hostname could not be resolved.")
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("Direct connections to private or reserved network addresses are blocked for security.")



def _write_sslrootcert(certificate: str) -> str:
    """Write a supplied CA PEM to a private temporary file for libpq."""
    handle = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".crt", delete=False)
    try:
        handle.write(certificate)
        handle.flush()
        path = handle.name
    finally:
        handle.close()
    os.chmod(path, 0o600)
    return path


def _engine_url(engine: str, host: str, port: int, database: str, username: str, password: str, sslrootcert: str = ""):
    if engine == "postgresql":
        query = {"sslmode": "verify-full" if sslrootcert else "require"}
        if sslrootcert:
            query["sslrootcert"] = sslrootcert
        return URL.create(
            "postgresql+psycopg", username=username, password=password, host=host,
            port=port, database=database, query=query,
        ), {"connect_timeout": 8}
    if engine == "mysql":
        return URL.create(
            "mysql+pymysql", username=username, password=password, host=host,
            port=port, database=database, query={"charset": "utf8mb4"},
        ), {"connect_timeout": 8, "ssl": ssl.create_default_context()}
    if engine == "sqlserver":
        return URL.create(
            "mssql+pymssql", username=username, password=password, host=host,
            port=port, database=database,
        ), {"login_timeout": 8, "timeout": 8, "encryption": True}
    if engine == "oracle":
        dsn = (
            "(DESCRIPTION=(ADDRESS=(PROTOCOL=TCPS)"
            f"(HOST={host})(PORT={port}))"
            f"(CONNECT_DATA=(SERVICE_NAME={database})))"
        )
        return URL.create("oracle+oracledb", username=username, password=password, query={"dsn": dsn}), {
            "tcp_connect_timeout": 8, "ssl_server_dn_match": True
        }
    raise ValueError("This database engine is not supported for direct connections.")


def _validate_postgres_read_only_role(conn) -> None:
    row = conn.execute(text(
        "select r.rolsuper, r.rolcreaterole, r.rolcreatedb, r.rolreplication, "
        "r.rolbypassrls, current_setting('default_transaction_read_only') = 'on', "
        "current_setting('transaction_read_only') = 'on', "
        "pg_has_role(current_user, 'pg_write_all_data', 'member') "
        "from pg_roles r where r.rolname = current_user"
    )).one()
    privilege_result = conn.execute(text(
        "select "
        "exists (select 1 from pg_tables t where t.schemaname not in ('pg_catalog','information_schema') "
        "and case when has_schema_privilege(current_user, t.schemaname, 'USAGE') then ("
        "has_table_privilege(current_user, format('%I.%I', t.schemaname, t.tablename), 'INSERT') "
        "or has_table_privilege(current_user, format('%I.%I', t.schemaname, t.tablename), 'UPDATE') "
        "or has_table_privilege(current_user, format('%I.%I', t.schemaname, t.tablename), 'DELETE') "
        "or has_table_privilege(current_user, format('%I.%I', t.schemaname, t.tablename), 'TRUNCATE')) "
        "else false end) "
        "as table_write, "
        "exists (select 1 from pg_sequences q where q.schemaname not in ('pg_catalog','information_schema') "
        "and case when has_schema_privilege(current_user, q.schemaname, 'USAGE') "
        "then has_sequence_privilege(current_user, format('%I.%I', q.schemaname, q.sequencename), 'UPDATE') "
        "else false end) "
        "as sequence_write, "
        "exists (select 1 from pg_namespace n where n.nspname not in ('pg_catalog','information_schema') "
        "and has_schema_privilege(current_user, n.oid, 'CREATE')) as schema_create, "
        "has_database_privilege(current_user, current_database(), 'CREATE') as database_create"
    )).one()
    problems = []
    if not row:
        problems.append("role lookup failed")
    else:
        if any(row[:5]):
            problems.append("elevated role attributes")
        if not row[5] or not row[6]:
            problems.append("read-only transaction defaults are not enabled")
        if row[7]:
            problems.append("pg_write_all_data membership")
    if privilege_result[0]:
        problems.append("INSERT/UPDATE/DELETE/TRUNCATE on a table")
    if privilege_result[1]:
        problems.append("UPDATE on a sequence")
    if privilege_result[2]:
        problems.append("CREATE on a schema")
    if privilege_result[3]:
        problems.append("CREATE on the database")
    if problems:
        raise ValueError(
            "Read-only account check failed: " + "; ".join(problems) +
            ". Remove only the listed privileges, then retry."
        )


def _test_database(config: dict, username: str, password: str):
    engine_name = config["database_engine"]
    _validate_public_host(config["host"])
    schema = config.get("schema_name") or (
        "public" if engine_name == "postgresql" else "dbo" if engine_name == "sqlserver" else ""
    )
    sslrootcert_path = _write_sslrootcert(config["sslrootcert"]) if engine_name == "postgresql" and config.get("sslrootcert") else ""
    url, connect_args = _engine_url(
        engine_name, config["host"], int(config["port"]),
        config["database_name"], username, password, sslrootcert_path,
    )
    engine = create_engine(
        url, pool_pre_ping=True, pool_size=1, max_overflow=0,
        pool_timeout=8, connect_args=connect_args,
    )
    try:
        with engine.connect() as conn:
            with conn.begin():
                if engine_name == "postgresql":
                    conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                    _validate_postgres_read_only_role(conn)
                if engine_name == "sqlserver":
                    version = conn.execute(text("select @@version")).scalar_one_or_none()
                elif engine_name == "oracle":
                    version = conn.execute(text("select 1 from dual")).scalar_one_or_none()
                else:
                    version = conn.execute(text("select version()")).scalar_one_or_none()
                inspector = inspect(conn)
                schemas = inspector.get_schema_names()
                selected_schema = schema or (schemas[0] if schemas else None)
                tables = inspector.get_table_names(schema=selected_schema) if selected_schema else inspector.get_table_names()
                table_data = []
                for table in tables[:100]:
                    if engine_name == "postgresql":
                        qualified_name = f"{selected_schema}.{table}"
                        can_select = conn.execute(
                            text("select has_table_privilege(current_user, :table_name, 'SELECT')"),
                            {"table_name": qualified_name},
                        ).scalar_one()
                        if not can_select:
                            continue
                    columns = inspector.get_columns(table, schema=selected_schema)
                    table_data.append({
                        "name": table,
                        "columns": [{"name": c["name"], "type": str(c["type"])} for c in columns[:100]],
                    })
                return {
                    "database_version": str(version or "Connected"),
                    "schemas": [str(item) for item in schemas[:100]],
                    "tables": table_data,
                    "selected_schema": selected_schema,
                    "read_only_verified": engine_name == "postgresql",
                }
    finally:
        engine.dispose()
        if sslrootcert_path:
            try:
                os.unlink(sslrootcert_path)
            except FileNotFoundError:
                pass


class SetupTokenIn(BaseModel):
    token: str = Field(min_length=40, max_length=160)


class DatabaseSetupIn(SetupTokenIn):
    database_engine: str
    host: str = Field(min_length=1, max_length=253)
    port: int = Field(ge=1, le=65535)
    database_name: str = Field(min_length=1, max_length=128)
    schema_name: str = Field(default="", max_length=128)
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=2048)
    sslrootcert: str = Field(default="", max_length=20000)
    read_only_confirmed: bool

    @field_validator("database_engine")
    @classmethod
    def engine_supported(cls, value):
        value = value.strip().lower()
        if value not in ENGINES:
            raise ValueError("Direct connections currently support PostgreSQL, MySQL/MariaDB, Microsoft SQL Server, and Oracle. Other catalog engines need a connector.")
        return value

    @field_validator("host", "database_name", "schema_name", "username", mode="before")
    @classmethod
    def trim_values(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("sslrootcert")
    @classmethod
    def validate_ssl_root_certificate(cls, value):
        value = value.strip()
        if value and ("-----BEGIN CERTIFICATE-----" not in value or "-----END CERTIFICATE-----" not in value):
            raise ValueError("Paste the complete PEM-encoded root CA certificate, including its BEGIN and END lines.")
        return value


class ApiSetupIn(SetupTokenIn):
    api_base_url: str = Field(min_length=9, max_length=500)
    auth_type: str
    credential: str = Field(min_length=1, max_length=4096)
    project_api_key: str = Field(default="", max_length=4096)
    api_key_header: str = Field(default="X-API-Key", min_length=1, max_length=80)
    read_only_confirmed: bool
    students_endpoint: str = Field(min_length=2, max_length=512)
    employees_endpoint: str = Field(min_length=2, max_length=512)
    students_method: str = "POST"
    employees_method: str = "POST"
    students_request_parameter: str = Field(default="identifier", min_length=1, max_length=160)
    employees_request_parameter: str = Field(default="identifier", min_length=1, max_length=160)

    @field_validator("api_base_url")
    @classmethod
    def validate_base_url(cls, value):
        return validate_api_base_url(value)

    @field_validator("auth_type")
    @classmethod
    def validate_auth_type(cls, value):
        value = value.strip().lower()
        if value not in {"bearer", "api_key"}:
            raise ValueError("Choose Bearer token or API key authentication.")
        return value

    @field_validator("credential")
    @classmethod
    def validate_credential(cls, value):
        if (not value or value != value.strip()
                or any(char.isspace() or ord(char) < 32 or ord(char) > 126 for char in value)):
            raise ValueError("Use a printable ASCII Bearer token or API key without whitespace or control characters.")
        return value

    @field_validator("project_api_key")
    @classmethod
    def validate_project_api_key(cls, value):
        if value and (value != value.strip()
                or any(char.isspace() or ord(char) < 32 or ord(char) > 126 for char in value)):
            raise ValueError("Use a printable ASCII Supabase project API key without whitespace or control characters.")
        return value

    @field_validator("api_key_header")
    @classmethod
    def validate_api_key_header(cls, value):
        value = value.strip()
        if (not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]{0,78}", value)
                or value.lower() in {"host", "content-length", "transfer-encoding", "connection",
                                      "cookie", "set-cookie", "proxy-authorization", "proxy-connection",
                                      "authorization", "apikey", "content-type", "accept", "user-agent"}):
            raise ValueError("Enter a valid custom HTTP header name for the API key.")
        return value

    @field_validator("students_endpoint", "employees_endpoint")
    @classmethod
    def validate_endpoint_path(cls, value):
        if (not value.startswith("/") or value.startswith("//") or "://" in value
                or "?" in value or "#" in value or ".." in value.split("/") or len(value) > 512):
            raise ValueError("Endpoints must be relative HTTPS paths beginning with /.")
        return value

    @field_validator("students_method", "employees_method")
    @classmethod
    def validate_method(cls, value):
        value = value.strip().upper()
        if value not in {"GET", "POST"}:
            raise ValueError("Use GET or POST for school identity verification.")
        return value

    @field_validator("students_request_parameter", "employees_request_parameter")
    @classmethod
    def validate_request_parameter(cls, value):
        value = value.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z_][A-Za-z0-9_-]*)*", value) or len(value) > 160:
            raise ValueError("Use a simple or dotted JSON property path, such as identifier or query.studentId.")
        return value


class MappingIn(SetupTokenIn):
    mapping: dict

    @field_validator("mapping")
    @classmethod
    def validate_mapping(cls, value):
        if value.get("adapter") == "rest_json":
            required_paths = {
                "students": ("id_path", "full_name_path", "status_path", "eligible_value"),
                "employees": ("id_path", "full_name_path", "role_path", "active_path", "active_value"),
            }
            for group, required in required_paths.items():
                item = value.get(group)
                if not isinstance(item, dict):
                    raise ValueError("Map both student and employee JSON responses.")
                for key in ("identifier_label", "identifier_placeholder"):
                    display_value = item.get(key)
                    if not isinstance(display_value, str) or not display_value.strip() or len(display_value.strip()) > 80:
                        raise ValueError("Set a non-empty school-specific identifier label and placeholder (80 characters maximum).")
                for key in required:
                    field_value = item.get(key)
                    if not isinstance(field_value, str) or not field_value.strip():
                        raise ValueError("Complete every required JSON response path and eligibility value.")
                for key in ("record_path", "id_path", "full_name_path", "status_path", "role_path",
                            "active_path", "department_id_path", "department_name_path"):
                    path = item.get(key)
                    if path and (not isinstance(path, str) or len(path) > 160
                                 or (path != "$" and not re.fullmatch(r"(?:\$\.)?(?:[A-Za-z_][A-Za-z0-9_-]*|\[\d+\])(?:\.?(?:[A-Za-z_][A-Za-z0-9_-]*|\[\d+\]))*", path))):
                        raise ValueError("Use simple JSON paths such as data.student.id or data.items[0].id.")
            return value
        for group in ("students", "employees"):
            item = value.get(group)
            if not isinstance(item, dict):
                raise ValueError("Map both student and employee records.")
            if group == "students":
                required = ("table", "id_column", "name_column", "status_column", "eligible_value")
            else:
                required = ("table", "id_column", "name_column", "role_column", "active_column", "active_value")
                required += (
                    ("access_code_staff_id_column", "access_code_column")
                    if item.get("access_code_table")
                    else ("access_code_column",)
                )
            for key in required:
                if not isinstance(item.get(key), str) or not item[key].strip():
                    raise ValueError("Each record mapping needs its required table and column fields.")
            for key in ("identifier_label", "identifier_placeholder"):
                display_value = item.get(key)
                if not isinstance(display_value, str) or not display_value.strip() or len(display_value.strip()) > 80:
                    raise ValueError("Set a non-empty school-specific identifier label and placeholder (80 characters maximum) for students and employees.")
            table_fields = ("table", "access_code_table") if group == "employees" else ("table",)
            for key in table_fields:
                table_name = item.get(key)
                if table_name is None and key == "access_code_table":
                    continue
                if not isinstance(table_name, str):
                    raise ValueError("Table names must be simple schema and table identifiers.")
                parts = table_name.split(".")
                if len(parts) > 2 or any(not IDENTIFIER_RE.fullmatch(part) for part in parts):
                    raise ValueError("Table names must use simple schema and table identifiers.")
            for key, column in item.items():
                if key.endswith("_column") and column and not IDENTIFIER_RE.fullmatch(str(column)):
                    raise ValueError("Column names must be simple database identifiers.")
        return value


@router.post("/setup/preview")
async def setup_preview(body: SetupTokenIn):
    async with pool.connection() as conn:
        access = await _authorized_setup(conn, body.token)
        integration = await _fetch_tuple(
            conn,
            "select connection_method,database_engine,host,port,database_name,schema_name,status,last_test_status,"
            "last_tested_at,schema_mapping,api_config from school_integrations where registration_id=%s",
            (access[0],),
        )
    return {
        "school_name": access[2], "contact_email": access[3], "application_status": access[4],
        "integration": ({
            "connection_method": integration[0], "database_engine": integration[1], "host": integration[2],
            "port": integration[3], "database_name": integration[4], "schema_name": integration[5],
            "status": integration[6], "last_test_status": integration[7], "last_tested_at": integration[8],
            "schema_mapping": integration[9], "api_config": integration[10],
        } if integration else None),
    }


@router.put("/setup/database")
async def save_database_setup(body: DatabaseSetupIn):
    if not body.read_only_confirmed:
        raise HTTPException(400, "Use a dedicated read-only database account for school verification.")
    try:
        await asyncio.to_thread(_validate_public_host, body.host)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    encrypted = _fernet().encrypt(("v2:" + json.dumps({"username": body.username, "password": body.password, "sslrootcert": body.sslrootcert})).encode("utf-8")).decode("ascii")
    async with pool.connection() as conn:
        async with conn.transaction():
            access = await _authorized_setup(conn, body.token, lock=True)
            await conn.execute(
                "insert into school_integrations(registration_id,school_id,connection_method,database_engine,"
                "host,port,database_name,schema_name,credentials_ciphertext,read_only_confirmed,status,"
                "last_test_status,updated_at) values (%s,%s,'database',%s,%s,%s,%s,%s,%s,true,'draft','not_tested',now()) "
                "on conflict (registration_id) do update set school_id=excluded.school_id,connection_method='database',"
                "database_engine=excluded.database_engine,host=excluded.host,port=excluded.port,"
                "database_name=excluded.database_name,schema_name=excluded.schema_name,"
                "credentials_ciphertext=excluded.credentials_ciphertext,read_only_confirmed=true,"
                "status='draft',last_test_status='not_tested',last_error_code=null,updated_at=now()",
                (access[0],access[1],body.database_engine,body.host,body.port,body.database_name,
                 body.schema_name,encrypted),
            )
    return {"ok": True, "message": "Connection details saved securely. Test the connection next."}


@router.post("/setup/test")
async def test_saved_connection(body: SetupTokenIn):
    async with pool.connection() as conn:
        access = await _authorized_setup(conn, body.token)
        integration = await _fetch_tuple(
            conn,
            "select database_engine,host,port,database_name,schema_name,credentials_ciphertext "
            "from school_integrations where registration_id=%s", (access[0],),
        )
    if not integration:
        raise HTTPException(409, "Save the database connection details first.")
    try:
        username, password, sslrootcert = _decrypt_connection_credentials(integration[5])
        result = await asyncio.to_thread(
            _test_database,
            {"database_engine": integration[0], "host": integration[1], "port": integration[2],
             "database_name": integration[3], "schema_name": integration[4], "sslrootcert": sslrootcert},
            username, password,
        )
    except HTTPException:
        raise
    except (InvalidToken, ValueError):
        raise HTTPException(503, "Saved connection credentials could not be decrypted. Ask the platform team to check secure storage.")
    except Exception as exc:
        code, message = _connection_failure(exc)
        async with pool.connection() as conn:
            await conn.execute(
                "update school_integrations set status='failed',last_test_status='failed',"
                "last_error_code=%s,last_tested_at=now(),updated_at=now() where registration_id=%s",
                (code, access[0]),
            )
        raise HTTPException(400, message)
    async with pool.connection() as conn:
        await conn.execute(
            "update school_integrations set status='tested',last_test_status='success',"
            "last_error_code=null,last_tested_at=now(),updated_at=now() where registration_id=%s",
            (access[0],),
        )
    return {"ok": True, **result}


@router.put("/setup/api")
async def save_api_setup(body: ApiSetupIn):
    if not body.read_only_confirmed:
        raise HTTPException(400, "Both school API endpoints must be read-only identity lookups.")
    api_host = (urlsplit(body.api_base_url).hostname or "").lower()
    if api_host.endswith(".supabase.co") and not body.project_api_key:
        raise HTTPException(400, "Enter the Supabase project API key. It is sent separately in the apikey header.")
    api_config = {
        "students": {
            "endpoint": body.students_endpoint, "method": body.students_method,
            "request_parameter": body.students_request_parameter,
        },
        "employees": {
            "endpoint": body.employees_endpoint, "method": body.employees_method,
            "request_parameter": body.employees_request_parameter,
        },
    }
    api_config["auth_type"] = body.auth_type
    api_config["api_key_header"] = body.api_key_header
    try:
        encrypted = encrypt_api_credentials(body.auth_type, body.credential, body.api_key_header, body.project_api_key)
    except RestApiError as exc:
        raise HTTPException(503, str(exc))
    async with pool.connection() as conn:
        async with conn.transaction():
            access = await _authorized_setup(conn, body.token, lock=True)
            await conn.execute(
                "insert into school_integrations(registration_id,school_id,connection_method,database_engine,"
                "host,port,database_name,schema_name,credentials_ciphertext,read_only_confirmed,api_config,"
                "status,last_test_status,last_error_code,schema_mapping,updated_at) "
                "values (%s,%s,'api','other',%s,443,'rest_json','',%s,true,%s,'draft','not_tested',null,null,now()) "
                "on conflict (registration_id) do update set school_id=excluded.school_id,connection_method='api',"
                "database_engine='other',host=excluded.host,port=443,database_name='rest_json',schema_name='',"
                "credentials_ciphertext=excluded.credentials_ciphertext,read_only_confirmed=true,"
                "api_config=excluded.api_config,schema_mapping=null,status='draft',last_test_status='not_tested',"
                "last_tested_at=null,last_error_code=null,updated_at=now()",
                (access[0], access[1], body.api_base_url, encrypted, Jsonb(api_config)),
            )
    return {"ok": True, "message": "REST API settings saved securely. Test both endpoints next."}


@router.post("/setup/api/test")
async def test_saved_api_connection(body: SetupTokenIn):
    async with pool.connection() as conn:
        access = await _authorized_setup(conn, body.token)
        integration = await _fetch_tuple(
            conn,
            "select connection_method,host,api_config,credentials_ciphertext "
            "from school_integrations where registration_id=%s",
            (access[0],),
        )
    if not integration or integration[0] != "api" or not integration[2]:
        raise HTTPException(409, "Save the REST API settings first.")
    try:
        credentials = decrypt_api_credentials(integration[3])
        result = await asyncio.to_thread(
            test_api_connection, integration[1], integration[2], credentials,
        )
    except RestApiError as exc:
        async with pool.connection() as conn:
            await conn.execute(
                "update school_integrations set status='failed',last_test_status='failed',"
                "last_error_code=%s,last_tested_at=now(),updated_at=now() where registration_id=%s",
                (exc.code, access[0]),
            )
        raise HTTPException(400, str(exc))
    except Exception:
        async with pool.connection() as conn:
            await conn.execute(
                "update school_integrations set status='failed',last_test_status='failed',"
                "last_error_code='api_unavailable',last_tested_at=now(),updated_at=now() where registration_id=%s",
                (access[0],),
            )
        raise HTTPException(400, "The school API connection test failed. Check the HTTPS endpoints, authentication, and JSON responses.")
    async with pool.connection() as conn:
        await conn.execute(
            "update school_integrations set status='tested',last_test_status='success',"
            "last_error_code=null,last_tested_at=now(),updated_at=now() where registration_id=%s",
            (access[0],),
        )
    return {"ok": True, **result}


@router.put("/setup/mapping")
async def save_schema_mapping(body: MappingIn):
    async with pool.connection() as conn:
        async with conn.transaction():
            access = await _authorized_setup(conn, body.token, lock=True)
            integration = await _fetch_tuple(
                conn,
                "select status,last_test_status from school_integrations where registration_id=%s for update",
                (access[0],),
            )
            if not integration or integration[1] != "success":
                raise HTTPException(409, "Test the database connection successfully before mapping records.")
            await conn.execute(
                "update school_integrations set schema_mapping=%s,status='draft',updated_at=now() "
                "where registration_id=%s", (Jsonb(body.mapping), access[0]),
            )
    return {"ok": True, "message": "Record mapping saved. Submit it for platform review when ready."}


@router.post("/setup/submit")
async def submit_integration(body: SetupTokenIn):
    async with pool.connection() as conn:
        async with conn.transaction():
            access = await _authorized_setup(conn, body.token, lock=True)
            integration = await _fetch_tuple(
                conn,
                "select last_test_status,read_only_confirmed,schema_mapping from school_integrations "
                "where registration_id=%s for update", (access[0],),
            )
            if not integration or integration[0] != "success" or not integration[1] or not integration[2]:
                raise HTTPException(409, "Complete the connection test and map student and employee records first.")
            await conn.execute(
                "update school_integrations set status='pending_review',updated_at=now() where registration_id=%s",
                (access[0],),
            )
    return {"ok": True, "message": "Your integration setup is ready for platform review. Identity verification remains inactive until the activation step is completed."}


def _decrypt_connection_credentials(ciphertext: str) -> tuple[str, str, str]:
    try:
        clear = _fernet().decrypt(ciphertext.encode("ascii")).decode("utf-8")
        if clear.startswith("v2:"):
            data = json.loads(clear[3:])
            return data["username"], data["password"], data.get("sslrootcert", "")
        username, password = clear.split("\n", 1)
        return username, password, ""
    except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError, ValueError, KeyError, TypeError):
        raise HTTPException(503, "The school's encrypted connection could not be opened.")


def _decrypt_credentials(ciphertext: str) -> tuple[str, str]:
    username, password, _ = _decrypt_connection_credentials(ciphertext)
    return username, password


def _connection_failure(exc: Exception) -> tuple[str, str]:
    """Classify database failures into safe, actionable messages."""
    chain, current, seen = [], exc, set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        chain.append(current)
        current = current.__cause__ or current.__context__ or getattr(current, "orig", None)
    detail = " ".join(str(item).lower() for item in chain)
    sqlstate = next((getattr(item, "sqlstate", None) or getattr(item, "pgcode", None) for item in chain if getattr(item, "sqlstate", None) or getattr(item, "pgcode", None)), None)
    if isinstance(exc, ValueError) and ("read-only" in str(exc).lower() or "read only" in str(exc).lower()):
        return "read_only_permissions", str(exc)
    if isinstance(exc, ValueError) and "could not be resolved" in str(exc).lower():
        return "hostname_unresolved", "The database hostname could not be resolved. Copy the complete hostname from the provider's Connect panel; do not construct it manually."
    if isinstance(exc, ValueError) and ("private or reserved" in str(exc).lower() or "publicly reachable" in str(exc).lower()):
        return "network_unreachable", "This database host is private or reserved and cannot be reached from the hosted application. Use a publicly reachable provider endpoint or an approved network connector."
    if sqlstate in {"28P01", "28000"} or "password authentication failed" in detail or "authentication failed" in detail:
        return "authentication_failed", "The database rejected the username or password. For Supabase Session Pooler, custom roles use role-name.project-ref; copy the exact username from Connect."
    if sqlstate == "3D000" or "database does not exist" in detail:
        return "database_not_found", "The database name was not found. For Supabase, the default database is usually postgres; copy the database name from Connect."
    if sqlstate == "42501" or "permission denied" in detail or "insufficient privilege" in detail:
        return "insufficient_permissions", "The login connected, but lacks permission to inspect the selected schema or read its tables. Grant CONNECT, schema USAGE, and SELECT only on the required tables."
    if any(word in detail for word in ("certificate verify failed", "certificate_unknown", "unknown ca", "root certificate", "certificate file", "ssl error", "tlsv")):
        return "tls_certificate_error", "TLS certificate verification failed. Paste the complete provider root CA PEM, or leave it blank to require encrypted TLS without certificate verification."
    if any(word in detail for word in ("timeout", "timed out", "connect_timeout")):
        return "connection_timeout", "The database host did not respond before timeout. Check the exact host, port, and outbound database access from the school network."
    if any(word in detail for word in ("could not translate host", "name or service not known", "temporary failure in name resolution", "getaddrinfo failed")):
        return "hostname_unresolved", "The database hostname could not be resolved. Copy the complete hostname from the provider's Connect panel; do not construct it manually."
    if any(word in detail for word in ("connection refused", "network is unreachable", "no route to host")):
        return "network_unreachable", "The database endpoint refused or could not be reached. Verify the exact host, port, network access rules, and database availability."
    return "connection_failed", "The database connection could not be completed. Recheck the exact host, port, database, credentials, and TLS settings. Contact the platform team with error code connection_failed."


async def mark_school_integration_unavailable(school_id: int, error_code: str = "connection_failed") -> None:
    """Record a transient health failure without revoking verified activation."""
    async with pool.connection() as conn:
        await conn.execute(
            "update school_integrations set health_status='unhealthy',health_checked_at=now(),"
            "health_error_code=%s where school_id=%s and status='active'",
            (error_code, school_id),
        )


def _ping_school_database(integration: dict) -> None:
    _validate_public_host(integration["host"])
    sslrootcert_path = (
        _write_sslrootcert(integration["sslrootcert"])
        if integration["database_engine"] == "postgresql" and integration.get("sslrootcert") else ""
    )
    url, connect_args = _engine_url(
        integration["database_engine"], integration["host"], int(integration["port"]),
        integration["database_name"], integration["username"], integration["password"], sslrootcert_path,
    )
    engine = create_engine(
        url, pool_pre_ping=True, pool_size=1, max_overflow=0, pool_timeout=8,
        connect_args=connect_args,
    )
    try:
        with engine.connect() as conn:
            with conn.begin():
                if integration["database_engine"] == "postgresql":
                    conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                query = "select 1 from dual" if integration["database_engine"] == "oracle" else "select 1"
                conn.exec_driver_sql(query).scalar_one()
    finally:
        engine.dispose()
        if sslrootcert_path:
            try:
                os.unlink(sslrootcert_path)
            except FileNotFoundError:
                pass


async def load_active_school_integration(school_id: int, include_revoked: bool = False) -> dict:
    async with pool.connection() as conn:
        row = await _fetch_tuple(
            conn,
            "select i.connection_method,i.database_engine,i.host,i.port,i.database_name,i.schema_name,"
            "i.credentials_ciphertext,i.schema_mapping,i.api_config "
            "from school_integrations i join schools s using(school_id) "
            "join school_registration_requests r using(registration_id) "
            "where i.school_id=%s and i.status='active' and s.is_active=true "
            "and r.status='approved' and r.deleted_at is null "
            "and (s.support_revoked_at is null or %s) order by i.updated_at desc limit 1",
            (school_id, include_revoked),
        )
    if not row or not row[7]:
        raise HTTPException(404, "This school's identity integration is not active.")
    if row[0] == "api":
        credentials = decrypt_api_credentials(row[6])
        return {
            "school_id": school_id, "connection_method": "api", "host": row[2],
            "mapping": row[7], "api_config": row[8], "credentials": credentials,
        }
    username, password, sslrootcert = _decrypt_connection_credentials(row[6])
    return {
        "school_id": school_id, "connection_method": "database",
        "database_engine": row[1], "host": row[2], "port": row[3],
        "database_name": row[4], "schema_name": row[5],
        "username": username, "password": password, "sslrootcert": sslrootcert,
        "mapping": row[7],
    }


async def check_school_integration_health(school_id: int, include_revoked: bool = False) -> bool:
    """Run a bounded live check; failures affect signup availability, not activation."""
    try:
        integration = await load_active_school_integration(school_id, include_revoked=include_revoked)
        if integration["connection_method"] == "api":
            await asyncio.to_thread(
                test_api_connection, integration["host"], integration["api_config"], integration["credentials"]
            )
        else:
            await asyncio.to_thread(_ping_school_database, integration)
    except Exception as exc:
        error_code = getattr(exc, "code", None)
        if not error_code:
            error_code, _ = _connection_failure(exc)
        async with pool.connection() as conn:
            await conn.execute(
                "update school_integrations set health_status='unhealthy',health_checked_at=now(),"
                "health_error_code=%s where school_id=%s and status='active'",
                (error_code, school_id),
            )
        return False
    async with pool.connection() as conn:
        await conn.execute(
            "update school_integrations set health_status='healthy',health_checked_at=now(),"
            "health_error_code=null where school_id=%s and status='active'",
            (school_id,),
        )
    return True


def lookup_external_record(integration: dict, record_type: str, lookup_value: str):
    if record_type not in {"students", "employees"}:
        raise ValueError("Unsupported identity record type.")
    mapping = integration["mapping"][record_type]
    _validate_public_host(integration["host"])
    table_parts = mapping["table"].split(".")
    table_name = table_parts[-1]
    schema = table_parts[0] if len(table_parts) == 2 else (integration.get("schema_name") or None)
    sslrootcert_path = _write_sslrootcert(integration["sslrootcert"]) if integration["database_engine"] == "postgresql" and integration.get("sslrootcert") else ""
    url, connect_args = _engine_url(
        integration["database_engine"], integration["host"], int(integration["port"]),
        integration["database_name"], integration["username"], integration["password"], sslrootcert_path,
    )
    engine = create_engine(
        url, pool_pre_ping=True, pool_size=1, max_overflow=0, pool_timeout=8,
        connect_args=connect_args,
    )
    try:
        with engine.connect() as conn:
            with conn.begin():
                if integration["database_engine"] == "postgresql":
                    conn.exec_driver_sql("SET TRANSACTION READ ONLY")
                table = Table(table_name, MetaData(), schema=schema, autoload_with=conn)
                if record_type == "students":
                    columns = {
                        "ref": mapping["id_column"],
                        "full_name": mapping["name_column"],
                        "status": mapping["status_column"],
                    }
                    predicate = table.c[mapping["id_column"]] == lookup_value
                    statement = select(
                        *[table.c[column] for column in columns.values()]
                    ).where(predicate).limit(2)
                else:
                    columns = {
                        "ref": mapping["id_column"],
                        "full_name": mapping["name_column"],
                        "role": mapping["role_column"],
                        "active": mapping["active_column"],
                        "department_id": mapping.get("department_id_column"),
                        "department_name": mapping.get("department_name_column"),
                    }
                    stored_code = hash_code(lookup_value) if mapping.get("access_code_is_hashed") else lookup_value
                    selected = [table.c[column] for column in columns.values() if column]
                    if mapping.get("access_code_table"):
                        code_parts = mapping["access_code_table"].split(".")
                        code_name = code_parts[-1]
                        code_schema = code_parts[0] if len(code_parts) == 2 else (integration.get("schema_name") or None)
                        code_table = Table(code_name, MetaData(), schema=code_schema, autoload_with=conn)
                        employee_join_column = (
                            mapping.get("access_code_employee_id_column") or mapping["id_column"]
                        )
                        join_condition = (
                            code_table.c[mapping["access_code_staff_id_column"]]
                            == table.c[employee_join_column]
                        )
                        predicates = [code_table.c[mapping["access_code_column"]] == stored_code]
                        expires_column = mapping.get("access_code_expires_at_column")
                        used_column = mapping.get("access_code_used_at_column")
                        if expires_column:
                            predicates.append(code_table.c[expires_column] > func.now())
                        if used_column:
                            predicates.append(code_table.c[used_column].is_(None))
                        statement = (
                            select(*selected)
                            .select_from(table.join(code_table, join_condition))
                            .where(*predicates)
                            .limit(2)
                        )
                    else:
                        predicates = [table.c[mapping["access_code_column"]] == stored_code]
                        expires_column = mapping.get("access_code_expires_at_column")
                        used_column = mapping.get("access_code_used_at_column")
                        if expires_column:
                            predicates.append(table.c[expires_column] > func.now())
                        if used_column:
                            predicates.append(table.c[used_column].is_(None))
                        statement = select(*selected).where(*predicates).limit(2)
                rows = conn.execute(statement).fetchmany(2)
                if len(rows) != 1:
                    return None
                values = iter(rows[0])
                return {key: next(values) if column else None for key, column in columns.items()}
    finally:
        engine.dispose()
        if sslrootcert_path:
            try:
                os.unlink(sslrootcert_path)
            except FileNotFoundError:
                pass
