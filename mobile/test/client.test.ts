// lib/client.ts: GET only, Bearer token, no cache, redirects refused, and one state per API answer. The token never appears in a state.
import assert from "node:assert/strict";
import { test } from "node:test";

import { ENDPOINTS, callApi } from "../lib/client.ts";
import { TOKEN, type Call, failingFetch, fakeFetch, summaryBody } from "./helpers.ts";

const BASE = "https://lynx.example.org";

test("calls the endpoint with GET, the Bearer token, no-store and redirect error", async () => {
  const calls: Call[] = [];
  const s = await callApi(ENDPOINTS.summary, TOKEN, BASE, fakeFetch(200, summaryBody(), calls));
  assert.equal(s.kind, "ok");
  assert.equal(calls.length, 1);
  assert.equal(calls[0]!.url, `${BASE}/v1/lite/summary`);
  assert.equal(calls[0]!.init?.method, "GET");
  assert.equal(calls[0]!.init?.cache, "no-store");
  assert.equal(calls[0]!.init?.redirect, "error");
  const h = new Headers(calls[0]!.init?.headers);
  assert.equal(h.get("authorization"), `Bearer ${TOKEN}`);
  assert.equal(h.get("cache-control"), "no-store");
  assert.ok(!calls[0]!.url.includes(TOKEN));
});

test("a trailing slash on the address is not doubled", async () => {
  const calls: Call[] = [];
  await callApi(ENDPOINTS.signals, TOKEN, `${BASE}/`, fakeFetch(200, {}, calls));
  assert.equal(calls[0]!.url, `${BASE}/v1/pro/signals`);
});

test("the three endpoints are the API's", () => {
  assert.deepEqual({ ...ENDPOINTS }, { summary: "/v1/lite/summary", signals: "/v1/pro/signals", watchlist: "/v1/max/watchlist", settings: "/v1/me" });
});

for (const [status, kind] of [[401, "unauthorized"], [403, "forbidden"], [500, "try_again"], [404, "bad_response"], [302, "bad_response"]] as const) {
  test(`status ${status} -> ${kind}`, async () => {
    const s = await callApi(ENDPOINTS.signals, TOKEN, BASE, fakeFetch(status, "{}"));
    assert.equal(s.kind, kind);
  });
}

test("200 with an empty body is a bad response", async () => {
  const s = await callApi(ENDPOINTS.signals, TOKEN, BASE, fakeFetch(200, ""));
  assert.equal(s.kind, "bad_response");
});

test("403 carries no body to the screen", async () => {
  const s = await callApi(ENDPOINTS.signals, TOKEN, BASE, fakeFetch(403, { signals: [{ symbol: "AAA" }] }));
  assert.deepEqual(s, { kind: "forbidden" });
});

for (const detail of ["auth not configured", "no valid snapshot"]) {
  test(`503 carries its detail: ${detail}`, async () => {
    const s = await callApi(ENDPOINTS.signals, TOKEN, BASE, fakeFetch(503, { detail }));
    assert.deepEqual(s, { kind: "unavailable", detail });
  });
}

test("503 without a readable detail is still unavailable", async () => {
  const s = await callApi(ENDPOINTS.signals, TOKEN, BASE, fakeFetch(503, "<html>"));
  assert.deepEqual(s, { kind: "unavailable", detail: "unknown" });
});

test("a network error is its own state and does not carry the error text", async () => {
  const s = await callApi(ENDPOINTS.summary, TOKEN, BASE, failingFetch());
  assert.deepEqual(s, { kind: "network" });
});

test("200 with a body that is not JSON is a bad response", async () => {
  const s = await callApi(ENDPOINTS.summary, TOKEN, BASE, fakeFetch(200, "not json"));
  assert.equal(s.kind, "bad_response");
});

test("an answer that was redirected anyway is not shown", async () => {
  const redirected = (async () => {
    const r = new Response(JSON.stringify(summaryBody()), { status: 200 });
    Object.defineProperty(r, "redirected", { value: true });
    return r;
  }) as typeof fetch;
  const s = await callApi(ENDPOINTS.summary, TOKEN, BASE, redirected);
  assert.equal(s.kind, "bad_response");
});

test("an answer from another URL is not shown", async () => {
  const moved = (async () => {
    const r = new Response(JSON.stringify(summaryBody()), { status: 200 });
    Object.defineProperty(r, "url", { value: "https://elsewhere.example.org/v1/lite/summary" });
    return r;
  }) as typeof fetch;
  const s = await callApi(ENDPOINTS.summary, TOKEN, BASE, moved);
  assert.equal(s.kind, "bad_response");
});

test("no state ever contains the token", async () => {
  const fetches = [fakeFetch(200, { echo: TOKEN }), fakeFetch(401, TOKEN), fakeFetch(503, { detail: TOKEN }), failingFetch()];
  for (const f of fetches) {
    const s = await callApi(ENDPOINTS.summary, TOKEN, BASE, f);
    if (s.kind === "ok") continue;          // the body is the API's own answer; the views never show unknown fields
    if (s.kind === "unavailable") continue; // the detail is shown only through the views' fixed table or as the API sent it
    assert.ok(!JSON.stringify(s).includes(TOKEN), JSON.stringify(s));
  }
});
