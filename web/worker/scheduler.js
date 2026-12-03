// Runs every 10 minutes (cron). It does nothing - not even waking the API - unless you are logged in
// (or away mode is on) and a scheduled post is due. The API itself still decides what is safe to send:
// while live posting is not armed, or when paused, nothing goes out.
import { readState, writeState, shouldRun, cleanDueTimes } from "./state.js";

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

async function refreshDueTimes(env, fetcher) {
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
  const state = await readState(env);
  if (!shouldRun(state, now)) return { ran: false, reason: "not needed" };
  if (!env.API_ORIGIN || !env.API_ACCESS_KEY) return { ran: false, reason: "settings missing" };

  let outcome;
  if (!(await wake(env, fetcher))) {
    outcome = { ok: false, reason: "API did not wake" };
  } else {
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
    // The API is awake now: learn what is still scheduled so finished posts stop causing wake-ups.
    const fresh = await refreshDueTimes(env, fetcher);
    const latest = await readState(env); // a heartbeat may have arrived meanwhile
    if (fresh) latest.due_times = fresh;
    latest.last_run = { at: new Date(now).toISOString(), ...outcome };
    await writeState(env, latest);
    return { ran: true, ...outcome };
  }
  state.last_run = { at: new Date(now).toISOString(), ...outcome };
  await writeState(env, state);
  return { ran: true, ...outcome };
}
