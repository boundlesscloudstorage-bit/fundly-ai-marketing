// "Is the owner here?" memory for the scheduler, kept in one Cloudflare KV key (binding STATE).
//
//   presence_until  set by the dashboard heartbeat while you are logged in and the page is open
//   away_until      set by "Away mode" so scheduled posts still go out while you are gone
//   due_times       when your scheduled X posts are due (sent by the dashboard, refreshed after each run)
//
// The scheduler only wakes the API when you are here (or away mode is on) AND something is due.

export const STATE_KEY = "state";
export const GRACE_MS = 30 * 60 * 1000; // stay active this long after the last heartbeat
export const MAX_AWAY_HOURS = 168; // one week
export const MAX_DUE_TIMES = 50;

const EMPTY = { presence_until: 0, away_until: 0, due_times: [], last_run: null };

function toNumber(value) {
  return Number.isFinite(value) ? value : 0;
}

export async function readState(env) {
  try {
    const raw = await env.STATE.get(STATE_KEY);
    if (!raw) return { ...EMPTY };
    const parsed = JSON.parse(raw);
    return {
      presence_until: toNumber(parsed.presence_until),
      away_until: toNumber(parsed.away_until),
      due_times: Array.isArray(parsed.due_times) ? cleanDueTimes(parsed.due_times) : [],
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

export function isHere(state, now) {
  return now < state.presence_until;
}

export function isAway(state, now) {
  return now < state.away_until;
}

export function dueNow(state, now) {
  return state.due_times.some((time) => Date.parse(time) <= now);
}

/** True only when the owner is here (or away mode is on) and at least one post is due. */
export function shouldRun(state, now) {
  return (isHere(state, now) || isAway(state, now)) && dueNow(state, now);
}

export function describe(state, now) {
  const upcoming = state.due_times.filter((time) => Date.parse(time) > now);
  return {
    here: isHere(state, now),
    away: isAway(state, now),
    away_until: isAway(state, now) ? new Date(state.away_until).toISOString() : null,
    scheduled_count: state.due_times.length,
    waiting_count: state.due_times.length - upcoming.length,
    next_due: state.due_times.length ? state.due_times[0] : null,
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

/** Handles /api/_presence, /api/_away and /api/_state. Returns null for any other path. */
export async function handleStateRoute({ request, env, now = Date.now() }) {
  const { pathname } = new URL(request.url);
  if (!["/api/_presence", "/api/_away", "/api/_state"].includes(pathname)) return null;
  if (!env.STATE) return json({ detail: "Scheduler storage is not set up yet." }, 503);

  const state = await readState(env);

  if (pathname === "/api/_state") {
    if (request.method !== "GET") return json({ detail: "Method not allowed." }, 405);
    return json(describe(state, now));
  }
  if (request.method !== "POST") return json({ detail: "Method not allowed." }, 405);
  const body = await readJson(request);
  if (Array.isArray(body.due_times)) state.due_times = cleanDueTimes(body.due_times);

  if (pathname === "/api/_presence") {
    state.presence_until = now + GRACE_MS;
  } else {
    const hours = Math.min(Math.max(Number(body.hours) || 0, 0), MAX_AWAY_HOURS);
    state.away_until = hours > 0 ? now + hours * 3_600_000 : 0;
    if (hours > 0) state.presence_until = Math.max(state.presence_until, now + GRACE_MS);
  }
  await writeState(env, state);
  return json(describe(state, now));
}
