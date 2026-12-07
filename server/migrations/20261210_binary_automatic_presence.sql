-- Enforce the two automatic presence states and clear legacy manual selections.
-- Run after 20261209_automatic_presence.sql, which adds the activity columns.
ALTER TABLE users DROP CONSTRAINT IF EXISTS users_presence_status_check;

UPDATE users
SET presence_status = CASE
      WHEN presence_active AND last_active_at > now() - interval '90 seconds' THEN 'online'
      ELSE 'offline'
    END,
    presence_expires_at = NULL,
    presence_manual = false,
    presence_updated_at = now();

ALTER TABLE users
  ADD CONSTRAINT users_presence_status_check
  CHECK (presence_status IN ('online', 'offline'));
