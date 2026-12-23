// WEB-2: the app design on the web (tokens with calculated contrast, detail page, settings, the shared states), following mobile/ APP-4.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { type ApiState, ENDPOINTS, callApi } from "../lib/api.ts";
import { detailHref, detailOf, detailQuery } from "../lib/detail.ts";
import { APP_VERSION, PLAN_NOT_REPORTED, pageModel, settingsModel } from "../lib/views.ts";
import { DISCLAIMER, TOKEN, signalsBody, summaryBody, watchlistBody } from "./helpers.ts";
import { renderPage } from "./render.ts";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const read = (p: string) => readFileSync(join(WEB, p), "utf8");
const ok = (body: unknown): ApiState => ({ kind: "ok", body });
const answer = (status: number, headers: Record<string, string> = {}, body: unknown = {}) =>
  (async () => new Response(JSON.stringify(body), { status, headers })) as typeof fetch;
const call = (f: typeof fetch) => callApi(ENDPOINTS.signals, TOKEN, { baseUrl: "http://127.0.0.1:8000", fetchImpl: f });

// ---- states

test("429 is its own state; retry-after is kept only as whole seconds", async () => {
  assert.deepEqual(await call(answer(429, { "retry-after": "30" })), { kind: "rate_limited", retryAfter: 30 });
  for (const bad of ["soon", "-1", "1.5", "1234567"]) assert.deepEqual(await call(answer(429, { "retry-after": bad })), { kind: "rate_limited", retryAfter: null });
  const m = pageModel("signals", { kind: "rate_limited", retryAfter: 30 });
  assert.ok(m.kind === "message" && m.title === "Too many requests" && m.text.includes("30 seconds"));
});

test("408, 500 and 504 say try again; other statuses stay unreadable answers", async () => {
  for (const s of [408, 500, 504]) assert.deepEqual(await call(answer(s)), { kind: "try_again" });
  assert.deepEqual(await call(answer(418)), { kind: "bad_response" });
  const m = pageModel("summary", { kind: "try_again" });
  assert.ok(m.kind === "message" && m.title === "Something went wrong");
});

test("503 rate limiter unavailable has its own text", () => {
  const m = pageModel("signals", { kind: "unavailable", detail: "rate limiter unavailable" });
  assert.ok(m.kind === "message" && m.text.includes("cannot check its rate limit"));
});

test("a row that breaks the contract hides the whole page", () => {
  const signals: Array<Record<string, unknown>> = [{ published: false }, { entry_rule: " " }, { exit_rule: "" }];
  for (const change of signals) {
    const body = signalsBody();
    Object.assign(body.signals[0]!, change);
    assert.equal(pageModel("signals", ok(body)).kind, "message", JSON.stringify(change));
  }
  const unpublishedWithRule = watchlistBody();
  Object.assign(unpublishedWithRule.watchlist[0]!, { entry_rule: "next session open" });
  assert.equal(pageModel("watchlist", ok(unpublishedWithRule)).kind, "message");
  const publishedWithout = watchlistBody();
  delete (publishedWithout.watchlist[1] as Record<string, unknown>).exit_rule;
  assert.equal(pageModel("watchlist", ok(publishedWithout)).kind, "message");
});

test("a watchlist with rows but none published says so and still shows the rows", () => {
  const body = watchlistBody();
  body.watchlist.length = 1;
  const m = pageModel("watchlist", ok(body));
  assert.ok(m.kind === "watchlist" && m.view.rows.length === 1 && m.view.emptyText === "No published signals for this decision date.");
});

test("the loading state is announced", async () => {
  assert.match(await renderPage("../app/loading.tsx", null), /role="status"[^>]*>Loading/);
});

test("error states are alerts; not being signed in is not", async () => {
  const net = await renderPage("../app/signals/page.tsx", pageModel("signals", { kind: "network" }));
  assert.match(net, /role="alert"/);
  const out = await renderPage("../app/signals/page.tsx", pageModel("signals", { kind: "signed_out" }));
  assert.doesNotMatch(out, /role="alert"/);
});

// ---- detail

test("the detail address carries only a checked symbol and horizon", () => {
  assert.equal(detailHref("signals", "M&M", 20), "/signals/detail?symbol=M%26M&horizon=20");
  assert.equal(detailHref("watchlist", "BAJAJ-AUTO", 60), "/watchlist/detail?symbol=BAJAJ-AUTO&horizon=60");
  for (const s of ["", "aaa", "A B", "../X", "<x>", "A".repeat(33)]) assert.equal(detailHref("signals", s, 20), null, s);
  for (const h of [0, -1, 1.5, 1000]) assert.equal(detailHref("signals", "AAA", h), null, String(h));
  assert.deepEqual(detailQuery({ symbol: "AAA", horizon: "20" }), { symbol: "AAA", horizon: 20 });
  for (const q of [{}, { symbol: "AAA" }, { horizon: "20" }, { symbol: ["AAA", "BBB"], horizon: "20" }, { symbol: "AAA", horizon: "020" },
    { symbol: "AAA", horizon: "2e1" }, { symbol: "aaa", horizon: "20" }, { symbol: "AAA", horizon: "0" }]) {
    assert.equal(detailQuery(q), null, JSON.stringify(q));
  }
});

test("the detail is the one row with that symbol and horizon", () => {
  const m = pageModel("signals", ok(signalsBody()));
  const d = detailOf(m, { symbol: "AAA", horizon: 60 });
  assert.ok(d && d.symbol === "AAA" && d.publishedText === "Published" && d.note === null && d.disclaimer === DISCLAIMER);
  assert.deepEqual(d.fields[0], ["Horizon (sessions)", "60"]);
  assert.equal(detailOf(m, { symbol: "BBB", horizon: 60 }), null);
  const twice = signalsBody();
  twice.signals.push({ ...twice.signals[0]! });
  assert.equal(detailOf(pageModel("signals", ok(twice)), { symbol: "BBB", horizon: 20 }), null);
  const w = detailOf(pageModel("watchlist", ok(watchlistBody())), { symbol: "CCC", horizon: 20 });
  assert.ok(w && w.publishedText === "Not published" && w.note !== null && !w.fields.some(([k]) => k === "Entry rule"));
});

const detail = (list: string, model: ReturnType<typeof pageModel>, params: Record<string, string>) =>
  renderPage(`../app/${list}/detail/page.tsx`, model, { searchParams: Promise.resolve(params) });

test("the detail page shows every served field, the stale warning and the disclaimer, and a way back", async () => {
  const html = await detail("signals", pageModel("signals", ok(signalsBody({ stale: true }))), { symbol: "BBB", horizon: "20" });
  for (const part of ["<h1>BBB</h1>", "Published", "next session open", "close of session 20 after entry", "0.95", "2026-09-25",
    "b1-hold-fixture", "test fixture", DISCLAIMER, 'data-state="stale"', 'href="/signals"']) assert.ok(html.includes(part), part);
  assert.doesNotMatch(html, /AAA/);
});

test("a detail that cannot be shown says why and shows no row", async () => {
  const good = pageModel("watchlist", ok(watchlistBody()));
  for (const params of [{ symbol: "ZZZ", horizon: "20" }, { symbol: "<img>", horizon: "20" }] as Array<Record<string, string>>) {
    const html = await detail("watchlist", good, params);
    assert.match(html, /data-state="no-row"/);
    assert.doesNotMatch(html, /<img|<dl|ZZZ/);
  }
  const net = await detail("watchlist", pageModel("watchlist", { kind: "network" }), { symbol: "AAA", horizon: "20" });
  assert.match(net, /data-state="network"/);
});

test("cards and rows link to their detail with a full accessible name", async () => {
  const cards = await renderPage("../app/signals/page.tsx", pageModel("signals", ok(signalsBody())));
  assert.match(cards, /<a[^>]*href="\/signals\/detail\?symbol=BBB&amp;horizon=20"[^>]*>Details<span class="sr-only"> for BBB, horizon 20 sessions<\/span><\/a>/);
  const table = await renderPage("../app/watchlist/page.tsx", pageModel("watchlist", ok(watchlistBody())));
  assert.match(table, /<a[^>]*href="\/watchlist\/detail\?symbol=CCC&amp;horizon=20"[^>]*>CCC<span class="sr-only">, horizon 20 sessions, details<\/span><\/a>/);
});

test("each detail page asks for its own list, and a bad address asks nothing", async () => {
  const asked = () => (globalThis as { __lynxAsked?: string[] }).__lynxAsked?.splice(0) ?? [];
  const model = pageModel("signals", ok(signalsBody()));
  for (const list of ["signals", "watchlist"]) {
    asked();
    await detail(list, model, { symbol: "AAA", horizon: "20" });
    assert.deepEqual(asked(), [list]);
    await detail(list, model, { symbol: "aaa", horizon: "20" });
    assert.deepEqual(asked(), []);
  }
});

// ---- settings

test("/v1/me failing never signs anyone out and the plan is not guessed", () => {
  const summary = ok(summaryBody());
  for (const me of [{ kind: "unauthorized" }, { kind: "unavailable", detail: "auth not configured" }] as ApiState[]) {
    const m = settingsModel(me, summary);
    assert.ok(m.kind === "settings" && m.tier === null && m.note === PLAN_NOT_REPORTED && m.disclaimer === DISCLAIMER);
  }
  const pro = settingsModel(ok({ user_id: "u-1", tier: "pro" }), summary);
  assert.ok(pro.kind === "settings" && pro.tier === "pro" && !JSON.stringify(pro).includes("u-1"));
  const net = settingsModel({ kind: "network" }, { kind: "network" });
  assert.ok(net.kind === "settings" && net.disclaimer === null && net.disclaimerNote?.includes("could not reach"));
  for (const k of ["signed_out", "unauthorized"] as const) {
    const m = settingsModel({ kind: k }, { kind: k });
    assert.ok(m.kind === "message" && m.key === k);
  }
});

test("the settings page shows plan, version and the disclaimer as sent; the version is the package's", async () => {
  const html = await renderPage("../app/settings/page.tsx", settingsModel(ok({ tier: "lite" }), ok(summaryBody())));
  for (const part of ["lite", APP_VERSION, DISCLAIMER]) assert.ok(html.includes(part), part);
  assert.equal(APP_VERSION, JSON.parse(read("package.json")).version);
  assert.equal(ENDPOINTS.settings, "/v1/me");
  assert.match(read("app/layout.tsx"), /href="\/settings"/);
});

// ---- design

const css = read("app/globals.css");
const tokens = (block: string): Record<string, string> => Object.fromEntries([...block.matchAll(/--([a-z-]+):\s*(#[0-9a-f]{6})/g)].map((m) => [m[1], m[2]]));
const darkAt = css.indexOf("@media (prefers-color-scheme: dark)");
const LIGHT = tokens(css.slice(0, darkAt));
const DARK = tokens(css.slice(darkAt, css.indexOf("\n}", darkAt)));
const lum = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r! + 0.7152 * g! + 0.0722 * b!;
};
const ratio = (a: string, b: string) => {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x! + 0.05) / (y! + 0.05);
};

test("the app's colours, light and dark, with enough contrast for every pair used", () => {
  assert.deepEqual(LIGHT, { bg: "#ffffff", fg: "#111111", muted: "#52525b", card: "#f4f4f5", control: "#63636b", accent: "#1d4ed8", "on-accent": "#ffffff", warn: "#fef3c7" });
  assert.deepEqual(DARK, { bg: "#0b0b0c", fg: "#f4f4f5", muted: "#a1a1aa", card: "#18181b", control: "#8b8b93", accent: "#93c5fd", "on-accent": "#0b0b0c", warn: "#422006" });
  for (const c of [LIGHT, DARK] as Array<Record<string, string>>) {
    for (const [a, b] of [["fg", "bg"], ["fg", "card"], ["muted", "bg"], ["muted", "card"], ["accent", "bg"], ["accent", "card"], ["fg", "warn"], ["on-accent", "accent"]]) {
      assert.ok(ratio(c[a!]!, c[b!]!) >= 4.5, `${a} on ${b}: ${ratio(c[a!]!, c[b!]!).toFixed(2)}`);
    }
    for (const bg of ["bg", "card"]) assert.ok(ratio(c.control!, c[bg]!) >= 3, `control on ${bg}`);
  }
});

test("colours are written only as tokens; controls are large enough, focus is visible, narrow screens stack", () => {
  const rules = css.slice(css.indexOf("\n}", darkAt) + 2);
  assert.doesNotMatch(rules, /#[0-9a-fA-F]{3,8}\b|rgba?\(|hsl/);
  assert.match(rules, /min-height:\s*3rem/);
  assert.match(rules, /:focus-visible[^{]*\{[^}]*outline:\s*3px solid var\(--accent\)/);
  assert.match(rules, /@media \(max-width: 30rem\)/);
  assert.match(rules, /\.sr-only\s*\{/);
  assert.match(read("app/layout.tsx"), /<main id="content" tabIndex=\{-1\}>/);
});
