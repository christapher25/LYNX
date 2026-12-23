// APP-4 c): the detail screen shows one row of data still held, and nothing the API did not send.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { cardSentence, detailOf } from "../lib/detail.ts";
import { PageLoader } from "../lib/refresh.ts";
import { NOT_PUBLISHED_NOTE, type PageModel, type PageName, pageModel } from "../lib/views.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
const source = (f: string) => readFileSync(join(HERE, "..", f), "utf8");
const load = (name: string) => JSON.parse(readFileSync(join(HERE, "fixtures", `${name}.json`), "utf8"));
const NORMAL = load("normal_week"), STALE = load("stale_data");
const model = (page: PageName, file: any): PageModel =>
  pageModel(page, { kind: "ok", body: file[`${page === "signals" ? "pro" : "max"}:${page}`].body });
const map = (m: PageModel, index: number) => Object.fromEntries(detailOf({ model: m, index }, m)!.fields);

test("a signal's detail holds exactly the row and its answer's facts, as sent", () => {
  const body = NORMAL["pro:signals"].body, row = body.signals[0];
  const d = detailOf({ model: model("signals", NORMAL), index: 0 }, null);
  assert.equal(d, null);
  const m = model("signals", NORMAL);
  assert.deepEqual(map(m, 0), {
    "Horizon (sessions)": String(row.horizon), "Rank in horizon": String(row.rank), "Percentile": String(row.percentile),
    "Entry rule": row.entry_rule, "Exit rule": row.exit_rule, "Decision date": body.decision_date,
    "Generated (UTC)": body.generated_at_utc, "Model version": body.model_version,
    "Selection gate": `q ${body.gate.q}, cap ${body.gate.cap}, arm ${body.gate.arm}`, "Source": body.source,
  });
  const detail = detailOf({ model: m, index: 0 }, m)!;
  assert.equal(detail.symbol, row.symbol);
  assert.equal(detail.publishedText, "Published");
  assert.equal(detail.note, null);
  assert.equal(detail.stale, null);
  assert.equal(detail.disclaimer, row.disclaimer);
});

test("an unpublished row's detail says it was not published and has no rule", () => {
  const m = model("watchlist", NORMAL);
  const index = NORMAL["max:watchlist"].body.watchlist.findIndex((r: any) => !r.published);
  const d = detailOf({ model: m, index }, m)!;
  assert.equal(d.publishedText, "Not published");
  assert.equal(d.note, NOT_PUBLISHED_NOTE);
  assert.ok(!("Entry rule" in map(m, index)) && !("Exit rule" in map(m, index)));
});

test("stale data is said on the detail too", () => {
  const m = model("watchlist", STALE);
  assert.match(detailOf({ model: m, index: 0 }, m)!.stale ?? "", /stale.*2026-12-24/);
});

test("no detail without its data: another answer, a message, a drop, a summary or a row that is not there", () => {
  const m = model("signals", NORMAL);
  const open = { model: m, index: 0 };
  assert.ok(detailOf(open, m));
  assert.equal(detailOf(open, model("signals", NORMAL)), null, "an equal answer that arrived later is another answer");
  assert.equal(detailOf(open, null), null);
  assert.equal(detailOf(open, pageModel("signals", { kind: "network" })), null);
  assert.equal(detailOf(null, m), null);
  assert.equal(detailOf({ model: m, index: 99 }, m), null);
  const summary = pageModel("summary", { kind: "ok", body: NORMAL["lite:summary"].body });
  assert.equal(detailOf({ model: summary, index: 0 }, summary), null);
});

test("a refresh, a tab change and a background drop each close the detail", async () => {
  for (const act of [(l: PageLoader) => l.refresh(), (l: PageLoader) => l.show("watchlist"), (l: PageLoader) => l.drop()]) {
    const loader = new PageLoader(async () => ({ kind: "ok", body: NORMAL["pro:signals"].body }), () => {});
    loader.show("signals");
    await new Promise((r) => setTimeout(r, 10));
    const open = { model: loader.state.model!, index: 0 };
    assert.ok(detailOf(open, loader.state.model));
    act(loader);
    assert.equal(detailOf(open, loader.state.model), null);
    await new Promise((r) => setTimeout(r, 10));
    assert.equal(detailOf(open, loader.state.model), null);
  }
});

test("a card reads as one sentence, with the published word and the disclaimer", () => {
  const m = model("watchlist", NORMAL);
  assert.equal(m.kind, "watchlist");
  if (m.kind !== "watchlist") return;
  const row = m.view.rows[0]!;
  assert.equal(cardSentence(row),
    `${row.symbol}, horizon ${row.horizon} sessions, rank ${row.rank}, percentile ${row.percentile}, ${row.published ? "published" : "not published"}. ${row.disclaimer}`);
});

test("cards open the detail as buttons; the screen clears it with the data, has a labelled Close and the Android back button", () => {
  const parts = source("components/Parts.tsx");
  assert.equal((parts.match(/accessibilityLabel=\{cardSentence\((signal|row)\)\}/g) ?? []).length, 2);
  assert.equal((parts.match(/accessibilityHint="Opens the details"/g) ?? []).length, 2);
  const screen = source("components/DataScreen.tsx");
  assert.match(screen, /detailOf\(open, state\.model\)/);
  assert.match(screen, /open\.model !== state\.model/);
  assert.match(screen, /sendAccessibilityEvent\([^)]*"focus"\)/);
  const detail = source("components/DetailScreen.tsx");
  assert.match(detail, /BackHandler\.addEventListener\("hardwareBackPress"/);
  assert.match(detail, /label="Close details"/);
  assert.match(detail, /<Disclaimer c=\{c\} text=\{detail\.disclaimer\} \/>/);
  assert.match(detail, /<StaleBanner c=\{c\} notice=\{detail\.stale\} \/>/);
  assert.ok(detail.indexOf("<StaleBanner") < detail.indexOf('accessibilityRole="header"'), "the stale banner comes first");
  assert.doesNotMatch(detail, /fetch|callApi|PageLoader/);
});
