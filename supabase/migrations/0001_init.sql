-- VietTravel initial schema: trips, plans, chat_sessions
-- All tables are multi-tenant via RLS on auth.uid().

create extension if not exists "pgcrypto";

-- ----------------------------------------------------------------- trips

create table if not exists public.trips (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null default auth.uid(),
    title text not null,
    destination text,
    status text not null default 'draft',
    start_date date,
    end_date date,
    created_at timestamptz not null default now()
);

-- ----------------------------------------------------------------- plans

create table if not exists public.plans (
    id uuid primary key default gen_random_uuid(),
    trip_id uuid references public.trips (id) on delete set null,
    user_id uuid not null default auth.uid(),
    version integer not null default 1,
    payload jsonb not null default '{}'::jsonb,
    created_at timestamptz not null default now()
);

-- ---------------------------------------------------------- chat_sessions

create table if not exists public.chat_sessions (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null default auth.uid(),
    trip_id uuid references public.trips (id) on delete set null,
    messages jsonb not null default '[]'::jsonb,
    updated_at timestamptz not null default now()
);

-- ------------------------------------------------------------------- RLS

alter table public.trips enable row level security;
alter table public.plans enable row level security;
alter table public.chat_sessions enable row level security;

-- trips
create policy "trips_select_own" on public.trips
    for select using (auth.uid() = user_id);
create policy "trips_insert_own" on public.trips
    for insert with check (auth.uid() = user_id);
create policy "trips_update_own" on public.trips
    for update using (auth.uid() = user_id);
create policy "trips_delete_own" on public.trips
    for delete using (auth.uid() = user_id);

-- plans
create policy "plans_select_own" on public.plans
    for select using (auth.uid() = user_id);
create policy "plans_insert_own" on public.plans
    for insert with check (auth.uid() = user_id);
create policy "plans_update_own" on public.plans
    for update using (auth.uid() = user_id);
create policy "plans_delete_own" on public.plans
    for delete using (auth.uid() = user_id);

-- chat_sessions
create policy "chat_sessions_select_own" on public.chat_sessions
    for select using (auth.uid() = user_id);
create policy "chat_sessions_insert_own" on public.chat_sessions
    for insert with check (auth.uid() = user_id);
create policy "chat_sessions_update_own" on public.chat_sessions
    for update using (auth.uid() = user_id);
create policy "chat_sessions_delete_own" on public.chat_sessions
    for delete using (auth.uid() = user_id);

-- ------------------------------------------------------------ indexes

create index if not exists idx_trips_user on public.trips (user_id, created_at desc);
create index if not exists idx_plans_user on public.plans (user_id, created_at desc);
create index if not exists idx_chat_sessions_user on public.chat_sessions (user_id, updated_at desc);
