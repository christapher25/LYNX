// WEB-3: passkey sign-in and enrolment with the browser's own API; tokens stay in HttpOnly cookies on the server side; refresh rotation and
// sign-out on the server. A stand-in answers for the LYNX API. No browser and no real authenticator: the WebAuthn calls are stand-ins too.
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

import { createPasskey, fromB64url, getPasskey, toB64url } from "../lib/passkey-browser.ts";
import { handlePasskeyOptions, handlePasskeyVerify } from "../lib/passkey-server.ts";
import { createRefresher } from "../lib/refresh.ts";
import { COOKIE, REFRESH_COOKIE, pairCookies, signOutEverywhere } from "../lib/session.ts";
import { signInError } from "../lib/views.ts";
import { createSigninLimiter } from "../lib/visitor.ts";

const NOW = Date.parse("2026-12-23T00:00:00Z");
const PAIR = {
  access_token: "access-SECRET", refresh_token: "refresh-SECRET", token_type: "Bearer",
  access_expires_at: "2026-12-23T00:15:00+00:00", refresh_expires_at: "2027-01-22T00:00:00+00:00",
};
type Seen = { url: string; init: RequestInit };

function api(answer: (path: string) => { status: number; body?: unknown }) {
  const seen: Seen[] = [];
  const fetchImpl = (async (url: string, init: RequestInit) => {
    seen.push({ url, init });
    const a = answer(new URL(url).pathname);
    return new Response(a.body === undefined ? "" : JSON.stringify(a.body), { status: a.status });
  }) as unknown as typeof fetch;
  return { seen, fetchImpl };
}

const post = (body: unknown, origin = "https://web.test") => new Request("https://web.test/api/passkey/x", {
  method: "POST", headers: { origin, host: "web.test", "content-type": "application/json" },
  body: typeof body === "string" ? body : JSON.stringify(body),
});
const deps = (fetchImpl: typeof fetch, extra = {}) => ({ baseUrl: "http://127.0.0.1:8000", secure: true, fetchImpl, clock: () => NOW, ...extra });
const CRED = { id: "abc", rawId: "abc", type: "public-key", response: {} };

test("the pair goes into two HttpOnly, SameSite=Strict, Secure cookies that end with the tokens", () => {
  const [access, refresh] = pairCookies(PAIR, true, NOW);
  assert.match(access!, new RegExp(`^${COOKIE}=access-SECRET; HttpOnly; SameSite=Strict; Path=/; Max-Age=870; Secure$`));
  assert.match(refresh!, new RegExp(`^${REFRESH_COOKIE}=refresh-SECRET; HttpOnly; SameSite=Strict; Path=/; Max-Age=2592000; Secure$`));
});

test("sign-in: options come from the API, the verified pair sets cookies and never reaches the page", async () => {
  const a = api((p) => (p === "/v1/auth/login/options" ? { status: 200, body: { challenge: "Y2g" } } : { status: 200, body: PAIR }));
  const options = await handlePasskeyOptions(post({ flow: "login" }), deps(a.fetchImpl, { visitor: "203.0.113.7" }));
  assert.equal(options.status, 200);
  assert.deepEqual(await options.json(), { challenge: "Y2g" });
  const res = await handlePasskeyVerify(post({ flow: "login", credential: CRED }), deps(a.fetchImpl, { visitor: "203.0.113.7" }));
  assert.equal(res.status, 200);
  const text = await res.text();
  assert.equal(text, JSON.stringify({ ok: true }));
  assert.equal(res.headers.getSetCookie().length, 2);
  assert.equal(res.headers.get("cache-control"), "no-store");
  assert.deepEqual(JSON.parse(String(a.seen[1]!.init.body)), { credential: CRED });
  assert.equal(new Headers(a.seen[1]!.init.headers).get("x-forwarded-for"), "203.0.113.7");
});

test("enrolment: the code and the device label go to the API's enrol routes", async () => {
  const a = api((p) => (p === "/v1/auth/enrol/begin" ? { status: 200, body: { challenge: "Y2g" } } : { status: 200, body: PAIR }));
  assert.equal((await handlePasskeyOptions(post({ flow: "enrol", code: "ONE-TIME" }), deps(a.fetchImpl))).status, 200);
  const res = await handlePasskeyVerify(post({ flow: "enrol", credential: CRED, device_label: "my phone" }), deps(a.fetchImpl));
  assert.equal(res.headers.getSetCookie().length, 2);
  assert.deepEqual(a.seen.map((s) => new URL(s.url).pathname), ["/v1/auth/enrol/begin", "/v1/auth/enrol/finish"]);
  assert.deepEqual(JSON.parse(String(a.seen[0]!.init.body)), { code: "ONE-TIME" });
  assert.deepEqual(JSON.parse(String(a.seen[1]!.init.body)), { credential: CRED, device_label: "my phone" });
});

test("refused: another origin, a bad body, a big body, too many tries, the API's no", async () => {
  const a = api(() => ({ status: 401, body: { detail: "unauthorized" } }));
  assert.equal((await handlePasskeyOptions(post({ flow: "login" }, "https://evil.test"), deps(a.fetchImpl))).status, 403);
  for (const bad of ["x", { flow: "other" }, { flow: "enrol" }, { flow: "login", credential: "s" }, "a".repeat(70_000)]) {
    const res = await handlePasskeyVerify(post(bad), deps(a.fetchImpl));
    assert.equal(res.status, 400);
  }
  assert.equal(a.seen.length, 0);
  const no = await handlePasskeyVerify(post({ flow: "login", credential: CRED }), deps(a.fetchImpl));
  assert.equal(no.status, 401);
  assert.deepEqual(await no.json(), { error: "invalid" });
  assert.equal(no.headers.getSetCookie().length, 0);
  const limiter = createSigninLimiter({ cap: 1 });
  await handlePasskeyOptions(post({ flow: "login" }), deps(a.fetchImpl, { limiter }));
  assert.equal((await handlePasskeyOptions(post({ flow: "login" }), deps(a.fetchImpl, { limiter }))).status, 429);
});

test("an answer that is not a token pair sets no cookie", async () => {
  const a = api(() => ({ status: 200, body: { access_token: "bad token" } }));
  const res = await handlePasskeyVerify(post({ flow: "login", credential: CRED }), deps(a.fetchImpl));
  assert.equal(res.status, 502);
  assert.equal(res.headers.getSetCookie().length, 0);
});

test("refresh rotates once, also when several requests arrive with the same refresh token", async () => {
  const a = api(() => ({ status: 200, body: PAIR }));
  let now = NOW;
  const refresh = createRefresher({ clock: () => now });
  const call = () => refresh("old-refresh", { baseUrl: "http://127.0.0.1:8000", fetchImpl: a.fetchImpl });
  const got = await Promise.all([call(), call(), call()]);
  now += 5_000;
  got.push(await call());                                     // a request that was sent before the new cookie arrived
  assert.equal(a.seen.length, 1);                             // a second use would revoke the whole session
  assert.deepEqual(got.map((g) => g.kind), ["ok", "ok", "ok", "ok"]);
  assert.deepEqual(JSON.parse(String(a.seen[0]!.init.body)), { refresh_token: "old-refresh" });
});

test("refresh: a refusal clears, a network fault keeps the cookie and is tried again", async () => {
  let status = 0;
  const refresh = createRefresher({ clock: () => NOW });
  const fetchImpl = (async () => {
    if (!status) throw new Error("down");
    return new Response("{}", { status });
  }) as unknown as typeof fetch;
  const call = () => refresh("r", { baseUrl: "http://127.0.0.1:8000", fetchImpl });
  assert.equal((await call()).kind, "unavailable");
  status = 401;
  assert.equal((await call()).kind, "refused");
});

test("sign-out revokes the session at the API and clears both cookies", async () => {
  const a = api(() => ({ status: 200, body: { status: "signed out" } }));
  const res = await signOutEverywhere(post(""), { secure: true, baseUrl: "http://127.0.0.1:8000", fetchImpl: a.fetchImpl, token: "access-SECRET" });
  assert.equal(res.status, 303);
  assert.deepEqual(res.headers.getSetCookie().map((c) => c.split("=")[0]), [COOKIE, REFRESH_COOKIE]);
  assert.equal(new URL(a.seen[0]!.url).pathname, "/v1/auth/logout");
  assert.equal(new Headers(a.seen[0]!.init.headers).get("authorization"), "Bearer access-SECRET");
  const other = await signOutEverywhere(post("", "https://evil.test"), { secure: true, baseUrl: "http://127.0.0.1:8000", fetchImpl: a.fetchImpl, token: "t" });
  assert.equal(other.status, 403);
  assert.equal(a.seen.length, 1);
});

const BASE = "http://127.0.0.1:8000";
const out = (fetchImpl: typeof fetch, extra = {}) => signOutEverywhere(post(""), { secure: true, baseUrl: BASE, fetchImpl, ...extra });
const names = (res: Response) => res.headers.getSetCookie().map((c) => c.split("=")[0]);
const cleared = (res: Response) => res.headers.getSetCookie().filter((c) => c.includes("Max-Age=0")).length;

test("sign-out that the API does not confirm says so and keeps the cookies for another try", async () => {
  for (const status of [429, 503, 500]) {
    const a = api(() => ({ status, body: {} }));
    const res = await out(a.fetchImpl, { token: "access-SECRET", refreshToken: "refresh-SECRET" });
    assert.equal(res.headers.get("location"), "/?error=signout_failed", String(status));
    assert.deepEqual(res.headers.getSetCookie(), []);
    assert.equal(a.seen.length, 1);          // only a 401 leads to a rotation
  }
  const dead = (async () => { throw new Error("down"); }) as typeof fetch;
  assert.equal((await out(dead, { token: "t", refreshToken: "r" })).headers.get("location"), "/?error=signout_failed");
  assert.match(signInError("signout_failed")!, /could not be ended/);
});

test("sign-out without a live access token rotates the refresh token and ends that session", async () => {
  for (const token of [undefined, "access-OLD"]) {
    const a = api((p) => (p === "/v1/auth/refresh" ? { status: 200, body: PAIR }
      : { status: a.seen.at(-1)!.init.headers && new Headers(a.seen.at(-1)!.init.headers).get("authorization") === "Bearer access-SECRET" ? 200 : 401 }));
    const res = await out(a.fetchImpl, { token, refreshToken: "refresh-OLD" });
    assert.equal(res.headers.get("location"), "/");
    assert.equal(cleared(res), 2);
    assert.equal(new URL(a.seen.at(-1)!.url).pathname, "/v1/auth/logout");
  }
  // rotated, but the sign-out itself is refused: the browser gets the NEW pair, or its spent refresh token could never be tried again
  const b = api((p) => (p === "/v1/auth/refresh" ? { status: 200, body: PAIR } : { status: 429 }));
  const res = await out(b.fetchImpl, { refreshToken: "refresh-OLD", clock: () => NOW });
  assert.equal(res.headers.get("location"), "/?error=signout_failed");
  assert.deepEqual(names(res), [COOKIE, REFRESH_COOKIE]);
  assert.equal(cleared(res), 0);
  // no rotation possible: nothing is cleared; a session the API already ended is simply cleared
  const c = api(() => ({ status: 503 }));
  assert.deepEqual((await out(c.fetchImpl, { refreshToken: "r" })).headers.getSetCookie(), []);
  const d = api(() => ({ status: 401 }));
  assert.equal(cleared(await out(d.fetchImpl, { refreshToken: "r" })), 2);
});

test("a static-token sign-in has no session to end: sign-out always clears it", async () => {
  const a = api(() => ({ status: 503 }));
  const res = await out(a.fetchImpl, { token: "static" });
  assert.equal(res.headers.get("location"), "/");
  assert.equal(cleared(res), 2);
});

test("sign-out is limited per visitor, and the visitor's address goes to the API", async () => {
  const a = api(() => ({ status: 200 }));
  const limiter = createSigninLimiter({ cap: 1 });
  const extra = { token: "t", refreshToken: "r", limiter, visitor: "203.0.113.7" };
  assert.equal((await out(a.fetchImpl, extra)).headers.get("location"), "/");
  const again = await out(a.fetchImpl, extra);
  assert.equal(again.headers.get("location"), "/?error=signout_failed");
  assert.deepEqual(again.headers.getSetCookie(), []);
  assert.equal(a.seen.length, 1);
  assert.equal(new Headers(a.seen[0]!.init.headers).get("x-forwarded-for"), "203.0.113.7");
});

test("the sign-out route passes both tokens, the visitor and a limiter", async () => {
  const { POST } = await import("../app/api/session/signout/route.ts");
  const real = globalThis.fetch;
  const a = api(() => ({ status: 200 }));
  globalThis.fetch = a.fetchImpl;
  process.env.LYNX_API_URL = BASE;
  process.env.LYNX_WEB_BEHIND_PROXY = "1";
  const call = () => POST(new Request("https://web.test/api/session/signout", { method: "POST", headers: {
    origin: "https://web.test", host: "web.test", "x-forwarded-for": "203.0.113.9", cookie: `${REFRESH_COOKIE}=spare` } }));
  try {
    await call();
    assert.equal(new URL(a.seen[0]!.url).pathname, "/v1/auth/refresh");
    assert.deepEqual(JSON.parse(String(a.seen[0]!.init.body)), { refresh_token: "spare" });
    assert.equal(new Headers(a.seen[0]!.init.headers).get("x-forwarded-for"), "203.0.113.9");
    for (let i = 0; i < 20; i++) await call();
    assert.ok(a.seen.length <= 10, String(a.seen.length));
  } finally {
    globalThis.fetch = real;
    delete process.env.LYNX_API_URL;
    delete process.env.LYNX_WEB_BEHIND_PROXY;
  }
});

test("a too-large body is refused without being read to the end", async () => {
  const a = api(() => ({ status: 200, body: {} }));
  let pulled = 0;
  const body = new ReadableStream({
    pull(ctl) { pulled += 1; if (pulled > 1000) ctl.close(); else ctl.enqueue(new Uint8Array(1024).fill(97)); },
  });
  const req = new Request("https://web.test/api/passkey/x", { method: "POST", headers: { origin: "https://web.test", host: "web.test" }, body, duplex: "half" } as RequestInit);
  assert.equal((await handlePasskeyVerify(req, deps(a.fetchImpl))).status, 400);
  assert.ok(pulled < 100, `read ${pulled} KiB`);
  // the limit counts bytes, not characters
  const wide = post({ flow: "login", credential: { id: "é".repeat(40_000) } });
  assert.equal((await handlePasskeyVerify(wide, deps(a.fetchImpl))).status, 400);
  assert.equal(a.seen.length, 0);
});

const bytes = (s: string) => new TextEncoder().encode(s).buffer as ArrayBuffer;

test("the browser code converts the options and the answers, with the browser's own API", async () => {
  assert.equal(toB64url(fromB64url("-_8")), "-_8");
  let asked: any;
  const credentials = {
    create: async (o: unknown) => { asked = o; return { id: "i", rawId: bytes("i"), type: "public-key", getClientExtensionResults: () => ({}), response: { clientDataJSON: bytes("c"), attestationObject: bytes("a") } }; },
    get: async (o: unknown) => { asked = o; return { id: "i", rawId: bytes("i"), type: "public-key", getClientExtensionResults: () => ({}), response: { clientDataJSON: bytes("c"), authenticatorData: bytes("d"), signature: bytes("s"), userHandle: null } }; },
  };
  const made = await createPasskey({ challenge: "Y2g", user: { id: "dQ", name: "n", displayName: "n" }, excludeCredentials: [{ id: "eA", type: "public-key" }] }, credentials);
  assert.equal(new TextDecoder().decode(asked.publicKey.challenge), "ch");
  assert.equal(new TextDecoder().decode(asked.publicKey.user.id), "u");
  assert.equal(new TextDecoder().decode(asked.publicKey.excludeCredentials[0].id), "x");
  assert.deepEqual(made.response, { clientDataJSON: "Yw", attestationObject: "YQ" });
  const got = await getPasskey({ challenge: "Y2g" }, credentials);
  assert.deepEqual(got.response, { clientDataJSON: "Yw", authenticatorData: "ZA", signature: "cw" });
});

registerHooks({
  resolve: (specifier, context, nextResolve) => nextResolve(specifier === "next/server" ? "next/server.js" : specifier, context),
});

test("the proxy rotates an ended access cookie, and never overwrites what sign-in or sign-out set", async () => {
  const { proxy } = await import("../proxy.ts");
  const real = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = (async () => { calls += 1; return new Response(JSON.stringify(PAIR), { status: 200 }); }) as typeof fetch;
  process.env.LYNX_API_URL = "http://127.0.0.1:8000";
  const run = async (path: string, jar: Record<string, string>) => {
    const headers = new Headers();
    const request = { headers, nextUrl: { pathname: path }, cookies: {
      get: (n: string) => (n in jar ? { value: jar[n] } : undefined),
      set: (n: string, v: string) => { jar[n] = v; },
    } };
    return (await proxy(request as never)).headers.getSetCookie();
  };
  try {
    const page = await run("/summary", { [REFRESH_COOKIE]: "spare-1" });
    assert.deepEqual(page.map((c) => c.split("=")[0]), [COOKIE, REFRESH_COOKIE]);
    assert.equal((await run("/summary", { [COOKIE]: "live", [REFRESH_COOKIE]: "spare-2" })).length, 0);
    for (const path of ["/api/session", "/api/session/signout", "/api/passkey/options", "/api/passkey/verify"]) assert.equal((await run(path, { [REFRESH_COOKIE]: "spare-3" })).length, 0);
    assert.equal(calls, 1);
  } finally {
    globalThis.fetch = real;
    delete process.env.LYNX_API_URL;
  }
});
