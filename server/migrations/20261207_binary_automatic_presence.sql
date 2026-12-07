-- Enforce the two automatic presence states and clear legacy manual selections.
-- This migration runs before 20261209_automatic_presence.sql on a fresh database,
-- so it intentionally uses only columns created by the earlier presence migration.
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_presence_status_check;

UPDATE users
SET presence_status = CASE
      WHEN presence_status = 'offline' THEN 'offline'
      ELSE 'online'
    END,
    presence_expires_at = NULL,
    presence_updated_at = now();

ALTER TABLE users
  ADD CONSTRAINT users_presence_status_check
  CHECK (presence_status IN ('online', 'offline'));
