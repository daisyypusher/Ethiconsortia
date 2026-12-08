ALTER TABLE messages ADD COLUMN IF NOT EXISTS forwarded_from_name text;
ALTER TABLE messages ADD COLUMN IF NOT EXISTS forwarded_from_message_id bigint;
ALTER TABLE dm_messages ADD COLUMN IF NOT EXISTS forwarded_from_name text;
ALTER TABLE dm_messages ADD COLUMN IF NOT EXISTS forwarded_from_message_id bigint;
