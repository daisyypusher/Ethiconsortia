-- Additive web-app schema updates. These are safe to re-run and do not import TK data.
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS email text,
  ADD COLUMN IF NOT EXISTS school_staff_ref text,
  ADD COLUMN IF NOT EXISTS school_department_id text,
  ADD COLUMN IF NOT EXISTS school_department_name text;

CREATE UNIQUE INDEX IF NOT EXISTS users_email_lower
  ON users (lower(email)) WHERE email IS NOT NULL;

ALTER TABLE rooms
  ADD COLUMN IF NOT EXISTS logo text,
  ADD COLUMN IF NOT EXISTS is_archived boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS archived_at timestamptz;

ALTER TABLE room_members
  ADD COLUMN IF NOT EXISTS can_send_messages boolean NOT NULL DEFAULT true,
  ADD COLUMN IF NOT EXISTS can_read_history boolean NOT NULL DEFAULT true,
  ADD COLUMN IF NOT EXISTS can_manage_members boolean NOT NULL DEFAULT false;

ALTER TABLE sub_rooms
  ADD COLUMN IF NOT EXISTS visibility text NOT NULL DEFAULT 'public',
  ADD COLUMN IF NOT EXISTS position integer NOT NULL DEFAULT 0,
  ADD COLUMN IF NOT EXISTS everyone_read boolean NOT NULL DEFAULT true,
  ADD COLUMN IF NOT EXISTS everyone_send boolean NOT NULL DEFAULT true,
  ADD COLUMN IF NOT EXISTS everyone_upload boolean NOT NULL DEFAULT true,
  ADD COLUMN IF NOT EXISTS is_deleted boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS deleted_at timestamptz,
  ADD COLUMN IF NOT EXISTS deleted_by bigint REFERENCES users(user_id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS admin_departments (
  user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  department_id text NOT NULL,
  PRIMARY KEY (user_id, department_id)
);

CREATE TABLE IF NOT EXISTS department_bans (
  department_id text NOT NULL,
  user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  banned_by bigint REFERENCES users(user_id) ON DELETE SET NULL,
  banned_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (department_id, user_id)
);

CREATE TABLE IF NOT EXISTS room_roles (
  role_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  room_id bigint NOT NULL REFERENCES rooms(room_id) ON DELETE CASCADE,
  role_name text NOT NULL CHECK (char_length(role_name) BETWEEN 1 AND 30),
  UNIQUE (room_id, role_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS room_roles_name_lower
  ON room_roles (room_id, lower(role_name));

CREATE TABLE IF NOT EXISTS room_member_roles (
  room_id bigint NOT NULL,
  user_id bigint NOT NULL,
  role_id bigint NOT NULL,
  PRIMARY KEY (room_id, user_id, role_id),
  FOREIGN KEY (room_id, user_id)
    REFERENCES room_members(room_id, user_id) ON DELETE CASCADE,
  FOREIGN KEY (room_id, role_id)
    REFERENCES room_roles(room_id, role_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sub_room_role_perms (
  sub_room_id bigint NOT NULL REFERENCES sub_rooms(sub_room_id) ON DELETE CASCADE,
  role_id bigint NOT NULL REFERENCES room_roles(role_id) ON DELETE CASCADE,
  can_read boolean NOT NULL DEFAULT false,
  can_send boolean NOT NULL DEFAULT false,
  can_upload boolean NOT NULL DEFAULT false,
  PRIMARY KEY (sub_room_id, role_id)
);

INSERT INTO admin_departments (user_id, department_id)
SELECT user_id, school_department_id
FROM users
WHERE role = 'admin' AND school_department_id IS NOT NULL AND btrim(school_department_id) <> ''
ON CONFLICT DO NOTHING;

ALTER TABLE admin_departments ENABLE ROW LEVEL SECURITY;
ALTER TABLE department_bans ENABLE ROW LEVEL SECURITY;
ALTER TABLE room_roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE room_member_roles ENABLE ROW LEVEL SECURITY;
ALTER TABLE sub_room_role_perms ENABLE ROW LEVEL SECURITY;