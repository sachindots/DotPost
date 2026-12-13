-- DotPost initial schema.
-- The backend uses the service key (bypasses RLS). The dashboard signs in with
-- Google through Supabase Auth and may only touch rows when its email is in
-- allowed_users. Platform tokens are encrypted by the backend with a key that
-- never enters the database.
--
-- The owner's email is NOT in this file (the repo is public). Add it after
-- applying, as in supabase/seed.example.sql.

create type platform as enum ('youtube', 'instagram', 'x', 'linkedin');
create type agent_power as enum ('drafts', 'queue');
create type post_status as enum ('idea', 'draft', 'scheduled', 'posted', 'failed', 'cancelled');
create type target_status as enum (
  'draft', 'scheduled', 'posting', 'platform_scheduled', 'posted', 'failed', 'held', 'cancelled'
);
create type actor as enum ('owner', 'claude_code', 'builtin_agent');

-- who may use the dashboard -------------------------------------------------
create table public.allowed_users (
  email text primary key check (email = lower(email)),
  created_at timestamptz not null default now()
);

create or replace function public.is_owner()
returns boolean
language sql
stable
security definer
set search_path = ''
as $$
  select exists (
    select 1 from public.allowed_users
    where email = lower(coalesce(auth.jwt() ->> 'email', ''))
  );
$$;

create or replace function public.touch_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

-- settings: exactly one row ------------------------------------------------
create table public.settings (
  id smallint primary key default 1 check (id = 1),
  paused boolean not null default false,
  platform_enabled jsonb not null default
    '{"youtube": true, "instagram": true, "x": false, "linkedin": false}'::jsonb,
  fallback_time time not null default '19:30',
  timezone text not null default 'Asia/Kolkata',
  quiet_hours jsonb,
  model_provider text,
  x_monthly_limit_usd numeric(10, 2) not null default 5,
  x_spend_month_usd numeric(10, 4) not null default 0,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
insert into public.settings default values;

-- accounts -------------------------------------------------------------------
create table public.accounts (
  id uuid primary key default gen_random_uuid(),
  platform platform not null,
  handle text not null,
  external_id text,
  display_name text,
  credentials_encrypted text not null,
  token_expires_at timestamptz,
  enabled boolean not null default true,
  agent_power agent_power not null default 'drafts',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (platform, external_id)
);

-- media found or cut by the laptop helper ------------------------------------
create table public.media (
  id uuid primary key default gen_random_uuid(),
  kind text not null check (kind in ('long', 'short', 'reel', 'x_clip', 'image')),
  source_path text,
  drive_file_id text,
  public_url text,
  mime_type text,
  duration_s numeric,
  size_bytes bigint,
  status text not null default 'new',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- posts and where each one goes ------------------------------------------------
create table public.posts (
  id uuid primary key default gen_random_uuid(),
  base_text text not null default '',
  media jsonb not null default '[]'::jsonb,   -- [{kind, url, path, mime_type}]
  thread jsonb not null default '[]'::jsonb,  -- extra X posts
  status post_status not null default 'draft',
  created_by actor not null default 'owner',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table public.post_targets (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references public.posts (id) on delete cascade,
  account_id uuid not null references public.accounts (id) on delete restrict,
  text_override text,
  first_comment text,
  options jsonb not null default '{}'::jsonb,
  scheduled_at timestamptz not null,
  next_attempt_at timestamptz not null,
  status target_status not null default 'draft',
  retry_count smallint not null default 0,
  last_error text,
  platform_post_id text,
  platform_url text,
  cost_usd numeric(10, 4) not null default 0,
  posted_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index post_targets_due on public.post_targets (status, next_attempt_at);
create index post_targets_post on public.post_targets (post_id);
create index post_targets_account on public.post_targets (account_id);

create table public.youtube_meta (
  target_id uuid primary key references public.post_targets (id) on delete cascade,
  title text not null,
  description text,
  tags text[] not null default '{}',
  chapters jsonb,
  cover_media_id uuid references public.media (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- reusable lists ----------------------------------------------------------------
create table public.hashtag_sets (
  id uuid primary key default gen_random_uuid(),
  name text not null unique,
  items text[] not null default '{}',
  created_at timestamptz not null default now()
);

create table public.saved_replies (
  id uuid primary key default gen_random_uuid(),
  name text not null unique,
  body text not null,
  created_at timestamptz not null default now()
);

-- engagement ------------------------------------------------------------------
create table public.comments (
  id uuid primary key default gen_random_uuid(),
  target_id uuid not null references public.post_targets (id) on delete cascade,
  platform_comment_id text not null,
  author text,
  body text,
  reply_draft text,
  reply_status text not null default 'none'
    check (reply_status in ('none', 'drafted', 'approved', 'sent', 'rejected')),
  created_at timestamptz not null default now(),
  unique (target_id, platform_comment_id)
);

-- analytics: append-only daily snapshots, kept forever ---------------------------
create table public.post_stats (
  target_id uuid not null references public.post_targets (id) on delete cascade,
  captured_on date not null,
  views bigint, likes bigint, comments bigint, shares bigint, saves bigint,
  watch_time_s bigint,
  extra jsonb,
  created_at timestamptz not null default now(),
  primary key (target_id, captured_on)
);

create table public.account_stats (
  account_id uuid not null references public.accounts (id) on delete cascade,
  captured_on date not null,
  followers bigint,
  reach bigint,
  extra jsonb,
  created_at timestamptz not null default now(),
  primary key (account_id, captured_on)
);

-- short links -------------------------------------------------------------------
create table public.short_links (
  code text primary key,
  target_url text not null,
  post_id uuid references public.posts (id) on delete set null,
  created_at timestamptz not null default now()
);

create table public.link_clicks (
  id bigint generated always as identity primary key,
  code text not null references public.short_links (code) on delete cascade,
  clicked_at timestamptz not null default now(),
  referrer text,
  created_at timestamptz not null default now()
);

-- ideas, approvals, audit ---------------------------------------------------------
create table public.ideas (
  id uuid primary key default gen_random_uuid(),
  body text not null,
  tags text[] not null default '{}',
  status text not null default 'open' check (status in ('open', 'used', 'dropped')),
  created_at timestamptz not null default now()
);

create table public.approvals (
  id uuid primary key default gen_random_uuid(),
  kind text not null check (kind in ('post', 'comment_reply', 'repost')),
  item_id uuid not null,
  telegram_message_id bigint,
  decision text check (decision in ('approved', 'rejected')),
  decided_at timestamptz,
  created_at timestamptz not null default now()
);

create table public.agent_runs (
  id uuid primary key default gen_random_uuid(),
  agent actor not null,
  task text not null,
  tools_called jsonb not null default '[]'::jsonb,
  result text,
  created_at timestamptz not null default now()
);

-- updated_at triggers ---------------------------------------------------------------
create trigger settings_touch before update on public.settings
  for each row execute function public.touch_updated_at();
create trigger accounts_touch before update on public.accounts
  for each row execute function public.touch_updated_at();
create trigger media_touch before update on public.media
  for each row execute function public.touch_updated_at();
create trigger posts_touch before update on public.posts
  for each row execute function public.touch_updated_at();
create trigger post_targets_touch before update on public.post_targets
  for each row execute function public.touch_updated_at();
create trigger youtube_meta_touch before update on public.youtube_meta
  for each row execute function public.touch_updated_at();

-- row-level security: every table on, only the owner gets in -------------------------
do $$
declare t text;
begin
  foreach t in array array[
    'allowed_users', 'settings', 'accounts', 'media', 'posts', 'post_targets',
    'youtube_meta', 'hashtag_sets', 'saved_replies', 'comments', 'post_stats',
    'account_stats', 'short_links', 'link_clicks', 'ideas', 'approvals', 'agent_runs'
  ] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from anon', t);
    if t not in ('allowed_users', 'accounts') then
      execute format(
        'create policy owner_all on public.%I for all to authenticated '
        'using ((select public.is_owner())) with check ((select public.is_owner()))', t);
    end if;
  end loop;
end $$;

-- allowed_users: the owner can see the list, only the backend changes it
create policy owner_read on public.allowed_users for select to authenticated
  using ((select public.is_owner()));
revoke insert, update, delete on public.allowed_users from authenticated;

-- accounts: the dashboard never sees encrypted tokens and only flips two switches
revoke all on public.accounts from authenticated;
grant select (id, platform, handle, external_id, display_name, token_expires_at,
              enabled, agent_power, created_at, updated_at)
  on public.accounts to authenticated;
grant update (enabled, agent_power) on public.accounts to authenticated;
create policy owner_read on public.accounts for select to authenticated
  using ((select public.is_owner()));
create policy owner_update on public.accounts for update to authenticated
  using ((select public.is_owner())) with check ((select public.is_owner()));

revoke execute on function public.is_owner() from public, anon;
grant execute on function public.is_owner() to authenticated;
