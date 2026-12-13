-- Keep the owner check out of the public API (no /rest/v1/rpc/is_owner).
-- Policies point at the function itself, so moving it keeps them working.
create schema if not exists private;
revoke all on schema private from public, anon;
grant usage on schema private to authenticated;
alter function public.is_owner() set schema private;
