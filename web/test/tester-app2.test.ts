// TESTER edge cases for APP-2 (own-key lookups, Origin/host matching, cookie token decoding, API redirects and odd answers, views).
import assert from "node:assert/strict";
import { test } from "node:test";

import { ENDPOINTS, callApi } from "../lib/api.ts";
import { handleSignIn, sameOrigin, sessionCookie, tokenFromCookie } from "../lib/session.ts";
import { MESSAGES, pageModel, signInError } from "../lib/views.ts";
import { DISCLAIMER, TOKEN, type Call, fakeFetch, signalsBody, summaryBody, watchlistBody } from "./helpers.ts";

const BASE = "http://127.0.0.1:9";

test("signInError: every inherited Object.prototype name gives no text", () => {
  for (const k of Object.getOwnPropertyNames(Object.prototype)) assert.equal(signInError(k), undefined, k);
  assert.equal(signInError("__proto__"), undefined);
  assert.equal(signInError("INVALID"), undefined);                         // case-sensitive: never a fuzzy match
  assert.equal(typeof signInError("invalid"), "string");
});

test("a 503 detail equal to an inherited name gets the fixed generic text, never an object", () => {
  for (const detail of ["__proto__", "constructor", "valueOf", "hasOwnProperty"]) {
    const m = pageModel("summary", { kind: "unavailable", detail });
    assert.equal(m.kind, "message");
    if (m.kind === "message") assert.equal(typeof m.text, "string") ;
    if (m.kind === "message") assert.equal(m.text, MESSAGES.unavailable.text);          // an unknown text is never shown (SEC-FIX-2b)
  }
});

function req(origin: string | null, host: string | null) {
  const h = new Headers();
  if (origin !== null) h.set("origin", origin);
  if (host !== null) h.set("host", host);
  return new Request("http://127.0.0.1:3000/api/session", { method: "POST", headers: h });
}

test("sameOrigin: port, subdomain and look-alike hosts are refused; default ports compare as URL hosts", () => {
  assert.equal(sameOrigin(req("http://127.0.0.1:3000", "127.0.0.1:3000")), true);
  assert.equal(sameOrigin(req("http://127.0.0.1:3001", "127.0.0.1:3000")), false);
  assert.equal(sameOrigin(req("http://evil.127.0.0.1:3000", "127.0.0.1:3000")), false);
  assert.equal(sameOrigin(req("http://127.0.0.1:3000.evil.com", "127.0.0.1:3000")), false);
  assert.equal(sameOrigin(req("http://lynx.example", "lynx.example")), true);
  assert.equal(sameOrigin(req("http://lynx.example:80", "lynx.example")), true);  // URL drops the default port
  assert.equal(sameOrigin(req("null", "127.0.0.1:3000")), false);
  assert.equal(sameOrigin(req("http://127.0.0.1:3000", null)), false);
  assert.equal(sameOrigin(req("not a url", "127.0.0.1:3000")), false);
});

test("tokenFromCookie: round-trips the encoded cookie and refuses malformed or oversized values", () => {
  const odd = "a;b,c=d%e";
  const v = sessionCookie(odd, false).split(";")[0]!.split("=").slice(1).join("=");
  assert.equal(tokenFromCookie(v), odd);
  assert.equal(tokenFromCookie("%E0%A4%A"), undefined);                      // broken escape
  assert.equal(tokenFromCookie("a%20b"), undefined);                         // space after decoding
  assert.equal(tokenFromCookie("x".repeat(513)), undefined);
  assert.equal(tokenFromCookie(""), undefined);
});

test("callApi: a redirect from the API is a network failure, never followed", async () => {
  const calls: Call[] = [];
  const redirectingFetch = (async (input: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(input), init });
    if (init?.redirect === "error") throw new TypeError("unexpected redirect");
    return new Response(JSON.stringify(summaryBody()), { status: 200 });
  }) as typeof fetch;
  const s = await callApi(ENDPOINTS.summary, TOKEN, { baseUrl: BASE, fetchImpl: redirectingFetch });
  assert.equal(s.kind, "network");
  assert.equal(calls[0]!.init?.redirect, "error");
});

test("callApi: other 2xx/3xx codes are a bad response, not data", async () => {
  for (const status of [201, 204, 302]) {
    const s = await callApi(ENDPOINTS.summary, TOKEN, { baseUrl: BASE, fetchImpl: fakeFetch(status === 204 ? 200 : status, status === 204 ? "" : summaryBody()) });
    assert.equal(s.kind, "bad_response", String(status));
  }
});

test("sign-in: a 503 detail other than 'no valid snapshot' never sets the cookie", async () => {
  for (const detail of ["auth not configured", "No valid snapshot", "no valid snapshot ", "__proto__"]) {
    const r = new Request("http://127.0.0.1:3000/api/session", {
      method: "POST", headers: { origin: "http://127.0.0.1:3000", host: "127.0.0.1:3000", "content-type": "application/x-www-form-urlencoded" },
      body: new URLSearchParams({ token: TOKEN }).toString(),
    });
    const res = await handleSignIn(r, { baseUrl: BASE, secure: true, fetchImpl: fakeFetch(503, { detail }) });
    assert.equal(res.headers.get("set-cookie"), null, detail);
    assert.equal(res.headers.get("location"), "/?error=unavailable");
  }
});

test("views: a numeric string where a number belongs is refused, not coerced", () => {
  const b = signalsBody();
  (b.signals as Array<Record<string, unknown>>)[0]!.percentile = "0.95";
  assert.equal(pageModel("signals", { kind: "ok", body: b }).kind, "message");
  const s = summaryBody({ published_counts: { "20": "2" } });
  assert.equal(pageModel("summary", { kind: "ok", body: s }).kind, "message");
});

test("views: one bad watchlist row in the middle hides the whole page, not just the row", () => {
  const b = watchlistBody();
  const rows = b.watchlist as Array<Record<string, unknown>>;
  rows.splice(1, 0, { symbol: "MID", horizon: 20, percentile: 0.6, rank: 2, published: false, disclaimer: "" });
  const m = pageModel("watchlist", { kind: "ok", body: b });
  assert.equal(m.kind, "message");
  if (m.kind === "message") assert.equal(m.key, "bad_response");
});

test("views: the disclaimer text is passed through exactly as the API sent it", () => {
  const m = pageModel("signals", { kind: "ok", body: signalsBody() });
  assert.equal(m.kind, "signals");
  if (m.kind === "signals") assert.ok(m.view.signals.every((s) => s.disclaimer === DISCLAIMER));
});
