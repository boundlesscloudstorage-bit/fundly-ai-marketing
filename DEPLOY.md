# Hosting the Fundly AI Marketing Agent (free setup)

Pieces: **Neon** (database) · **Render Free** (API) · **Cloudflare Pages** (dashboard) · **Cloudflare Access** (login) · **Cloudflare Cron Worker** (scheduler).
Keep every key, token and connection string out of chat and out of git: type them only into the provider's settings page or `api/.env`.

Free-plan behaviour to expect: Render sleeps after ~15 idle minutes and takes about a minute to wake; Neon sleeps after 5 idle minutes. The first page load after a quiet spell is slow; the scheduler wakes both every 10 minutes.

## 1. Neon database
1. Create a Neon project. Copy the **pooled** connection string (host contains `-pooler`).
2. In PowerShell, from `api` with the venv active:
   ```powershell
   $env:TARGET_DATABASE_URL = "<paste the Neon string>"
   $env:DATABASE_URL = $env:TARGET_DATABASE_URL
   alembic upgrade head
   Remove-Item Env:DATABASE_URL
   python -m scripts.copy_to_postgres --source sqlite:///./fundly.db
   ```
   It prints a row count per table and "All row counts match." It stops if the target already holds data.

## 2. Render API
1. Push the repo to GitHub. In Render: **New > Blueprint**, pick the repo (it reads `render.yaml`).
2. Fill the prompted values: `DATABASE_URL` (the Neon string), `GEMINI_API_KEY`, `X_CLIENT_ID`, `X_CLIENT_SECRET`, and `X_TOKEN_KEY` (**the same value as your local `api/.env`**, or the saved X login can't be decrypted). Leave `X_REDIRECT_URI`, `WEB_ORIGIN`, `CORS_ORIGINS` empty for now.
3. After the first deploy, note the service address (`https://<name>.onrender.com`) and open **Environment** to copy the generated `API_ACCESS_KEY`.
4. Set `X_REDIRECT_URI` to `https://<name>.onrender.com/api/x/callback`, and add the same address to your app's callback URLs in the X developer console.
5. `X_PUBLISH_MODE` starts as `dry_run`. Change it to `live` in Render only when everything below works.

## 3. Cloudflare Pages (dashboard)
1. **Workers & Pages > Create > Pages > Connect to Git**, pick the repo.
2. Root directory `web`, build command `npm run build:pages`, output directory `out`.
3. Add **Secrets** (Settings > Variables): `API_ORIGIN` = the Render address, `API_ACCESS_KEY` = the key from step 2.3.
4. Back on Render set `WEB_ORIGIN` and `CORS_ORIGINS` to the Pages address (`https://<project>.pages.dev` or your own domain).

## 4. Login with Cloudflare Access (do this before sharing the link)
**Zero Trust > Access > Applications > Add > Self-hosted.** Add the Pages hostname (and the `*.pages.dev` preview hostnames), and allow only your own email. Without this step anyone with the link could use the dashboard.

## 5. Scheduler
```powershell
cd cloudflare-cron
npx wrangler login
npx wrangler secret put API_ORIGIN
npx wrangler secret put API_ACCESS_KEY
npx wrangler deploy
```
It runs every 10 minutes: wakes the API, then calls `/api/publishing/run`. The API still refuses to post live unless live mode is on, scheduled posting is armed, and publishing is not paused.

## 6. Check it
- Open the dashboard (after Access login): panels load, X shows connected.
- In `dry_run`, schedule a draft and confirm it appears in the log within ~10 minutes.
- Only then set `X_PUBLISH_MODE=live` on Render and do the first **Post now** by hand.

## Tests for these pieces
`cd web && npm run test:cloudflare` and `node --test ../cloudflare-cron/scheduler.test.mjs`; API tests as usual.
