import getpass
import os
import sys

import psycopg
from argon2 import PasswordHasher
from psycopg.rows import tuple_row

EMAIL_RE = re.compile(r"^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$")


def main():
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        print("DATABASE_URL is not configured.", file=sys.stderr)
        raise SystemExit(1)
    full_name = input("Leader full name: ").strip()
    email = input("Leader email: ").strip().lower()
    username = input("Leader username: ").strip()
    password = getpass.getpass("Leader password (min 12 characters): ")
    confirm = getpass.getpass("Confirm password: ")
    email_local, separator, email_domain = email.partition("@")
    if (len(full_name) < 2 or not separator or not email_local or not email_domain
            or "." not in email_domain or " " in email or len(username) < 3):
        raise SystemExit("Enter a valid name, email, and username.")
    if len(password) < 12 or password != confirm:
        raise SystemExit("Passwords must match and contain at least 12 characters.")
    password_hash = PasswordHasher().hash(password)
    with psycopg.connect(database_url) as conn:
        with conn.transaction():
            conn.execute("select pg_advisory_xact_lock(hashtext('platform-manager-bootstrap'))")
            if conn.execute("select 1 from platform_managers limit 1").fetchone():
                raise SystemExit("A Manager account already exists. Bootstrap is one-time only.")
            if conn.execute("select 1 from users where username=%s", (username,)).fetchone():
                raise SystemExit("That username is already used by a regular account.")
            manager_id = conn.execute(
                "insert into platform_managers(full_name,email,username,password_hash,manager_role,status,email_verified_at) "
                "values (%s,%s,%s,%s,'leader','active',now()) returning manager_id",
                (full_name,email,username,password_hash),
            ).fetchone()[0]
            conn.execute(
                "update platform_manager_settings set leader_manager_id=%s,updated_at=now() where singleton=true",
                (manager_id,),
            )
            conn.execute(
                "insert into platform_audit_log(actor_manager_id,action,entity_type,entity_id,details) "
                "values (%s,'leadership.initialized','manager',%s,'{}'::jsonb)",
                (manager_id,str(manager_id)),
            )
    print("Initial Leader account created. Sign in at /manager-login.html; email verification is required.")


if __name__ == "__main__":
    main()
