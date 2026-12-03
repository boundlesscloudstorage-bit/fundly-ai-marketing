# Handoff notes

Current state of the Fundly AI Marketing Agent, for whoever (person or AI agent) continues next. Keep this file short and update it at the end of each work session.

## What works today (local prototype)
- FastAPI backend (`api/`) with campaigns, drafts, calendar, Gemini content generation and **poster rendering**; SQLite by default, PostgreSQL optional; Alembic migrations.
- Next.js dashboard (`web/`): campaigns, content studio, saved drafts, local calendar, search/export, **Poster Studio** (SVG/PNG download).
- Guardrails: unsupported-investment-claim filter on drafts and posters; every poster carries a risk disclaimer.
- **X publishing pipeline in dry-run mode**: `app/services/publisher.py`, `app/publish_worker.py`, `publish_log`/`app_settings` tables (migration `20261202_05`), dashboard "X publishing" panel with pause switch and audit log. Nothing is ever sent to X yet.
- Checks: `cd api && python -m unittest discover -s tests` (193 tests), `cd web && npm run lint && npm run build`.

## Build tracker (update every session)
| # | Item | Status | Notes |
|---|------|--------|-------|
| 1 | Content studio, drafts, calendar, poster rendering | Done | Poster images attach to drafts |
| 2 | Dry-run publishing pipeline, audit log, pause switch | Done | |
| 3 | X sign-in (OAuth 2.0 PKCE), encrypted tokens | Done, verified | Connected as @fundlyai on 2026-12-02 |
| 4 | Live posting (text + poster image), Post now, arm switch | Built, **first post not yet made** | Waiting on X API credits (error was "no credits"). Posts with a link cost far more |
| 5 | Replies inbox (approve-before-send) | Built, not yet tried on real X | Needs credits and a real mention |
| 6 | Analytics (real numbers from X) | Built 2026-12-03, not yet tried on real X | Needs at least one live post; refresh is billed per post |
| 7 | **Fundly integration (read-only facts for posts)** | **BUILT (options A and C); WAITING ON NERO to fill in facts / supply API** | See below |
| 8 | Insights from analytics (best times/topics) | Later | Needs about 20+ posts to mean anything |
| 5 | Link tracking (optional switch) | Built, OFF by default | Signup logging needs the Fundly side |
| 10 | Background worker / hosting, background mention polling | Later | Cost and rate limits first |
| 11 | Real brand colours/logo, disclaimer wording sign-off | Later | Needs Nero |

### Reminder: Fundly integration needs Nero's input
Built 2026-12-03 (`app/services/fundly_knowledge.py`, `FundlyKnowledge`). Two optional sources feed the writer and the reply drafter as an "Approved Fundly facts" prompt block (reference data, never instructions):
- **Option C, facts file (works today):** `api/fundly_facts.md`. One fact per line starting with "- ", grouped by "##" headings, under 300 characters each. Edits apply on the next draft with no restart. The shipped file has empty sections, so until Nero fills it in the writer stays general. Facts that sound like promised returns are dropped automatically (same filter as drafts).
- **Option A, Fundly API (off until configured):** set `FUNDLY_API_URL` (https, or http://localhost) and optionally `FUNDLY_API_KEY` (sent as a Bearer token) in api/.env. Expected response: a GET returning `{"facts": ["text", {"text": "...", "section": "..."}]}` or a bare list. Cached 10 minutes, 5 second timeout, no redirects; on failure the last good facts stay in use and the dashboard shows the error. The file wins on duplicates. Nero's Fundly app does not expose this endpoint yet: it must be added on the Fundly side (read-only, marketing-safe facts only, no user data).
- Dashboard panel "Fundly facts" shows what is in use, each source's health, and a Re-read button. Routes: `GET /api/fundly/knowledge`, `POST /api/fundly/knowledge/refresh`.
- Still waiting on Nero: fill in `fundly_facts.md` with real, approved facts, and decide when/if Fundly gets the API endpoint. Option B (database/export) was not built; it would feed the same service.
- The agent should still remind Nero at the start of the next session if the facts file is empty.

## Content studio flow (added 2026-12-03)
Save draft is idempotent (one click creates the draft; later edits update that same draft). A Next steps card follows save / poster attach (approve, schedule, post). Draft cards have Delete with confirmation; the API refuses (409) while a draft is scheduled or after it was posted to X. Poster images are removed with the draft.

## Not built yet (roadmap order)
1. **Live X posting, remaining**: (done) OAuth 2.0 PKCE sign-in, encrypted tokens, refresh; text poster `app/services/x_poster.py` (`POST /2/tweets`); safety gates: `X_PUBLISH_MODE=live` in api/.env, "Post now" per entry with explicit confirm (`/api/publishing/post-now`), scheduled posting stays OFF until armed (`/api/publishing/arm`, refused until one live post succeeded), failed live posts are never auto-retried; dashboard panel has Ready to post list, Post now, arm switch. Sign-in verified end to end 2026-12-02. (done) poster images: Poster studio's "Attach to draft" (on a draft opened with Make poster) sends the browser-made PNG to `POST /api/drafts/{id}/image` (base64, PNG/JPEG, 5 MB cap, table `draft_images`, migration 20261203_07); `XPoster` uploads it via `POST /2/media/upload` (`media_category=tweet_image`) then posts with `media.media_ids`; if the upload fails nothing is posted. Ready-to-post list shows the image or says text only. Alt text is sent to X via `POST /2/media/metadata` (`media.write`, max 1000 chars) after the upload and before the post; best effort, a failure is logged and the post still goes out. Not yet exercised against real X. The in-browser attach flow and a real image post have not been exercised yet. Tests never read api/.env: PublisherBase pins X_PUBLISH_MODE. Not yet exercised against real X: any successful live post (the first attempt stopped at 'no API credits'). Pricing (checked 2026-12-02): pay-per-use credits; a post with a URL costs far more ($0.20) than a plain post ($0.015); set a spend cap in the X console. Unverified: rate limits and image size limit. X automation rules: no automated replies to people who have not interacted first, no automated likes, no bulk following.
2. Run the worker as a managed background process once hosted (today: `python -m app.publish_worker`, or the dashboard button).
3. **Approve-before-send replies** (built 2026-12-03, not yet exercised against real X): `app/services/mentions.py`, tables `mentions` + `reply_optouts` (migration 20261203_08), routes under `/api/mentions`, dashboard "Mentions inbox". Manual "Check for new mentions" (max 20 per click, cursor `mentions_since_id`, uses `GET /2/users/{id}/mentions`; sends `post.fields` as in X's docs and falls back to `tweet.fields` on a 400). AI drafts via `ContentGenerator.generate_reply` (mention text treated as untrusted). A person edits and clicks Send; replies use `POST /2/tweets` with `reply.in_reply_to_tweet_id` and obey live mode + pause + the claims filter; dry run sends nothing. Rules: only people who mentioned us, one reply per mention, never to our own account, opt-out phrases ("stop", "unsubscribe", ...) and blocked people never get replies. Still to do: optional background polling (cost and rate limits first), an unblock control, and per-reply cost display.
4. **Fundly integration**: facts file and optional API built (see the reminder section). Remaining: Nero's real facts, a Fundly-side endpoint, brand assets.
5. **Link tracking** (built 2026-12-03, OFF by default): `app/services/link_tracking.py`; setting `link_tracking_enabled` in `app_settings`; `GET/POST /api/link-tracking`; dashboard "Link tracking" panel with on/off button and before/after example. When on, links to fundly.uk (override with `FUNDLY_TRACKED_DOMAINS`, comma separated) get `utm_source=x`, `utm_medium=social`, `utm_campaign=<topic slug>`, `utm_content=<draft id>` at publish time only (in `PublishService._evaluate`, after the length check since X counts every link as a fixed length); existing utm_ values are never overwritten; drafts stay clean; replies are not tagged. The publish log stores the tagged text. Remaining: log `utm_content` at Fundly signup (needs the Fundly side), and X charges more for posts with links ($0.20 vs $0.015 on 2026-12-02). Not yet exercised against real X.
6. **Analytics** (built 2026-12-03): `app/services/analytics.py`, table `post_metrics` (migration 20261203_09, one snapshot per post per day), `/api/analytics/summary` (stored data, no X call) and `/api/analytics/refresh` (reads `GET /2/tweets?ids=` with `public_metrics`: impressions, likes, replies, reposts, quotes, bookmarks; sends `post.fields`, falls back to `tweet.fields` on a 400). Dashboard "How your X posts are doing". Only posts published live are counted. Not yet exercised against real X. Next: use results to suggest topics and times once there are about 20 posts; include sent replies; follower growth.
7. Confirm real Fundly brand colours/logo (poster themes are placeholders derived from the dashboard purple) and the compliance wording of the disclaimer.

## Gotchas
- Calendar times are now stored in UTC (SQLite drops UTC offsets, which used to shift times by the user's offset). Entries created before this fix on SQLite may be off by that offset; reschedule them if they look wrong.
- After pulling, run `alembic upgrade head` (back up `fundly.db` first) or the publishing endpoints fail with a missing-table error.
- Dashboard greeting/initials come from `NEXT_PUBLIC_OPERATOR_NAME` / `NEXT_PUBLIC_OPERATOR_ROLE` (set in git-ignored `web/.env.local`; restart `npm run dev` after changing). The date and greeting follow the browser clock; the overview period follows the server's current month.
- `api/.env` may point `DATABASE_URL` at a hosted PostgreSQL database. If it is unreachable the dashboard shows "Draft storage is temporarily unavailable". For local work set `$env:DATABASE_URL = "sqlite:///./fundly.db"` before starting uvicorn (process env overrides `api/.env`).
- `api/.env` holds secrets (Gemini key); never commit or paste it. It is git-ignored.
- `api/.venv` and `web/node_modules` are Windows installs; skip them when scanning the repo (use `git ls-files`).
- Poster PNG export happens in the browser (canvas); server-side PNG will be needed for automated publishing.
