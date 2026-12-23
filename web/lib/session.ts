// Sign-in and sign-out, the only non-GET routes. The token arrives in the sign-in form, is checked once against /v1/lite/summary on the
// server, and is kept only in an HttpOnly, SameSite=Strict, Path=/ session cookie (Secure in production). JavaScript in the browser never
// sees it. A request whose Origin is not this host is refused. Nothing here logs.
import { ENDPOINTS, callApi, postApi } from "./api.ts";
import { type SigninLimiter, visitorBucket } from "./visitor.ts";

export const COOKIE = "lynx_session";
export const REFRESH_COOKIE = "lynx_refresh";          // passkey sessions only; read by the server (proxy.ts) to rotate
const MAX_TOKEN = 512;
const TOKEN_RE = /^[\x21-\x7e]+$/;          // printable ASCII, no spaces or control characters

const FLAGS = "HttpOnly; SameSite=Strict; Path=/";

export function sessionCookie(token: string, secure: boolean): string {
  return `${COOKIE}=${encodeURIComponent(token)}; ${FLAGS}${secure ? "; Secure" : ""}`;
}

export function clearedCookie(secure: boolean): string {
  return `${COOKIE}=; ${FLAGS}; Max-Age=0${secure ? "; Secure" : ""}`;
}

/** The token from the cookie value (as next/headers returns it), or undefined. */
export function tokenFromCookie(value: string | undefined): string | undefined {
  if (!value) return undefined;
  try {
    const t = decodeURIComponent(value);
    return validToken(t) ? t : undefined;
  } catch {
    return undefined;
  }
}

export function validToken(t: unknown): t is string {
  return typeof t === "string" && t.length > 0 && t.length <= MAX_TOKEN && TOKEN_RE.test(t);
}

/** True only when the Origin header names exactly this host (scheme ignored: the Host header carries none). */
export function sameOrigin(req: Request): boolean {
  const origin = req.headers.get("origin");
  const host = req.headers.get("host");
  if (!origin || !host || origin === "null") return false;
  try {
    return new URL(origin).host === host;
  } catch {
    return false;
  }
}

function redirect(location: string, setCookie?: string): Response {
  const headers = new Headers({ Location: location, "Cache-Control": "no-store" });
  if (setCookie) headers.set("Set-Cookie", setCookie);
  return new Response(null, { status: 303, headers });
}

function refused(): Response {
  return new Response("Forbidden", { status: 403, headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" } });
}

export type SessionDeps = {
  baseUrl: string | null | undefined; secure: boolean; fetchImpl?: typeof fetch; visitor?: string; limiter?: SigninLimiter;
};

export async function handleSignIn(req: Request, deps: SessionDeps): Promise<Response> {
  if (!sameOrigin(req)) return refused();
  if (deps.limiter && !deps.limiter.allow(visitorBucket(deps.visitor))) return redirect("/?error=rate_limited");
  if (!deps.baseUrl?.trim()) return redirect("/?error=not_configured");
  let token: unknown;
  try {
    token = (await req.formData()).get("token");
  } catch {
    token = null;
  }
  if (!validToken(token)) return redirect("/?error=invalid");
  const state = await callApi(ENDPOINTS.summary, token, { baseUrl: deps.baseUrl, fetchImpl: deps.fetchImpl, visitor: deps.visitor });
  switch (state.kind) {
    case "ok":
      return redirect("/summary", sessionCookie(token, deps.secure));
    case "unavailable":
      // the API checks the token before the snapshot: "no valid snapshot" means the token was accepted
      return state.detail === "no valid snapshot" ? redirect("/summary", sessionCookie(token, deps.secure)) : redirect("/?error=unavailable");
    case "unauthorized":
    case "forbidden":
      return redirect("/?error=invalid");
    case "network":
      return redirect("/?error=network");
    case "not_configured":
      return redirect("/?error=not_configured");
    default:
      return redirect("/?error=bad_response");
  }
}

export function handleSignOut(req: Request, deps: { secure: boolean }): Response {
  if (!sameOrigin(req)) return refused();
  return redirect("/", clearedCookie(deps.secure));
}

export type TokenPair = { access_token: string; refresh_token: string; access_expires_at: string; refresh_expires_at: string };

/** The API's token answer, or null when it is not one. */
export function asPair(v: unknown): TokenPair | null {
  const p = v as Partial<TokenPair> | null;
  if (!p || !validToken(p.access_token) || !validToken(p.refresh_token)) return null;
  if (!Number.isFinite(Date.parse(String(p.access_expires_at))) || !Number.isFinite(Date.parse(String(p.refresh_expires_at)))) return null;
  return p as TokenPair;
}

const EARLY_S = 30;          // the access cookie ends before the token does, so it is rotated before the API would refuse it

/** [access cookie, refresh cookie]. Both HttpOnly and SameSite=Strict, each ending with its token. */
export function pairCookies(pair: TokenPair, secure: boolean, now: number): string[] {
  const age = (iso: string, early: number) => Math.max(1, Math.floor((Date.parse(iso) - now) / 1000) - early);
  const one = (name: string, value: string, seconds: number) =>
    `${name}=${encodeURIComponent(value)}; ${FLAGS}; Max-Age=${seconds}${secure ? "; Secure" : ""}`;
  return [one(COOKIE, pair.access_token, age(pair.access_expires_at, EARLY_S)), one(REFRESH_COOKIE, pair.refresh_token, age(pair.refresh_expires_at, 0))];
}

export function clearedRefreshCookie(secure: boolean): string {
  return `${REFRESH_COOKIE}=; ${FLAGS}; Max-Age=0${secure ? "; Secure" : ""}`;
}

export type SignOutDeps = {
  secure: boolean; baseUrl: string | null | undefined; fetchImpl?: typeof fetch; token?: string; refreshToken?: string; visitor?: string;
  limiter?: SigninLimiter; clock?: () => number;
};

/** Sign out: end the session at the API, then clear both cookies. Only a passkey session (it has a refresh cookie) lives at the API: when its
 *  end is not confirmed the cookies stay, the page says so and the visitor can try again. A static token has no session to end. */
export async function signOutEverywhere(req: Request, deps: SignOutDeps): Promise<Response> {
  const res = handleSignOut(req, deps);
  if (res.status !== 303) return res;
  if (deps.limiter && !deps.limiter.allow(visitorBucket(deps.visitor))) return redirect("/?error=signout_failed");
  const logout = async (token: string) => (await postApi("/v1/auth/logout", {}, { ...deps, token })).status;
  const status = deps.token ? await logout(deps.token) : 401;
  if (deps.refreshToken && status !== 200) {
    if (status !== 401) return redirect("/?error=signout_failed");
    // the access token is gone or ended: rotate, so that there is a token to end the session with
    const answer = await postApi("/v1/auth/refresh", { refresh_token: deps.refreshToken }, deps);
    if (answer.status !== 401 && answer.status !== 422) {          // refused: the session is already over
      const pair = answer.status === 200 ? asPair(answer.body) : null;
      const ended = pair ? await logout(pair.access_token) : 0;
      if (ended !== 200 && ended !== 401) {
        const failed = redirect("/?error=signout_failed");
        // the old refresh token is spent now: without the new pair a second try could not reach the session
        if (pair) for (const c of pairCookies(pair, deps.secure, (deps.clock ?? Date.now)())) failed.headers.append("Set-Cookie", c);
        return failed;
      }
    }
  }
  res.headers.append("Set-Cookie", clearedRefreshCookie(deps.secure));
  return res;
}
