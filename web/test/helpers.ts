// Test helpers: a fake fetch that records calls and answers like the LYNX API, and the API fixture (tests/api/fixtures/snapshot_ok.json
// shaped through api/main.py's response models).
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

export const DISCLAIMER = "Research output of an academic project. Not investment advice.";
export const TOKEN = "tok-SECRET-0123456789abcdefghijklmnopqrstuvwxyz";

export type Call = { url: string; init: RequestInit | undefined };

export function fakeFetch(status: number, body: unknown, calls: Call[] = []): typeof fetch {
  return (async (input: string | URL | Request, init?: RequestInit) => {
    calls.push({ url: String(input), init });
    const text = typeof body === "string" ? body : JSON.stringify(body);
    return new Response(text, { status, headers: { "content-type": "application/json" } });
  }) as typeof fetch;
}

export function failingFetch(): typeof fetch {
  return (async () => {
    throw new TypeError("fetch failed: ECONNREFUSED");
  }) as typeof fetch;
}

const here = dirname(fileURLToPath(import.meta.url));
export const SNAPSHOT = JSON.parse(readFileSync(join(here, "..", "..", "tests", "api", "fixtures", "snapshot_ok.json"), "utf8"));

const meta = { decision_date: "2026-09-25", generated_at_utc: "2026-09-26T03:00:00Z", stale: false };

export function summaryBody(extra: Record<string, unknown> = {}) {
  return { ...meta, published_counts: { "20": 2, "60": 1 }, disclaimer: DISCLAIMER, ...extra };
}

const full = { ...meta, model_version: "b1-hold-fixture", gate: { q: 0.3, cap: 10, arm: "a" }, source: "test fixture", horizons: [20, 60] };

export function signalsBody(extra: Record<string, unknown> = {}) {
  return {
    ...full,
    signals: [
      { symbol: "BBB", horizon: 20, entry_rule: "next session open", exit_rule: "close of session 20 after entry", percentile: 0.95, rank: 2, published: true, disclaimer: DISCLAIMER },
      { symbol: "AAA", horizon: 20, entry_rule: "next session open", exit_rule: "close of session 20 after entry", percentile: 0.99, rank: 1, published: true, disclaimer: DISCLAIMER },
      { symbol: "AAA", horizon: 60, entry_rule: "next session open", exit_rule: "close of session 60 after entry", percentile: 0.97, rank: 1, published: true, disclaimer: DISCLAIMER },
    ],
    ...extra,
  };
}

export function watchlistBody(extra: Record<string, unknown> = {}) {
  return {
    ...full,
    watchlist: [
      { symbol: "CCC", horizon: 20, percentile: 0.5, rank: 3, published: false, disclaimer: DISCLAIMER },
      { symbol: "AAA", horizon: 20, percentile: 0.99, rank: 1, published: true, entry_rule: "next session open", exit_rule: "close of session 20 after entry", disclaimer: DISCLAIMER },
    ],
    ...extra,
  };
}
