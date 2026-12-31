-- Website subscriptions: one row per account, written only by the server functions.
create table if not exists public.entitlements (
  user_id uuid primary key references auth.users(id) on delete cascade,
  lifetime boolean not null default false,
  monthly_status text,
  monthly_until timestamptz,
  trial_used boolean not null default false,
  stripe_customer text unique,
  stripe_subscription text,
  updated_at timestamptz not null default now()
);
alter table public.entitlements enable row level security;
revoke all on public.entitlements from anon, authenticated;
grant select (user_id, lifetime, monthly_status, monthly_until, trial_used) on public.entitlements to authenticated;
drop policy if exists "own entitlement: read" on public.entitlements;
create policy "own entitlement: read" on public.entitlements for select to authenticated using ((select auth.uid()) = user_id);
