// SEC-FIX-1: the website takes the visitor's address only from the proxy in front of it, hands it to the API, and limits sign-in per
// visitor by itself.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { ENDPOINTS, callApi } from "../lib/api.ts";
import { handleSignIn } from "../lib/session.ts";
import { signInError } from "../lib/views.ts";
import { createSigninLimiter, visitorAddress, visitorBucket } from "../lib/visitor.ts";
import { TOKEN, fakeFetch, summaryBody, type Call } from "./helpers.ts";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (p: string) => readFileSync(join(WEB, p), "utf8");
const h = (value?: string) => new Headers(value === undefined ? {} : { "x-forwarded-for": value });

test("without a proxy the header is the browser's and is ignored", () => {
  assert.equal(visitorAddress(h("198.51.100.7"), false), undefined);
});

test("behind the proxy one single address is taken, anything else is not", () => {
  assert.equal(visitorAddress(h("198.51.100.7"), true), "198.51.100.7");
  assert.equal(visitorAddress(h("2001:db8::1"), true), "2001:db8::1");
  for (const bad of [undefined, "", "198.51.100.7, 198.51.100.8", "198.51.100.7:80", "[2001:db8::1]", "fe80::1%eth0", "localhost"]) {
    assert.equal(visitorAddress(h(bad), true), undefined, String(bad));
  }
  const twice = new Headers();
  twice.append("x-forwarded-for", "198.51.100.7");
  twice.append("x-forwarded-for", "198.51.100.8");
  assert.equal(visitorAddress(twice, true), undefined);
});

test("IPv6 is counted by its /64; an IPv4-mapped address is that IPv4", () => {
  assert.equal(visitorBucket("2001:db8:1:2:aaaa::1"), visitorBucket("2001:DB8:0001:0002::9"));
  assert.notEqual(visitorBucket("2001:db8:1:2::1"), visitorBucket("2001:db8:1:3::1"));
  assert.equal(visitorBucket("::ffff:198.51.100.7"), "198.51.100.7");
  assert.equal(visitorBucket("198.51.100.7"), "198.51.100.7");
  assert.equal(visitorBucket(undefined), "direct");
});

test("the API is told the visitor only when one is known", async () => {
  const calls: Call[] = [];
  const opts = { baseUrl: "http://127.0.0.1:8000", fetchImpl: fakeFetch(200, summaryBody(), calls) };
  await callApi(ENDPOINTS.summary, TOKEN, { ...opts, visitor: "198.51.100.7" });
  await callApi(ENDPOINTS.summary, TOKEN, opts);
  assert.equal(new Headers(calls[0]!.init?.headers).get("x-forwarded-for"), "198.51.100.7");
  assert.equal(new Headers(calls[1]!.init?.headers).has("x-forwarded-for"), false);
});

const signIn = (limiter: ReturnType<typeof createSigninLimiter>, visitor: string | undefined, calls: Call[] = [], origin = "web.test") =>
  handleSignIn(
    new Request("http://web.test/api/session", { method: "POST", headers: { host: "web.test", origin: `http://${origin}` }, body: new URLSearchParams({ token: TOKEN }) }),
    { baseUrl: "http://127.0.0.1:8000", secure: false, fetchImpl: fakeFetch(200, summaryBody(), calls), visitor, limiter },
  );

test("sign-in has its own limit per visitor; a refused attempt never reaches the API", async () => {
  let now = 1_000_000;
  const limiter = createSigninLimiter({ cap: 2, clock: () => now });
  const calls: Call[] = [];
  for (let i = 0; i < 2; i++) assert.equal((await signIn(limiter, "198.51.100.7", calls)).headers.get("location"), "/summary");
  const refused = await signIn(limiter, "198.51.100.7", calls);
  assert.equal(refused.headers.get("location"), "/?error=rate_limited");
  assert.equal(refused.headers.get("set-cookie"), null);
  assert.equal(calls.length, 2);
  assert.equal(new Headers(calls[0]!.init?.headers).get("x-forwarded-for"), "198.51.100.7");
  assert.equal((await signIn(limiter, "198.51.100.8")).headers.get("location"), "/summary", "another visitor is not affected");
  now += 60_000;
  assert.equal((await signIn(limiter, "198.51.100.7")).headers.get("location"), "/summary", "a new window");
  assert.match(signInError("rate_limited") ?? "", /Too many/);
});

test("a foreign origin is refused before it can use up the allowance", async () => {
  const limiter = createSigninLimiter({ cap: 1 });
  assert.equal((await signIn(limiter, "198.51.100.7", [], "evil.test")).status, 403);
  assert.equal((await signIn(limiter, "198.51.100.7")).headers.get("location"), "/summary");
});

test("the limiter's memory is bounded", () => {
  const limiter = createSigninLimiter({ cap: 1, maxKeys: 3 });
  for (const k of ["a", "b", "c", "d"]) assert.equal(limiter.allow(k), true);
  assert.equal(limiter.size(), 3);
  assert.equal(limiter.allow("d"), false);
});

test("the sign-in route and the pages use the proxy setting and the limiter", () => {
  const route = read("app/api/session/route.ts");
  assert.match(route, /visitorAddress\(req\.headers, behindProxy\(\)\), limiter,/);
  assert.match(route, /visitorAddress\(req\.headers, behindProxy\(\)\)/);
  assert.match(read("lib/server.ts"), /visitorAddress\(await headers\(\), behindProxy\(\)\)/);
  assert.match(read("lib/visitor.ts"), /process\.env\.LYNX_WEB_BEHIND_PROXY === "1"/);
});
