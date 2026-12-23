// Security headers on every response. The Content-Security-Policy allows only this origin, plus a per-request nonce that Next puts on its
// own inline bootstrap scripts (Next reads the nonce from the request's CSP header). No external font, script, image or connection.
import { NextResponse, type NextRequest } from "next/server";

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

export function proxy(request: NextRequest) {
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const headers = securityHeaders(
    nonce, process.env.NODE_ENV === "development", hsts(process.env.NODE_ENV, request.headers.get("x-forwarded-proto")));
  const forwarded = new Headers(request.headers);
  forwarded.set("Content-Security-Policy", headers["Content-Security-Policy"]!);
  const response = NextResponse.next({ request: { headers: forwarded } });
  for (const [k, v] of Object.entries(headers)) response.headers.set(k, v);
  return response;
}
