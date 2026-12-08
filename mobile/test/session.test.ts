// lib/session.ts: sign-in checks the address and the token (once, with GET /v1/lite/summary) and keeps both only in the secure store;
// sign-out deletes them. The token never appears in an error, a result text or the console.
import assert from "node:assert/strict";
import { test } from "node:test";

import { SESSION_KEY, loadSession, signIn, signOut } from "../lib/session.ts";
import { TOKEN, type Call, FakeStore, failingFetch, fakeFetch, summaryBody } from "./helpers.ts";

const ADDR = "https://lynx.example.org";

test("a good token is checked once against the summary and stored with the address", async () => {
  const store = new FakeStore();
  const calls: Call[] = [];
  const r = await signIn(ADDR, TOKEN, { store, dev: false, fetchImpl: fakeFetch(200, summaryBody(), calls) });
  assert.deepEqual(r, { ok: true, session: { address: ADDR, token: TOKEN } });
  assert.equal(calls.length, 1);
  assert.equal(calls[0]!.url, `${ADDR}/v1/lite/summary`);
  assert.deepEqual(JSON.parse(store.items.get(SESSION_KEY)!), { address: ADDR, token: TOKEN });
  assert.deepEqual(await loadSession(store, false), { address: ADDR, token: TOKEN });
});

test("503 no valid snapshot still means the token was accepted", async () => {
  const store = new FakeStore();
  const r = await signIn(ADDR, TOKEN, { store, dev: false, fetchImpl: fakeFetch(503, { detail: "no valid snapshot" }) });
  assert.equal(r.ok, true);
});

const REFUSALS: Array<[string, typeof fetch, string]> = [
  ["401", fakeFetch(401, ""), "invalid"],
  ["403", fakeFetch(403, ""), "invalid"],
  ["503 auth not configured", fakeFetch(503, { detail: "auth not configured" }), "unavailable"],
  ["network", failingFetch(), "network"],
  ["500", fakeFetch(500, ""), "bad_response"],
];

for (const [what, f, error] of REFUSALS) {
  test(`sign-in refused (${what}) -> ${error}, nothing stored, token not in the text`, async () => {
    const store = new FakeStore();
    const r = await signIn(ADDR, TOKEN, { store, dev: false, fetchImpl: f });
    assert.equal(r.ok, false);
    if (r.ok) return;
    assert.equal(r.error, error);
    assert.ok(r.text.length > 0);
    assert.ok(!JSON.stringify(r).includes(TOKEN));
    assert.equal(store.items.size, 0);
    assert.ok(!store.calls.some((c) => c.op === "set"));
  });
}

for (const bad of ["", " ", "has space", "a".repeat(513), "tab\there", "é-unicode", undefined, 42]) {
  test(`a malformed token is refused without a call: ${JSON.stringify(bad)?.slice(0, 20)}`, async () => {
    const store = new FakeStore();
    const calls: Call[] = [];
    const r = await signIn(ADDR, bad, { store, dev: true, fetchImpl: fakeFetch(200, summaryBody(), calls) });
    assert.ok(!r.ok && r.error === "invalid");
    assert.equal(calls.length, 0);
    assert.equal(store.items.size, 0);
  });
}

test("http to a local host is refused in a release build, without a call", async () => {
  const calls: Call[] = [];
  const r = await signIn("http://127.0.0.1:8000", TOKEN, { store: new FakeStore(), dev: false, fetchImpl: fakeFetch(200, summaryBody(), calls) });
  assert.ok(!r.ok && r.error === "address");
  if (!r.ok) assert.match(r.text, /https/);
  assert.equal(calls.length, 0);
});

test("http to a local host is accepted in a development build", async () => {
  const r = await signIn("http://10.0.2.2:8000", TOKEN, { store: new FakeStore(), dev: true, fetchImpl: fakeFetch(200, summaryBody()) });
  assert.equal(r.ok, true);
});

test("a store that cannot save -> storage error, token not in the text", async () => {
  const store = new FakeStore();
  store.failOn = "set";
  const r = await signIn(ADDR, TOKEN, { store, dev: false, fetchImpl: fakeFetch(200, summaryBody()) });
  assert.ok(!r.ok && r.error === "storage");
  assert.ok(!JSON.stringify(r).includes(TOKEN));
});

test("sign-out deletes the stored session", async () => {
  const store = new FakeStore();
  await signIn(ADDR, TOKEN, { store, dev: false, fetchImpl: fakeFetch(200, summaryBody()) });
  assert.equal(await signOut(store), true);
  assert.equal(store.items.has(SESSION_KEY), false);
  assert.ok(store.calls.some((c) => c.op === "delete" && c.key === SESSION_KEY));
  assert.equal(await loadSession(store, false), null);
});

test("sign-out reports a store that could not delete", async () => {
  const store = new FakeStore();
  store.failOn = "delete";
  assert.equal(await signOut(store), false);
});

for (const stored of ["not json", "{}", JSON.stringify({ address: ADDR }), JSON.stringify({ address: ADDR, token: "has space" }),
  JSON.stringify({ address: "http://127.0.0.1:8000", token: TOKEN }), JSON.stringify([ADDR, TOKEN])]) {
  test(`an unusable stored session is deleted and treated as signed out: ${stored.slice(0, 40)}`, async () => {
    const store = new FakeStore();
    store.items.set(SESSION_KEY, stored);
    assert.equal(await loadSession(store, false), null);
    assert.equal(store.items.has(SESSION_KEY), false);
  });
}

test("a store that cannot be read means signed out", async () => {
  const store = new FakeStore();
  store.failOn = "get";
  assert.equal(await loadSession(store, false), null);
});

test("nothing is written to the console during sign-in, refusal or sign-out", async () => {
  const seen: string[] = [];
  const saved = { log: console.log, warn: console.warn, error: console.error, info: console.info, debug: console.debug };
  for (const k of Object.keys(saved) as Array<keyof typeof saved>) console[k] = (...a: unknown[]) => { seen.push(a.map(String).join(" ")); };
  try {
    const store = new FakeStore();
    await signIn(ADDR, TOKEN, { store, dev: false, fetchImpl: failingFetch() });
    await signIn(ADDR, TOKEN, { store, dev: false, fetchImpl: fakeFetch(200, summaryBody()) });
    store.failOn = "delete";
    await signOut(store);
  } finally {
    Object.assign(console, saved);
  }
  assert.deepEqual(seen, []);
});
