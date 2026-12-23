// Security headers on every response. The Content-Security-Policy allows only this origin, plus a per-request nonce that Next puts on its
// own inline bootstrap scripts (Next reads the nonce from the request's CSP header). No external font, script, image or connection.
import { NextResponse, type NextRequest } from "next/server";

import { apiBaseUrl } from "./lib/api.ts";
import { createRefresher, type Refreshed } from "./lib/refresh.ts";
import { COOKIE, REFRESH_COOKIE, clearedRefreshCookie, pairCookies, tokenFromCookie } from "./lib/session.ts";
import { behindProxy, visitorAddress } from "./lib/visitor.ts";

const refresh = createRefresher();

/** HSTS only for a production build whose request came over HTTPS (the proxy in front says so; a browser ignores it over plain HTTP). */
export function hsts(env: string | undefined, forwardedProto: string | null): boolean {
  return env === "production" && forwardedProto === "https";
}

export function securityHeaders(nonce: string, dev: boolean, secure: boolean): Record<string, string> {
  const csp = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self'",
    "img-src 'self'",
    "font-src 'self'",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
  return {
    "Content-Security-Policy": csp,
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",   // not a stricter policy: that makes browsers send Origin: null on form posts (sign-in refused)
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    ...(secure ? { "Strict-Transport-Security": "max-age=63072000; includeSubDomains" } : {}),
  };
}

/** An ended access cookie with a refresh cookie: rotate first, so the page and its routes see the new token. */
export function proxy(request: NextRequest): NextResponse | Promise<NextResponse> {
  const spare = request.cookies?.get(REFRESH_COOKIE)?.value;
  const path = request.nextUrl?.pathname ?? "";
  // sign-in, sign-out and passkey routes set the cookies themselves; sign-out also rotates by itself
  const ownCookies = path === "/api/session" || path === "/api/session/signout" || path.startsWith("/api/passkey/");
  const token = ownCookies || request.cookies?.get(COOKIE) ? undefined : tokenFromCookie(spare);
  if (!token) return respond(request);
  const via = { baseUrl: apiBaseUrl(), visitor: visitorAddress(request.headers, behindProxy()) };
  return refresh(token, via).then((r) => respond(request, r));
}

function respond(request: NextRequest, refreshed?: Refreshed): NextResponse {
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const headers = securityHeaders(
    nonce, process.env.NODE_ENV === "development", hsts(process.env.NODE_ENV, request.headers.get("x-forwarded-proto")));
  if (refreshed?.kind === "ok") request.cookies.set(COOKIE, encodeURIComponent(refreshed.pair.access_token));
  const forwarded = new Headers(request.headers);
  forwarded.set("Content-Security-Policy", headers["Content-Security-Policy"]!);
  const response = NextResponse.next({ request: { headers: forwarded } });
  for (const [k, v] of Object.entries(headers)) response.headers.set(k, v);
  const secure = process.env.NODE_ENV === "production";
  if (refreshed?.kind === "ok") for (const c of pairCookies(refreshed.pair, secure, Date.now())) response.headers.append("Set-Cookie", c);
  if (refreshed?.kind === "refused") response.headers.append("Set-Cookie", clearedRefreshCookie(secure));
  return response;
}
