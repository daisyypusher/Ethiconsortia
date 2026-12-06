-- Global presence, separate room settings access and per-member unread cursors.
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS presence_status text NOT NULL DEFAULT 'online',
  ADD COLUMN IF NOT EXISTS presence_expires_at timestamptz,
  ADD COLUMN IF NOT EXISTS presence_updated_at timestamptz NOT NULL DEFAULT now(),
  ADD COLUMN IF NOT EXISTS last_active_at timestamptz NOT NULL DEFAULT now();

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'users_presence_status_check') THEN
    ALTER TABLE users ADD CONSTRAINT users_presence_status_check
      CHECK (presence_status IN ('online', 'idle', 'dnd', 'offline'));
  END IF;
END
$$;

ALTER TABLE room_members
  ADD COLUMN IF NOT EXISTS can_manage_room_settings boolean NOT NULL DEFAULT false;

CREATE TABLE IF NOT EXISTS room_read_cursors (
  user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  sub_room_id bigint NOT NULL REFERENCES sub_rooms(sub_room_id) ON DELETE CASCADE,
  last_read_message_id bigint NOT NULL DEFAULT 0,
  updated_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, sub_room_id)
);
CREATE INDEX IF NOT EXISTS room_read_cursors_sub_room ON room_read_cursors (sub_room_id, user_id);
ALTER TABLE room_read_cursors ENABLE ROW LEVEL SECURITY;

-- Existing members start at the latest message so historical messages do not become unread.
INSERT INTO room_read_cursors (user_id, sub_room_id, last_read_message_id)
SELECT rm.user_id, s.sub_room_id, coalesce(max(m.message_id), 0)
FROM room_members rm JOIN sub_rooms s ON s.room_id = rm.room_id
LEFT JOIN messages m ON m.sub_room_id = s.sub_room_id
WHERE s.visibility = 'public' AND NOT s.is_deleted
GROUP BY rm.user_id, s.sub_room_id
ON CONFLICT (user_id, sub_room_id) DO NOTHING;

CREATE OR REPLACE FUNCTION seed_room_read_cursors_for_member()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  INSERT INTO room_read_cursors (user_id, sub_room_id, last_read_message_id)
  SELECT NEW.user_id, s.sub_room_id, coalesce(max(m.message_id), 0)
  FROM sub_rooms s LEFT JOIN messages m ON m.sub_room_id = s.sub_room_id
  WHERE s.room_id = NEW.room_id AND s.visibility = 'public' AND NOT s.is_deleted
  GROUP BY s.sub_room_id
  ON CONFLICT (user_id, sub_room_id) DO NOTHING;
  RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION seed_room_read_cursors_for_sub_room()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.visibility = 'public' AND NOT NEW.is_deleted THEN
    INSERT INTO room_read_cursors (user_id, sub_room_id, last_read_message_id)
    SELECT rm.user_id, NEW.sub_room_id, coalesce(max(m.message_id), 0)
    FROM room_members rm LEFT JOIN messages m ON m.sub_room_id = NEW.sub_room_id
    WHERE rm.room_id = NEW.room_id GROUP BY rm.user_id
    ON CONFLICT (user_id, sub_room_id) DO NOTHING;
  END IF;
  RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS room_members_seed_read_cursors ON room_members;
CREATE TRIGGER room_members_seed_read_cursors AFTER INSERT ON room_members
FOR EACH ROW EXECUTE FUNCTION seed_room_read_cursors_for_member();

DROP TRIGGER IF EXISTS sub_rooms_seed_read_cursors ON sub_rooms;
CREATE TRIGGER sub_rooms_seed_read_cursors AFTER INSERT ON sub_rooms
FOR EACH ROW EXECUTE FUNCTION seed_room_read_cursors_for_sub_room();
