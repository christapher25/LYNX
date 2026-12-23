// What a page shows for an API state. The API's answer is shown as it is: rows keep the API's sequence, numbers are passed through, and
// nothing is ranked, thresholded or calculated here. An object without a non-empty disclaimer is never shown: the whole page becomes an
// error. Only the fields listed below ever reach a page.
import type { ApiState } from "./api.ts";

export type MessageKey = "signed_out" | "unauthorized" | "forbidden" | "unavailable" | "network" | "not_configured" | "bad_response" | "rate_limited" | "try_again";

export const MESSAGES: Readonly<Record<MessageKey, { title: string; text: string }>> = Object.freeze({
  signed_out: { title: "Not signed in", text: "Sign in with your access token on the home page to see this page." },
  unauthorized: { title: "Sign in again", text: "Your access token was not accepted. Sign out, then sign in again with a valid token." },
  forbidden: { title: "Not in your plan", text: "Your plan does not include this page." },
  unavailable: { title: "LYNX is unavailable", text: "The LYNX API answered that it cannot serve signals right now." },
  network: { title: "LYNX could not be reached", text: "The website could not reach the LYNX API. Try again later." },
  not_configured: { title: "API not configured", text: "The LYNX API address is not set on this server, so nothing can be shown." },
  bad_response: { title: "Cannot show this answer", text: "The LYNX API answer was incomplete or not in the expected form, so it is not shown." },
  rate_limited: { title: "Too many requests", text: "The LYNX API is refusing requests for a moment. Reload the page again later." },
  try_again: { title: "Something went wrong", text: "The LYNX API could not answer. Reload the page to try again." },
});

const UNAVAILABLE_TEXT: Readonly<Record<string, string>> = Object.freeze({
  "auth not configured": "Access control is not configured on the LYNX API (auth not configured).",
  "no valid snapshot": "There is no valid signal snapshot to show yet (no valid snapshot).",
  "rate limiter unavailable": "The LYNX API cannot check its rate limit right now (rate limiter unavailable). Try again later.",
});

/** A table lookup that sees only the table's own keys: "__proto__", "constructor" or "toString" never resolve to an inherited value. */
function own(table: Readonly<Record<string, string>>, key: unknown): string | undefined {
  return typeof key === "string" && Object.hasOwn(table, key) ? table[key] : undefined;
}

const SIGN_IN_ERRORS: Readonly<Record<string, string>> = Object.freeze({
  invalid: "That access token was not accepted.",
  unavailable: "The LYNX API cannot check access tokens right now (auth not configured).",
  network: "The LYNX API could not be reached. Try again later.",
  rate_limited: "Too many sign-in attempts. Wait a minute, then try again.",
  signout_failed: "The session could not be ended. You may still be signed in: wait a minute, then press Sign out again.",
  not_configured: "API not configured: the LYNX API address is not set on this server.",
  bad_response: "The LYNX API gave an answer the website could not read.",
});

/** The home page's sign-in error text for the `error` query value, or undefined (the value itself is never shown). */
export function signInError(raw: unknown): string | undefined {
  return own(SIGN_IN_ERRORS, raw);
}

export type Meta = { decisionDate: string; generatedAtUtc: string; stale: boolean };
export type SummaryView = Meta & { counts: Array<[string, number]>; disclaimer: string; noneText: string | null };
export type Gate = { q: number; cap: number; arm: string };
export type FullMeta = Meta & { modelVersion: string; gate: Gate; source: string; horizons: number[] };
export type SignalView = {
  symbol: string; horizon: number; percentile: number; rank: number; published: boolean;
  entryRule: string; exitRule: string; disclaimer: string;
};
export type SignalsView = FullMeta & { signals: SignalView[]; emptyText: string | null };
export type WatchRowView = {
  symbol: string; horizon: number; percentile: number; rank: number; published: boolean;
  entryRule: string | null; exitRule: string | null; disclaimer: string;
};
export type WatchlistView = FullMeta & { rows: WatchRowView[]; emptyText: string | null };

export type PageModel =
  | { kind: "message"; key: MessageKey; title: string; text: string }
  | { kind: "summary"; view: SummaryView }
  | { kind: "signals"; view: SignalsView }
  | { kind: "watchlist"; view: WatchlistView }
  | { kind: "settings"; tier: string | null; note: string | null; disclaimer: string | null; disclaimerNote: string | null };

export type PageName = "summary" | "signals" | "watchlist";

class Bad extends Error {}

type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj => {
  if (!v || typeof v !== "object" || Array.isArray(v)) throw new Bad();
  return v as Obj;
};
const str = (v: unknown): string => {
  if (typeof v !== "string") throw new Bad();
  return v;
};
const num = (v: unknown): number => {
  if (typeof v !== "number" || !Number.isFinite(v)) throw new Bad();
  return v;
};
const bool = (v: unknown): boolean => {
  if (typeof v !== "boolean") throw new Bad();
  return v;
};
const arr = (v: unknown): unknown[] => {
  if (!Array.isArray(v)) throw new Bad();
  return v;
};
/** The signals route holds published rows only. */
const isTrue = (v: unknown): true => {
  if (v !== true) throw new Bad();
  return true;
};
/** An entry or exit rule of a published row: required, not blank. */
const rule = (v: unknown): string => {
  const t = str(v);
  if (!t.trim()) throw new Bad();
  return t;
};
/** An unpublished row carries no rule. */
const noRule = (v: unknown): null => {
  if (v !== undefined && v !== null) throw new Bad();
  return null;
};
/** The disclaimer each object carries: required, non-empty. */
const disclaimer = (v: unknown): string => {
  const s = str(v);
  if (!s.trim()) throw new Bad();
  return s;
};

function meta(b: Obj): Meta {
  return { decisionDate: str(b.decision_date), generatedAtUtc: str(b.generated_at_utc), stale: bool(b.stale) };
}

function fullMeta(b: Obj): FullMeta {
  const g = obj(b.gate);
  return {
    ...meta(b), modelVersion: str(b.model_version), source: str(b.source),
    gate: { q: num(g.q), cap: num(g.cap), arm: str(g.arm) },
    horizons: arr(b.horizons).map(num),
  };
}

const NONE = "No published signals for this decision date.";

function summaryView(body: unknown): SummaryView {
  const b = obj(body);
  const counts = Object.entries(obj(b.published_counts)).map(([h, n]) => [h, num(n)] as [string, number]);
  const anyPublished = counts.some(([, n]) => n !== 0);
  return { ...meta(b), counts, disclaimer: disclaimer(b.disclaimer), noneText: anyPublished ? null : NONE };
}

function signalsView(body: unknown): SignalsView {
  const b = obj(body);
  const signals = arr(b.signals).map((v) => {
    const s = obj(v);
    return {
      symbol: str(s.symbol), horizon: num(s.horizon), percentile: num(s.percentile), rank: num(s.rank), published: isTrue(s.published),
      entryRule: rule(s.entry_rule), exitRule: rule(s.exit_rule), disclaimer: disclaimer(s.disclaimer),
    };
  });
  return { ...fullMeta(b), signals, emptyText: signals.length ? null : NONE };
}

function watchlistView(body: unknown): WatchlistView {
  const b = obj(body);
  const rows = arr(b.watchlist).map((v) => {
    const r = obj(v);
    const published = bool(r.published);
    const check = published ? rule : noRule;
    return {
      symbol: str(r.symbol), horizon: num(r.horizon), percentile: num(r.percentile), rank: num(r.rank), published,
      entryRule: check(r.entry_rule), exitRule: check(r.exit_rule), disclaimer: disclaimer(r.disclaimer),
    };
  });
  const emptyText = !rows.length ? "The watchlist has no rows for this decision date." : rows.some((r) => r.published) ? null : NONE;
  return { ...fullMeta(b), rows, emptyText };
}

function message(key: MessageKey, text?: string): PageModel {
  return { kind: "message", key, title: MESSAGES[key].title, text: text ?? MESSAGES[key].text };
}

export function pageModel(page: PageName, state: ApiState): PageModel {
  switch (state.kind) {
    case "ok":
      try {
        if (page === "summary") return { kind: "summary", view: summaryView(state.body) };
        if (page === "signals") return { kind: "signals", view: signalsView(state.body) };
        return { kind: "watchlist", view: watchlistView(state.body) };
      } catch (e) {
        if (e instanceof Bad) return message("bad_response");
        throw e;
      }
    case "unavailable":
      return message("unavailable", own(UNAVAILABLE_TEXT, state.detail) ?? `${MESSAGES.unavailable.text} (${state.detail})`);
    case "rate_limited":
      return message("rate_limited", state.retryAfter === null ? undefined
        : `The LYNX API is refusing requests for a moment. Reload the page again in ${state.retryAfter} seconds.`);
    default:
      return message(state.kind);
  }
}

/** The website's version, as package.json states it (a test compares them). */
export const APP_VERSION = "0.1.0";
export const PLAN_NOT_REPORTED = "Your plan is not reported for this kind of sign-in.";
export const NOT_PUBLISHED_NOTE = "This row has no entry or exit rule because it was not published.";
export const publishedText = (published: boolean): string => (published ? "Published" : "Not published");

/** Settings. /v1/me answers only passkey accounts: a static access token gets 401 there although it works on the data routes, so no
 * failure of that route alone signs anyone out, and the plan is never guessed. The user id is not kept. The disclaimer is the one the
 * summary route (every plan has it) sends now; the website never holds its own copy. */
export function settingsModel(me: ApiState, summary: ApiState): PageModel {
  if (summary.kind === "signed_out" || summary.kind === "unauthorized" || summary.kind === "not_configured") return message(summary.kind);
  const data = pageModel("summary", summary);
  const disclaimerText = data.kind === "summary" ? data.view.disclaimer : null;
  const disclaimerNote = data.kind === "message" ? data.text : null;
  const settings = (tier: string | null, note: string | null): PageModel => ({ kind: "settings", tier, note, disclaimer: disclaimerText, disclaimerNote });
  switch (me.kind) {
    case "ok": {
      const tier = (me.body as { tier?: unknown } | null)?.tier;
      return typeof tier === "string" && tier.trim() ? settings(tier, null) : settings(null, MESSAGES.bad_response.text);
    }
    case "unauthorized":
    case "unavailable":
      return settings(null, PLAN_NOT_REPORTED);
    default:
      return settings(null, MESSAGES[me.kind].text);
  }
}
