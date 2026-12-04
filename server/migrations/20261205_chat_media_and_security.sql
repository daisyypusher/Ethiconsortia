-- Complete the web chat schema used by chat_media.py and dm.py.
-- Safe to run repeatedly; the server migration runner applies each file once.

-- Attachment IDs share one sequence because the API resolves IDs across both tables.
CREATE SEQUENCE IF NOT EXISTS chat_attachment_id_seq;

CREATE TABLE IF NOT EXISTS message_attachments (
  attachment_id bigint PRIMARY KEY DEFAULT nextval('chat_attachment_id_seq'),
  message_id bigint NOT NULL REFERENCES messages(message_id) ON DELETE CASCADE,
  uploader_id bigint REFERENCES users(user_id) ON DELETE SET NULL,
  original_name text NOT NULL CHECK (char_length(original_name) BETWEEN 1 AND 180),
  storage_path text NOT NULL UNIQUE,
  mime_type text NOT NULL CHECK (mime_type IN (
    'image/jpeg', 'image/png', 'image/webp', 'image/gif', 'video/mp4', 'video/webm'
  )),
  file_size bigint NOT NULL CHECK (file_size > 0 AND file_size <= 52428800),
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (
    (mime_type IN ('image/jpeg', 'image/png', 'image/webp', 'image/gif') AND file_size <= 10485760)
    OR (mime_type IN ('video/mp4', 'video/webm') AND file_size <= 52428800)
  )
);
CREATE INDEX IF NOT EXISTS message_attachments_message
  ON message_attachments (message_id, attachment_id);

CREATE TABLE IF NOT EXISTS dm_message_attachments (
  attachment_id bigint PRIMARY KEY DEFAULT nextval('chat_attachment_id_seq'),
  message_id bigint NOT NULL REFERENCES dm_messages(message_id) ON DELETE CASCADE,
  uploader_id bigint REFERENCES users(user_id) ON DELETE SET NULL,
  original_name text NOT NULL CHECK (char_length(original_name) BETWEEN 1 AND 180),
  storage_path text NOT NULL UNIQUE,
  mime_type text NOT NULL CHECK (mime_type IN (
    'image/jpeg', 'image/png', 'image/webp', 'image/gif', 'video/mp4', 'video/webm'
  )),
  file_size bigint NOT NULL CHECK (file_size > 0 AND file_size <= 52428800),
  created_at timestamptz NOT NULL DEFAULT now(),
  CHECK (
    (mime_type IN ('image/jpeg', 'image/png', 'image/webp', 'image/gif') AND file_size <= 10485760)
    OR (mime_type IN ('video/mp4', 'video/webm') AND file_size <= 52428800)
  )
);
CREATE INDEX IF NOT EXISTS dm_message_attachments_message
  ON dm_message_attachments (message_id, attachment_id);

CREATE TABLE IF NOT EXISTS message_reactions (
  message_id bigint NOT NULL REFERENCES messages(message_id) ON DELETE CASCADE,
  user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  emoji text NOT NULL CHECK (char_length(emoji) BETWEEN 1 AND 16),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (message_id, user_id, emoji)
);
CREATE INDEX IF NOT EXISTS message_reactions_message
  ON message_reactions (message_id);

CREATE TABLE IF NOT EXISTS dm_message_reactions (
  message_id bigint NOT NULL REFERENCES dm_messages(message_id) ON DELETE CASCADE,
  user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  emoji text NOT NULL CHECK (char_length(emoji) BETWEEN 1 AND 16),
  created_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (message_id, user_id, emoji)
);
CREATE INDEX IF NOT EXISTS dm_message_reactions_message
  ON dm_message_reactions (message_id);

CREATE TABLE IF NOT EXISTS dm_message_tag_edits (
  tag_edit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  message_id bigint NOT NULL REFERENCES dm_messages(message_id) ON DELETE CASCADE,
  old_tag text NOT NULL,
  old_label text,
  new_tag text NOT NULL,
  new_label text,
  edited_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS dm_message_tag_edits_message
  ON dm_message_tag_edits (message_id);

-- Keep the chat bucket private. The API checks room/thread membership before
-- it creates a short-lived signed URL; the service-role key never reaches clients.
-- If CHAT_STORAGE_BUCKET is customized, create that bucket privately with the
-- same MIME and size limits in Supabase Storage.
DO $$
BEGIN
  IF to_regclass('storage.buckets') IS NOT NULL THEN
    INSERT INTO storage.buckets
      (id, name, public, file_size_limit, allowed_mime_types)
    VALUES
      ('chat-attachments', 'chat-attachments', false, 52428800,
       ARRAY['image/jpeg', 'image/png', 'image/webp', 'image/gif', 'video/mp4', 'video/webm'])
    ON CONFLICT (id) DO UPDATE SET
      public = false,
      file_size_limit = EXCLUDED.file_size_limit,
      allowed_mime_types = EXCLUDED.allowed_mime_types;
  END IF;
END
$$;

-- No client-facing policies are added: the web app uses its authenticated
-- FastAPI server and a server-only service-role key for Storage operations.
-- RLS with no policies prevents direct anon/authenticated Data API access.
ALTER TABLE message_attachments ENABLE ROW LEVEL SECURITY;
ALTER TABLE dm_message_attachments ENABLE ROW LEVEL SECURITY;
ALTER TABLE message_reactions ENABLE ROW LEVEL SECURITY;
ALTER TABLE dm_message_reactions ENABLE ROW LEVEL SECURITY;
ALTER TABLE dm_message_tag_edits ENABLE ROW LEVEL SECURITY;
