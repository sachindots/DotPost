-- Optional: have Supabase call the DotPost API every 5 minutes to publish due posts.
-- Apply only once the API is deployed. Store the URL and job secret in Vault
-- first (Dashboard > Project Settings > Vault), never in this file:
--   select vault.create_secret('https://YOUR-API-HOST', 'dotpost_api_url');
--   select vault.create_secret('YOUR_JOB_SECRET', 'dotpost_job_secret');

create extension if not exists pg_cron;
create extension if not exists pg_net;

select cron.schedule(
  'dotpost-publish-due',
  '*/5 * * * *',
  $$
  select net.http_post(
    url := (select decrypted_secret from vault.decrypted_secrets where name = 'dotpost_api_url')
           || '/jobs/publish-due',
    headers := jsonb_build_object(
      'Content-Type', 'application/json',
      'X-Job-Secret',
      (select decrypted_secret from vault.decrypted_secrets where name = 'dotpost_job_secret')
    ),
    body := '{}'::jsonb
  );
  $$
);
