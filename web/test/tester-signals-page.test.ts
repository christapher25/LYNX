// P-SIGNALS-UI tester: answers the page must refuse whole, the served order, and the states with no signal.
import assert from "node:assert/strict";
import { test } from "node:test";

import { DISCLAIMER, signalsBody } from "./helpers.ts";
import { renderSignals } from "./render.ts";

const ok = (body: unknown) => ({ kind: "ok" as const, body });
const count = (html: string, needle: string) => html.split(needle).length - 1;
const noData = (html: string) => {
  assert.match(html, /data-state="bad_response"/);
  assert.doesNotMatch(html, /<(ul|li|table|article)\b|AAA|No published signals/);
};

for (const [name, patch] of [
  ["a missing disclaimer", { disclaimer: undefined }], ["a blank disclaimer", { disclaimer: "  " }], ["a text published flag", { published: "false" }],
  ["a missing published flag", { published: undefined }], ["a text rank", { rank: "1" }], ["a missing exit rule", { exit_rule: null }],
] as const) {
  test(`one signal with ${name} hides every signal`, async () => {
    const body = signalsBody();
    Object.assign(body.signals[1]!, patch);
    noData(await renderSignals(ok(body)));
  });
}

test("a text stale flag is refused, never read as fresh or stale", async () => {
  noData(await renderSignals(ok(signalsBody({ stale: "false" }))));
});

test("each card carries its own disclaimer, not a neighbour's", async () => {
  const body = signalsBody();
  body.signals.forEach((s, i) => { s.disclaimer = `${DISCLAIMER} #${i}`; });
  const cards = (await renderSignals(ok(body))).split('<li class="card">').slice(1);
  cards.forEach((card, i) => assert.deepEqual(card.match(/#\d/g), [`#${i}`]));
});

test("the API's order is kept even when ranks and percentiles run the other way", async () => {
  const body = signalsBody();
  body.signals.reverse();
  const html = await renderSignals(ok(body));
  const shown = [...html.matchAll(/<h3>([^<]*)<\/h3>/g)].map((m) => m[1]);
  assert.deepEqual(shown, body.signals.map((s) => s.symbol));
});

test("no signals: the page says none are published, keeps the stale banner and shows no list", async () => {
  const html = await renderSignals(ok(signalsBody({ signals: [], stale: true })));
  assert.match(html, /data-state="none-published"/);
  assert.match(html, /data-state="stale"/);
  assert.doesNotMatch(html, /<(ul|li|table|article)\b/);
});

test("a 503 detail written as markup stays text", async () => {
  const html = await renderSignals({ kind: "unavailable", detail: "<img src=x>" });
  assert.doesNotMatch(html, /<img/);
  assert.equal(count(html, "<li"), 0);
});

for (const kind of ["signed_out", "unauthorized", "forbidden", "network", "not_configured", "bad_response"] as const) {
  test(`the ${kind} state shows no signal and no empty-list line`, async () => {
    assert.doesNotMatch(await renderSignals({ kind }), /<(ul|li|table|article)\b|No published signals/);
  });
}
