// The only place the app talks to the LYNX API (ported from web/lib/api.ts). GET only, the token as a Bearer header, no cache, redirects
// refused. Each answer becomes one state; nothing here computes, sorts or filters anything, and no state carries the token.

export const ENDPOINTS = Object.freeze({
  summary: "/v1/lite/summary",
  signals: "/v1/pro/signals",
  watchlist: "/v1/max/watchlist",
  settings: "/v1/me",
} as const);

export type ApiState =
  | { kind: "ok"; body: unknown }
  | { kind: "unauthorized" }
  | { kind: "forbidden" }
  | { kind: "unavailable"; detail: string }
  | { kind: "rate_limited"; retryAfter: number | null }
  | { kind: "try_again" }
  | { kind: "network" }
  | { kind: "bad_response" };

export async function callApi(path: string, token: string, base: string, fetchImpl: typeof fetch = fetch): Promise<ApiState> {
  const url = `${base.replace(/\/+$/, "")}${path}`;
  let res: Response;
  try {
    res = await fetchImpl(url, {
      method: "GET",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/json", "Cache-Control": "no-store" },
      cache: "no-store",
      redirect: "error",
    });
  } catch {
    return { kind: "network" };
  }
  // React Native's fetch may follow a redirect even with redirect: "error"; an answer that was redirected is never shown.
  if (res.redirected || (res.url && res.url !== url)) return { kind: "bad_response" };
  if (res.status === 401) return { kind: "unauthorized" };
  if (res.status === 403) return { kind: "forbidden" };
  if (res.status === 503) {
    let detail = "unknown";
    try {
      const j: unknown = await res.json();
      if (j && typeof j === "object" && typeof (j as { detail?: unknown }).detail === "string") detail = (j as { detail: string }).detail;
    } catch {
      // detail stays "unknown"
    }
    return { kind: "unavailable", detail };
  }
  if (res.status === 429) {
    const wait = res.headers.get("retry-after") ?? "";              // shown only as a whole number of seconds; never retried
    return { kind: "rate_limited", retryAfter: /^[0-9]{1,6}$/.test(wait) ? Number(wait) : null };
  }
  if (res.status === 408 || res.status === 500 || res.status === 504) return { kind: "try_again" };
  if (res.status !== 200) return { kind: "bad_response" };
  try {
    return { kind: "ok", body: await res.json() };
  } catch {
    return { kind: "bad_response" };
  }
}
