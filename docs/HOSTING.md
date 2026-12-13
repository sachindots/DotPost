# Running DotPost for free

Checked on 2026-12-13. Free tiers change, so check again before relying on a number.

## The shape

| Part | Where it runs | Cost |
|---|---|---|
| Database, sign-in, file links | Supabase free project (Mumbai) | free |
| Posting job (`python -m dotpost.jobs publish-due`) | GitHub Actions schedule, every 10 minutes | free on a public repo |
| Claude Code plugin (MCP server) | Your laptop, inside Claude Code | free |
| Video cutting and folder watching | Your laptop helper | free |
| Dashboard (React PWA) | Static hosting (GitHub Pages or similar), talking to Supabase with RLS | free |
| FastAPI app | Your laptop, or a free web host if you want the API online | free |
| Captions and replies (built-in agent) | Free open-model API (Groq), swappable | free within limits |

Nothing needs an always-on server. Posting runs on a schedule, and the dashboard
and plugin talk to Supabase directly.

## Why this split

- **Supabase free projects pause** after about a week with little activity. The
  posting job reads the database every 10 minutes, which counts as activity, so
  the project stays awake. A paused project can be restored from the dashboard.
- **Free web hosts sleep.** Render's free web services spin down after 15
  minutes without traffic and take about a minute to wake, and have no free
  cron. That is why posting does not depend on a web host.
- **GitHub Actions schedules** can run every 5 minutes at most. GitHub can run
  them late, or drop a run, when it is busy, especially at the top of the hour,
  so the job runs at :07, :17 and so on. GitHub switches a schedule off after 60
  days with no activity in the repo. YouTube posts don't depend on the job's
  timing, because YouTube publishes them itself at the set time.
- **Supabase Edge Functions** (500,000 calls on the free plan) are a fallback
  if GitHub's timing ever matters. They run TypeScript, so the job would need
  porting.
- **Groq's free open models** (for example gpt-oss-20b and Qwen) allow about
  1,000 requests a day at the time of checking. That is far more than one person's
  captions need. Keep the AI layer swappable in case limits change.

## Turning the posting job on

1. Make the repo public (Settings, General, Danger Zone, Change visibility).
2. In the repo's Settings, Secrets and variables, Actions, add these secrets:
   `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `TOKEN_KEY` (the same one as your
   laptop's `.env`), `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and
   `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` for alerts.
3. Leave the variable `PLATFORM_X` unset (off) until you want X on.
4. Run the workflow once from the Actions tab to check it.

Until the secrets are added, the workflow runs and does nothing.
