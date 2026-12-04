# Hosting the Fundly AI Marketing Agent (free setup)

Pieces: **Supabase** (database) · **Render Free** (API) · **Cloudflare Workers** (dashboard) · **Cloudflare Access** (login) · **the same Worker's 10-minute cron** (scheduler, wakes the API only when a post is due).
Keep every key, token and connection string out of chat and out of git: type them only into the provider's settings page or `api/.env`.

Free-plan behaviour to expect: Render sleeps after ~15 idle minutes and takes about a minute to wake. A free Supabase project is paused after about a week with too little database activity (a few requests a day is usually enough); a short safety check every 6 hours (and using the dashboard) keeps it active. If it is ever paused, restore it from the Supabase dashboard; the data is kept.

## 1. Supabase database
1. Open your Supabase project. (If you create a new one, choose Frankfurt; your existing one is in Ireland, which is fine. Pick Frankfurt on Render either way.)
2. Click **Connect** and copy the **Session pooler** connection string (host like `aws-0-<region>.pooler.supabase.com`, port 5432, user `postgres.<project-ref>`). Use the session pooler, not "Direct connection": the direct address is IPv6 only and Render cannot reach it. Do not use the transaction pooler (port 6543).
3. Replace `[YOUR-PASSWORD]` in it with your database password (reset it on Supabase if you don't have it). If the password contains special characters such as `@` or `/`, they must be URL-encoded.
4. Test the string first (it prints how many tables exist, never the string):
   ```powershell
   $env:TARGET_DATABASE_URL = "<paste the Supabase string>"
   python -m scripts.check_connection
   ```
5. If the database is empty (or only has your own unrelated tables), run, from `api` with the venv active:
   ```powershell
   $env:TARGET_DATABASE_URL = "<paste the Supabase string>"
   $env:DATABASE_URL = $env:TARGET_DATABASE_URL
   alembic upgrade head
   Remove-Item Env:DATABASE_URL
   python -m scripts.copy_to_postgres --source sqlite:///./fundly.db
   ```
   It prints a row count per table and "All row counts match." It stops if the target already holds data. Use an empty Supabase project (or at least no tables named like ours) so nothing of yours is touched.

## 2. Render API
1. Push the repo to GitHub. In Render: **New > Blueprint**, pick the repo (it reads `render.yaml`).
2. Fill the prompted values: `DATABASE_URL` (the Supabase session pooler string), `GEMINI_API_KEY`, `X_CLIENT_ID`, `X_CLIENT_SECRET`, and `X_TOKEN_KEY` (**the same value as your local `api/.env`**, or the saved X login can't be decrypted). Leave `X_REDIRECT_URI`, `WEB_ORIGIN`, `CORS_ORIGINS` empty for now.
3. After the first deploy, note the service address (`https://<name>.onrender.com`) and open **Environment** to copy the generated `API_ACCESS_KEY`.
4. Set `X_REDIRECT_URI` to `https://<name>.onrender.com/api/x/callback`, and add the same address to your app's callback URLs in the X developer console.
5. `X_PUBLISH_MODE` starts as `dry_run`. Change it to `live` in Render only when everything below works.

## 3. Cloudflare Workers (dashboard)
Cloudflare now deploys sites as Workers with static files. `web/wrangler.toml` serves the built dashboard (`web/out`) and runs `web/worker/index.js` only for `/api/*`, which forwards to Render with the secret key added on the server.
1. **Workers & Pages > Create application > From Git repository**. Connect GitHub as `boundlesscloudstorage-bit` for `fundly-ai-marketing` only, then pick the repo.
2. Project name `fundly-dashboard` (it must match `name` in `web/wrangler.toml`). Under advanced settings set **Root directory** `web`. Build command `npm run build:pages`, deploy command `npx wrangler deploy`. Deploy.
3. When it finishes, open the Worker > **Settings > Variables and Secrets** and add two **Secrets**: `API_ORIGIN` = the Render address, `API_ACCESS_KEY` = the key from step 2.3. Deploy again if asked.
4. The dashboard address is `https://fundly-dashboard.<your-subdomain>.workers.dev`. Back on Render set `WEB_ORIGIN` and `CORS_ORIGINS` to it.

## 4. Login with Cloudflare Access (do this before sharing the link)
In the Worker's **Settings > Domains & Routes**, turn on **Cloudflare Access** for the `workers.dev` address (or use **Zero Trust > Access > Applications > Self-hosted** for the hostname), and allow only your own email. Without this step anyone with the link could use the dashboard.

## 5. Scheduler (built into the dashboard Worker)
No separate Worker. Create a free **KV namespace** named `fundly-state` (Storage & databases > KV) and put its ID in `web/wrangler.toml` (`[[kv_namespaces]]`, binding `STATE`). The Worker's cron (`*/10 * * * *`) reads a saved list of when your scheduled posts are due (from `GET /api/publishing/schedule`):
- Something due: it wakes the Render API and calls `/api/publishing/run`, whether or not you are logged in, then refreshes the list.
- Nothing due: it does nothing at all, so the API stays asleep.
- The list is refreshed on the server the moment you change anything through the dashboard (the Worker asks the API for the new list right after any successful schedule, approve, reschedule, pause and so on), so you can log out the second after scheduling. Backups: the open dashboard also sends it every 2 minutes, and one safety check runs every 6 hours.

The API still refuses to post live unless live mode is on, scheduled posting is armed and publishing is not paused. The old `cloudflare-cron/` folder was removed.

## 6. Check it
- Open the dashboard (after Access login): panels load, X shows connected.
- In `dry_run`, schedule a draft and confirm it appears in the log within ~10 minutes.
- Only then set `X_PUBLISH_MODE=live` on Render and do the first **Post now** by hand.

## Tests for these pieces
`cd web && npm run test:cloudflare` (proxy, presence and scheduler tests); API tests as usual.
