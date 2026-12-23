// The only place the website talks to the LYNX API. Server-side only: the token comes from the HttpOnly cookie and is sent as a Bearer
// header; responses are never cached. Each answer becomes one state; nothing here computes, sorts or filters anything.

export const ENDPOINTS = Object.freeze({
  summary: "/v1/lite/summary",
  signals: "/v1/pro/signals",
  watchlist: "/v1/max/watchlist",
} as const);

export type ApiState =
  | { kind: "ok"; body: unknown }
  | { kind: "signed_out" }
  | { kind: "unauthorized" }
  | { kind: "forbidden" }
  | { kind: "unavailable"; detail: string }
  | { kind: "network" }
  | { kind: "not_configured" }
  | { kind: "bad_response" };

export type CallOptions = { baseUrl: string | null | undefined; fetchImpl?: typeof fetch; visitor?: string };

/** LYNX_API_URL (server-only, no default). Unset or blank -> null, which every page shows as "API not configured". */
export function apiBaseUrl(): string | null {
  const v = process.env.LYNX_API_URL;
  return v && v.trim() ? v.trim() : null;
}

export async function callApi(path: string, token: string | undefined, opts: CallOptions): Promise<ApiState> {
  const base = opts.baseUrl?.trim();
  if (!base) return { kind: "not_configured" };
  if (!token) return { kind: "signed_out" };
  const doFetch = opts.fetchImpl ?? fetch;
  let res: Response;
  try {
    res = await doFetch(`${base.replace(/\/+$/, "")}${path}`, {
      method: "GET",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/json", ...(opts.visitor ? { "X-Forwarded-For": opts.visitor } : {}) },
      cache: "no-store",
      redirect: "error",
    });
  } catch {
    return { kind: "network" };
  }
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
  if (res.status !== 200) return { kind: "bad_response" };
  try {
    return { kind: "ok", body: await res.json() };
  } catch {
    return { kind: "bad_response" };
  }
}
