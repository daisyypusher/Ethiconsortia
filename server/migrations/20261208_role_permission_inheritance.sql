-- Move room-wide permission defaults into roles and keep member settings as optional exceptions.
DO $$
BEGIN
  IF to_regclass('public.room_role_permissions') IS NULL THEN
    ALTER TABLE room_role_mute_permissions RENAME TO room_role_permissions;
    ALTER TABLE room_role_permissions RENAME COLUMN can_mute TO can_mute_subrooms;
  ELSE
    ALTER TABLE room_role_permissions
      ADD COLUMN IF NOT EXISTS can_mute_subrooms boolean;
    IF to_regclass('public.room_role_mute_permissions') IS NOT NULL THEN
      INSERT INTO room_role_permissions (room_id, role_id, can_mute_subrooms)
      SELECT room_id, role_id, can_mute
      FROM room_role_mute_permissions
      ON CONFLICT (room_id, role_id)
      DO UPDATE SET can_mute_subrooms = EXCLUDED.can_mute_subrooms;
      DROP TABLE room_role_mute_permissions;
    END IF;
  END IF;
END
$$;

ALTER TABLE room_role_permissions
  ALTER COLUMN can_mute_subrooms DROP NOT NULL,
  ADD COLUMN IF NOT EXISTS can_send_messages boolean,
  ADD COLUMN IF NOT EXISTS can_read_history boolean,
  ADD COLUMN IF NOT EXISTS can_manage_members boolean,
  ADD COLUMN IF NOT EXISTS can_manage_room_settings boolean;

ALTER TABLE room_members
  ALTER COLUMN can_send_messages DROP NOT NULL,
  ALTER COLUMN can_send_messages DROP DEFAULT,
  ALTER COLUMN can_read_history DROP NOT NULL,
  ALTER COLUMN can_read_history DROP DEFAULT,
  ALTER COLUMN can_manage_members DROP NOT NULL,
  ALTER COLUMN can_manage_members DROP DEFAULT,
  ALTER COLUMN can_manage_room_settings DROP NOT NULL,
  ALTER COLUMN can_manage_room_settings DROP DEFAULT;

-- Establish each protected role's initial defaults from current room members where possible.
-- The existing majority behavior is preserved; rooms without members use sensible role defaults.
INSERT INTO room_role_permissions
  (room_id, role_id, can_send_messages, can_read_history, can_manage_members,
   can_manage_room_settings, can_mute_subrooms)
SELECT rr.room_id, rr.role_id,
       COALESCE(stats.can_send_messages, true),
       COALESCE(stats.can_read_history, true),
       COALESCE(stats.can_manage_members, rr.system_key = 'professor'),
       COALESCE(stats.can_manage_room_settings, false),
       COALESCE(existing.can_mute_subrooms, false)
FROM room_roles rr
LEFT JOIN room_role_permissions existing
  ON existing.room_id = rr.room_id AND existing.role_id = rr.role_id
LEFT JOIN LATERAL (
  SELECT mode() WITHIN GROUP (ORDER BY rm.can_send_messages) AS can_send_messages,
         mode() WITHIN GROUP (ORDER BY rm.can_read_history) AS can_read_history,
         mode() WITHIN GROUP (ORDER BY rm.can_manage_members) AS can_manage_members,
         mode() WITHIN GROUP (ORDER BY rm.can_manage_room_settings) AS can_manage_room_settings
  FROM room_members rm
  JOIN users u ON u.user_id = rm.user_id
  WHERE rm.room_id = rr.room_id AND u.role = rr.system_key
) stats ON true
WHERE rr.system_key IS NOT NULL
ON CONFLICT (room_id, role_id) DO UPDATE SET
  can_send_messages = COALESCE(room_role_permissions.can_send_messages, EXCLUDED.can_send_messages),
  can_read_history = COALESCE(room_role_permissions.can_read_history, EXCLUDED.can_read_history),
  can_manage_members = COALESCE(room_role_permissions.can_manage_members, EXCLUDED.can_manage_members),
  can_manage_room_settings = COALESCE(room_role_permissions.can_manage_room_settings, EXCLUDED.can_manage_room_settings);

-- Convert existing member values that match their protected role into inheritance.
-- Values that differ remain as deliberate individual overrides.
UPDATE room_members rm
SET can_send_messages = NULL
FROM users u, room_roles rr, room_role_permissions p
WHERE u.user_id = rm.user_id AND rr.room_id = rm.room_id AND rr.system_key = u.role
  AND p.room_id = rr.room_id AND p.role_id = rr.role_id
  AND rm.can_send_messages IS NOT DISTINCT FROM p.can_send_messages;

UPDATE room_members rm
SET can_read_history = NULL
FROM users u, room_roles rr, room_role_permissions p
WHERE u.user_id = rm.user_id AND rr.room_id = rm.room_id AND rr.system_key = u.role
  AND p.room_id = rr.room_id AND p.role_id = rr.role_id
  AND rm.can_read_history IS NOT DISTINCT FROM p.can_read_history;

UPDATE room_members rm
SET can_manage_members = NULL
FROM users u, room_roles rr, room_role_permissions p
WHERE u.user_id = rm.user_id AND rr.room_id = rm.room_id AND rr.system_key = u.role
  AND p.room_id = rr.room_id AND p.role_id = rr.role_id
  AND rm.can_manage_members IS NOT DISTINCT FROM p.can_manage_members;

UPDATE room_members rm
SET can_manage_room_settings = NULL
FROM users u, room_roles rr, room_role_permissions p
WHERE u.user_id = rm.user_id AND rr.room_id = rm.room_id AND rr.system_key = u.role
  AND p.room_id = rr.room_id AND p.role_id = rr.role_id
  AND rm.can_manage_room_settings IS NOT DISTINCT FROM p.can_manage_room_settings;

ALTER TABLE room_members DROP COLUMN IF EXISTS can_mute_subrooms;
