begin;

-- The day's high and low, so a touch between two checks isn't missed.
alter table public.market_prices
  add column day_high  numeric(12, 2),
  add column day_low   numeric(12, 2),
  add column trade_date date;

-- One closing price per stock per day, for "this week" in the summary.
create table public.price_history (
  symbol      text not null check (symbol = upper(symbol)),
  trade_date  date not null,
  close       numeric(12, 2) not null check (close > 0),
  primary key (symbol, trade_date)
);
alter table public.price_history enable row level security;
create policy "read history" on public.price_history for select to authenticated using (true);

-- A plan: a target range on a stock, owned or not, with its mode and alert state.
create table public.plans (
  id           bigint generated always as identity primary key,
  user_id      uuid not null default auth.uid() references auth.users (id) on delete cascade,
  symbol       text not null check (symbol = upper(symbol) and length(symbol) between 1 and 20),
  direction    text not null check (direction in ('sell', 'buy')),
  low          numeric(12, 2) not null check (low > 0),
  high         numeric(12, 2) not null check (high >= low),
  stop         numeric(12, 2) check (stop > 0),
  near_pct     numeric(5, 2) not null default 2 check (near_pct between 0 and 20),
  mode         text not null default 'summary' check (mode in ('watch', 'summary', 'alert')),
  note         text,
  -- written by the price job: has each alert fired since the price last left the zone?
  zone_fired   boolean not null default false,
  near_fired   boolean not null default false,
  stop_fired   boolean not null default false,
  created_at   timestamptz not null default now()
);
create index plans_symbol_idx on public.plans (symbol) where mode = 'alert';
alter table public.plans enable row level security;
create policy "own plans" on public.plans for all to authenticated
  using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));

-- What each user wants to receive.
create table public.notify_settings (
  user_id                uuid primary key default auth.uid() references auth.users (id) on delete cascade,
  email_on               boolean not null default true,
  summary_on             boolean not null default true,
  telegram_on            boolean not null default true,
  telegram_code          text unique,
  telegram_code_expires  timestamptz,
  updated_at             timestamptz not null default now()
);
alter table public.notify_settings enable row level security;
create policy "own notify settings" on public.notify_settings for all to authenticated
  using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));

-- Telegram chats, linked by the price job when someone sends the bot their code.
create table public.telegram_links (
  user_id    uuid primary key references auth.users (id) on delete cascade,
  chat_id    bigint not null,
  linked_at  timestamptz not null default now()
);
alter table public.telegram_links enable row level security;
create policy "see own link" on public.telegram_links for select to authenticated using (user_id = (select auth.uid()));
create policy "remove own link" on public.telegram_links for delete to authenticated using (user_id = (select auth.uid()));

-- Every alert sent, so you can see what went out and when.
create table public.alert_log (
  id        bigint generated always as identity primary key,
  user_id   uuid not null references auth.users (id) on delete cascade,
  plan_id   bigint references public.plans (id) on delete set null,
  symbol    text not null,
  kind      text not null check (kind in ('near', 'zone', 'stop', 'summary')),
  channel   text not null check (channel in ('email', 'telegram')),
  price     numeric(12, 2),
  ok        boolean not null,
  sent_at   timestamptz not null default now()
);
create index alert_log_user_idx on public.alert_log (user_id, sent_at desc);
alter table public.alert_log enable row level security;
create policy "see own alerts" on public.alert_log for select to authenticated using (user_id = (select auth.uid()));

commit;