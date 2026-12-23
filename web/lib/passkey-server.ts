// The server half of passkey sign-in and enrolment: same-origin POSTs from this site's own page, passed to the API's /v1/auth/ routes. The
// token pair the API returns goes straight into HttpOnly cookies and is never part of an answer. Nothing here logs.
import { postApi } from "./api.ts";
import { asPair, pairCookies, sameOrigin } from "./session.ts";
import { type SigninLimiter, visitorBucket } from "./visitor.ts";

const MAX_BODY = 65_536;

export type PasskeyDeps = {
  baseUrl: string | null | undefined; secure: boolean; fetchImpl?: typeof fetch; visitor?: string; limiter?: SigninLimiter; clock?: () => number;
};

function json(status: number, body: unknown, cookies: string[] = []): Response {
  const headers = new Headers({ "Content-Type": "application/json", "Cache-Control": "no-store" });
  for (const c of cookies) headers.append("Set-Cookie", c);
  return new Response(JSON.stringify(body), { status, headers });
}

const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const short = (v: unknown, max: number): v is string => typeof v === "string" && v.length > 0 && v.length <= max;

/** The body as text, or null as soon as it passes MAX_BODY bytes: the rest is never read. */
async function limitedText(req: Request): Promise<string | null> {
  if (!req.body) return "";
  const reader = req.body.getReader();
  const decoder = new TextDecoder();
  let size = 0;
  let text = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return text + decoder.decode();
    size += value.byteLength;
    if (size > MAX_BODY) {
      await reader.cancel();
      return null;
    }
    text += decoder.decode(value, { stream: true });
  }
}

/** The checked request body, or the refusal to send. */
async function accept(req: Request, deps: PasskeyDeps): Promise<Record<string, unknown> | Response> {
  if (!sameOrigin(req)) return json(403, { error: "forbidden" });
  if (deps.limiter && !deps.limiter.allow(visitorBucket(deps.visitor))) return json(429, { error: "rate_limited" });
  if (!deps.baseUrl?.trim()) return json(503, { error: "not_configured" });
  try {
    const text = await limitedText(req);
    const body: unknown = text === null ? null : JSON.parse(text);
    if (isObject(body) && (body.flow === "login" || body.flow === "enrol")) return body;
  } catch {
    // not JSON
  }
  return json(400, { error: "bad_request" });
}

function failed(status: number): Response {
  if (status === 401 || status === 422) return json(401, { error: "invalid" });
  if (status === 429) return json(429, { error: "rate_limited" });
  if (status === 503) return json(503, { error: "unavailable" });
  return json(502, { error: status === 0 ? "network" : "bad_response" });
}

export async function handlePasskeyOptions(req: Request, deps: PasskeyDeps): Promise<Response> {
  const body = await accept(req, deps);
  if (body instanceof Response) return body;
  if (body.flow === "enrol" && !short(body.code, 128)) return json(400, { error: "bad_request" });
  const answer = body.flow === "login"
    ? await postApi("/v1/auth/login/options", {}, deps)
    : await postApi("/v1/auth/enrol/begin", { code: body.code }, deps);
  return answer.status === 200 && isObject(answer.body) ? json(200, answer.body) : failed(answer.status);
}

export async function handlePasskeyVerify(req: Request, deps: PasskeyDeps): Promise<Response> {
  const body = await accept(req, deps);
  if (body instanceof Response) return body;
  if (!isObject(body.credential) || (body.flow === "enrol" && !short(body.device_label, 200))) return json(400, { error: "bad_request" });
  const answer = body.flow === "login"
    ? await postApi("/v1/auth/login/verify", { credential: body.credential }, deps)
    : await postApi("/v1/auth/enrol/finish", { credential: body.credential, device_label: body.device_label }, deps);
  if (answer.status !== 200) return failed(answer.status);
  const pair = asPair(answer.body);
  return pair ? json(200, { ok: true }, pairCookies(pair, deps.secure, (deps.clock ?? Date.now)())) : failed(200);
}
