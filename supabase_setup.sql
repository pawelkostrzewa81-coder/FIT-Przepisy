-- Uruchom w Supabase: SQL Editor → New query → wklej → Run.
-- Skrypt można uruchomić ponownie, nie kasuje istniejących danych.

-- Zapisane plany
create table if not exists public.saved_plans (
    name text primary key,
    days jsonb not null,
    created_at timestamptz not null default now()
);

-- Dziennik: jeden wiersz na dzień
create table if not exists public.diary_days (
    day date primary key,
    data jsonb not null
);

-- Bez polityk RLS tabele czyta i zmienia tylko klucz „secret” aplikacji.
alter table public.saved_plans enable row level security;
alter table public.diary_days enable row level security;
grant select, insert, update, delete on public.saved_plans, public.diary_days to service_role;
