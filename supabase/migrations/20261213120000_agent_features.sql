-- DotPost phases 1-6: connections, laptop media pipeline, Telegram state,
-- voice samples, activity log, reposts, best times, short-link redirect.

-- backend-only secrets for services that are not posting accounts (Google Drive)
create table public.connections (
  name text primary key,
  credentials_encrypted text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- settings: Telegram polling offset, best posting times, built-in agent switch
alter table public.settings
  add column telegram_offset bigint not null default 0,
  add column best_times jsonb not null default '{}'::jsonb,
  add column agent_enabled boolean not null default true;

-- media: cuts made from a source video, and the laptop helper's progress
alter table public.media drop constraint media_kind_check;
alter table public.media
  add constraint media_kind_check
    check (kind in ('long', 'short', 'reel', 'x_clip', 'linkedin_clip', 'image', 'cover')),
  add column parent_id uuid references public.media (id) on delete cascade,
  add column title text,
  add column spec jsonb not null default '{}'::jsonb,
  add column error text,
  add constraint media_status_check
    check (status in ('new', 'cut_requested', 'cutting', 'ready', 'uploaded', 'failed', 'used'));
create index media_parent on public.media (parent_id);
create index media_status on public.media (status);

-- comments: which account, and what happened to the reply
alter table public.comments
  add column account_id uuid references public.accounts (id) on delete cascade,
  add column commented_at timestamptz,
  add column reply_platform_id text,
  add column sent_at timestamptz,
  add column updated_at timestamptz not null default now();

-- approvals: short text shown in Telegram and the dashboard
alter table public.approvals add column summary text;
create index approvals_open on public.approvals (kind, item_id) where decision is null;

-- writing samples the agent learns SacD's voice from
create table public.voice_samples (
  id uuid primary key default gen_random_uuid(),
  source text not null check (source in ('post', 'script', 'manual')),
  platform platform,
  body text not null,
  created_at timestamptz not null default now()
);

-- everything the agents and the owner change, for the dashboard's activity log
create table public.activity_log (
  id bigint generated always as identity primary key,
  actor actor not null,
  action text not null,
  item_type text,
  item_id text,
  detail jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);
create index activity_log_recent on public.activity_log (created_at desc);

-- old posts worth posting again; only the owner approves
create table public.reposts (
  id uuid primary key default gen_random_uuid(),
  source_target_id uuid not null references public.post_targets (id) on delete cascade,
  reason text,
  status text not null default 'suggested'
    check (status in ('suggested', 'approved', 'rejected', 'scheduled')),
  new_post_id uuid references public.posts (id) on delete set null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table public.short_links add column clicks bigint not null default 0;

create trigger connections_touch before update on public.connections
  for each row execute function public.touch_updated_at();
create trigger comments_touch before update on public.comments
  for each row execute function public.touch_updated_at();
create trigger reposts_touch before update on public.reposts
  for each row execute function public.touch_updated_at();

-- row-level security
do $$
declare t text;
begin
  foreach t in array array['connections', 'voice_samples', 'activity_log', 'reposts'] loop
    execute format('alter table public.%I enable row level security', t);
    execute format('revoke all on public.%I from anon', t);
  end loop;
  foreach t in array array['voice_samples', 'activity_log', 'reposts'] loop
    execute format(
      'create policy owner_all on public.%I for all to authenticated '
      'using ((select private.is_owner())) with check ((select private.is_owner()))', t);
  end loop;
end $$;
-- connections hold tokens: no dashboard access at all
revoke all on public.connections from authenticated;

-- short links: anyone with the link may open it; this records the click and
-- returns where it goes, and exposes nothing else.
create or replace function public.open_short_link(p_code text, p_referrer text default null)
returns text
language plpgsql
volatile
security definer
set search_path = ''
as $$
declare target text;
begin
  update public.short_links set clicks = clicks + 1
    where code = p_code
    returning target_url into target;
  if target is null then
    return null;
  end if;
  insert into public.link_clicks (code, referrer) values (p_code, left(p_referrer, 300));
  return target;
end;
$$;
revoke execute on function public.open_short_link(text, text) from public;
grant execute on function public.open_short_link(text, text) to anon, authenticated;
