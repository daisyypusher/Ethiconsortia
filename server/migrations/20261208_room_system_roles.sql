-- Promote Student and Professor to protected, automatically assigned room roles.
ALTER TABLE room_roles
  ADD COLUMN IF NOT EXISTS system_key text;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.room_roles'::regclass
      AND conname = 'room_roles_system_key_check'
  ) THEN
    ALTER TABLE room_roles
      ADD CONSTRAINT room_roles_system_key_check
      CHECK (system_key IS NULL OR system_key IN ('student', 'professor'));
  END IF;
END
$$;

CREATE UNIQUE INDEX IF NOT EXISTS room_roles_system_key_unique
  ON room_roles (room_id, system_key)
  WHERE system_key IS NOT NULL;

-- Reserve the protected names if a regular role already uses either name.
UPDATE room_roles
SET role_name = 'Legacy ' || role_id::text
WHERE system_key IS NULL
  AND lower(role_name) IN ('student', 'professor');

INSERT INTO room_roles (room_id, role_name, system_key)
SELECT r.room_id, role_def.role_name, role_def.system_key
FROM rooms r
CROSS JOIN (VALUES ('Student', 'student'), ('Professor', 'professor'))
  AS role_def(role_name, system_key)
ON CONFLICT (room_id, system_key) WHERE system_key IS NOT NULL DO NOTHING;

-- Preserve existing built-in mute settings when the legacy table is still present.
DO $$
BEGIN
  IF to_regclass('public.room_mute_default_permissions') IS NOT NULL THEN
    INSERT INTO room_role_mute_permissions (room_id, role_id, can_mute)
    SELECT rr.room_id, rr.role_id, COALESCE(old_setting.can_mute, false)
    FROM room_roles rr
    LEFT JOIN room_mute_default_permissions old_setting
      ON old_setting.room_id = rr.room_id
     AND old_setting.account_role = rr.system_key
    WHERE rr.system_key IS NOT NULL
    ON CONFLICT (room_id, role_id)
    DO UPDATE SET can_mute = EXCLUDED.can_mute;
  ELSE
    INSERT INTO room_role_mute_permissions (room_id, role_id, can_mute)
    SELECT rr.room_id, rr.role_id, false
    FROM room_roles rr
    WHERE rr.system_key IS NOT NULL
    ON CONFLICT (room_id, role_id) DO NOTHING;
  END IF;
END
$$;

-- Existing members receive the protected role matching their verified account role.
INSERT INTO room_member_roles (room_id, user_id, role_id)
SELECT rm.room_id, rm.user_id, rr.role_id
FROM room_members rm
JOIN users u ON u.user_id = rm.user_id
JOIN room_roles rr ON rr.room_id = rm.room_id AND rr.system_key = u.role
WHERE u.role IN ('student', 'professor')
ON CONFLICT DO NOTHING;

DROP TABLE IF EXISTS room_mute_default_permissions;
