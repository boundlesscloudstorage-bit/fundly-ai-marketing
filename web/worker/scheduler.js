// Runs every 10 minutes (cron). It wakes the API only when a scheduled post is due (login does not matter),
// plus one safety check every 6 hours to confirm the list. The API itself still decides what is safe to
// send: while live posting is not armed, or when paused, nothing goes out.
import { readState, writeState, dueNow, needsRefresh, cleanDueTimes } from "./state.js";

const WAKE_TRIES = 3;
const WAKE_TIMEOUT_MS = 30_000;
const RUN_TIMEOUT_MS = 60_000;

const base = (env) => env.API_ORIGIN.replace(/\/$/, "");

async function wake(env, fetcher) {
  for (let attempt = 0; attempt < WAKE_TRIES; attempt += 1) {
    try {
      const response = await fetcher(`${base(env)}/health`, { signal: AbortSignal.timeout(WAKE_TIMEOUT_MS) });
      if (response.ok) return true;
    } catch {
      // still waking up; try again
    }
  }
  return false;
}

async function fetchDueTimes(env, fetcher) {
  try {
    const response = await fetcher(`${base(env)}/api/publishing/schedule`, {
      headers: { "X-Api-Key": env.API_ACCESS_KEY },
      signal: AbortSignal.timeout(RUN_TIMEOUT_MS),
    });
    if (!response.ok) return null;
    const body = await response.json();
    return cleanDueTimes(body.due_times);
  } catch {
    return null;
  }
}

export async function runScheduler(env, fetcher = fetch, now = Date.now()) {
  if (!env.STATE) return { ran: false, reason: "storage missing" };
  if (!env.API_ORIGIN || !env.API_ACCESS_KEY) return { ran: false, reason: "settings missing" };
  const state = await readState(env);
  const due = dueNow(state, now);
  if (!due && !needsRefresh(state, now)) return { ran: false, reason: "nothing due" };

  if (!(await wake(env, fetcher))) {
    if (due) {
      state.last_run = { at: new Date(now).toISOString(), ok: false, reason: "API did not wake" };
      await writeState(env, state);
    }
    return { ran: due, ok: false, reason: "API did not wake" };
  }

  let outcome = null;
  if (due) {
    try {
      const response = await fetcher(`${base(env)}/api/publishing/run`, {
        method: "POST",
        headers: { "X-Api-Key": env.API_ACCESS_KEY },
        signal: AbortSignal.timeout(RUN_TIMEOUT_MS),
      });
      outcome = { ok: response.ok, status: response.status };
    } catch {
      // The post may or may not have gone out; the API never retries a failed live post by itself.
      outcome = { ok: false, reason: "run request failed" };
    }
  }

  // The API is awake: learn what is still scheduled so finished posts stop causing wake-ups.
  const fresh = await fetchDueTimes(env, fetcher);
  const latest = await readState(env); // the dashboard may have sent a newer list meanwhile
  if (fresh) {
    latest.due_times = fresh;
    latest.refreshed_at = now;
  }
  if (outcome) latest.last_run = { at: new Date(now).toISOString(), ...outcome };
  await writeState(env, latest);
  return outcome ? { ran: true, ...outcome } : { ran: false, reason: "list refreshed" };
}

/** Called right after you change something through the dashboard (schedule, approve, pause...), so the saved
 *  list is correct even if you log out the same second. The API is awake: it just answered you. */
export async function refreshDueList(env, fetcher = fetch, now = Date.now()) {
  if (!env.STATE || !env.API_ORIGIN || !env.API_ACCESS_KEY) return false;
  const fresh = await fetchDueTimes(env, fetcher);
  if (!fresh) return false;
  const state = await readState(env);
  state.due_times = fresh;
  state.refreshed_at = now;
  await writeState(env, state);
  return true;
}
