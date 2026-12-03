// Kept so the same proxy also works if the dashboard is ever deployed as a Cloudflare Pages project.
import { proxyToApi } from "../../worker/proxy.js";

export const onRequest = proxyToApi;
