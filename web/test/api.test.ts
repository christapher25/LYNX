// lib/api.ts: one server-side call per page, Bearer token, no-store, and one state per API answer.
import assert from "node:assert/strict";
import { test } from "node:test";

import { ENDPOINTS, callApi } from "../lib/api.ts";
import { TOKEN, type Call, failingFetch, fakeFetch, summaryBody } from "./helpers.ts";

const BASE = "http://127.0.0.1:9";

test("calls the endpoint with the Bearer token and no-store", async () => {
  const calls: Call[] = [];
  const s = await callApi(ENDPOINTS.summary, TOKEN, { baseUrl: BASE, fetchImpl: fakeFetch(200, summaryBody(), calls) });
  assert.equal(s.kind, "ok");
  assert.equal(calls.length, 1);
  assert.equal(calls[0]!.url, `${BASE}/v1/lite/summary`);
  assert.equal(calls[0]!.init?.cache, "no-store");
  assert.equal(new Headers(calls[0]!.init?.headers).get("authorization"), `Bearer ${TOKEN}`);
});

test("a trailing slash on the base URL is not doubled", async () => {
  const calls: Call[] = [];
  await callApi(ENDPOINTS.signals, TOKEN, { baseUrl: `${BASE}/`, fetchImpl: fakeFetch(200, {}, calls) });
  assert.equal(calls[0]!.url, `${BASE}/v1/pro/signals`);
});

test("the endpoints are the API's", () => {
  assert.deepEqual({ ...ENDPOINTS }, { summary: "/v1/lite/summary", signals: "/v1/pro/signals", watchlist: "/v1/max/watchlist", settings: "/v1/me" });
});

for (const [status, kind] of [[401, "unauthorized"], [403, "forbidden"], [500, "try_again"], [404, "bad_response"]] as const) {
  test(`status ${status} -> ${kind}`, async () => {
    const s = await callApi(ENDPOINTS.signals, TOKEN, { baseUrl: BASE, fetchImpl: fakeFetch(status, "") });
    assert.equal(s.kind, kind);
  });
}

for (const detail of ["auth not configured", "no valid snapshot"]) {
  test(`503 carries its detail: ${detail}`, async () => {
    const s = await callApi(ENDPOINTS.signals, TOKEN, { baseUrl: BASE, fetchImpl: fakeFetch(503, { detail }) });
    assert.deepEqual(s, { kind: "unavailable", detail });
  });
}

test("503 without a readable detail is still unavailable", async () => {
  const s = await callApi(ENDPOINTS.signals, TOKEN, { baseUrl: BASE, fetchImpl: fakeFetch(503, "<html>") });
  assert.deepEqual(s, { kind: "unavailable", detail: "unknown" });
});

test("a network error is its own state", async () => {
  const s = await callApi(ENDPOINTS.summary, TOKEN, { baseUrl: BASE, fetchImpl: failingFetch() });
  assert.equal(s.kind, "network");
});

test("200 with a body that is not JSON is a bad response", async () => {
  const s = await callApi(ENDPOINTS.summary, TOKEN, { baseUrl: BASE, fetchImpl: fakeFetch(200, "not json") });
  assert.equal(s.kind, "bad_response");
});

for (const base of [undefined, null, "", "   "]) {
  test(`unset base URL (${JSON.stringify(base)}) -> not_configured, no call`, async () => {
    const calls: Call[] = [];
    const s = await callApi(ENDPOINTS.summary, TOKEN, { baseUrl: base, fetchImpl: fakeFetch(200, {}, calls) });
    assert.equal(s.kind, "not_configured");
    assert.equal(calls.length, 0);
  });
}

for (const tok of [undefined, ""]) {
  test(`no token (${JSON.stringify(tok)}) -> signed_out, no call`, async () => {
    const calls: Call[] = [];
    const s = await callApi(ENDPOINTS.summary, tok, { baseUrl: BASE, fetchImpl: fakeFetch(200, {}, calls) });
    assert.equal(s.kind, "signed_out");
    assert.equal(calls.length, 0);
  });
}

test("apiBaseUrl reads LYNX_API_URL only", async () => {
  const { apiBaseUrl } = await import("../lib/api.ts");
  const old = process.env.LYNX_API_URL;
  try {
    delete process.env.LYNX_API_URL;
    assert.equal(apiBaseUrl(), null);
    process.env.LYNX_API_URL = "http://127.0.0.1:8000";
    assert.equal(apiBaseUrl(), "http://127.0.0.1:8000");
  } finally {
    if (old === undefined) delete process.env.LYNX_API_URL;
    else process.env.LYNX_API_URL = old;
  }
});

test("no state ever carries the token", async () => {
  const fetches = [fakeFetch(200, summaryBody()), fakeFetch(401, ""), fakeFetch(403, ""), fakeFetch(503, { detail: "no valid snapshot" }), failingFetch()];
  for (const f of fetches) {
    const s = await callApi(ENDPOINTS.summary, TOKEN, { baseUrl: BASE, fetchImpl: f });
    assert.ok(!JSON.stringify(s).includes(TOKEN));
  }
});
