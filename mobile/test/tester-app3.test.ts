// TESTER edge cases for APP-3 (address rules, redirect guard, sign-in and stored sessions, views). Plain .ts modules only, fake fetch and
// fake secure store; nothing touches a device or the network.
import assert from "node:assert/strict";
import { test } from "node:test";

import { checkAddress } from "../lib/address.ts";
import { ENDPOINTS, callApi } from "../lib/client.ts";
import { SESSION_KEY, loadSession, signIn } from "../lib/session.ts";
import { MESSAGES, pageModel } from "../lib/views.ts";
import { DISCLAIMER, TOKEN, type Call, FakeStore, fakeFetch, signalsBody, summaryBody } from "./helpers.ts";

const BASE = "https://api.example.com";

// ------------------------------------------------------------------------------------------------ address
test("address: odd local spellings are accepted only in a development build", () => {
  for (const a of ["http://127.1:8000", "http://0x7f.0.0.1", "http://LOCALHOST:8000"]) {
    assert.equal(checkAddress(a, true).ok, true, a);
    assert.equal(checkAddress(a, false).ok, false, a);
  }
});

test("address: IPv6 loopback, look-alike hosts and other schemes are refused for http", () => {
  for (const a of ["http://[::1]:8000", "http://10.0.2.2.nip.io", "http://localhost.", "http://127.0.0.2", "http://localhost.evil.com"]) {
    const c = checkAddress(a, true);
    assert.equal(c.ok, false, a);
  }
  for (const a of ["ftp://api.example.com", "javascript:alert(1)", "file:///etc/passwd", "data:text/plain,x", "wss://api.example.com"]) {
    assert.deepEqual(checkAddress(a, true), { ok: false, reason: a.startsWith("javascript") || a.startsWith("data") || a.startsWith("file") || a.startsWith("ftp") || a.startsWith("wss") ? "scheme" : "not_url" }, a);
  }
});

test("address: user info, query and fragment are refused even when empty", () => {
  for (const a of ["https://u@api.example.com", "https://:p@api.example.com", "https://api.example.com/?", "https://api.example.com/#",
                   "https://api.example.com/?a=1", "https://api.example.com/#x"]) {
    assert.deepEqual(checkAddress(a, true), { ok: false, reason: "extra_parts" }, a);
  }
});

test("address: normalised base so the redirect guard compares like with like", async () => {
  for (const [a, base] of [["HTTPS://API.Example.COM/", BASE], ["https://api.example.com:443/v/", `${BASE}/v`], ["https://api.example.com/a/../b", `${BASE}/b`]]) {
    const c = checkAddress(a, false);
    assert.deepEqual(c, { ok: true, base }, a);
  }
});

test("address: 512 characters accepted, 513 refused (after trimming)", () => {
  const head = "https://api.example.com/";
  const ok = head + "a".repeat(512 - head.length);
  assert.equal(checkAddress(`  ${ok}  `, false).ok, true);
  assert.deepEqual(checkAddress(ok + "a", false), { ok: false, reason: "too_long" });
});

// ------------------------------------------------------------------------------------------------ client: redirect guard
function answer(status: number, body: unknown, opts: { redirected?: boolean; url?: string } = {}): typeof fetch {
  return (async (input: string | URL | Request) => {
    const r = new Response(JSON.stringify(body), { status });
    Object.defineProperty(r, "redirected", { value: opts.redirected ?? false });
    Object.defineProperty(r, "url", { value: opts.url ?? String(input) });
    return r;
  }) as typeof fetch;
}

test("client: an answer marked redirected is never shown, even a 200", async () => {
  const s = await callApi(ENDPOINTS.summary, TOKEN, BASE, answer(200, summaryBody(), { redirected: true }));
  assert.equal(s.kind, "bad_response");
});

test("client: an answer from another URL is never shown (a 403 from elsewhere is not 'forbidden' either)", async () => {
  const other = "https://evil.example.com/v1/lite/summary";
  assert.equal((await callApi(ENDPOINTS.summary, TOKEN, BASE, answer(200, summaryBody(), { url: other }))).kind, "bad_response");
  assert.equal((await callApi(ENDPOINTS.summary, TOKEN, BASE, answer(403, {}, { url: other }))).kind, "bad_response");
});

test("client: an empty response URL (some platforms leave it blank) is accepted as the requested one", async () => {
  const s = await callApi(ENDPOINTS.summary, TOKEN, BASE, answer(200, summaryBody(), { url: "" }));
  assert.equal(s.kind, "ok");
});

test("client: the request is GET with the Bearer header, no-store, and redirect error", async () => {
  const calls: Call[] = [];
  await callApi(ENDPOINTS.signals, TOKEN, `${BASE}/`, fakeFetch(200, signalsBody(), calls));
  assert.equal(calls[0]!.url, `${BASE}${ENDPOINTS.signals}`);
  const init = calls[0]!.init!;
  assert.equal(init.method, "GET");
  assert.equal(init.redirect, "error");
  assert.equal(init.cache, "no-store");
  assert.equal((init.headers as Record<string, string>).Authorization, `Bearer ${TOKEN}`);
});

// ------------------------------------------------------------------------------------------------ session
test("sign-in: a 503 other than exactly 'no valid snapshot' stores nothing", async () => {
  for (const detail of ["auth not configured", "No valid snapshot", "no valid snapshot ", "__proto__"]) {
    const store = new FakeStore();
    const r = await signIn(BASE, TOKEN, { store, dev: false, fetchImpl: fakeFetch(503, { detail }) });
    assert.equal(r.ok, false, detail);
    assert.equal(store.items.size, 0, detail);
  }
});

test("sign-in: a redirected answer stores nothing and its text never carries the token", async () => {
  const store = new FakeStore();
  const r = await signIn(BASE, TOKEN, { store, dev: false, fetchImpl: answer(200, summaryBody(), { redirected: true }) });
  assert.equal(r.ok, false);
  assert.equal(store.items.size, 0);
  if (!r.ok) assert.ok(!r.text.includes(TOKEN));
});

test("sign-in: surrounding spaces are trimmed, inner spaces refused without a call", async () => {
  const store = new FakeStore();
  const calls: Call[] = [];
  const ok = await signIn(BASE, `  ${TOKEN}\n`, { store, dev: false, fetchImpl: fakeFetch(200, summaryBody(), calls) });
  assert.equal(ok.ok, true);
  assert.equal(JSON.parse(store.items.get(SESSION_KEY)!).token, TOKEN);
  const before = calls.length;
  const bad = await signIn(BASE, "tok en", { store: new FakeStore(), dev: false, fetchImpl: fakeFetch(200, summaryBody(), calls) });
  assert.equal(bad.ok, false);
  assert.equal(calls.length, before);
});

test("loadSession: a stored http session from a dev build is deleted in a release build", async () => {
  const store = new FakeStore();
  store.items.set(SESSION_KEY, JSON.stringify({ address: "http://127.0.0.1:8000", token: TOKEN }));
  assert.deepEqual(await loadSession(store, true), { address: "http://127.0.0.1:8000", token: TOKEN });
  assert.equal(await loadSession(store, false), null);
  assert.equal(store.items.has(SESSION_KEY), false);
});

test("loadSession: a store that cannot be read returns null and does not delete", async () => {
  const store = new FakeStore();
  store.items.set(SESSION_KEY, JSON.stringify({ address: BASE, token: TOKEN }));
  store.failOn = "get";
  assert.equal(await loadSession(store, false), null);
  assert.equal(store.calls.some((c) => c.op === "delete"), false);
});

test("loadSession: stored JSON with extra or wrong-typed fields", async () => {
  for (const v of ['{"address":"https://api.example.com","token":123}', "[]", "null", '"x"', '{"address":["https://api.example.com"],"token":"t"}']) {
    const store = new FakeStore();
    store.items.set(SESSION_KEY, v);
    assert.equal(await loadSession(store, false), null, v);
    assert.equal(store.items.has(SESSION_KEY), false, v);
  }
});

// ------------------------------------------------------------------------------------------------ views
test("views: a 503 detail equal to an inherited name gives the generic text with the detail", () => {
  for (const detail of ["__proto__", "constructor", "toString"]) {
    const m = pageModel("summary", { kind: "unavailable", detail });
    assert.equal(m.kind, "message");
    if (m.kind === "message") assert.ok(typeof m.text === "string" && m.text.startsWith(MESSAGES.unavailable.text) && m.text.includes(detail));
  }
});

test("views: numeric strings are refused, not coerced", () => {
  const b = signalsBody();
  (b.signals as Array<Record<string, unknown>>)[0]!.rank = "1";
  assert.equal(pageModel("signals", { kind: "ok", body: b }).kind, "message");
});

test("views: only 401 offers sign-in again", () => {
  for (const kind of ["forbidden", "network", "bad_response"] as const) {
    const m = pageModel("signals", { kind });
    assert.equal(m.kind === "message" && m.signInAgain, false, kind);
  }
  const m = pageModel("signals", { kind: "unauthorized" });
  assert.equal(m.kind === "message" && m.signInAgain, true);
});

test("views: the disclaimer reaches every signal exactly as sent", () => {
  const m = pageModel("signals", { kind: "ok", body: signalsBody() });
  assert.equal(m.kind, "signals");
  if (m.kind === "signals") assert.ok(m.view.signals.length > 0 && m.view.signals.every((s) => s.disclaimer === DISCLAIMER));
});
