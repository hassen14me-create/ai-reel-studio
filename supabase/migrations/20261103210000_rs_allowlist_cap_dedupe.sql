-- Who may use the bot, how many fal images a shop may make in a day, and one alert per failure. Adds only: no column or row is dropped or rewritten.
-- New tables have RLS on and no policies, like the others: only the database role n8n connects with reaches them.

-- allowed_chats: only a chat in this table reaches the agent. Add a shop with
--   insert into allowed_chats (channel, external_id, note) values ('telegram', '<chat id>', '<shop name>');
-- and remove one with a delete on the same two columns. A removal takes effect on the shop's next message; work already started finishes.
create table if not exists public.allowed_chats (
  channel text not null,
  external_id text not null,
  note text,
  created_at timestamptz not null default now(),
  primary key (channel, external_id)
);
alter table public.allowed_chats enable row level security;
-- Add your own Telegram chat id to allowed_chats, for example:
-- insert into public.allowed_chats (channel, external_id, note) values ('telegram', '<TELEGRAM_CHAT_ID>', 'Hassan') on conflict do nothing;

-- blocked_chats: who wrote and was not allowed (so you can see whom to add). last_notified keeps the polite line to once an hour per chat.
create table if not exists public.blocked_chats (
  channel text not null,
  external_id text not null,
  label text,
  attempts integer not null default 1,
  first_seen timestamptz not null default now(),
  last_seen timestamptz not null default now(),
  last_notified timestamptz,
  primary key (channel, external_id)
);
alter table public.blocked_chats enable row level security;

-- shops.fal_daily_cap: fal image calls a shop may make in a day (the day turns at midnight Baghdad time); change one shop with an update on this column
alter table public.shops add column if not exists fal_daily_cap integer not null default 10;
create index if not exists cost_log_fal_day_idx on public.cost_log (shop_id, created_at) where provider = 'fal';

-- error_dedupe: RS Error alerts once per key in two minutes (the key is the shop, or the error's text when no shop is known)
create table if not exists public.error_dedupe (
  key text primary key,
  at timestamptz not null default now()
);
alter table public.error_dedupe enable row level security;
