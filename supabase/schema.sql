-- Supabase / PostgreSQL schema for MRU-VOICE-AGENT
-- Run this SQL in the Supabase SQL Editor before switching DATABASE_BACKEND=supabase.

create extension if not exists "pgcrypto";

create table if not exists public.enquiries (
    id uuid primary key default gen_random_uuid(),
    session_id text,
    student_name text not null,
    email text not null,
    phone text not null,
    program_interest text not null,
    qualification text default '',
    message text default '',
    source text not null default 'web_voice_agent',
    status text not null default 'new' check (status in ('new', 'contacted', 'resolved')),
    created_at timestamptz not null default timezone('utc', now())
);

create index if not exists idx_enquiries_created_at on public.enquiries (created_at desc);
create index if not exists idx_enquiries_status on public.enquiries (status);

create table if not exists public.appointments (
    id uuid primary key default gen_random_uuid(),
    session_id text,
    student_name text not null,
    email text not null,
    phone text not null,
    program_interest text not null,
    preferred_date date not null,
    preferred_time text not null,
    counseling_mode text not null default 'phone' check (counseling_mode in ('phone', 'video', 'campus')),
    notes text default '',
    status text not null default 'scheduled' check (status in ('scheduled', 'completed', 'cancelled')),
    created_at timestamptz not null default timezone('utc', now())
);

create index if not exists idx_appointments_date_time on public.appointments (preferred_date, preferred_time);
create index if not exists idx_appointments_status on public.appointments (status);

create table if not exists public.call_logs (
    session_id text primary key,
    model text not null,
    turn_count integer not null default 0,
    started_at timestamptz not null default timezone('utc', now()),
    ended_at timestamptz,
    status text not null default 'active' check (status in ('active', 'ended'))
);

-- Enable Row Level Security and keep direct public anonymous reads/writes locked down
-- because the FastAPI backend accesses Supabase using the server-side key.
alter table public.enquiries enable row level security;
alter table public.appointments enable row level security;
alter table public.call_logs enable row level security;
