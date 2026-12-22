begin;

create table public.wacc_overrides (
  user_id     uuid not null default auth.uid() references auth.users (id) on delete cascade,
  symbol      text not null check (symbol = upper(symbol)),
  wacc        numeric(14, 4) not null check (wacc > 0),
  updated_at  timestamptz not null default now(),
  primary key (user_id, symbol)
);

alter table public.wacc_overrides enable row level security;

create policy "own wacc overrides" on public.wacc_overrides
  for all to authenticated
  using (user_id = (select auth.uid())) with check (user_id = (select auth.uid()));

commit;