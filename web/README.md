# DotPost dashboard

The web dashboard where the owner watches what the agent does, approves drafts,
moves posts and steps in. It is a static site (Vite + React + TypeScript) that
talks straight to Supabase with the public anon key and the owner's Google
sign-in. Row-level security limits every row to the emails in `allowed_users`;
there is no other backend, and no secret ever goes in this code.

Pages: Week (default), New post, Approvals, Problems, Activity, Reports,
Settings, plus a separate short-link page at `l/#code`.

## Run it locally

```bash
cd web
npm install
cp .env.example .env.local   # fill in VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY
npm run dev                  # http://localhost:5173
npm test                     # unit tests for the pure helpers in src/lib
npm run build                # type check + production build into dist/
```

`npm run build` also writes `dist/config.js` (`window.DOTPOST_CONFIG`) from the
two `VITE_` variables. The short-link page reads it; the dev server serves the
same file. Only the public URL and anon key go in it.

## Google sign-in (Supabase Auth)

1. Google Cloud Console > APIs & Services > Credentials: create an **OAuth client
   ID** of type **Web application**. Add this authorised redirect URI:
   `https://YOUR-PROJECT.supabase.co/auth/v1/callback`.
2. Supabase > Authentication > Sign In / Providers > **Google**: switch it on and
   paste the client ID and client secret.
3. Supabase > Authentication > **URL Configuration**:
   - **Site URL**: where the dashboard lives, e.g. `https://YOU.github.io/dotpost/`.
   - **Redirect URLs**: add the same URL, plus `http://localhost:5173/` for local work.
4. Add the owner's email (lower case) to `allowed_users` (see
   `supabase/seed.example.sql`). Anyone else who signs in sees
   that this Google account is not allowed.

The app uses the PKCE flow, so after Google sends you back the URL briefly has
`?code=…`; the app removes it once the session is ready.

## Deploy to GitHub Pages

1. Repository Settings > Pages > Source: **GitHub Actions**.
2. Repository Settings > Secrets and variables > Actions > **Variables**: add
   `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` (variables, not secrets:
   both are public by design).
3. Move `web/deploy-pages.yml.example` to `.github/workflows/deploy-pages.yml`.
4. Actions > Deploy dashboard > **Run workflow**. It only runs when started by hand.

The build uses relative paths (`base: './'`) and a hash router, so it works under
any sub-path such as `/dotpost/`. Short links look like
`https://YOU.github.io/dotpost/l/#abc12`; the page records the click through the
`open_short_link` database function and then opens the target (only `http://`
and `https://` targets).

## Install on a phone

The site is a small PWA (`manifest.webmanifest`, `sw.js`). In a production build
the service worker caches the app shell only; Supabase requests always go to the
network and are never cached. Use the browser's "Add to Home screen".

## Layout

```
src/lib/        supabase client, row types, queries, pure helpers + tests
  time.ts       time zone and week math (Intl + Date, no date library)
  moves.ts      calendar move rules and next_attempt_at
  caption.ts    per-platform caption limits and previews
  bestTime.ts   next best posting slot
  reports.ts    weekly report math
  media.ts      Drive id / link to a posts.media item
src/pages/      one file per page
public/l/       short-link redirect page (plain HTML)
public/sw.js    service worker
scripts/        make-icons.mjs (regenerates the PNG icons)
```
