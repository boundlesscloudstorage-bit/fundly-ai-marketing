// Cloudflare Worker for the dashboard.
//  - Static files come from ./out (only /api/* runs this code, see run_worker_first in wrangler.toml).
//  - /api/_presence, /api/_away, /api/_state: "is the owner here?" (handled here, never sent to the API).
//  - Any other /api/* call goes to the Render API through the proxy that adds the secret key.
//  - Every 10 minutes (cron) the scheduler runs, but only when you are here / away and a post is due.
import { proxyToApi } from "./proxy.js";
import { handleStateRoute } from "./state.js";
import { runScheduler } from "./scheduler.js";

export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url);
    if (pathname.startsWith("/api/")) {
      const handled = await handleStateRoute({ request, env });
      if (handled) return handled;
      return proxyToApi({ request, env });
    }
    return env.ASSETS.fetch(request);
  },

  async scheduled(_event, env, ctx) {
    ctx.waitUntil(runScheduler(env));
  },
};
