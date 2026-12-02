# Handoff notes

Current state of the Fundly AI Marketing Agent, for whoever (person or AI agent) continues next. Keep this file short and update it at the end of each work session.

## What works today (local prototype)
- FastAPI backend (`api/`) with campaigns, drafts, calendar, Gemini content generation and **poster rendering**; SQLite by default, PostgreSQL optional; Alembic migrations.
- Next.js dashboard (`web/`): campaigns, content studio, saved drafts, local calendar, search/export, **Poster Studio** (SVG/PNG download).
- Guardrails: unsupported-investment-claim filter on drafts and posters; every poster carries a risk disclaimer.
- Checks: `cd api && python -m unittest discover -s tests` (72 tests), `cd web && npm run lint && npm run build`.

## Not built yet (roadmap order)
1. **X (Twitter) connection**: OAuth 2.0 PKCE login, token storage encrypted server-side, publish approved drafts with an attached poster (needs X developer app keys and a check of current API tier pricing/limits).
2. **Real scheduler/worker** that publishes due calendar entries (today "schedule" is a local planning entry only).
3. **Approve-before-send replies**: monitor mentions, draft replies, human approves. Suggest-only for discovery; no unsolicited auto-replies to strangers.
4. **Fundly integration** with scoped, read-only access (features, milestones, brand assets) instead of generic copy.
5. **Link tracking**: UTM-tag every link and log the UTM at Fundly signup.
6. **Analytics** (impressions, engagement rate, follower growth) feeding theme/time recommendations.
7. Confirm real Fundly brand colours/logo (poster themes are placeholders derived from the dashboard purple) and the compliance wording of the disclaimer.

## Gotchas
- Dashboard greeting/initials come from `NEXT_PUBLIC_OPERATOR_NAME` / `NEXT_PUBLIC_OPERATOR_ROLE` (set in git-ignored `web/.env.local`; restart `npm run dev` after changing). The date and greeting follow the browser clock; the overview period follows the server's current month.
- `api/.env` may point `DATABASE_URL` at a hosted PostgreSQL database. If it is unreachable the dashboard shows "Draft storage is temporarily unavailable". For local work set `$env:DATABASE_URL = "sqlite:///./fundly.db"` before starting uvicorn (process env overrides `api/.env`).
- `api/.env` holds secrets (Gemini key); never commit or paste it. It is git-ignored.
- `api/.venv` and `web/node_modules` are Windows installs; skip them when scanning the repo (use `git ls-files`).
- Poster PNG export happens in the browser (canvas); server-side PNG will be needed for automated publishing.
