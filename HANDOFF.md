# Handoff notes

Current state of the Fundly AI Marketing Agent, for whoever (person or AI agent) continues next. Keep this file short and update it at the end of each work session.

## What works today (local prototype)
- FastAPI backend (`api/`) with campaigns, drafts, calendar, Gemini content generation and **poster rendering**; SQLite by default, PostgreSQL optional; Alembic migrations.
- Next.js dashboard (`web/`): campaigns, content studio, saved drafts, local calendar, search/export, **Poster Studio** (SVG/PNG download).
- Guardrails: unsupported-investment-claim filter on drafts and posters; every poster carries a risk disclaimer.
- **X publishing pipeline in dry-run mode**: `app/services/publisher.py`, `app/publish_worker.py`, `publish_log`/`app_settings` tables (migration `20261202_05`), dashboard "X publishing" panel with pause switch and audit log. Nothing is ever sent to X yet.
- Checks: `cd api && python -m unittest discover -s tests` (87 tests), `cd web && npm run lint && npm run build`.

## Content studio flow (added 2026-12-03)
Save draft is idempotent (one click creates the draft; later edits update that same draft). A Next steps card follows save / poster attach (approve, schedule, post). Draft cards have Delete with confirmation; the API refuses (409) while a draft is scheduled or after it was posted to X. Poster images are removed with the draft.

## Not built yet (roadmap order)
1. **Live X posting, remaining**: (done) OAuth 2.0 PKCE sign-in, encrypted tokens, refresh; text poster `app/services/x_poster.py` (`POST /2/tweets`); safety gates: `X_PUBLISH_MODE=live` in api/.env, "Post now" per entry with explicit confirm (`/api/publishing/post-now`), scheduled posting stays OFF until armed (`/api/publishing/arm`, refused until one live post succeeded), failed live posts are never auto-retried; dashboard panel has Ready to post list, Post now, arm switch. Sign-in verified end to end 2026-12-02. (done) poster images: Poster studio's "Attach to draft" (on a draft opened with Make poster) sends the browser-made PNG to `POST /api/drafts/{id}/image` (base64, PNG/JPEG, 5 MB cap, table `draft_images`, migration 20261203_07); `XPoster` uploads it via `POST /2/media/upload` (`media_category=tweet_image`) then posts with `media.media_ids`; if the upload fails nothing is posted. Ready-to-post list shows the image or says text only. Alt text is stored but not yet sent to X (needs the media metadata endpoint; verify in docs first). The in-browser attach flow and a real image post have not been exercised yet. Tests never read api/.env: PublisherBase pins X_PUBLISH_MODE. Not yet exercised against real X: any successful live post (the first attempt stopped at 'no API credits'). Pricing (checked 2026-12-02): pay-per-use credits; a post with a URL costs far more ($0.20) than a plain post ($0.015); set a spend cap in the X console. Unverified: rate limits and image size limit. X automation rules: no automated replies to people who have not interacted first, no automated likes, no bulk following.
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
