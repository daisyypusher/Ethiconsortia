-- Store verified room-message mentions and support per-member unread mention badges.
CREATE TABLE IF NOT EXISTS message_mentions (
  mention_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  message_id bigint NOT NULL REFERENCES messages(message_id) ON DELETE CASCADE,
  user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  start_index integer NOT NULL CHECK (start_index >= 0),
  end_index integer NOT NULL CHECK (end_index > start_index),
  mention_text text NOT NULL CHECK (char_length(mention_text) BETWEEN 2 AND 101),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT message_mentions_unique_position
    UNIQUE (message_id, user_id, start_index)
);
CREATE INDEX IF NOT EXISTS message_mentions_user_message
  ON message_mentions (user_id, message_id);
ALTER TABLE message_mentions ENABLE ROW LEVEL SECURITY;
