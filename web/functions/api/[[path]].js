// Cloudflare Pages Function: forwards the dashboard's /api/* calls to the Render API and adds the
// secret key on the server, so the key never reaches the browser. Cloudflare Access (login) protects
// this whole site, so only the signed-in owner can reach it.
//
// Settings (Pages > Settings > Environment variables, add as Secrets):
//   API_ORIGIN       e.g. https://fundly-api.onrender.com   (no trailing slash)
//   API_ACCESS_KEY   the same value as on Render

const DROP_REQUEST_HEADERS = ["host", "cookie", "cf-connecting-ip", "x-forwarded-for", "x-api-key", "authorization"];

export async function onRequest({ request, env }) {
  if (!env.API_ORIGIN || !env.API_ACCESS_KEY) {
    return Response.json({ detail: "The dashboard is not connected to the API yet (settings missing)." }, { status: 503 });
  }
  const incoming = new URL(request.url);
  const target = new URL(incoming.pathname + incoming.search, env.API_ORIGIN.replace(/\/$/, ""));

  const headers = new Headers(request.headers);
  for (const name of DROP_REQUEST_HEADERS) headers.delete(name);
  headers.set("X-Api-Key", env.API_ACCESS_KEY);

  const hasBody = !["GET", "HEAD"].includes(request.method);
  try {
    return await fetch(target, {
      method: request.method,
      headers,
      body: hasBody ? request.body : undefined,
      redirect: "manual",
    });
  } catch {
    return Response.json({ detail: "The API could not be reached. It may be waking up; try again in a minute." }, { status: 502 });
  }
}
