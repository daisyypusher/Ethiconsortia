-- Complete the web chat schema used by chat_media.py and dm.py.
-- Safe to run repeatedly; the server migration runner applies each file once.

-- Attachment IDs share one sequence because the API resolves IDs across both tables.
CREATE SEQUENCE IF NOT EXISTS public.chat_attachment_id_seq;

CREATE TABLE IF NOT EXISTS message_attachments (
  attachment_id bigint PRIMARY KEY DEFAULT nextval('public.chat_attachment_id_seq'),
  message_id bigint NOT NULL REFERENCES messages(message_id) ON DELETE CASCADE,
  uploader_id bigint REFERENCES users(user_id) ON DELETE SET NULL,
  original_name text NOT NULL CHECK (char_length(original_name) BETWEEN 1 AND 180),
  storage_path text NOT NULL UNIQUE,
  mime_type text NOT NULL CHECK (mime_type IN (
    'image/jpeg', 'image/png', 'image/webp', 'image/gif', 'video/mp4', 'video/webm'
  )),
  file_size bigint NOT NULL CHECK (file_size > 0 AND file_size <= 52428800),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT message_attachments_type_size_check CHECK (
    (mime_type IN ('image/jpeg', 'image/png', 'image/webp', 'image/gif') AND file_size <= 10485760)
    OR (mime_type IN ('video/mp4', 'video/webm') AND file_size <= 52428800)
  )
);
CREATE INDEX IF NOT EXISTS message_attachments_message
  ON message_attachments (message_id, attachment_id);

CREATE TABLE IF NOT EXISTS dm_message_attachments (
  attachment_id bigint PRIMARY KEY DEFAULT nextval('public.chat_attachment_id_seq'),
  message_id bigint NOT NULL REFERENCES dm_messages(message_id) ON DELETE CASCADE,
  uploader_id bigint REFERENCES users(user_id) ON DELETE SET NULL,
  original_name text NOT NULL CHECK (char_length(original_name) BETWEEN 1 AND 180),
  storage_path text NOT NULL UNIQUE,
  mime_type text NOT NULL CHECK (mime_type IN (
    'image/jpeg', 'image/png', 'image/webp', 'image/gif', 'video/mp4', 'video/webm'
  )),
  file_size bigint NOT NULL CHECK (file_size > 0 AND file_size <= 52428800),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT dm_message_attachments_type_size_check CHECK (
    (mime_type IN ('image/jpeg', 'image/png', 'image/webp', 'image/gif') AND file_size <= 10485760)
    OR (mime_type IN ('video/mp4', 'video/webm') AND file_size <= 52428800)
  )
);
CREATE INDEX IF NOT EXISTS dm_message_attachments_message
  ON dm_message_attachments (message_id, attachment_id);

-- Existing deployments used independent identity sequences. Replace them with
-- one shared sequence so /attachments/{attachment_id}/url is unambiguous.
ALTER TABLE message_attachments
  ALTER COLUMN attachment_id DROP IDENTITY IF EXISTS;
ALTER TABLE dm_message_attachments
  ALTER COLUMN attachment_id DROP IDENTITY IF EXISTS;
ALTER TABLE message_attachments
  ALTER COLUMN attachment_id SET DEFAULT nextval('public.chat_attachment_id_seq');
ALTER TABLE dm_message_attachments
  ALTER COLUMN attachment_id SET DEFAULT nextval('public.chat_attachment_id_seq');

-- Keep attachment metadata if an account is deleted; the object can then be
-- cleaned up by storage maintenance without cascading away its message link.
ALTER TABLE message_attachments
  DROP CONSTRAINT IF EXISTS message_attachments_uploader_id_fkey;
ALTER TABLE message_attachments
  ADD CONSTRAINT message_attachments_uploader_id_fkey
  FOREIGN KEY (uploader_id) REFERENCES users(user_id) ON DELETE SET NULL;
ALTER TABLE dm_message_attachments
  DROP CONSTRAINT IF EXISTS dm_message_attachments_uploader_id_fkey;
ALTER TABLE dm_message_attachments
  ADD CONSTRAINT dm_message_attachments_uploader_id_fkey
  FOREIGN KEY (uploader_id) REFERENCES users(user_id) ON DELETE SET NULL;

SELECT setval(
  'public.chat_attachment_id_seq',
  GREATEST(
    COALESCE((SELECT max(attachment_id) FROM message_attachments), 0),
    COALESCE((SELECT max(attachment_id) FROM dm_message_attachments), 0)
  ) + 1,
  false
);

-- Resolve any pre-existing numeric ID overlap between the two attachment tables.
UPDATE dm_message_attachments d
SET attachment_id = nextval('public.chat_attachment_id_seq')
WHERE EXISTS (
  SELECT 1 FROM message_attachments r WHERE r.attachment_id = d.attachment_id
);

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.message_attachments'::regclass
      AND conname = 'message_attachments_type_size_check'
  ) THEN
    ALTER TABLE message_attachments ADD CONSTRAINT message_attachments_type_size_check
      CHECK (
        (mime_type IN ('image/jpeg', 'image/png', 'image/webp', 'image/gif') AND file_size <= 10485760)
        OR (mime_type IN ('video/mp4', 'video/webm') AND file_size <= 52428800)
      );
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint
    WHERE conrelid = 'public.dm_message_attachments'::regclass
      AND conname = 'dm_message_attachments_type_size_check'
  ) THEN
    ALTER TABLE dm_message_attachments ADD CONSTRAINT dm_message_attachments_type_size_check
      CHECK (
        (mime_type IN ('image/jpeg', 'image/png', 'image/webp', 'image/gif') AND file_size <= 10485760)
        OR (mime_type IN ('video/mp4', 'video/webm') AND file_size <= 52428800)
      );
  END IF;
END
$$;

CREATE TABLE IF NOT EXISTS message_reactions (
  reaction_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  message_id bigint NOT NULL REFERENCES messages(message_id) ON DELETE CASCADE,
  user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  emoji text NOT NULL CHECK (char_length(emoji) BETWEEN 1 AND 16),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (message_id, user_id, emoji)
);
CREATE INDEX IF NOT EXISTS message_reactions_message
  ON message_reactions (message_id);

CREATE TABLE IF NOT EXISTS dm_message_reactions (
  reaction_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  message_id bigint NOT NULL REFERENCES dm_messages(message_id) ON DELETE CASCADE,
  user_id bigint NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  emoji text NOT NULL CHECK (char_length(emoji) BETWEEN 1 AND 16),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (message_id, user_id, emoji)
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
