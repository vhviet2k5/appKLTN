-- VietTravel 0002: trip management + expense tracking
-- Adds trip lifecycle columns and an expenses table (VND only).

-- ------------------------------------------------------- trips: new columns

alter table public.trips add column if not exists followed boolean not null default false;
alter table public.trips add column if not exists budget numeric(14, 2);
alter table public.trips add column if not exists notes text;

-- Status values used by app + agent:
--   draft | planning | ongoing | completed | cancelled
alter table public.trips drop constraint if exists trips_status_check;
alter table public.trips add constraint trips_status_check
    check (status in ('draft', 'planning', 'ongoing', 'completed', 'cancelled'));

-- ----------------------------------------------------------------- expenses

create table if not exists public.expenses (
    id uuid primary key default gen_random_uuid(),
    trip_id uuid not null references public.trips (id) on delete cascade,
    user_id uuid not null default auth.uid(),
    location text not null default '',
    description text not null default '',
    amount numeric(14, 2) not null,
    category text not null default 'other',
    spent_at date not null default current_date,
    created_at timestamptz not null default now()
);

alter table public.expenses enable row level security;

create policy "expenses_select_own" on public.expenses
    for select using (auth.uid() = user_id);
create policy "expenses_insert_own" on public.expenses
    for insert with check (auth.uid() = user_id);
create policy "expenses_update_own" on public.expenses
    for update using (auth.uid() = user_id);
create policy "expenses_delete_own" on public.expenses
    for delete using (auth.uid() = user_id);

create index if not exists idx_expenses_trip on public.expenses (trip_id, spent_at);
create index if not exists idx_trips_followed on public.trips (user_id) where followed;
