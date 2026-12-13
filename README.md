# DotPost

An open-source, self-hosted post scheduler and analytics app for YouTube,
Instagram and X, built to be **operated by an agent** and supervised by a person.
Claude Code (through MCP) or a built-in agent plans and schedules posts; the
owner watches, approves and steps in from Telegram or the dashboard.

Status: **Phase 0** (foundations and platform tests). Not ready for daily use yet.

## What works now

| Part | State |
| --- | --- |
| FastAPI backend: accounts, posts, platform switches, pause, approvals, publish job | Done, tested |
| Supabase schema with row-level security locked to the owner's Google account | Done, tested on Postgres 16 |
| Platform tokens encrypted with a key outside the database | Done |
| YouTube adapter (resumable upload, scheduled publish, thumbnails, stats) | Written, tested with mocks |
| Instagram adapter (Reels, images, carousels, direct upload, first comment, stats) | Written, tested with mocks |
| X adapter (posts, threads, media, links moved to a reply to save cost, spend limit) | Written, **off by default** |
| Retry 3 times over 15 minutes, then a Telegram alert | Done, tested |
| Sign-in helper scripts and a test-post script | Done |
| MCP server, Claude Code plugin, laptop video helper, React dashboard | Later phases |

## Rules built in

- Each platform and each account has its own on/off switch. X starts **off**.
- An agent can switch a platform off or pause everything, but only the owner can switch one on or resume.
- Agent posts go to the queue or wait as drafts, set per account. Only the owner approves drafts.
- X posts are held once the monthly spend limit is reached.

## Layout

```
dotpost/            backend package
  adapters/         one file per platform, all with the same interface
  api.py            HTTP API (MCP tools will wrap these routes)
  publisher.py      publishes due posts, retries, alerts
  store.py          Supabase (PostgREST) and in-memory storage
supabase/
  migrations/       database schema
  optional/         scheduled job that calls the API every 5 minutes
scripts/            sign-in helpers and Phase 0 test posts
docs/SETUP.md       accounts to create and how to connect them
docs/HOSTING.md     how DotPost runs on free tiers
.github/workflows/  scheduled posting job (GitHub Actions)
tests/              pytest suite
```

## Run it

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
cp .env.example .env && python -m scripts.gen_keys   # fill in .env
uvicorn dotpost.api:app --reload
```

Posting runs from a free GitHub Actions schedule: see [docs/HOSTING.md](docs/HOSTING.md).

Then follow [docs/SETUP.md](docs/SETUP.md).

## License

MIT
