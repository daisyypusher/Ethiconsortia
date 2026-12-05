CREATE TABLE IF NOT EXISTS user_reaction_preferences (
  user_id bigint PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
  recent_emojis text[] NOT NULL DEFAULT '{}'::text[],
  updated_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT user_reaction_preferences_max_three
    CHECK (cardinality(recent_emojis) <= 3)
);

-- The application accesses this table through its authenticated server API only.
ALTER TABLE user_reaction_preferences ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE user_reaction_preferences FROM anon, authenticated;
