// The scheduler's memory, kept in one Cloudflare KV key (binding STATE):
//   due_times     when your scheduled X posts are due (sent by the dashboard, refreshed after each run)
//   refreshed_at  when that list was last confirmed
//   last_run      what the last scheduler run did
//
// The scheduler wakes the API only when a post in that list is due, whether or not you are logged in.
// The list is updated whenever you use the dashboard, after every run, and by a safety check every 6 hours.

export const STATE_KEY = "state";
export const MAX_DUE_TIMES = 50;
export const REFRESH_AFTER_MS = 6 * 60 * 60 * 1000;

const EMPTY = { due_times: [], refreshed_at: 0, last_run: null };

function toNumber(value) {
  return Number.isFinite(value) ? value : 0;
}

export async function readState(env) {
  try {
    const raw = await env.STATE.get(STATE_KEY);
    if (!raw) return { ...EMPTY };
    const parsed = JSON.parse(raw);
    return {
      due_times: Array.isArray(parsed.due_times) ? cleanDueTimes(parsed.due_times) : [],
      refreshed_at: toNumber(parsed.refreshed_at),
      last_run: parsed.last_run && typeof parsed.last_run === "object" ? parsed.last_run : null,
    };
  } catch {
    return { ...EMPTY };
  }
}

export async function writeState(env, state) {
  await env.STATE.put(STATE_KEY, JSON.stringify(state));
}

export function cleanDueTimes(values) {
  const times = [];
  for (const value of Array.isArray(values) ? values : []) {
    if (typeof value !== "string") continue;
    const ms = Date.parse(value);
    if (Number.isNaN(ms)) continue;
    times.push(new Date(ms).toISOString());
    if (times.length >= MAX_DUE_TIMES) break;
  }
  return times.sort();
}

export function dueNow(state, now) {
  return state.due_times.some((time) => Date.parse(time) <= now);
}

export function needsRefresh(state, now) {
  return now - state.refreshed_at >= REFRESH_AFTER_MS;
}

export function describe(state, now) {
  const waiting = state.due_times.filter((time) => Date.parse(time) <= now).length;
  return {
    scheduled_count: state.due_times.length,
    waiting_count: waiting,
    next_due: state.due_times.length ? state.due_times[0] : null,
    refreshed_at: state.refreshed_at ? new Date(state.refreshed_at).toISOString() : null,
    last_run: state.last_run,
  };
}

async function readJson(request) {
  try {
    const text = await request.text();
    if (text.length > 20_000) return {};
    return text ? JSON.parse(text) : {};
  } catch {
    return {};
  }
}

const json = (body, status = 200) => Response.json(body, { status });

/** Handles /api/_sync (dashboard sends the due list) and /api/_state. Returns null for any other path. */
export async function handleStateRoute({ request, env, now = Date.now() }) {
  const { pathname } = new URL(request.url);
  if (!["/api/_sync", "/api/_state"].includes(pathname)) return null;
  if (!env.STATE) return json({ detail: "Scheduler storage is not set up yet." }, 503);

  const state = await readState(env);
  if (pathname === "/api/_state") {
    if (request.method !== "GET") return json({ detail: "Method not allowed." }, 405);
    return json(describe(state, now));
  }
  if (request.method !== "POST") return json({ detail: "Method not allowed." }, 405);
  const body = await readJson(request);
  if (Array.isArray(body.due_times)) {
    state.due_times = cleanDueTimes(body.due_times);
    state.refreshed_at = now;
    await writeState(env, state);
  }
  return json(describe(state, now));
}
