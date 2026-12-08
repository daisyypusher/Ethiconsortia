-- Reply notifications and explicit room forwarding permissions.
ALTER TABLE room_members ADD COLUMN IF NOT EXISTS can_forward_messages boolean;
ALTER TABLE room_role_permissions ADD COLUMN IF NOT EXISTS can_forward_messages boolean;

ALTER TABLE messages ADD COLUMN IF NOT EXISTS reply_to_message_id bigint
  REFERENCES messages(message_id) ON DELETE SET NULL;
ALTER TABLE dm_messages ADD COLUMN IF NOT EXISTS reply_to_message_id bigint
  REFERENCES dm_messages(message_id) ON DELETE SET NULL;

CREATE TABLE IF NOT EXISTS message_reply_notifications (
  reply_message_id bigint PRIMARY KEY REFERENCES messages(message_id) ON DELETE CASCADE,
  original_message_id bigint NOT NULL REFERENCES messages(message_id) ON DELETE CASCADE,
  target_user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  source_sub_room_id bigint NOT NULL REFERENCES sub_rooms(sub_room_id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  read_at timestamptz
);
CREATE INDEX IF NOT EXISTS message_reply_notifications_unread
  ON message_reply_notifications(target_user_id, source_sub_room_id)
  WHERE read_at IS NULL;

CREATE TABLE IF NOT EXISTS dm_reply_notifications (
  reply_message_id bigint PRIMARY KEY REFERENCES dm_messages(message_id) ON DELETE CASCADE,
  original_message_id bigint NOT NULL REFERENCES dm_messages(message_id) ON DELETE CASCADE,
  target_user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  source_thread_id bigint NOT NULL REFERENCES dm_threads(thread_id) ON DELETE CASCADE,
  created_at timestamptz NOT NULL DEFAULT now(),
  read_at timestamptz
);
CREATE INDEX IF NOT EXISTS dm_reply_notifications_unread
  ON dm_reply_notifications(target_user_id, source_thread_id)
  WHERE read_at IS NULL;

ALTER TABLE message_reply_notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE dm_reply_notifications ENABLE ROW LEVEL SECURITY;
