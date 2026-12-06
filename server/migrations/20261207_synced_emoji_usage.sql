create table if not exists user_emoji_usage (
  user_id bigint not null references users(user_id) on delete cascade,
  emoji text not null check (char_length(emoji) between 1 and 16),
  usage_count integer not null default 1 check (usage_count between 1 and 1000000),
  last_used_at timestamptz not null default now(),
  primary key (user_id, emoji)
);

create index if not exists user_emoji_usage_rank
  on user_emoji_usage (user_id, usage_count desc, last_used_at desc);

alter table user_emoji_usage enable row level security;
revoke all on table user_emoji_usage from anon, authenticated;
