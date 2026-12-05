-- Preserve authored content and identity while disabling account access.
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS account_deleted_at timestamptz;

CREATE INDEX IF NOT EXISTS users_active_role_idx
  ON users (role)
  WHERE account_deleted_at IS NULL;
