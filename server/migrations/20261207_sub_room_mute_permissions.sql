-- Host-controlled sub-room muting with individual > custom-role > built-in role precedence.
ALTER TABLE room_members
  ADD COLUMN IF NOT EXISTS can_mute_subrooms boolean;

CREATE TABLE IF NOT EXISTS room_mute_default_permissions (
  room_id bigint NOT NULL REFERENCES rooms(room_id) ON DELETE CASCADE,
  account_role text NOT NULL CHECK (account_role IN ('student', 'professor')),
  can_mute boolean NOT NULL DEFAULT false,
  PRIMARY KEY (room_id, account_role)
);
ALTER TABLE room_mute_default_permissions ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS room_role_mute_permissions (
  room_id bigint NOT NULL REFERENCES rooms(room_id) ON DELETE CASCADE,
  role_id bigint NOT NULL REFERENCES room_roles(role_id) ON DELETE CASCADE,
  can_mute boolean NOT NULL,
  PRIMARY KEY (room_id, role_id)
);
ALTER TABLE room_role_mute_permissions ENABLE ROW LEVEL SECURITY;

CREATE TABLE IF NOT EXISTS sub_room_mutes (
  user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  sub_room_id bigint NOT NULL REFERENCES sub_rooms(sub_room_id) ON DELETE CASCADE,
  muted_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (user_id, sub_room_id)
);
CREATE INDEX IF NOT EXISTS sub_room_mutes_sub_room ON sub_room_mutes (sub_room_id, user_id);
ALTER TABLE sub_room_mutes ENABLE ROW LEVEL SECURITY;
