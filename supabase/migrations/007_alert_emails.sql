alter table public.notify_settings
  add column alert_emails text[] not null default '{}'
  check (cardinality(alert_emails) <= 3);