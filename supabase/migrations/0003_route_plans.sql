-- VietTravel 0003: manual map planner
-- Stores the route a user drew by hand on the /planner map: origin,
-- destination, the stops they picked along the way, and the last drawn road
-- geometry. Distinct from `plans`, which holds agent-written day-by-day
-- itineraries.

create table if not exists public.route_plans (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null default auth.uid(),
    trip_id uuid references public.trips (id) on delete cascade,
    name text not null default '',
    origin jsonb,
    destination jsonb,
    stops jsonb not null default '[]'::jsonb,
    geometry jsonb not null default '[]'::jsonb,
    geometry_source text not null default 'osrm',
    corridor_km numeric(6, 2) not null default 15,
    total_distance_km numeric(10, 2),
    total_duration_min numeric(10, 2),
    optimize_order boolean not null default false,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now()
);

alter table public.route_plans enable row level security;

create policy "route_plans_select_own" on public.route_plans
    for select using (auth.uid() = user_id);
create policy "route_plans_insert_own" on public.route_plans
    for insert with check (auth.uid() = user_id);
create policy "route_plans_update_own" on public.route_plans
    for update using (auth.uid() = user_id);
create policy "route_plans_delete_own" on public.route_plans
    for delete using (auth.uid() = user_id);

-- One map plan per trip; drafts (trip_id null) are unconstrained.
create unique index if not exists idx_route_plans_trip
    on public.route_plans (trip_id) where trip_id is not null;
create index if not exists idx_route_plans_user
    on public.route_plans (user_id, updated_at desc);

-- Keep updated_at honest so "most recently edited plan" ordering works.
create or replace function public.touch_route_plan_updated_at()
returns trigger language plpgsql as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

drop trigger if exists trg_route_plans_updated_at on public.route_plans;
create trigger trg_route_plans_updated_at
    before update on public.route_plans
    for each row execute function public.touch_route_plan_updated_at();
