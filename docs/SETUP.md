# DotPost setup: your part

These are the accounts only you can open, because each one is in your name and
asks you to accept its terms. All of them are free. Keep every secret in `.env`
or `.secrets/` on your own computer; never paste them into chat, issues or commits.

Before you start, on your laptop:

```bash
git clone <your DotPost repo>   # once the repo exists
cd dotpost
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
python -m scripts.gen_keys      # paste the three lines into .env
```

Time needed: about an hour in all.

---

## Part 1. Google Cloud project for YouTube (about 15 minutes, free, no billing)

1. Open https://console.cloud.google.com and sign in with the Google account that owns your YouTube channel.
2. Top bar project menu → **New project** → name it `DotPost` → **Create**. You do not need to add billing.
3. **APIs & Services → Library** → search **YouTube Data API v3** → **Enable**.
4. **Google Auth Platform** (older screens call it **OAuth consent screen**) → **Get started**:
   - App name `DotPost`, support email: your own.
   - Audience: **External**.
   - Contact email: your own → accept the user data policy → **Create**.
5. **Audience → Test users → Add users** → add your own Gmail address.
6. **Data access → Add or remove scopes** → tick `.../auth/youtube.upload`, `.../auth/youtube.readonly`, `.../auth/youtube.force-ssl` (to read and answer comments) and `.../auth/drive.file` (DotPost's own Drive folder only) → **Update** → **Save**.
   Also **APIs & Services → Library** → enable **Google Drive API**.
7. **Clients → Create client** → Application type **Desktop app** → name `DotPost laptop` → **Create**. Copy the client ID and secret into `.env` as `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.
8. Run `python -m scripts.youtube_auth`. A browser opens; pick your channel's account. Google shows "Google hasn't verified this app" because it is your own private app: choose **Continue**. The script prints your channel name. If you signed in before this guide added the comments scope, run it again.
9. Run `python -m scripts.drive_auth` and sign in the same way. It makes a `DotPost` folder in your Drive and prints `DRIVE_FOLDER_ID`; put it in `.env`.

**One thing to know:** while the app is in **Testing**, Google lets the sign-in last only 7 days. For a sign-in that lasts, go to **Audience → Publish app**. Google will still call it unverified, which is fine for an app only you use. If Google does not let you publish, DotPost sends a Telegram alert when the sign-in runs out, and you run step 8 again.

## Part 2. Meta app for Instagram (about 20 minutes, free)

You need: your Instagram creator or business account linked to your Facebook Page (you said it is), and admin rights on that Page.

1. Open https://developers.facebook.com, sign in with the Facebook account that manages the Page, and register as a developer if asked (this asks you to accept Meta's developer terms).
2. **My Apps → Create app**.
   - Use case: **Other** → **Next**.
   - App type: **Business** → **Next**.
   - App name `DotPost`, your email → **Create app**. You can skip connecting a business portfolio for now.
3. On the app dashboard, find **Instagram** → **Set up** → choose **API setup with Facebook login**.
4. **App settings → Basic**: copy **App ID** and **App secret** into `.env` as `META_APP_ID` and `META_APP_SECRET`.
5. Leave the app in **Development** mode. As the app's admin you can use it on your own accounts without Meta's App Review.
6. Open **Tools → Graph API Explorer**:
   - Meta App: `DotPost`. User or Page: **Get User Access Token**.
   - Add these permissions: `instagram_basic`, `instagram_content_publish`, `instagram_manage_comments`, `instagram_manage_insights`, `pages_show_list`, `pages_read_engagement`, `business_management`.
   - **Generate Access Token**. In the pop-up, choose your Page **and** your Instagram account, then allow.
   - Copy the token.
7. Run `python -m scripts.instagram_auth` and paste the token when asked (it is hidden as you type). The script swaps it for a long-lasting Page token and prints your Instagram handle.

If the script finds no Instagram account, check in Instagram: **Settings → Account type and tools** shows Creator or Business, and **Accounts Centre** or the Page's **Linked accounts** shows the link.

## Part 3. Telegram bot for alerts (about 5 minutes, free)

1. In Telegram, open a chat with **@BotFather** (blue tick).
2. Send `/newbot`, give a name like `DotPost`, then a username ending in `bot`, like `sachindots_dotpost_bot`.
3. BotFather replies with a token. Put it in `.env` as `TELEGRAM_BOT_TOKEN`.
4. Open your new bot and send it `/start`.
5. Run `python -m scripts.telegram_setup`. It prints your chat id; add it to `.env` as `TELEGRAM_CHAT_ID`, run it once more, and you get a test alert.

## Part 4. X (later, when you top up)

The X code is written and switched off. When you are ready:

1. https://developer.x.com → sign up for the developer account and buy a small amount of credit (X adds the $20 free credit after the first purchase).
2. Create an app → **User authentication settings**: OAuth 2.0, type **Web App** (confidential), callback URL `http://127.0.0.1:8765/callback`, permissions **Read and write**.
3. Put the OAuth 2.0 client ID and secret in `.env` as `X_CLIENT_ID` and `X_CLIENT_SECRET`, set `PLATFORM_X=true`, and run `python -m scripts.x_auth`.
4. The monthly spend limit (`X_MONTHLY_LIMIT_USD`, default $5) holds X posts once reached.

## Part 5. Free model key for the built-in agent (about 3 minutes, free)

1. Open https://console.groq.com and sign in (this asks you to accept Groq's terms).
2. **API Keys → Create API key**, name it `DotPost`.
3. Put it in `.env` as `MODEL_API_KEY`. Leave `MODEL_BASE_URL` and `MODEL_NAME` as they are unless you switch provider; any OpenAI-compatible API works.

Without a key, DotPost still runs: the built-in agent just skips captions and reply drafts.

## Part 6. LinkedIn (optional, later)

1. https://www.linkedin.com/developers/apps → **Create app**. LinkedIn asks for a company Page to attach the app to; your own Page works.
2. **Products**: add **Sign In with LinkedIn using OpenID Connect** and **Share on LinkedIn**.
3. **Auth**: add the redirect URL `http://127.0.0.1:8765/callback`. Put the client ID and secret in `.env` as `LINKEDIN_CLIENT_ID` and `LINKEDIN_CLIENT_SECRET`.
4. Run `python -m scripts.linkedin_auth`, then set `PLATFORM_LINKEDIN=true` (or switch it on in the dashboard).

Personal post stats need LinkedIn's Community Management API, which LinkedIn gives only to registered companies, so DotPost posts to LinkedIn but shows no LinkedIn stats.

## Part 7. Register each account in DotPost

After each sign-in script, add the account to DotPost and choose how much the agent may do there:

```bash
python -m scripts.register_account youtube --handle "My channel" --power drafts
```

`--power drafts` means agent posts wait for your yes in Telegram or the dashboard. `--power queue` lets the agent schedule directly. You can change it later in the dashboard. Repeat for every account, on every platform: there is no limit on the number of accounts.

---

## The Phase 0 tests

Each command only checks and prints until you add `--yes`.

1. **Does an unaudited YouTube app keep uploads public?**
   `python -m scripts.test_post youtube --file test.mp4 --title "DotPost test" --privacy unlisted`
   then the same with `--yes`. The script reports the privacy YouTube actually set. Unlisted is enough to show whether YouTube locks the video to private; delete the test video afterwards in YouTube Studio.
2. **Can Instagram fetch from a Google Drive link?** Share a short test video in Drive as "Anyone with the link", then
   `python -m scripts.test_post probe-url "<Drive share link>"`
   This makes no post. If it says the link serves the file, try a real post with `instagram --video-url ... --yes`; if not, use `instagram --file test.mp4`, which uploads straight to Instagram with no public link.
3. **Telegram:** `python -m scripts.telegram_setup` sends a test alert.

## After Supabase exists

1. Apply `supabase/migrations/` (Supabase CLI `supabase db push`, or the SQL editor). For SacD's own `dotpost` project this is already done.
2. Run `supabase/seed.example.sql` with your own email in the SQL editor (never commit it).
3. **Authentication → Providers → Google**: create a second Google client, type **Web application**, with the redirect URL Supabase shows (`https://<project>.supabase.co/auth/v1/callback`), and paste its ID and secret into Supabase.
4. **Authentication → URL Configuration**: add your dashboard's address (for example `https://<you>.github.io/DotPost/`) to the redirect URLs, plus `http://localhost:5173` for local work.
5. Put `SUPABASE_URL`, the service key and `OWNER_EMAILS` in `.env`.
6. Apply any newer files in `supabase/migrations/` whenever you pull an update (the third one, `20261213120000_agent_features.sql`, adds media, approvals, comments, stats, ideas and links).

## The dashboard

`cd web && cp .env.example .env.local`, then fill in `VITE_SUPABASE_URL` and the publishable (anon) key. Both are public by design: row-level security keeps the data to your account. See docs/HOSTING.md to put it on GitHub Pages.
