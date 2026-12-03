// Cloudflare Worker for the dashboard: static files come from ./out, and only /api/* runs this code
// (see run_worker_first in wrangler.toml).
import { proxyToApi } from "./proxy.js";

export default {
  async fetch(request, env) {
    const { pathname } = new URL(request.url);
    if (pathname.startsWith("/api/")) return proxyToApi({ request, env });
    return env.ASSETS.fetch(request);
  },
};
