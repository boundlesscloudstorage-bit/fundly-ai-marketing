import assert from "node:assert/strict";
import { test } from "node:test";
import { runScheduler } from "./src/index.js";

const env = { API_ORIGIN: "https://api.example.com/", API_ACCESS_KEY: "k" };

test("wakes the API then posts the run request with the key", async () => {
  const calls = [];
  const fetcher = async (url, init = {}) => {
    calls.push({ url, method: init.method ?? "GET", key: init.headers?.["X-Api-Key"] });
    return new Response("{}", { status: 200 });
  };
  const result = await runScheduler(env, fetcher);
  assert.deepEqual(result, { ok: true, status: 200 });
  assert.deepEqual(calls.map((c) => `${c.method} ${c.url}`), ["GET https://api.example.com/health", "POST https://api.example.com/api/publishing/run"]);
  assert.equal(calls[1].key, "k");
});

test("keeps trying to wake, then runs once", async () => {
  let health = 0;
  const calls = [];
  const fetcher = async (url, init = {}) => {
    calls.push(init.method ?? "GET");
    if (url.endsWith("/health") && (health += 1) < 3) return new Response("", { status: 503 });
    return new Response("{}", { status: 200 });
  };
  assert.equal((await runScheduler(env, fetcher)).ok, true);
  assert.equal(calls.filter((m) => m === "POST").length, 1);
});

test("never posts the run request if the API will not wake", async () => {
  const calls = [];
  const fetcher = async (_u, init = {}) => {
    calls.push(init.method ?? "GET");
    throw new Error("down");
  };
  const result = await runScheduler(env, fetcher);
  assert.equal(result.ok, false);
  assert.ok(!calls.includes("POST"));
});

test("a failed run request is reported, not retried", async () => {
  const calls = [];
  const fetcher = async (url, init = {}) => {
    calls.push(init.method ?? "GET");
    if (init.method === "POST") throw new Error("timeout");
    return new Response("{}");
  };
  assert.equal((await runScheduler(env, fetcher)).ok, false);
  assert.equal(calls.filter((m) => m === "POST").length, 1);
});

test("missing settings do nothing", async () => {
  assert.equal((await runScheduler({}, async () => assert.fail("no calls"))).ok, false);
});
