# DotPost

An open-source, self-hosted post scheduler and analytics app for YouTube,
Instagram, X and LinkedIn, built to be **operated by an agent** and supervised
by a person. Claude Code (through the DotPost plugin) or the built-in agent
plans, writes and schedules posts; the owner watches, approves and steps in
from Telegram or the dashboard.

Status: **all phases written and tested offline.** Nothing has posted to a real
platform yet; that waits on the owner's accounts and keys (see
[docs/SETUP.md](docs/SETUP.md)).

## What is in it

| Part | State |
| --- | --- |
| FastAPI backend: accounts, posts, media, calendar, approvals, comments, stats, ideas, links | Done, tested |
| Supabase schema with row-level security locked to the owner's Google account | Done, tested on Postgres 16 |
| Platform tokens encrypted with a key outside the database | Done |
| Adapters for YouTube, Instagram, X (off by default) and LinkedIn (off by default) | Written, tested with mocks |
| Retry 3 times over 15 minutes, then a Telegram alert | Done, tested |
| MCP server and Claude Code plugin (tools plus two skills) | Done, tested |
| Telegram bot: approve and reject buttons, `/pause`, `/resume`, `/status`, `/queue` | Done, tested |
| Built-in daily agent on a free open model (drafts replies, schedules ready clips) | Done, tested |
| Analytics pulled daily, best posting times, weekly report, repost suggestions | Done, tested |
| DotPost short links with click counts | Done, tested |
| Laptop helper: watches a folder, cuts Shorts, Reels and clips with ffmpeg, uploads to Drive | Done, tested with a real ffmpeg cut |
| React dashboard (installable PWA, week calendar, approvals, report) | Done, tested |

## Rules built in

- Each platform and each account has its own on/off switch. X and LinkedIn start **off**.
- An agent can switch a platform off or pause everything, but only the owner can switch one on or resume.
- Agent posts either go straight to the queue or wait as drafts, set per account. Only the owner approves drafts, comment replies and repost suggestions.
- X posts are held once the monthly spend limit is reached.
- There is no daily post cap. The Telegram `/pause` command stops everything at once.

## Layout

```
dotpost/              backend package
  adapters/           one file per platform, all with the same interface
  agent/              model provider, writer (captions, hashtags, YouTube metadata), daily agent
  api.py              HTTP API; the MCP tools wrap these routes
  mcp_server.py       MCP server used by the Claude Code plugin
  client.py           API client (in-process or against DOTPOST_API_URL)
  jobs.py             frequent (every 10 min) and daily jobs
  telegram_bot.py     alerts with buttons, and commands
  helper.py           laptop folder watcher and video cutter
  publisher.py        publishes due posts, retries, alerts
  store.py            Supabase (PostgREST) and in-memory storage
plugin/               Claude Code plugin (MCP server launcher and skills)
.claude-plugin/       plugin marketplace file, so the repo can be added as a marketplace
web/                  React dashboard (Vite, PWA)
supabase/migrations/  database schema
scripts/              sign-in helpers, account registration, test posts
docs/SETUP.md         accounts to create and how to connect them
docs/HOSTING.md       how DotPost runs on free tiers
.github/workflows/    scheduled jobs and the dashboard deploy
tests/                pytest suite
```

## Run it

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
cp .env.example .env && python -m scripts.gen_keys   # fill in .env
uvicorn dotpost.api:app --reload
```

Then follow [docs/SETUP.md](docs/SETUP.md) to connect accounts, and
[docs/HOSTING.md](docs/HOSTING.md) to turn on the scheduled jobs.

### Claude Code plugin

On the laptop where DotPost is cloned (with its `.venv` and `.env`):

```
/plugin marketplace add sachindots/DotPost
/plugin install dotpost@dotpost
```

The plugin starts `python -m dotpost.mcp_server` from `DOTPOST_HOME`
(default `~/Projects/DotPost`). Set `DOTPOST_HOME` if the repo lives elsewhere.
Set `DOTPOST_API_URL` only if the API runs online; otherwise the plugin talks
to Supabase through the API in-process.

### Laptop helper

```bash
python -m dotpost.helper watch     # keeps watching DOTPOST_MEDIA_FOLDER
python -m dotpost.helper once      # one pass, then exit
```

It needs `ffmpeg` and `ffprobe` on the PATH and Drive connected
(`python -m scripts.drive_auth`).

### Telegram bot

The scheduled job reads Telegram button presses every 10 minutes. For instant
answers while the laptop is on, run `python -m dotpost.telegram_bot`.

### Dashboard

```bash
cd web && npm install && cp .env.example .env.local && npm run dev
```

## License

MIT
