begin;

create table public.manual_prices (
  user_id  uuid not null default auth.uid() references auth.users (id) on delete cascade,
  symbol   text not null check (symbol = upper(symbol)),
  ltp      numeric(12, 2) not null check (ltp > 0),
  set_at   timestamptz not null default now(),
  primary key (user_id, symbol)
);

alter table public.manual_prices enable row level security;

create policy "own manual prices" on public.manual_prices
  for all to authenticated
  using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));

-- Shared prices: signed-in users may read them, only the price job writes them.
drop policy "insert prices" on public.market_prices;
drop policy "update prices" on public.market_prices;

-- Remove old manual prices from the shared table; the price job refills real ones.
delete from public.market_prices where source <> 'nepse';

commit;