// Cloudflare Worker for the dashboard.
//  - Static files come from ./out (only /api/* runs this code, see run_worker_first in wrangler.toml).
//  - /api/_sync, /api/_state: the scheduler's saved list of due posts (handled here, never sent to the API).
//  - Any other /api/* call goes to the Render API through the proxy that adds the secret key.
//  - After every change you make, the saved due list is refreshed. Every 10 minutes (cron) the scheduler wakes
//    the API only if a post is due.
import { proxyToApi } from "./proxy.js";
import { handleStateRoute } from "./state.js";
import { refreshDueList, runScheduler } from "./scheduler.js";

export default {
  async fetch(request, env, ctx) {
    const { pathname } = new URL(request.url);
    if (pathname.startsWith("/api/")) {
      const handled = await handleStateRoute({ request, env });
      if (handled) return handled;
      const response = await proxyToApi({ request, env });
      // Any change made through the dashboard (schedule, approve, pause...) may change what is due, so the saved
      // list is refreshed on the server right away. That way you can log out the instant you schedule a post.
      if (!["GET", "HEAD", "OPTIONS"].includes(request.method) && response.ok && ctx?.waitUntil) {
        ctx.waitUntil(refreshDueList(env));
      }
      return response;
    }
    return env.ASSETS.fetch(request);
  },

  async scheduled(_event, env, ctx) {
    ctx.waitUntil(runScheduler(env));
  },
};
