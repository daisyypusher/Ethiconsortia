-- Persist first-ever room joins even when a member later leaves or is removed.
ALTER TABLE messages
  ADD COLUMN IF NOT EXISTS is_system boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS room_join_announcements (
  room_id bigint NOT NULL REFERENCES rooms(room_id) ON DELETE CASCADE,
  user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  announced_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (room_id, user_id)
);

-- Existing members have already joined; seed the ledger so they are not
-- announced again merely because they use the invite link after this release.
INSERT INTO room_join_announcements (room_id, user_id, announced_at)
SELECT room_id, user_id, joined_at
FROM room_members
ON CONFLICT DO NOTHING;

ALTER TABLE room_join_announcements ENABLE ROW LEVEL SECURITY;
