-- Run once in the Supabase SQL editor after the migration, with your own
-- Google account's email. Do not commit a filled-in copy.
insert into public.allowed_users (email) values (lower('you@example.com'));
