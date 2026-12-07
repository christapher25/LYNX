// lib/session.ts: sign-in and sign-out. The token goes from the form to an HttpOnly cookie after one check against /v1/lite/summary;
// a foreign Origin is refused; the token never appears in a header other than Set-Cookie, a Location, a body or a log line.
import assert from "node:assert/strict";
import { test } from "node:test";

import { COOKIE, clearedCookie, handleSignIn, handleSignOut, sameOrigin, sessionCookie } from "../lib/session.ts";
import { TOKEN, type Call, failingFetch, fakeFetch, summaryBody } from "./helpers.ts";

const HOST = "127.0.0.1:3000";
const BASE = "http://127.0.0.1:9";

function post(path: string, { origin = `http://${HOST}` as string | null, token = TOKEN as string | null }: { origin?: string | null; token?: string | null } = {}) {
  const headers = new Headers({ host: HOST, "content-type": "application/x-www-form-urlencoded" });
  if (origin !== null) headers.set("origin", origin);
  const body = token === null ? "" : new URLSearchParams({ token }).toString();
  return new Request(`http://${HOST}${path}`, { method: "POST", headers, body });
}

function cookieFlags(setCookie: string) {
  return setCookie.split(";").map((p) => p.trim().toLowerCase());
}

test("session cookie flags (production): HttpOnly, SameSite=Strict, Path=/, Secure, session cookie", () => {
  const c = sessionCookie(TOKEN, true);
  const flags = cookieFlags(c);
  assert.ok(c.startsWith(`${COOKIE}=`));
  for (const f of ["httponly", "samesite=strict", "path=/", "secure"]) assert.ok(flags.includes(f), f);
  assert.ok(!flags.some((f) => f.startsWith("max-age") || f.startsWith("expires")), "a session cookie has no expiry");
});

test("session cookie outside production has no Secure flag but keeps the others", () => {
  const flags = cookieFlags(sessionCookie(TOKEN, false));
  assert.ok(!flags.includes("secure"));
  for (const f of ["httponly", "samesite=strict", "path=/"]) assert.ok(flags.includes(f), f);
});

test("cleared cookie expires now with the same flags", () => {
  const flags = cookieFlags(clearedCookie(true));
  assert.ok(flags[0] === `${COOKIE}=`);
  for (const f of ["httponly", "samesite=strict", "path=/", "secure", "max-age=0"]) assert.ok(flags.includes(f), f);
});

test("sameOrigin", () => {
  assert.equal(sameOrigin(post("/api/session")), true);
  assert.equal(sameOrigin(post("/api/session", { origin: "https://evil.example" })), false);
  assert.equal(sameOrigin(post("/api/session", { origin: `http://${HOST}.evil.example` })), false);
  assert.equal(sameOrigin(post("/api/session", { origin: "null" })), false);
  assert.equal(sameOrigin(post("/api/session", { origin: null })), false);
});

test("sign-in: valid token -> 303 to /summary and the HttpOnly cookie", async () => {
  const calls: Call[] = [];
  const r = await handleSignIn(post("/api/session"), { baseUrl: BASE, secure: true, fetchImpl: fakeFetch(200, summaryBody(), calls) });
  assert.equal(r.status, 303);
  assert.equal(r.headers.get("location"), "/summary");
  const sc = r.headers.get("set-cookie") ?? "";
  assert.ok(cookieFlags(sc).includes("httponly"));
  assert.equal(calls.length, 1);
  assert.equal(calls[0]!.url, `${BASE}/v1/lite/summary`);
});

test("sign-in: a valid token with no snapshot yet (503 no valid snapshot) is still signed in", async () => {
  const r = await handleSignIn(post("/api/session"), { baseUrl: BASE, secure: true, fetchImpl: fakeFetch(503, { detail: "no valid snapshot" }) });
  assert.equal(r.status, 303);
  assert.equal(r.headers.get("location"), "/summary");
  assert.ok(r.headers.get("set-cookie"));
});

const REFUSALS: Array<[string, typeof fetch, string]> = [
  ["401", fakeFetch(401, ""), "/?error=invalid"],
  ["403", fakeFetch(403, ""), "/?error=invalid"],
  ["503 auth", fakeFetch(503, { detail: "auth not configured" }), "/?error=unavailable"],
  ["500", fakeFetch(500, ""), "/?error=bad_response"],
  ["network", failingFetch(), "/?error=network"],
];

for (const [name, f, location] of REFUSALS) {
  test(`sign-in: ${name} -> ${location}, no cookie`, async () => {
    const r = await handleSignIn(post("/api/session"), { baseUrl: BASE, secure: true, fetchImpl: f });
    assert.equal(r.status, 303);
    assert.equal(r.headers.get("location"), location);
    assert.equal(r.headers.get("set-cookie"), null);
  });
}

test("sign-in: API not configured -> /?error=not_configured, no call", async () => {
  const calls: Call[] = [];
  const r = await handleSignIn(post("/api/session"), { baseUrl: null, secure: true, fetchImpl: fakeFetch(200, {}, calls) });
  assert.equal(r.headers.get("location"), "/?error=not_configured");
  assert.equal(calls.length, 0);
});

for (const bad of ["", " ", "a b", "x".repeat(513), "tok\nen", "tök"]) {
  test(`sign-in: malformed token ${JSON.stringify(bad.slice(0, 12))} -> invalid, no call`, async () => {
    const calls: Call[] = [];
    const r = await handleSignIn(post("/api/session", { token: bad }), { baseUrl: BASE, secure: true, fetchImpl: fakeFetch(200, {}, calls) });
    assert.equal(r.headers.get("location"), "/?error=invalid");
    assert.equal(calls.length, 0);
  });
}

test("sign-in: no token field -> invalid", async () => {
  const r = await handleSignIn(post("/api/session", { token: null }), { baseUrl: BASE, secure: true, fetchImpl: fakeFetch(200, {}) });
  assert.equal(r.headers.get("location"), "/?error=invalid");
});

for (const origin of ["https://evil.example", null]) {
  test(`sign-in and sign-out refuse a foreign or missing Origin (${origin})`, async () => {
    const calls: Call[] = [];
    const a = await handleSignIn(post("/api/session", { origin }), { baseUrl: BASE, secure: true, fetchImpl: fakeFetch(200, {}, calls) });
    const b = handleSignOut(post("/api/session/signout", { origin, token: null }), { secure: true });
    for (const r of [a, b]) {
      assert.equal(r.status, 403);
      assert.equal(r.headers.get("set-cookie"), null);
    }
    assert.equal(calls.length, 0);
  });
}

test("sign-out clears the cookie and goes home", () => {
  const r = handleSignOut(post("/api/session/signout", { token: null }), { secure: true });
  assert.equal(r.status, 303);
  assert.equal(r.headers.get("location"), "/");
  assert.ok(cookieFlags(r.headers.get("set-cookie") ?? "").includes("max-age=0"));
});

test("the token never appears in a Location, a body or any console output", async () => {
  const seen: string[] = [];
  const orig = { log: console.log, info: console.info, warn: console.warn, error: console.error, debug: console.debug };
  for (const k of Object.keys(orig) as Array<keyof typeof orig>) console[k] = (...a: unknown[]) => void seen.push(a.map(String).join(" "));
  try {
    const fetches = [fakeFetch(200, summaryBody()), ...REFUSALS.map(([, f]) => f)];
    for (const f of fetches) {
      const r = await handleSignIn(post("/api/session"), { baseUrl: BASE, secure: true, fetchImpl: f });
      seen.push(r.headers.get("location") ?? "", await r.text());
    }
    const foreign = await handleSignIn(post("/api/session", { origin: "https://evil.example" }), { baseUrl: BASE, secure: true });
    seen.push(await foreign.text());
  } finally {
    Object.assign(console, orig);
  }
  assert.ok(!seen.join("\n").includes(TOKEN));
});
