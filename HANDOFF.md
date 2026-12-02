# Handoff notes

Current state of the Fundly AI Marketing Agent, for whoever (person or AI agent) continues next. Keep this file short and update it at the end of each work session.

## What works today (local prototype)
- FastAPI backend (`api/`) with campaigns, drafts, calendar, Gemini content generation and **poster rendering**; SQLite by default, PostgreSQL optional; Alembic migrations.
- Next.js dashboard (`web/`): campaigns, content studio, saved drafts, local calendar, search/export, **Poster Studio** (SVG/PNG download).
- Guardrails: unsupported-investment-claim filter on drafts and posters; every poster carries a risk disclaimer.
- **X publishing pipeline in dry-run mode**: `app/services/publisher.py`, `app/publish_worker.py`, `publish_log`/`app_settings` tables (migration `20261202_05`), dashboard "X publishing" panel with pause switch and audit log. Nothing is ever sent to X yet.
- Checks: `cd api && python -m unittest discover -s tests` (87 tests), `cd web && npm run lint && npm run build`.

## Not built yet (roadmap order)
1. **Live X posting, remaining**: (done) OAuth 2.0 PKCE sign-in (`/api/x/connect|callback|status|disconnect`, `app/services/x_connection.py`), Fernet-encrypted token storage (`X_TOKEN_KEY` in `api/.env`; losing it means reconnecting), refresh with rotation, dashboard Connect X panel, tests with mocked X. (todo) a real `SocialPoster` that calls `POST https://api.x.com/2/tweets` using `XConnectionService.get_access_token`, poster image upload (`POST https://api.x.com/2/media/upload`, `media_category=tweet_image`, scope `media.write`), then allow `X_PUBLISH_MODE=live` with the first post manually approved. Pricing (checked 2026-12-02): pay-per-use credits; a post with a URL costs far more ($0.20) than a plain post ($0.015); set a spend cap in the X console. Unverified: rate limits and image size limit. code-exchange request was assumed to use the same token URL as refresh, so confirm on the first real sign-in. X automation rules: no automated replies to people who have not interacted first, no automated likes, no bulk following.
2. Run the worker as a managed background process once hosted (today: `python -m app.publish_worker`, or the dashboard button).
3. **Approve-before-send replies**: monitor mentions, draft replies, human approves. Suggest-only for discovery; no unsolicited auto-replies to strangers.
4. **Fundly integration** with scoped, read-only access (features, milestones, brand assets) instead of generic copy.
5. **Link tracking**: UTM-tag every link and log the UTM at Fundly signup.
6. **Analytics** (impressions, engagement rate, follower growth) feeding theme/time recommendations.
7. Confirm real Fundly brand colours/logo (poster themes are placeholders derived from the dashboard purple) and the compliance wording of the disclaimer.

## Gotchas
- Calendar times are now stored in UTC (SQLite drops UTC offsets, which used to shift times by the user's offset). Entries created before this fix on SQLite may be off by that offset; reschedule them if they look wrong.
- After pulling, run `alembic upgrade head` (back up `fundly.db` first) or the publishing endpoints fail with a missing-table error.
- Dashboard greeting/initials come from `NEXT_PUBLIC_OPERATOR_NAME` / `NEXT_PUBLIC_OPERATOR_ROLE` (set in git-ignored `web/.env.local`; restart `npm run dev` after changing). The date and greeting follow the browser clock; the overview period follows the server's current month.
- `api/.env` may point `DATABASE_URL` at a hosted PostgreSQL database. If it is unreachable the dashboard shows "Draft storage is temporarily unavailable". For local work set `$env:DATABASE_URL = "sqlite:///./fundly.db"` before starting uvicorn (process env overrides `api/.env`).
- `api/.env` holds secrets (Gemini key); never commit or paste it. It is git-ignored.
- `api/.venv` and `web/node_modules` are Windows installs; skip them when scanning the repo (use `git ls-files`).
- Poster PNG export happens in the browser (canvas); server-side PNG will be needed for automated publishing.
