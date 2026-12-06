-- Persist optional channel symbols and emoji accents for every public sub-room.
ALTER TABLE sub_rooms
  ADD COLUMN IF NOT EXISTS channel_symbol text NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS emoji text NOT NULL DEFAULT '';
