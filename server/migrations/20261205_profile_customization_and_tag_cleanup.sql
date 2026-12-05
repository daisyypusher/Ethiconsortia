-- Profile customization and removal of the obsolete "Sent by mistake" tag.
ALTER TABLE users
  ADD COLUMN IF NOT EXISTS bio text NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS avatar_path text;

UPDATE messages
SET tag = 'none', tag_label = NULL
WHERE tag = 'wrong_sent';

UPDATE dm_messages
SET tag = 'none', tag_label = NULL
WHERE tag = 'wrong_sent';

ALTER TABLE messages DROP CONSTRAINT IF EXISTS messages_tag_check;
ALTER TABLE messages
  ADD CONSTRAINT messages_tag_check
  CHECK (tag IN ('none', 'announcement', 'question', 'emergency', 'other'));

ALTER TABLE dm_messages DROP CONSTRAINT IF EXISTS dm_messages_tag_check;
ALTER TABLE dm_messages
  ADD CONSTRAINT dm_messages_tag_check
  CHECK (tag IN ('none', 'announcement', 'question', 'emergency', 'other'));
