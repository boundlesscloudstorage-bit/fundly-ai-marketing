import assert from "node:assert/strict";
import { test } from "node:test";
import { refreshDueList, runScheduler } from "../worker/scheduler.js";
import { handleStateRoute, readState, REFRESH_AFTER_MS } from "../worker/state.js";
import worker from "../worker/index.js";

const NOW = Date.parse("2026-12-03T12:00:00Z");
const HOUR = 3_600_000;
const due = new Date(NOW - 5 * 60_000).toISOString();
const later = new Date(NOW + 5 * HOUR).toISOString();

function makeEnv(state) {
  const map = new Map();
  const env = {
    STATE: { get: async (key) => map.get(key) ?? null, put: async (key, value) => void map.set(key, value) },
    API_ORIGIN: "https://api.example.com",
    API_ACCESS_KEY: "secret-key",
  };
  if (state) map.set("state", JSON.stringify(state));
  return env;
}
function apiFetcher({ health = true, schedule = [] } = {}) {
  const calls = [];
  const fetcher = async (url, init = {}) => {
    calls.push({ url: String(url), method: init.method ?? "GET", key: init.headers?.["X-Api-Key"] });
    if (String(url).endsWith("/health")) return new Response("{}", { status: health ? 200 : 503 });
    if (String(url).endsWith("/api/publishing/run")) return Response.json({ processed: 1 });
    if (String(url).endsWith("/api/publishing/schedule")) return Response.json({ will_run: schedule.length > 0, due_times: schedule });
    return new Response("nope", { status: 404 });
  };
  return { fetcher, calls };
}
const paths = (calls) => calls.map((call) => call.url.replace("https://api.example.com", ""));
const fresh = (extra) => ({ refreshed_at: NOW - HOUR, ...extra });

test("a due post is sent even when nobody is logged in", async () => {
  const env = makeEnv(fresh({ due_times: [due] }));
  const { fetcher, calls } = apiFetcher({ schedule: [later] });
  const result = await runScheduler(env, fetcher, NOW);
  assert.equal(result.ran, true);
  assert.equal(result.ok, true);
  assert.deepEqual(paths(calls), ["/health", "/api/publishing/run", "/api/publishing/schedule"]);
  assert.equal(calls[1].method, "POST");
  assert.equal(calls[1].key, "secret-key");
  const saved = await readState(env);
  assert.deepEqual(saved.due_times, [later]);
  assert.equal(saved.last_run.ok, true);
});

test("nothing due: no network call at all, so the API stays asleep", async () => {
  const env = makeEnv(fresh({ due_times: [later] }));
  const { fetcher, calls } = apiFetcher();
  const result = await runScheduler(env, fetcher, NOW);
  assert.equal(result.ran, false);
  assert.equal(calls.length, 0);
});

test("an empty list that was confirmed recently also leaves the API asleep", async () => {
  const env = makeEnv(fresh({ due_times: [] }));
  const { fetcher, calls } = apiFetcher();
  assert.equal((await runScheduler(env, fetcher, NOW)).ran, false);
  assert.equal(calls.length, 0);
});

test("once the list is older than 6 hours, one safety check refreshes it without posting", async () => {
  const env = makeEnv({ due_times: [later], refreshed_at: NOW - REFRESH_AFTER_MS - 1 });
  const { fetcher, calls } = apiFetcher({ schedule: [later] });
  const result = await runScheduler(env, fetcher, NOW);
  assert.equal(result.ran, false);
  assert.deepEqual(paths(calls), ["/health", "/api/publishing/schedule"]);
  assert.equal((await readState(env)).refreshed_at, NOW);
  const again = apiFetcher();
  await runScheduler(env, again.fetcher, NOW + 600_000);
  assert.equal(again.calls.length, 0);
});

test("a finished post stops causing wake-ups", async () => {
  const env = makeEnv(fresh({ due_times: [due] }));
  await runScheduler(env, apiFetcher({ schedule: [] }).fetcher, NOW);
  const next = apiFetcher();
  assert.equal((await runScheduler(env, next.fetcher, NOW + 600_000)).ran, false);
  assert.equal(next.calls.length, 0);
});

test("if the API will not wake, nothing is posted and the failure is recorded", async () => {
  const env = makeEnv(fresh({ due_times: [due] }));
  const { fetcher, calls } = apiFetcher({ health: false });
  const result = await runScheduler(env, fetcher, NOW);
  assert.equal(result.ok, false);
  assert.ok(!calls.some((call) => call.url.endsWith("/api/publishing/run")));
  assert.equal((await readState(env)).last_run.reason, "API did not wake");
});

test("missing settings or storage do nothing", async () => {
  const { fetcher, calls } = apiFetcher();
  const env = makeEnv(fresh({ due_times: [due] }));
  delete env.API_ACCESS_KEY;
  assert.equal((await runScheduler(env, fetcher, NOW)).ran, false);
  assert.equal((await runScheduler({ API_ORIGIN: "x", API_ACCESS_KEY: "y" }, fetcher, NOW)).ran, false);
  assert.equal(calls.length, 0);
});

test("the dashboard sends the due list, which is cleaned and sorted", async () => {
  const env = makeEnv();
  const request = new Request("https://dash.example.com/api/_sync", {
    method: "POST",
    body: JSON.stringify({ due_times: [later, "not a date", 42, due] }),
  });
  const body = await (await handleStateRoute({ request, env, now: NOW })).json();
  assert.equal(body.scheduled_count, 2);
  assert.equal(body.waiting_count, 1);
  const saved = await readState(env);
  assert.deepEqual(saved.due_times, [due, later]);
  assert.equal(saved.refreshed_at, NOW);
});

test("a sync without a list changes nothing", async () => {
  const env = makeEnv(fresh({ due_times: [later] }));
  await handleStateRoute({ request: new Request("https://d.example.com/api/_sync", { method: "POST", body: "{}" }), env, now: NOW });
  assert.deepEqual((await readState(env)).due_times, [later]);
});

test("state routes refuse wrong methods and report missing storage", async () => {
  const env = makeEnv();
  assert.equal((await handleStateRoute({ request: new Request("https://d.example.com/api/_sync"), env, now: NOW })).status, 405);
  assert.equal((await handleStateRoute({ request: new Request("https://d.example.com/api/_state"), env: {}, now: NOW })).status, 503);
  assert.equal(await handleStateRoute({ request: new Request("https://d.example.com/api/drafts"), env, now: NOW }), null);
});

test("worker sends state routes to itself and everything else to the API proxy", async () => {
  const env = { ...makeEnv(), ASSETS: { fetch: async () => new Response("asset") } };
  const original = globalThis.fetch;
  let proxied;
  globalThis.fetch = async (url) => ((proxied = String(url)), new Response("{}", { status: 200 }));
  try {
    assert.equal((await worker.fetch(new Request("https://d.example.com/api/_state"), env)).status, 200);
    assert.equal(proxied, undefined);
    await worker.fetch(new Request("https://d.example.com/api/drafts"), env);
    assert.equal(proxied, "https://api.example.com/api/drafts");
    assert.equal(await (await worker.fetch(new Request("https://d.example.com/"), env)).text(), "asset");
  } finally {
    globalThis.fetch = original;
  }
});

test("the cron entry point runs the scheduler", async () => {
  const env = makeEnv(fresh({ due_times: [] }));
  let waited;
  await worker.scheduled({}, env, { waitUntil: (promise) => (waited = promise) });
  assert.equal((await waited).ran, false);
});

test("changing something through the dashboard refreshes the saved list at once, so you can log out immediately", async () => {
  const env = { ...makeEnv(fresh({ due_times: [] })), ASSETS: { fetch: async () => new Response("asset") } };
  const original = globalThis.fetch;
  const seen = [];
  globalThis.fetch = async (url, init = {}) => {
    seen.push(`${init.method ?? "GET"} ${String(url).replace("https://api.example.com", "")}`);
    if (String(url).endsWith("/api/publishing/schedule")) return Response.json({ will_run: true, due_times: [later] });
    return Response.json({ id: "calendar-1" }, { status: 201 });
  };
  const waits = [];
  const ctx = { waitUntil: (promise) => waits.push(promise) };
  try {
    await worker.fetch(new Request("https://d.example.com/api/drafts", { method: "GET" }), env, ctx);
    assert.equal(waits.length, 0); // reading never triggers a refresh
    await worker.fetch(new Request("https://d.example.com/api/calendar", { method: "POST", body: "{}" }), env, ctx);
    assert.equal(waits.length, 1);
    await Promise.all(waits);
    assert.deepEqual((await readState(env)).due_times, [later]);
    assert.ok(seen.includes("GET /api/publishing/schedule"));
  } finally {
    globalThis.fetch = original;
  }
});

test("a failed change does not refresh the list", async () => {
  const env = { ...makeEnv(fresh({ due_times: [] })), ASSETS: { fetch: async () => new Response("asset") } };
  const original = globalThis.fetch;
  globalThis.fetch = async () => Response.json({ detail: "no" }, { status: 422 });
  const waits = [];
  try {
    await worker.fetch(new Request("https://d.example.com/api/calendar", { method: "POST", body: "{}" }), env, { waitUntil: (p) => waits.push(p) });
    assert.equal(waits.length, 0);
  } finally {
    globalThis.fetch = original;
  }
});

test("refreshDueList keeps the old list when the API cannot be reached", async () => {
  const env = makeEnv(fresh({ due_times: [later] }));
  const broken = async () => {
    throw new Error("down");
  };
  assert.equal(await refreshDueList(env, broken, NOW), false);
  assert.deepEqual((await readState(env)).due_times, [later]);
});
