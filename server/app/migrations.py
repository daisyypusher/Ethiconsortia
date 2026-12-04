from pathlib import Path

from .db import pool

MIGRATIONS = Path(__file__).resolve().parent.parent / "migrations"


async def run_migrations():
    """Apply additive SQL migrations once, serializing concurrent server starts."""
    files = sorted(MIGRATIONS.glob("*.sql"))
    if not files:
        return

    async with pool.connection() as conn:
        async with conn.transaction():
            await conn.execute(
                "select pg_advisory_xact_lock(hashtext('ethiconsortia-schema-migrations'))")
            await conn.execute(
                "create table if not exists app_schema_migrations ("
                "name text primary key, applied_at timestamptz not null default now())")
            for path in files:
                cur = await conn.execute(
                    "select 1 from app_schema_migrations where name = %s",
                    (path.name,))
                if await cur.fetchone():
                    continue
                await conn.execute(path.read_text(encoding="utf-8"), prepare=False)
                await conn.execute(
                    "insert into app_schema_migrations (name) values (%s)",
                    (path.name,))