// APP-4 a): the app against the API's real answers (test/fixtures, see its README).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { callApi } from "../lib/client.ts";
import { PageLoader } from "../lib/refresh.ts";
import { signIn } from "../lib/session.ts";
import { NOT_PUBLISHED_NOTE, type PageName, pageModel, publishedText, staleNotice } from "../lib/views.ts";
import { FakeStore } from "./helpers.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
const APP = join(HERE, "..");
const source = (f: string) => readFileSync(join(APP, f), "utf8");
type Answer = { route: string; status: number; body: any; retryAfter?: string };
const load = (name: string): Record<string, Answer> => JSON.parse(readFileSync(join(HERE, "fixtures", `${name}.json`), "utf8"));
const NORMAL = load("normal_week"), STALE = load("stale_data"), ZERO = load("zero_publish_week"), ERRORS = load("errors");

const serve = (a: Answer) => (async () => new Response(a.body === null ? "" : JSON.stringify(a.body),
  { status: a.status, headers: a.retryAfter === undefined ? {} : { "retry-after": a.retryAfter } })) as typeof fetch;
const model = async (page: PageName, a: Answer) => pageModel(page, await callApi(a.route, "t", "https://lynx.example.org", serve(a)));
const PAGES = ["summary", "signals", "watchlist"] as const;
const tierFor = { summary: "lite", signals: "pro", watchlist: "max" } as const;
const copy = <T>(v: T): T => JSON.parse(JSON.stringify(v));

test("every real data answer is shown, in the API's order", async () => {
  for (const file of [NORMAL, STALE, ZERO]) {
    for (const page of PAGES) {
      const a = file[`${tierFor[page]}:${page}`]!;
      const m = await model(page, a);
      assert.equal(m.kind, page);
      if (m.kind === "watchlist") assert.deepEqual(m.view.rows.map((r) => r.symbol), a.body.watchlist.map((r: any) => r.symbol));
    }
  }
});

test("published and not published are said in words", async () => {
  assert.equal(publishedText(true), "Published");
  assert.equal(publishedText(false), "Not published");
  assert.match(NOT_PUBLISHED_NOTE, /no entry or exit rule because it was not published/i);
  const parts = source("components/Parts.tsx");
  assert.match(parts, /publishedText\(row\.published\)/);
  assert.match(parts, /NOT_PUBLISHED_NOTE/);
});

test("a row that breaks the contract makes the whole answer unshowable", async () => {
  const watch = NORMAL["max:watchlist"]!;
  const at = (published: boolean) => watch.body.watchlist.findIndex((r: any) => r.published === published);
  const broken: Array<(rows: any[]) => void> = [
    (r) => { delete r[at(true)].entry_rule; },
    (r) => { delete r[at(true)].exit_rule; },
    (r) => { r[at(true)].entry_rule = "  "; },
    (r) => { r[at(false)].entry_rule = "next session open"; },
    (r) => { r[at(false)].exit_rule = "close of session 20 after entry"; },
  ];
  for (const breakIt of broken) {
    const a = copy(watch);
    breakIt(a.body.watchlist);
    const m = await model("watchlist", a);
    assert.equal(m.kind === "message" && m.key, "bad_response");
  }
  const sig = copy(NORMAL["pro:signals"]!);
  sig.body.signals[0].published = false;                       // the signals route holds published rows only
  const m = await model("signals", sig);
  assert.equal(m.kind === "message" && m.key, "bad_response");
});

test("a week with nothing published is an empty state of its own, not the 503 screen", async () => {
  const NONE = "No published signals for this decision date.";
  const summary = await model("summary", ZERO["lite:summary"]!);
  assert.equal(summary.kind === "summary" && summary.view.noneText, NONE);
  const signals = await model("signals", ZERO["pro:signals"]!);
  assert.equal(signals.kind === "signals" && signals.view.emptyText, NONE);
  const watch = await model("watchlist", ZERO["max:watchlist"]!);
  assert.equal(watch.kind === "watchlist" && watch.view.emptyText, NONE);
  assert.equal(watch.kind === "watchlist" && watch.view.rows.length, ZERO["max:watchlist"]!.body.watchlist.length);
  const normal = await model("watchlist", NORMAL["max:watchlist"]!);
  assert.equal(normal.kind === "watchlist" && normal.view.emptyText, null);
  const none = await model("signals", ERRORS.no_snapshot!);
  assert.equal(none.kind === "message" && none.key, "unavailable");
  assert.match(none.kind === "message" ? none.text : "", /no valid snapshot/);
});

test("a 503 after data leaves no old rows", async () => {
  const answers = [NORMAL["max:watchlist"]!, ERRORS.no_snapshot!];
  const loader = new PageLoader((() => callApi("/v1/max/watchlist", "t", "https://lynx.example.org", serve(answers.shift()!))), () => {});
  loader.show("watchlist");
  await new Promise((r) => setTimeout(r, 20));
  assert.equal(loader.state.model?.kind, "watchlist");
  loader.refresh();
  assert.equal(loader.state.model, null);
  await new Promise((r) => setTimeout(r, 20));
  const after = () => loader.state.model;                    // read afresh: the compiler still sees the null above
  assert.equal(after()?.kind, "message");
});

test("stale is the server's word; the notice comes first on every data screen and is read out", async () => {
  for (const page of PAGES) {
    const stale = staleNotice(await model(page, STALE[`${tierFor[page]}:${page}`]!));
    assert.match(stale ?? "", /stale.*2026-12-24/);
    assert.equal(staleNotice(await model(page, NORMAL[`${tierFor[page]}:${page}`]!)), null);
  }
  assert.equal(staleNotice(null), null);
  const screen = source("components/DataScreen.tsx");
  const banner = screen.indexOf("<StaleBanner"), heading = screen.indexOf('accessibilityRole="header"'), body = screen.indexOf("<Body ");
  assert.ok(banner > 0 && banner < heading && banner < body, "the banner is the first thing on the screen");
  const parts = source("components/Parts.tsx");
  assert.equal((parts.match(/<StaleBanner/g) ?? []).length, 0, "one banner, not one per screen body");
  assert.match(parts.slice(parts.indexOf("function StaleBanner")), /useAnnounce\(notice\)/);
});

test("429 has its own message, with the wait only when it is a whole number of seconds; nothing is retried", async () => {
  const m = await model("summary", ERRORS.rate_limited!);
  assert.equal(m.kind === "message" && m.title, "Too many requests");
  assert.match(m.kind === "message" ? m.text : "", new RegExp(`in ${ERRORS.rate_limited!.retryAfter} seconds`));
  for (const retryAfter of [undefined, "soon", "1.5", "-1", "Wed, 01 Jan 2027 00:00:00 GMT", ""]) {
    const other = await model("summary", { ...ERRORS.rate_limited!, retryAfter });
    assert.equal(other.kind === "message" && other.title, "Too many requests");
    assert.doesNotMatch(other.kind === "message" ? other.text : "", /seconds|[0-9]/);
  }
  let calls = 0;
  await callApi("/v1/lite/summary", "t", "https://lynx.example.org", (async (u: any) => { calls++; return serve(ERRORS.rate_limited!)(u); }) as typeof fetch);
  assert.equal(calls, 1);
});

test("408, 500 and 504 say try again, not an unreadable answer", async () => {
  for (const status of [408, 500, 504]) {
    const m = await model("signals", { route: "/v1/pro/signals", status, body: { detail: "internal error" } });
    assert.equal(m.kind === "message" && m.key, "try_again");
    assert.match(m.kind === "message" ? m.text : "", /try again/i);
  }
});

test("a rate limiter that is down is named", async () => {
  const m = await model("summary", { route: "/v1/lite/summary", status: 503, body: { detail: "rate limiter unavailable" } });
  assert.match(m.kind === "message" ? m.text : "", /rate limit/i);
});

test("sign-in says the same about a rate limit and a server error, and stores nothing", async () => {
  for (const [a, re] of [[ERRORS.rate_limited!, /too many requests/i], [{ route: "/", status: 500, body: null }, /try again/i]] as const) {
    const store = new FakeStore();
    const r = await signIn("https://lynx.example.org", "tok", { store, dev: false, fetchImpl: serve(a) });
    assert.ok(!r.ok);
    assert.match(r.text, re);
    assert.equal(store.items.size, 0);
  }
});
