// SEC-FIX-2: Permissions-Policy always; HSTS only in production over HTTPS; the CSP exactly as before.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { registerHooks } from "node:module";
import { fileURLToPath } from "node:url";

// proxy.ts imports "next/server", which Next resolves itself; node needs the file's name
registerHooks({ resolve: (specifier, context, next) => next(specifier === "next/server" ? "next/server.js" : specifier, context) });
const { hsts, securityHeaders } = await import("../proxy.ts");

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");

test("Permissions-Policy turns off what the site never uses, and leaves passkeys alone", () => {
  const h = securityHeaders("n", false, false);
  assert.equal(h["Permissions-Policy"], "camera=(), microphone=(), geolocation=(), payment=(), usb=()");
  assert.doesNotMatch(h["Permissions-Policy"]!, /publickey/);
});

test("HSTS only in production and only when the request came over HTTPS", () => {
  const value = "max-age=63072000; includeSubDomains";
  assert.equal(securityHeaders("n", false, true)["Strict-Transport-Security"], value);
  assert.equal(securityHeaders("n", false, false)["Strict-Transport-Security"], undefined);
  assert.equal(hsts("production", "https"), true);
  for (const [env, proto] of [["production", "http"], ["production", null], ["production", "https, http"], ["development", "https"], ["test", "https"], [undefined, "https"]] as const) {
    assert.equal(hsts(env, proto), false, `${env} ${proto}`);
  }
});

test("the CSP is what it was", () => {
  assert.equal(securityHeaders("abc", false, true)["Content-Security-Policy"],
    "default-src 'self'; script-src 'self' 'nonce-abc'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'");
});

test("the proxy decides HSTS from the environment and the forwarded scheme", () => {
  assert.match(readFileSync(join(WEB, "proxy.ts"), "utf8"), /hsts\(process\.env\.NODE_ENV, request\.headers\.get\("x-forwarded-proto"\)\)/);
});
