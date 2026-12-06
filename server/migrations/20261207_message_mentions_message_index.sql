-- Support loading mentions by message ID and cascading message deletion.
CREATE INDEX IF NOT EXISTS message_mentions_message_id
  ON message_mentions (message_id);
