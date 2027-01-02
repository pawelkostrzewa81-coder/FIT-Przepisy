-- Uruchom raz w Supabase: SQL Editor → New query → wklej → Run.
create table if not exists public.saved_plans (
    name text primary key,
    days jsonb not null,
    created_at timestamptz not null default now()
);

-- Bez polityk RLS tabelę czyta i zmienia tylko klucz „secret” aplikacji.
alter table public.saved_plans enable row level security;
grant select, insert, update, delete on public.saved_plans to service_role;
