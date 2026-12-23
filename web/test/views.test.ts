// lib/views.ts: turns an API state into what a page shows. Order as the API sent it; no data on 401/403/503/network; an object without a
// non-empty disclaimer means the page shows an error, not the object.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { ApiState } from "../lib/api.ts";
import { MESSAGES, pageModel } from "../lib/views.ts";
import { DISCLAIMER, TOKEN, signalsBody, summaryBody, watchlistBody } from "./helpers.ts";

const ok = (body: unknown): ApiState => ({ kind: "ok", body });

test("summary data", () => {
  const m = pageModel("summary", ok(summaryBody()));
  assert.equal(m.kind, "summary");
  if (m.kind !== "summary") return;
  assert.deepEqual(m.view.counts, [["20", 2], ["60", 1]]);
  assert.equal(m.view.disclaimer, DISCLAIMER);
  assert.equal(m.view.decisionDate, "2026-09-25");
  assert.equal(m.view.stale, false);
  assert.equal(m.view.noneText, null);
});

test("signals keep the API order exactly (no sort)", () => {
  const m = pageModel("signals", ok(signalsBody()));
  assert.equal(m.kind, "signals");
  if (m.kind !== "signals") return;
  assert.deepEqual(m.view.signals.map((s) => `${s.symbol}/${s.horizon}/${s.rank}`), ["BBB/20/2", "AAA/20/1", "AAA/60/1"]);
  assert.ok(m.view.signals.every((s) => s.disclaimer === DISCLAIMER));
});

test("watchlist keeps the API order and shows rules only when sent", () => {
  const m = pageModel("watchlist", ok(watchlistBody()));
  assert.equal(m.kind, "watchlist");
  if (m.kind !== "watchlist") return;
  assert.deepEqual(m.view.rows.map((r) => r.symbol), ["CCC", "AAA"]);
  assert.equal(m.view.rows[0]!.entryRule, null);
  assert.equal(m.view.rows[0]!.exitRule, null);
  assert.equal(m.view.rows[1]!.entryRule, "next session open");
});

const STATES: Array<[ApiState, keyof typeof MESSAGES]> = [
  [{ kind: "signed_out" }, "signed_out"],
  [{ kind: "unauthorized" }, "unauthorized"],
  [{ kind: "forbidden" }, "forbidden"],
  [{ kind: "network" }, "network"],
  [{ kind: "not_configured" }, "not_configured"],
  [{ kind: "bad_response" }, "bad_response"],
];

for (const page of ["summary", "signals", "watchlist"] as const) {
  for (const [state, key] of STATES) {
    test(`${page}: ${state.kind} -> its own message and no data`, () => {
      const m = pageModel(page, state);
      assert.deepEqual(m, { kind: "message", key, title: MESSAGES[key].title, text: MESSAGES[key].text });
    });
  }
  for (const detail of ["auth not configured", "no valid snapshot"]) {
    test(`${page}: 503 ${detail} -> the detail is shown`, () => {
      const m = pageModel(page, { kind: "unavailable", detail });
      assert.equal(m.kind, "message");
      if (m.kind !== "message") return;
      assert.equal(m.key, "unavailable");
      assert.ok(m.text.includes(detail));
    });
  }
}

test("each state has its own, different text", () => {
  const texts = Object.values(MESSAGES).map((m) => m.text);
  assert.equal(new Set(texts).size, texts.length);
  assert.match(MESSAGES.forbidden.text, /plan does not include/);
  assert.match(MESSAGES.unauthorized.text, /sign in again/i);
  assert.match(MESSAGES.not_configured.title + MESSAGES.not_configured.text, /API not configured/);
});

test("403 never renders data even if a body were present", () => {
  const m = pageModel("signals", { kind: "forbidden" });
  assert.ok(!JSON.stringify(m).includes("AAA"));
});

const missing: Array<[string, unknown]> = [
  ["absent", undefined],
  ["empty", ""],
  ["blank", "   "],
  ["not a string", 1],
];

for (const [what, value] of missing) {
  test(`summary without a disclaimer (${what}) -> error`, () => {
    const body: Record<string, unknown> = summaryBody();
    if (value === undefined) delete body.disclaimer;
    else body.disclaimer = value;
    assert.deepEqual(pageModel("summary", ok(body)), { kind: "message", key: "bad_response", ...MESSAGES.bad_response });
  });
  test(`one signal without a disclaimer (${what}) -> the whole page is an error`, () => {
    const body = signalsBody();
    const sig = body.signals[1] as Record<string, unknown>;
    if (value === undefined) delete sig.disclaimer;
    else sig.disclaimer = value;
    assert.deepEqual(pageModel("signals", ok(body)), { kind: "message", key: "bad_response", ...MESSAGES.bad_response });
  });
  test(`one watchlist row without a disclaimer (${what}) -> error`, () => {
    const body = watchlistBody();
    const row = body.watchlist[0] as Record<string, unknown>;
    if (value === undefined) delete row.disclaimer;
    else row.disclaimer = value;
    assert.deepEqual(pageModel("watchlist", ok(body)), { kind: "message", key: "bad_response", ...MESSAGES.bad_response });
  });
}

test("malformed bodies are a bad response", () => {
  const bad = { kind: "message", key: "bad_response", ...MESSAGES.bad_response };
  for (const body of [null, [], "x", { signals: "no" }, signalsBody({ signals: [{ symbol: 1 }] }), signalsBody({ decision_date: 5 })]) {
    assert.deepEqual(pageModel("signals", ok(body)), bad);
  }
  assert.deepEqual(pageModel("watchlist", ok(watchlistBody({ watchlist: null }))), bad);
  assert.deepEqual(pageModel("watchlist", ok(watchlistBody({ watchlist: [{ symbol: "A", horizon: 20, percentile: 0.5, rank: 1, published: "no", disclaimer: DISCLAIMER }] }))), bad);
  assert.deepEqual(pageModel("summary", ok(summaryBody({ published_counts: { "20": "two" } }))), bad);
  assert.deepEqual(pageModel("summary", ok(summaryBody({ stale: "yes" }))), bad);
});

test("zero published signals: an explicit, empty view with its own text", () => {
  const m = pageModel("signals", ok(signalsBody({ signals: [] })));
  assert.equal(m.kind, "signals");
  if (m.kind !== "signals") return;
  assert.equal(m.view.signals.length, 0);
  assert.match(m.view.emptyText ?? "", /No published signals/);
  const s = pageModel("summary", ok(summaryBody({ published_counts: { "20": 0, "60": 0 } })));
  assert.equal(s.kind, "summary");
  if (s.kind !== "summary") return;
  assert.match(s.view.noneText ?? "", /No published signals/);
});

test("stale is passed through with the decision date", () => {
  for (const page of ["summary", "signals", "watchlist"] as const) {
    const body = { summary: summaryBody, signals: signalsBody, watchlist: watchlistBody }[page]({ stale: true });
    const m = pageModel(page, ok(body));
    if (m.kind === "message" || m.kind === "settings") assert.fail("stale page rendered as a message");
    assert.equal(m.view.stale, true);
    assert.equal(m.view.decisionDate, "2026-09-25");
  }
});

test("no stop, target, price, quantity or order field reaches a view", () => {
  const body = signalsBody();
  (body.signals[0] as Record<string, unknown>).stop = 1;
  const m = pageModel("signals", ok(body));
  assert.ok(!/stop|target|price|quantity/.test(JSON.stringify(m)));
});

test("the token never appears in a page model", () => {
  for (const [state] of STATES) assert.ok(!JSON.stringify(pageModel("signals", state)).includes(TOKEN));
});

// ---- APP-2 Round 1 (TESTER finding 1): lookups use own keys only -------------------------------------------------------
test("signInError: known keys give their text; inherited or unknown keys give nothing", async () => {
  const { signInError } = await import("../lib/views.ts");
  assert.match(signInError("invalid") ?? "", /not accepted/);
  assert.match(signInError("not_configured") ?? "", /API not configured/);
  for (const k of ["__proto__", "constructor", "toString", "hasOwnProperty", "valueOf", "nope", "", undefined, ["invalid"]]) {
    assert.equal(signInError(k), undefined, String(k));
  }
});

for (const detail of ["__proto__", "constructor", "toString"]) {
  test(`503 with the detail ${detail} gives the fixed generic text, never an inherited value`, () => {
    const m = pageModel("summary", { kind: "unavailable", detail });
    assert.equal(m.kind, "message");
    if (m.kind !== "message") return;
    assert.equal(typeof m.text, "string");
    assert.equal(m.text, MESSAGES.unavailable.text);          // an unknown text is never shown (SEC-FIX-2b)
  });
}
