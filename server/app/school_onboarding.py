import html
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, BackgroundTasks, HTTPException
from psycopg.types.json import Jsonb
from psycopg.rows import tuple_row
from pydantic import BaseModel, Field, field_validator, model_validator

from .config import settings
from .db import pool
from .mailer import send_mail
from .school_integrations import check_school_integration_health

router = APIRouter(prefix="/api/schools", tags=["school onboarding"])

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SCHOOL_TYPES = {"K-12 school", "College or university", "Vocational or technical school", "Other"}
DATABASE_TYPES = {
    "PostgreSQL",
    "MySQL",
    "MariaDB",
    "Microsoft SQL Server",
    "Oracle Database",
    "Oracle",
    "SQLite",
    "IBM Db2",
    "SAP HANA",
    "CockroachDB",
    "TiDB",
    "YugabyteDB",
    "Firebird",
    "Informix",
    "MongoDB",
    "CouchDB",
    "Couchbase",
    "Amazon DynamoDB",
    "Apache Cassandra",
    "ScyllaDB",
    "Google Cloud Firestore",
    "Snowflake",
    "Google BigQuery",
    "Amazon Redshift",
    "Azure Synapse Analytics",
    "Databricks",
    "Neo4j",
    "Elasticsearch",
    "OpenSearch",
    "Redis",
    "ClickHouse",
    "REST / JSON API",
    "Not sure yet",
    "Other",
    "Other / not listed",
}


DIRECT_DATABASE_ENGINES = {"postgresql", "mysql", "mariadb", "microsoft sql server", "oracle", "oracle database"}
SUPPORTED_DIRECT_INTEGRATIONS = DIRECT_DATABASE_ENGINES | {"rest / json api"}


def assess_database_request(engine_name: str, hosting: str, api_available: str) -> dict:
    normalized = engine_name.strip().lower()
    relational = {"sqlite", "ibm db2", "sap hana", "cockroachdb", "tidb", "yugabytedb", "firebird", "informix"}
    nosql = {"mongodb", "couchdb", "couchbase", "amazon dynamodb", "apache cassandra", "scylladb", "google cloud firestore", "neo4j", "redis", "elasticsearch", "opensearch"}
    warehouses = {"snowflake", "google bigquery", "amazon redshift", "azure synapse analytics", "databricks", "clickhouse"}
    if normalized in relational:
        category, path = "relational_database", "evaluate_read_only_sql_connector"
    elif normalized in nosql:
        category, path = "nosql_or_search_database", "evaluate_vendor_api_or_read_only_sdk"
    elif normalized in warehouses:
        category, path = "cloud_warehouse", "evaluate_read_only_warehouse_connector"
    else:
        category, path = "custom_or_unknown", "technical_discovery_required"
    flags = ["No direct Ethiconsortia connector is currently available for this engine.",
             "Any future connector must use least-privilege, read-only access and approved identity fields.",
             "Network reachability, vendor authentication, and data residency require manual review."]
    if hosting in {"on_premises", "private_network"}:
        flags.append("Private or on-premises hosting may require a school-managed secure agent or gateway.")
    if api_available == "no":
        flags.append("No API was reported; assess whether a secure read-only driver or managed export is feasible.")
    elif api_available == "yes":
        flags.append("A school-reported API is available; its authentication and read scopes must be verified.")
    return {
        "assessment_status": "preliminary_complete",
        "engine_category": category,
        "direct_connector_available": False,
        "recommended_path": path,
        "manual_review_required": True,
        "summary": f"{engine_name} is not currently supported by a direct Ethiconsortia connector. A technical reviewer must assess a secure integration approach before any connection is authorized.",
        "security_considerations": flags,
    }


class SchoolRegistrationIn(BaseModel):
    school_name: str = Field(min_length=2, max_length=180)
    school_type: str = Field(min_length=2, max_length=60)
    school_type_other: str = Field(default="", max_length=80)
    country: str = Field(min_length=2, max_length=80)
    region: str = Field(default="", max_length=100)
    city: str = Field(min_length=2, max_length=100)
    website: str = Field(default="", max_length=240)
    contact_name: str = Field(min_length=2, max_length=120)
    contact_role: str = Field(min_length=2, max_length=120)
    contact_email: str = Field(min_length=5, max_length=254)
    contact_phone: str = Field(default="", max_length=40)
    database_type: str = Field(min_length=2, max_length=60)
    database_version: str = Field(default="", max_length=80)
    integration_notes: str = Field(default="", max_length=2000)
    custom_database_name: str = Field(default="", max_length=120)
    database_hosting: str = Field(default="unknown", pattern=r"^(unknown|school_managed|cloud_managed|on_premises|private_network)$")
    database_api_available: str = Field(default="unknown", pattern=r"^(unknown|yes|no)$")
    database_docs_url: str = Field(default="", max_length=500)
    database_integration_notes: str = Field(default="", max_length=2000)
    authorized: bool
    company_website: str = Field(default="", max_length=200)

    @field_validator(
        "school_name", "school_type", "school_type_other", "country", "region", "city", "website",
        "contact_name", "contact_role", "contact_email", "contact_phone",
        "database_type", "database_version", "integration_notes", "custom_database_name",
        "database_hosting", "database_api_available", "database_docs_url", "database_integration_notes", mode="before"
    )
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("contact_email")
    @classmethod
    def validate_email(cls, value):
        value = value.lower()
        if not EMAIL_RE.fullmatch(value):
            raise ValueError("Enter a valid contact email.")
        return value

    @field_validator("school_type")
    @classmethod
    def validate_school_type(cls, value):
        if value not in SCHOOL_TYPES:
            raise ValueError("Choose a valid school type.")
        return value

    @model_validator(mode="after")
    def validate_school_type_other(self):
        if self.school_type == "Other" and len(self.school_type_other.strip()) < 2:
            raise ValueError("Enter your institution type.")
        return self

    @field_validator("database_type")
    @classmethod
    def validate_database_type(cls, value):
        if value not in DATABASE_TYPES:
            raise ValueError("Choose a valid database type.")
        return value

    @field_validator("database_docs_url")
    @classmethod
    def validate_database_docs_url(cls, value):
        if value:
            parsed = urlsplit(value if "://" in value else "https://" + value)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("Enter a valid database documentation URL without embedded credentials.")
            return parsed.geturl()
        return value

    @field_validator("website")
    @classmethod
    def validate_website(cls, value):
        if value:
            parsed = urlsplit(value if "://" in value else "https://" + value)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise ValueError("Enter a valid school website URL.")
            return parsed.geturl()
        return value


@router.post("/registrations", status_code=201)
async def create_school_registration(body: SchoolRegistrationIn, tasks: BackgroundTasks):
    if body.company_website:
        # Quietly accept the request without persisting bot submissions.
        return {"status": "pending", "message": "Thank you. Your request has been received."}
    if not body.authorized:
        raise HTTPException(400, "Confirm that you are authorized to submit this school inquiry.")

    values = body.model_dump(exclude={"company_website", "authorized"})
    if values["database_type"] in {"Other", "Other / not listed"} and len(values["custom_database_name"]) < 2:
        raise HTTPException(400, "Enter the name of the database engine you want Ethiconsortia to assess.")
    if values["school_type"] not in SCHOOL_TYPES or values["database_type"] not in DATABASE_TYPES:
        raise HTTPException(400, "Choose a valid school or database type.")

    async with pool.connection() as conn:
        async with conn.transaction():
            # Serialize submissions per contact email so concurrent requests cannot
            # bypass the daily limit. Only the Ethiconsortia application database is used.
            await conn.execute(
                "select pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (values["contact_email"],),
            )
            async with conn.cursor(row_factory=tuple_row) as cur:
                await cur.execute(
                    "select count(*) from school_registration_requests "
                    "where lower(contact_email) = %s "
                    "and created_at > now() - interval '24 hours'",
                    (values["contact_email"],),
                )
                recent_count = (await cur.fetchone())[0]
            if recent_count >= 3:
                raise HTTPException(
                    429,
                    "This email has reached the submission limit. Please try again later.",
                    headers={"Retry-After": "86400"},
                )

            async with conn.cursor(row_factory=tuple_row) as cur:
                await cur.execute(
                    "insert into school_registration_requests ("
                    "school_name, school_type, school_type_other, country, region, city, website, "
                    "contact_name, contact_role, contact_email, contact_phone, "
                    "database_type, database_version, integration_notes"
                    ") values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "returning registration_id",
                    (
                        values["school_name"], values["school_type"], values["school_type_other"], values["country"],
                        values["region"], values["city"], values["website"],
                        values["contact_name"], values["contact_role"], values["contact_email"],
                        values["contact_phone"], values["database_type"],
                        values["database_version"], values["integration_notes"],
                    ),
                )
                registration_id = (await cur.fetchone())[0]

            database_integration_request = None
            selected_engine = values["custom_database_name"] if values["database_type"] in {"Other", "Other / not listed"} else values["database_type"]
            if selected_engine.strip().lower() not in SUPPORTED_DIRECT_INTEGRATIONS and selected_engine != "Not sure yet":
                assessment = assess_database_request(
                    selected_engine, values["database_hosting"], values["database_api_available"]
                )
                async with conn.cursor(row_factory=tuple_row) as cur:
                    await cur.execute(
                        "insert into school_database_integration_requests (registration_id,engine_name,engine_version,"
                        "hosting_model,api_available,documentation_url,technical_notes,assessment_status,assessment_result,"
                        "review_status) values (%s,%s,%s,%s,%s,%s,%s,'preliminary_complete',%s,'submitted') returning request_id",
                        (registration_id, selected_engine, values["database_version"], values["database_hosting"],
                         values["database_api_available"], values["database_docs_url"],
                         values["database_integration_notes"], Jsonb(assessment)),
                    )
                    request_id = (await cur.fetchone())[0]
                database_integration_request = {
                    "request_id": request_id, "status": "submitted", "assessment": assessment
                }
                tasks.add_task(
                    send_mail,
                    values["contact_email"],
                    "Your Ethiconsortia database integration request",
                    f"<p>Hello {html.escape(values['contact_name'])},</p>"
                    f"<p>We received the database integration request for {html.escape(values['school_name'])} "
                    f"(request #{request_id}) covering {html.escape(selected_engine)}.</p>"
                    f"<p>{html.escape(assessment['summary'])}</p>"
                    "<p>The preliminary assessment is complete. An Ethiconsortia Manager must manually review "
                    "the request. This does not authorize database access or create a connection.</p>",
                )

    return {
        "registration_id": registration_id,
        "database_integration_request": database_integration_request,
        "status": "pending",
        "message": "Your school inquiry has been submitted. Ethiconsortia will contact the person listed.",
    }


@router.get("/available")
async def available_schools():
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=tuple_row) as cur:
            await cur.execute(
                "select s.school_id,s.name,i.connection_method,i.status,i.last_test_status,"
                "i.schema_mapping,i.api_config,i.health_status,"
                "coalesce(i.health_checked_at > now()-interval '60 seconds',false) "
                "from schools s "
                "join lateral ("
                "select r.registration_id from school_registration_requests r "
                "join school_integrations si on si.registration_id=r.registration_id and si.school_id=s.school_id "
                "where r.school_id=s.school_id and r.status='approved' and r.deleted_at is null "
                "and si.status='active' and si.last_test_status='success' and si.schema_mapping is not null "
                "order by r.updated_at desc limit 1"
                ") r on true "
                "join school_integrations i on i.registration_id=r.registration_id "
                "where s.is_active=true and s.support_revoked_at is null "
                "and s.adapter in ('external_db','rest_api') "
                "order by lower(s.name)")
            rows = await cur.fetchall()

    items = []
    for row in rows:
        school_id, name, connection_method, integration_status, last_test_status, mapping, api_config, health_status, health_fresh = row
        mapping = mapping or {}
        student = mapping.get("students") or {}
        employee = mapping.get("employees") or {}
        if not student or not employee or (connection_method == "api" and not api_config):
            continue
        if health_fresh:
            if health_status != "healthy":
                continue
        elif not await check_school_integration_health(school_id):
            continue
        items.append({
            "school_id": school_id,
            "name": name,
            "available": True,
            "status_label": "Available",
            "student_identifier_label": student.get("identifier_label") or "Student ID",
            "student_identifier_placeholder": student.get("identifier_placeholder") or "Enter your student ID",
            "employee_identifier_label": employee.get("identifier_label") or "School-issued staff access code",
            "employee_identifier_placeholder": employee.get("identifier_placeholder") or "Enter your school-issued identifier",
        })
    return {"items": items}
