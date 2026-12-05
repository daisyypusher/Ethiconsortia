-- Support the per-conversation message flood checks without scanning full histories.
CREATE INDEX IF NOT EXISTS messages_sender_sub_room_created_at_idx
  ON public.messages (sender_id, sub_room_id, created_at DESC);

CREATE INDEX IF NOT EXISTS dm_messages_sender_thread_created_at_idx
  ON public.dm_messages (sender_id, thread_id, created_at DESC);
