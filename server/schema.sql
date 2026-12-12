-- Run once in Supabase SQL Editor.

create table if not exists schools (
  school_id bigint generated always as identity primary key,
  name text not null,
  adapter text not null default 'demo_db',
  is_active boolean not null default true
);

create table users (
  user_id       bigint generated always as identity primary key,
  full_name     text not null default '',
  username      text not null,
  password_hash text not null,
  role          text not null default 'student'
                check (role in ('student','professor','admin','supervisor')),
  email                  text,
  school_id              bigint references schools(school_id),
  email_verified_at      timestamptz,
  school_staff_ref       text,
  school_identity_type   text check (school_identity_type is null or school_identity_type in ('student','employee')),
  school_department_id   text,
  school_department_name text,
  created_at    timestamptz not null default now(),
  presence_status text not null default 'online'
    check (presence_status in ('online','idle','dnd','offline')),
  presence_expires_at timestamptz,
  presence_updated_at timestamptz not null default now(),
  last_active_at timestamptz not null default now(),
  presence_manual boolean not null default false,
  presence_active boolean not null default false
);
create unique index users_username_exact on users (username);
create unique index users_email_lower on users (lower(email)) where email is not null;
create unique index users_school_identity_unique
  on users (school_id, school_identity_type, school_staff_ref)
  where school_id is not null and school_identity_type is not null and school_staff_ref is not null;

create table verification_codes (
  code_id   bigint generated always as identity primary key,
  role      text not null check (role in ('professor','admin','supervisor')),
  code      text not null unique,
  is_active boolean not null default true
);

-- Discord-style sessions: only a hash of the token is stored.
create table sessions (
  session_id   bigint generated always as identity primary key,
  user_id      bigint not null references users(user_id) on delete cascade,
  token_hash   text not null unique,
  device       text not null default '',
  created_at   timestamptz not null default now(),
  last_used_at timestamptz not null default now(),
  expires_at   timestamptz not null
);
create index sessions_user on sessions (user_id);

create table rooms (
  room_id         bigint generated always as identity primary key,
  room_name       text not null,
  description     text not null default '',
  host_id         bigint references users(user_id) on delete set null,
  invite_code     text not null unique,
  department_id   text,
  department_name text,
  logo            text,
  is_archived     boolean not null default false,
  archived_at     timestamptz,
  created_at      timestamptz not null default now(),
  school_id bigint references schools(school_id)
);

create table room_members (
  room_id            bigint not null references rooms(room_id) on delete cascade,
  user_id            bigint not null references users(user_id) on delete cascade,
  room_role          text not null default 'member' check (room_role in ('host','member')),
  can_send_messages  boolean,
  can_read_history   boolean,
  can_manage_members boolean,
  can_manage_room_settings boolean,
  can_forward_messages boolean,
  joined_at          timestamptz not null default now(),
  primary key (room_id, user_id)
);
create index room_members_user on room_members (user_id);

create table sub_rooms (
  sub_room_id   bigint generated always as identity primary key,
  room_id       bigint not null references rooms(room_id) on delete cascade,
  name          text not null,
  kind          text not null default 'text' check (kind in ('text','announcement')),
  visibility    text not null default 'public' check (visibility in ('public','private')),
  position      int  not null default 0,
  dm_user_a     bigint references users(user_id) on delete cascade,
  dm_user_b     bigint references users(user_id) on delete cascade,
  everyone_read boolean not null default true,
  everyone_send boolean not null default true,
  everyone_upload boolean not null default true,
  is_deleted    boolean not null default false,
  deleted_at    timestamptz,
  deleted_by    bigint references users(user_id) on delete set null
);
create index sub_rooms_room on sub_rooms (room_id);
create unique index sub_rooms_dm_pair on sub_rooms (room_id, dm_user_a, dm_user_b)
  where visibility = 'private';

create table messages (
  message_id    bigint generated always as identity primary key,
  sub_room_id   bigint not null references sub_rooms(sub_room_id) on delete cascade,
  sender_id     bigint not null references users(user_id),
  receiver_id   bigint references users(user_id) on delete set null,
  receiver_read boolean not null default false,
  content       text not null,
  tag           text not null default 'none'
                check (tag in ('none','announcement','question','emergency','wrong_sent','other')),
  tag_label     text,
  is_edited     boolean not null default false,
  edited_at     timestamptz,
  reply_to_message_id bigint references messages(message_id) on delete set null,
  forwarded_from_name text,
  forwarded_from_message_id bigint,
  created_at    timestamptz not null default now()
);
-- "give me messages after id X" (catch-up after a sleep) uses this index
create index messages_sub_room_id on messages (sub_room_id, message_id);

create table message_reply_notifications (
  reply_message_id bigint primary key references messages(message_id) on delete cascade,
  original_message_id bigint not null references messages(message_id) on delete cascade,
  target_user_id bigint not null references users(user_id) on delete cascade,
  source_sub_room_id bigint not null references sub_rooms(sub_room_id) on delete cascade,
  created_at timestamptz not null default now(),
  read_at timestamptz
);
create index message_reply_notifications_unread
  on message_reply_notifications(target_user_id, source_sub_room_id)
  where read_at is null;
alter table message_reply_notifications enable row level security;
 
create table room_read_cursors (
  user_id bigint not null references users(user_id) on delete cascade,
  sub_room_id bigint not null references sub_rooms(sub_room_id) on delete cascade,
  last_read_message_id bigint not null default 0,
  updated_at timestamptz not null default now(),
  primary key (user_id, sub_room_id)
);
create index room_read_cursors_sub_room on room_read_cursors (sub_room_id, user_id);

create table message_edits (
  edit_id     bigint generated always as identity primary key,
  message_id  bigint not null references messages(message_id) on delete cascade,
  old_content text not null,
  new_content text not null,
  edited_at   timestamptz not null default now()
);

create table message_tag_edits (
  tag_edit_id bigint generated always as identity primary key,
  message_id  bigint not null references messages(message_id) on delete cascade,
  old_tag     text not null,
  old_label   text,
  new_tag     text not null,
  new_label   text,
  edited_at   timestamptz not null default now()
);

create table filtered_words (
  word_id    bigint generated always as identity primary key,
  room_id    bigint references rooms(room_id) on delete cascade,  -- null = all rooms
  word       text not null,
  added_by   bigint references users(user_id) on delete set null,
  created_at timestamptz not null default now()
);

create table flagged_messages (
  id          bigint generated always as identity primary key,
  user_id     bigint not null references users(user_id) on delete cascade,
  sub_room_id bigint not null references sub_rooms(sub_room_id) on delete cascade,
  original    text not null,
  censored    text not null,
  category    text not null default 'filtered' check (category in ('filtered','suspicious')),
  flagged_at  timestamptz not null default now()
);

create table flagged_reads (
  flag_id  bigint not null references flagged_messages(id) on delete cascade,
  admin_id bigint not null references users(user_id) on delete cascade,
  read_at  timestamptz not null default now(),
  primary key (flag_id, admin_id)
);

create table room_bans (
  room_id   bigint not null references rooms(room_id) on delete cascade,
  user_id   bigint not null references users(user_id) on delete cascade,
  banned_by bigint references users(user_id) on delete set null,
  banned_at timestamptz not null default now(),
  primary key (room_id, user_id)
);

create table room_warnings (
  room_id    bigint not null references rooms(room_id) on delete cascade,
  user_id    bigint not null references users(user_id) on delete cascade,
  warn_count int not null default 0,
  primary key (room_id, user_id)
);

create table admin_departments (
  user_id       bigint not null references users(user_id) on delete cascade,
  department_id text not null,
  primary key (user_id, department_id)
);

create table department_bans (
  department_id text not null,
  user_id       bigint not null references users(user_id) on delete cascade,
  banned_by     bigint references users(user_id) on delete set null,
  banned_at     timestamptz not null default now(),
  primary key (department_id, user_id)
);

create table room_roles (
  role_id   bigint generated always as identity primary key,
  room_id   bigint not null references rooms(room_id) on delete cascade,
  role_name text not null check (char_length(role_name) between 1 and 30),
  system_key text check (system_key is null or system_key in ('student','professor')),
  unique (room_id, role_id)
);
create unique index room_roles_name_lower on room_roles (room_id, lower(role_name));
create unique index room_roles_system_key_unique on room_roles (room_id, system_key) where system_key is not null;

create table room_role_permissions (
  room_id bigint not null references rooms(room_id) on delete cascade,
  role_id bigint not null references room_roles(role_id) on delete cascade,
  can_send_messages boolean,
  can_read_history boolean,
  can_manage_members boolean,
  can_manage_room_settings boolean,
  can_mute_subrooms boolean,
  can_forward_messages boolean,
  primary key (room_id, role_id)
);
alter table room_role_permissions enable row level security;

create table room_member_roles (
  room_id bigint not null,
  user_id bigint not null,
  role_id bigint not null,
  primary key (room_id, user_id, role_id),
  foreign key (room_id, user_id)
    references room_members(room_id, user_id) on delete cascade,
  foreign key (room_id, role_id)
    references room_roles(room_id, role_id) on delete cascade
);

create table sub_room_role_perms (
  sub_room_id bigint not null references sub_rooms(sub_room_id) on delete cascade,
  role_id     bigint not null references room_roles(role_id) on delete cascade,
  can_read    boolean not null default false,
  can_send    boolean not null default false,
  can_upload  boolean not null default false,
  primary key (sub_room_id, role_id)
);
-- SECURITY: Supabase can expose tables in "public" through its own API.
-- We only use our own server, so lock every table. With RLS on and no
-- policies, Supabase's public API can read nothing.
alter table users              enable row level security;
alter table verification_codes enable row level security;
alter table sessions           enable row level security;
alter table rooms              enable row level security;
alter table room_members       enable row level security;
alter table sub_rooms          enable row level security;
alter table messages           enable row level security;
alter table message_edits      enable row level security;
alter table message_tag_edits  enable row level security;
alter table filtered_words     enable row level security;
alter table flagged_messages   enable row level security;
alter table flagged_reads      enable row level security;
alter table room_bans          enable row level security;
alter table room_warnings      enable row level security;
alter table admin_departments    enable row level security;
alter table department_bans      enable row level security;
alter table room_roles           enable row level security;
alter table room_member_roles    enable row level security;
alter table sub_room_role_perms  enable row level security;
alter table room_read_cursors     enable row level security;

-- Access codes for professor / admin sign-up. CHANGE THESE.
insert into verification_codes (role, code) values
  ('professor', 'CHANGE-ME-PROF'),
  ('admin',     'CHANGE-ME-ADMIN');

create table dm_threads (
  thread_id  bigint generated always as identity primary key,
  room_id    bigint not null references rooms(room_id) on delete cascade,
  user_a     bigint not null references users(user_id) on delete cascade,  -- lower id
  user_b     bigint not null references users(user_id) on delete cascade,  -- higher id
  created_by bigint not null references users(user_id) on delete cascade,
  created_at timestamptz not null default now(),
  check (user_a < user_b),
  unique (room_id, user_a, user_b)
);
create index dm_threads_a on dm_threads (user_a);
create index dm_threads_b on dm_threads (user_b);

create table dm_messages (
  message_id bigint generated always as identity primary key,
  thread_id  bigint not null references dm_threads(thread_id) on delete cascade,
  sender_id  bigint not null references users(user_id),
  content    text not null,
  tag        text not null default 'none'
             check (tag in ('none','announcement','question','emergency','wrong_sent','other')),
  tag_label  text,
  is_edited  boolean not null default false,
  edited_at  timestamptz,
  reply_to_message_id bigint references dm_messages(message_id) on delete set null,
  forwarded_from_name text,
  forwarded_from_message_id bigint,
  read_at    timestamptz,                -- set when the other person opens it
  created_at timestamptz not null default now()
);
create index dm_messages_thread on dm_messages (thread_id, message_id);
create index dm_messages_unread on dm_messages (thread_id) where read_at is null;

create table dm_reply_notifications (
  reply_message_id bigint primary key references dm_messages(message_id) on delete cascade,
  original_message_id bigint not null references dm_messages(message_id) on delete cascade,
  target_user_id bigint not null references users(user_id) on delete cascade,
  source_thread_id bigint not null references dm_threads(thread_id) on delete cascade,
  created_at timestamptz not null default now(),
  read_at timestamptz
);
create index dm_reply_notifications_unread
  on dm_reply_notifications(target_user_id, source_thread_id)
  where read_at is null;
alter table dm_reply_notifications enable row level security;

create table dm_message_edits (
  edit_id     bigint generated always as identity primary key,
  message_id  bigint not null references dm_messages(message_id) on delete cascade,
  old_content text not null,
  new_content text not null,
  edited_at   timestamptz not null default now()
);
create index dm_message_edits_msg on dm_message_edits (message_id);

alter table dm_threads       enable row level security;
alter table dm_messages      enable row level security;
alter table dm_message_edits enable row level security;

alter table flagged_messages alter column sub_room_id drop not null;
alter table flagged_messages add column thread_id bigint
  references dm_threads(thread_id) on delete cascade;
alter table flagged_messages add constraint flagged_one_place
  check ((sub_room_id is null) <> (thread_id is null));
create index flagged_messages_time on flagged_messages (flagged_at desc);

-- optional: old rooms get their host's school department
update rooms r set department_id = u.school_department_id,
                   department_name = u.school_department_name
from users u where u.user_id = r.host_id and r.department_id is null;
-- Room mentions are stored by user ID and content position so duplicate full names remain unambiguous.
create table message_mentions (
  mention_id bigint generated always as identity primary key,
  message_id bigint not null references messages(message_id) on delete cascade,
  user_id bigint not null references users(user_id) on delete cascade,
  start_index integer not null check (start_index >= 0),
  end_index integer not null check (end_index > start_index),
  mention_text text not null check (char_length(mention_text) between 2 and 101),
  created_at timestamptz not null default now(),
  constraint message_mentions_unique_position unique (message_id, user_id, start_index)
);
create index message_mentions_user_message on message_mentions (user_id, message_id);
alter table message_mentions enable row level security;


-- Per-account emoji usage powers the synchronized Frequently Used emoji category.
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
