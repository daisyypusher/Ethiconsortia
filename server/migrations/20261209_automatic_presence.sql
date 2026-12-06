-- Track whether the app is active separately from a member's manually selected status.
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS presence_manual boolean NOT NULL DEFAULT false,
  ADD COLUMN IF NOT EXISTS presence_active boolean NOT NULL DEFAULT false;

-- Preserve explicit non-Online selections made before automatic presence existed.
UPDATE users
SET presence_manual = (presence_status <> 'online' OR presence_expires_at IS NOT NULL),
    presence_active = false;
