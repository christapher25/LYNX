// SEC-FIX-2 on WEB-3: the headers are on the answers that rotate (or fail to rotate) the session too; an unknown 503 text is never shown.
import assert from "node:assert/strict";
import { test } from "node:test";
import { registerHooks } from "node:module";

import { COOKIE, REFRESH_COOKIE } from "../lib/session.ts";
import { MESSAGES, pageModel } from "../lib/views.ts";

registerHooks({ resolve: (s, c, next) => next(s === "next/server" ? "next/server.js" : s, c) });

const PAIR = { access_token: "a", refresh_token: "r", token_type: "Bearer", access_expires_at: "2026-12-23T00:15:00+00:00", refresh_expires_at: "2027-01-22T00:00:00+00:00" };
const EVERY = ["Content-Security-Policy", "X-Frame-Options", "X-Content-Type-Options", "Referrer-Policy", "Permissions-Policy", "Strict-Transport-Security"];

for (const [name, answer] of [
  ["rotated", () => new Response(JSON.stringify(PAIR), { status: 200 })],
  ["refused", () => new Response("", { status: 401 })],
  ["API error", () => new Response("", { status: 500 })],
  ["API unreachable", () => { throw new TypeError("fetch failed"); }],
] as const) {
  test(`a ${name} refresh still answers with every security header`, async () => {
    const { proxy } = await import("../proxy.ts");
    const realFetch = globalThis.fetch, env = process.env as Record<string, string | undefined>, was = env.NODE_ENV;
    globalThis.fetch = (async () => answer()) as typeof fetch;
    env.LYNX_API_URL = "http://127.0.0.1:8000";
    env.NODE_ENV = "production";
    const jar: Record<string, string> = { [REFRESH_COOKIE]: `spare-${name}` };
    const request = { headers: new Headers({ "x-forwarded-proto": "https" }), nextUrl: { pathname: "/summary" }, cookies: {
      get: (n: string) => (n in jar ? { value: jar[n] } : undefined), set: (n: string, v: string) => { jar[n] = v; },
    } };
    try {
      const res = await proxy(request as never);
      for (const h of EVERY) assert.ok(res.headers.get(h), h);
      assert.equal(res.headers.getSetCookie().some((c) => c.startsWith(`${COOKIE}=`)), name === "rotated");
    } finally {
      globalThis.fetch = realFetch;
      env.NODE_ENV = was;
      delete env.LYNX_API_URL;
    }
  });
}

test("an unknown 503 text is never shown", () => {
  for (const detail of ["unknown", "Traceback: db at 10.0.0.5", "<b>x</b>", ""]) {
    const m = pageModel("summary", { kind: "unavailable", detail });
    assert.equal(m.kind === "message" && m.text, MESSAGES.unavailable.text);
  }
});
