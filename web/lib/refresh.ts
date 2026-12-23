// Refresh rotation on the server. The API revokes the whole session when a spent refresh token is shown again, and a browser often sends
// several requests with the same cookie, so one rotation is shared by every request that brings that token for a short time. The memory is
// this process's (one web server), like the sign-in limiter.
import { createHash } from "node:crypto";

import { postApi } from "./api.ts";
import { type TokenPair, asPair } from "./session.ts";

export type Refreshed = { kind: "ok"; pair: TokenPair } | { kind: "refused" } | { kind: "unavailable" };
type Via = { baseUrl: string | null | undefined; fetchImpl?: typeof fetch; visitor?: string };

export function createRefresher({ graceMs = 30_000, maxKeys = 10_000, clock = Date.now } = {}) {
  const shared = new Map<string, { at: number; result: Promise<Refreshed> }>();

  async function rotate(token: string, via: Via): Promise<Refreshed> {
    const answer = await postApi("/v1/auth/refresh", { refresh_token: token }, via);
    if (answer.status === 401 || answer.status === 422) return { kind: "refused" };
    const pair = answer.status === 200 ? asPair(answer.body) : null;
    return pair ? { kind: "ok", pair } : { kind: "unavailable" };
  }

  return (token: string, via: Via): Promise<Refreshed> => {
    const key = createHash("sha256").update(token).digest("hex");
    const held = shared.get(key);
    if (held && clock() - held.at < graceMs) return held.result;
    if (shared.size >= maxKeys) shared.delete(shared.keys().next().value!);
    const result = rotate(token, via).then((r) => {
      if (r.kind === "unavailable") shared.delete(key);          // nothing was spent that we know of: the next request tries again
      return r;
    });
    shared.set(key, { at: clock(), result });
    return result;
  };
}
