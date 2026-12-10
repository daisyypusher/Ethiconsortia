import re
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException
from psycopg.rows import tuple_row
from pydantic import BaseModel, Field, field_validator

from .db import pool

router = APIRouter(prefix="/api/schools", tags=["school onboarding"])

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
SCHOOL_TYPES = {"K-12 school", "College or university", "Vocational or technical school", "Other"}
DATABASE_TYPES = {
    "PostgreSQL",
    "MySQL",
    "MariaDB",
    "Microsoft SQL Server",
    "Oracle Database",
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
    "Not sure yet",
}


class SchoolRegistrationIn(BaseModel):
    school_name: str = Field(min_length=2, max_length=180)
    school_type: str = Field(min_length=2, max_length=60)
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
    authorized: bool
    company_website: str = Field(default="", max_length=200)

    @field_validator(
        "school_name", "school_type", "country", "region", "city", "website",
        "contact_name", "contact_role", "contact_email", "contact_phone",
        "database_type", "database_version", "integration_notes", mode="before"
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

    @field_validator("database_type")
    @classmethod
    def validate_database_type(cls, value):
        if value not in DATABASE_TYPES:
            raise ValueError("Choose a valid database type.")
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
async def create_school_registration(body: SchoolRegistrationIn):
    if body.company_website:
        # Quietly accept the request without persisting bot submissions.
        return {"status": "pending", "message": "Thank you. Your request has been received."}
    if not body.authorized:
        raise HTTPException(400, "Confirm that you are authorized to submit this school inquiry.")

    values = body.model_dump(exclude={"company_website", "authorized"})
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
                    "school_name, school_type, country, region, city, website, "
                    "contact_name, contact_role, contact_email, contact_phone, "
                    "database_type, database_version, integration_notes"
                    ") values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
                    "returning registration_id",
                    (
                        values["school_name"], values["school_type"], values["country"],
                        values["region"], values["city"], values["website"],
                        values["contact_name"], values["contact_role"], values["contact_email"],
                        values["contact_phone"], values["database_type"],
                        values["database_version"], values["integration_notes"],
                    ),
                )
                registration_id = (await cur.fetchone())[0]

    return {
        "registration_id": registration_id,
        "status": "pending",
        "message": "Your school inquiry has been submitted. Ethiconsortia will contact the person listed.",
    }


@router.get("/available")
async def available_schools():
    async with pool.connection() as conn:
        async with conn.cursor(row_factory=tuple_row) as cur:
            await cur.execute(
                "select school_id,name from schools where is_active=true order by lower(name)")
            rows = await cur.fetchall()
    return {"items":[{"school_id":row[0],"name":row[1]} for row in rows]}
