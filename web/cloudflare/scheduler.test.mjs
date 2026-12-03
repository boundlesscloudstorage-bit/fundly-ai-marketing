import assert from "node:assert/strict";
import { test } from "node:test";
import { runScheduler } from "../worker/scheduler.js";
import { handleStateRoute, readState, writeState, GRACE_MS } from "../worker/state.js";
import worker from "../worker/index.js";

const NOW = Date.parse("2026-12-03T12:00:00Z");
const HOUR = 3_600_000;

function kv() {
  const map = new Map();
  return { map, get: async (key) => map.get(key) ?? null, put: async (key, value) => void map.set(key, value) };
}
function makeEnv(state) {
  const store = kv();
  const env = { STATE: store, API_ORIGIN: "https://api.example.com", API_ACCESS_KEY: "secret-key" };
  if (state) store.map.set("state", JSON.stringify(state));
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
const due = new Date(NOW - 5 * 60_000).toISOString();
const later = new Date(NOW + 5 * HOUR).toISOString();

test("does nothing, and makes no network call, when you are not here and not away", async () => {
  const env = makeEnv({ presence_until: NOW - 1, away_until: 0, due_times: [due] });
  const { fetcher, calls } = apiFetcher();
  const result = await runScheduler(env, fetcher, NOW);
  assert.equal(result.ran, false);
  assert.equal(calls.length, 0);
});

test("does nothing with no saved state at all", async () => {
  const { fetcher, calls } = apiFetcher();
  assert.equal((await runScheduler(makeEnv(), fetcher, NOW)).ran, false);
  assert.equal(calls.length, 0);
});

test("when you are here but nothing is due yet, the API is left asleep", async () => {
  const env = makeEnv({ presence_until: NOW + GRACE_MS, away_until: 0, due_times: [later] });
  const { fetcher, calls } = apiFetcher();
  assert.equal((await runScheduler(env, fetcher, NOW)).ran, false);
  assert.equal(calls.length, 0);
});

test("when you are here and a post is due, it wakes the API, runs, and refreshes the list", async () => {
  const env = makeEnv({ presence_until: NOW + GRACE_MS, away_until: 0, due_times: [due] });
  const { fetcher, calls } = apiFetcher({ schedule: [later] });
  const result = await runScheduler(env, fetcher, NOW);
  assert.equal(result.ran, true);
  assert.equal(result.ok, true);
  assert.deepEqual(calls.map((call) => call.url.replace("https://api.example.com", "")), ["/health", "/api/publishing/run", "/api/publishing/schedule"]);
  assert.equal(calls[1].method, "POST");
  assert.equal(calls[1].key, "secret-key");
  const saved = await readState(env);
  assert.deepEqual(saved.due_times, [later]);
  assert.equal(saved.last_run.ok, true);
});

test("away mode runs while a post is due, and the finished post stops causing wake-ups", async () => {
  const env = makeEnv({ presence_until: 0, away_until: NOW + 8 * HOUR, due_times: [due] });
  const first = apiFetcher({ schedule: [] });
  assert.equal((await runScheduler(env, first.fetcher, NOW)).ran, true);
  const second = apiFetcher();
  assert.equal((await runScheduler(env, second.fetcher, NOW + 600_000)).ran, false);
  assert.equal(second.calls.length, 0);
});

test("away mode that has ended does nothing, even with posts waiting", async () => {
  const env = makeEnv({ presence_until: 0, away_until: NOW - 1, due_times: [due] });
  const { fetcher, calls } = apiFetcher();
  assert.equal((await runScheduler(env, fetcher, NOW)).ran, false);
  assert.equal(calls.length, 0);
});

test("if the API will not wake, nothing is posted and the failure is recorded", async () => {
  const env = makeEnv({ presence_until: NOW + GRACE_MS, away_until: 0, due_times: [due] });
  const { fetcher, calls } = apiFetcher({ health: false });
  const result = await runScheduler(env, fetcher, NOW);
  assert.equal(result.ok, false);
  assert.ok(!calls.some((call) => call.url.endsWith("/api/publishing/run")));
  assert.equal((await readState(env)).last_run.reason, "API did not wake");
});

test("heartbeat records presence and sanitises the due times", async () => {
  const env = makeEnv();
  const request = new Request("https://dash.example.com/api/_presence", {
    method: "POST",
    body: JSON.stringify({ due_times: [later, "not a date", 42, due] }),
  });
  const response = await handleStateRoute({ request, env, now: NOW });
  const body = await response.json();
  assert.equal(body.here, true);
  assert.equal(body.scheduled_count, 2);
  const saved = await readState(env);
  assert.equal(saved.presence_until, NOW + GRACE_MS);
  assert.deepEqual(saved.due_times, [due, later]);
});

test("away mode is set in hours, capped at one week, and 0 cancels it", async () => {
  const env = makeEnv();
  const call = async (hours) =>
    (await handleStateRoute({ request: new Request("https://d.example.com/api/_away", { method: "POST", body: JSON.stringify({ hours }) }), env, now: NOW })).json();
  assert.equal((await call(8)).away, true);
  assert.equal((await readState(env)).away_until, NOW + 8 * HOUR);
  await call(100000);
  assert.equal((await readState(env)).away_until, NOW + 168 * HOUR);
  assert.equal((await call(0)).away, false);
  assert.equal((await readState(env)).away_until, 0);
});

test("state route refuses wrong methods and reports missing storage", async () => {
  const env = makeEnv();
  const get = await handleStateRoute({ request: new Request("https://d.example.com/api/_presence"), env, now: NOW });
  assert.equal(get.status, 405);
  const none = await handleStateRoute({ request: new Request("https://d.example.com/api/_state"), env: {}, now: NOW });
  assert.equal(none.status, 503);
  assert.equal(await handleStateRoute({ request: new Request("https://d.example.com/api/drafts"), env, now: NOW }), null);
});

test("worker sends state routes to itself and everything else to the API proxy", async () => {
  const env = { ...makeEnv(), ASSETS: { fetch: async () => new Response("asset") } };
  const original = globalThis.fetch;
  let proxied;
  globalThis.fetch = async (url) => ((proxied = String(url)), new Response("{}", { status: 200 }));
  try {
    const state = await worker.fetch(new Request("https://d.example.com/api/_state"), env);
    assert.equal(state.status, 200);
    assert.equal(proxied, undefined);
    await worker.fetch(new Request("https://d.example.com/api/drafts"), env);
    assert.equal(proxied, "https://api.example.com/api/drafts");
    assert.equal(await (await worker.fetch(new Request("https://d.example.com/"), env)).text(), "asset");
  } finally {
    globalThis.fetch = original;
  }
});

test("cron entry point runs the scheduler without error when nothing is needed", async () => {
  const env = makeEnv();
  let waited;
  await worker.scheduled({}, env, { waitUntil: (promise) => (waited = promise) });
  assert.equal((await waited).ran, false);
});
