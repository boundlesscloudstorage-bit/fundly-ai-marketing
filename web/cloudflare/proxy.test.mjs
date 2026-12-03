import assert from "node:assert/strict";
import { test } from "node:test";
import { proxyToApi as onRequest } from "../worker/proxy.js";
import worker from "../worker/index.js";
import { onRequest as pagesRoute } from "../functions/api/[[path]].js";

const env = { API_ORIGIN: "https://api.example.com/", API_ACCESS_KEY: "secret-key" };

test("forwards path, query and method, and adds the key", async () => {
  let seen;
  const original = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    seen = { url: String(url), init };
    return new Response('{"ok":true}', { status: 200 });
  };
  try {
    const request = new Request("https://dash.example.com/api/drafts?limit=5", {
      method: "POST",
      body: '{"a":1}',
      headers: { "content-type": "application/json", "x-api-key": "browser-supplied", cookie: "CF_Authorization=abc" },
    });
    const response = await onRequest({ request, env });
    assert.equal(response.status, 200);
    assert.equal(seen.url, "https://api.example.com/api/drafts?limit=5");
    assert.equal(seen.init.method, "POST");
    assert.equal(seen.init.headers.get("x-api-key"), "secret-key");
    assert.equal(seen.init.headers.get("cookie"), null);
    assert.equal(seen.init.headers.get("content-type"), "application/json");
  } finally {
    globalThis.fetch = original;
  }
});

test("a key from the browser is never forwarded", async () => {
  let seen;
  const original = globalThis.fetch;
  globalThis.fetch = async (_url, init) => ((seen = init), new Response("{}"));
  try {
    const request = new Request("https://dash.example.com/api/x/status", { headers: { authorization: "Bearer evil" } });
    await onRequest({ request, env });
    assert.equal(seen.headers.get("authorization"), null);
    assert.equal(seen.headers.get("x-api-key"), "secret-key");
  } finally {
    globalThis.fetch = original;
  }
});

test("missing settings give a clear 503 and nothing is forwarded", async () => {
  const response = await onRequest({ request: new Request("https://dash.example.com/api/x/status"), env: {} });
  assert.equal(response.status, 503);
});

test("an unreachable API becomes a friendly 502", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () => {
    throw new Error("boom");
  };
  try {
    const response = await onRequest({ request: new Request("https://dash.example.com/api/x/status"), env });
    assert.equal(response.status, 502);
    assert.match((await response.json()).detail, /waking up/);
  } finally {
    globalThis.fetch = original;
  }
});

test("the Worker sends /api/* to the proxy and everything else to the static files", async () => {
  const original = globalThis.fetch;
  const assetCalls = [];
  const assets = { fetch: async (request) => (assetCalls.push(new URL(request.url).pathname), new Response("page")) };
  let proxied;
  globalThis.fetch = async (url) => ((proxied = String(url)), new Response("{}"));
  try {
    const page = await worker.fetch(new Request("https://dash.example.com/"), { ...env, ASSETS: assets });
    assert.equal(await page.text(), "page");
    assert.deepEqual(assetCalls, ["/"]);
    await worker.fetch(new Request("https://dash.example.com/api/drafts"), { ...env, ASSETS: assets });
    assert.equal(proxied, "https://api.example.com/api/drafts");
    assert.deepEqual(assetCalls, ["/"]);
  } finally {
    globalThis.fetch = original;
  }
});

test("the Pages route is the same proxy", () => {
  assert.equal(pagesRoute, onRequest);
});
