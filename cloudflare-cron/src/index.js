// Cloudflare Cron Worker: wakes the sleeping API, then asks it to publish whatever is due.
// The API decides what is safe: while live posting is not armed, or when paused, nothing goes out.

const WAKE_TRIES = 3;
const WAKE_TIMEOUT_MS = 30_000;
const RUN_TIMEOUT_MS = 60_000;

async function wake(env, fetcher) {
  for (let attempt = 0; attempt < WAKE_TRIES; attempt += 1) {
    try {
      const response = await fetcher(`${env.API_ORIGIN.replace(/\/$/, "")}/health`, { signal: AbortSignal.timeout(WAKE_TIMEOUT_MS) });
      if (response.ok) return true;
    } catch {
      // still waking up; try again
    }
  }
  return false;
}

export async function runScheduler(env, fetcher = fetch) {
  if (!env.API_ORIGIN || !env.API_ACCESS_KEY) return { ok: false, reason: "settings missing" };
  if (!(await wake(env, fetcher))) return { ok: false, reason: "API did not wake" };
  try {
    const response = await fetcher(`${env.API_ORIGIN.replace(/\/$/, "")}/api/publishing/run`, {
      method: "POST",
      headers: { "X-Api-Key": env.API_ACCESS_KEY },
      signal: AbortSignal.timeout(RUN_TIMEOUT_MS),
    });
    return { ok: response.ok, status: response.status };
  } catch {
    // The post may or may not have gone out; the API never retries a failed live post by itself.
    return { ok: false, reason: "run request failed" };
  }
}

export default {
  async scheduled(_event, env, ctx) {
    ctx.waitUntil(runScheduler(env));
  },
};
