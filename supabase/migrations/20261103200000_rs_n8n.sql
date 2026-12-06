-- What the RS n8n workflows need on top of the tables built by hand. Adds only: no column or row is dropped or rewritten.
-- New tables have RLS on and no policies, like the old ones: only the database role n8n connects with reaches them.

-- shops: how a shop is reached (channel-neutral), and its language for the messages written in code
alter table public.shops
  add column if not exists channel text,
  add column if not exists external_id text,
  add column if not exists language text,
  add column if not exists hours text;
create unique index if not exists shops_channel_external_uq on public.shops (channel, external_id) where external_id is not null;

-- orders: the status text is draft / card_shown / approved / rendering / sent / delivered
alter table public.orders
  add column if not exists card_version integer not null default 0,
  add column if not exists card_line text,
  add column if not exists card_images jsonb,
  add column if not exists card_shown_at timestamptz,
  add column if not exists changed_at timestamptz,
  add column if not exists updated_at timestamptz not null default now(),
  add column if not exists scene text,
  add column if not exists images_status text,
  add column if not exists images_started_at timestamptz,
  add column if not exists render_job_id text,
  add column if not exists render_attempts integer not null default 0;
create index if not exists orders_shop_status_idx on public.orders (shop_id, status, updated_at desc);

-- photos: the shop's originals and the images made from them (kind original / scene / angle / backup)
alter table public.photos
  add column if not exists order_id uuid references public.orders (id),
  add column if not exists kind text not null default 'original',
  add column if not exists media_group_id text,
  add column if not exists channel_file_id text,
  add column if not exists public_url text,
  add column if not exists scene text,
  add column if not exists angle text,
  add column if not exists source_photo_id uuid references public.photos (id),
  add column if not exists generation integer not null default 0;
create index if not exists photos_order_kind_idx on public.photos (order_id, kind, created_at);
create unique index if not exists photos_shop_file_uq on public.photos (shop_id, channel_file_id) where channel_file_id is not null;

-- videos: which render, which card, and what the reviewer said
alter table public.videos
  add column if not exists render_id text,
  add column if not exists card_version integer,
  add column if not exists attempt integer not null default 1,
  add column if not exists review jsonb,
  add column if not exists warnings jsonb,
  add column if not exists sent_at timestamptz;
create index if not exists videos_order_idx on public.videos (order_id, created_at desc);

-- cost_log: the endpoint and request of a paid call; "estimated" when the provider did not return the cost
alter table public.cost_log
  add column if not exists shop_id uuid references public.shops (id),
  add column if not exists endpoint text,
  add column if not exists request_id text,
  add column if not exists estimated boolean not null default false;

-- messages: what the shop and the bot said. The digit check reads the shop's own words here; external_id stops a repeated update being handled twice
create table if not exists public.messages (
  id uuid primary key default gen_random_uuid(),
  shop_id uuid not null references public.shops (id),
  order_id uuid references public.orders (id),
  role text not null,
  text text,
  external_id text,
  media_group_id text,
  created_at timestamptz not null default now()
);
create unique index if not exists messages_external_uq on public.messages (external_id) where external_id is not null;
create index if not exists messages_shop_idx on public.messages (shop_id, role, created_at desc);
create index if not exists messages_order_idx on public.messages (order_id, role);
create index if not exists messages_group_idx on public.messages (media_group_id) where media_group_id is not null;
alter table public.messages enable row level security;

-- exec_context: which shop and order an n8n execution works for, so RS Error can tell the right shop
create table if not exists public.exec_context (
  execution_id text primary key,
  workflow text,
  shop_id uuid references public.shops (id),
  order_id uuid references public.orders (id),
  created_at timestamptz not null default now()
);
alter table public.exec_context enable row level security;

-- error_log: every error RS Error saw, and a review that failed twice
create table if not exists public.error_log (
  id uuid primary key default gen_random_uuid(),
  workflow text,
  execution_id text,
  shop_id uuid references public.shops (id),
  order_id uuid references public.orders (id),
  level text not null default 'error',
  message text,
  created_at timestamptz not null default now()
);
create index if not exists error_log_shop_idx on public.error_log (shop_id, created_at desc);
alter table public.error_log enable row level security;

-- cache: get_catalogue's copy of the render service's catalogue
create table if not exists public.cache (
  key text primary key,
  value jsonb not null,
  fetched_at timestamptz not null default now()
);
alter table public.cache enable row level security;

-- chat_memory: the agent's Postgres chat memory, keyed by shop. Made here (the node would make it without RLS)
create table if not exists public.chat_memory (
  id serial primary key,
  session_id varchar(255) not null,
  message jsonb not null
);
create index if not exists chat_memory_session_idx on public.chat_memory (session_id, id);
alter table public.chat_memory enable row level security;
