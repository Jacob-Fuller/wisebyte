-- Accounts allowed to check out while a Stripe test key is set. Never readable or writable by users.
alter table public.entitlements add column if not exists tester boolean not null default false;
