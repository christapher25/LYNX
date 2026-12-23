// P-SIGNALS-UI: what the rendered signals page shows.
import assert from "node:assert/strict";
import { test } from "node:test";

import { DISCLAIMER, signalsBody } from "./helpers.ts";
import { renderSignals } from "./render.ts";

const ok = (body: unknown) => ({ kind: "ok" as const, body });
const count = (html: string, needle: string) => html.split(needle).length - 1;
const field = (label: string, value: string | number) => `<dt>${label}</dt><dd>${value}</dd>`;

test("every served field of every signal, in the served order, with its disclaimer", async () => {
  const body = signalsBody();
  const html = await renderSignals(ok(body));
  const cards = html.split('<li class="card">').slice(1);
  assert.equal(cards.length, body.signals.length);
  body.signals.forEach((s, i) => {
    const card = cards[i]!;
    for (const part of [`<h3>${s.symbol}</h3>`, field("Horizon (sessions)", s.horizon), field("Rank in horizon", s.rank),
      field("Percentile", s.percentile), field("Published", "yes"), field("Entry rule", s.entry_rule), field("Exit rule", s.exit_rule), DISCLAIMER]) {
      assert.ok(card.includes(part), `${i}: ${part}`);
    }
  });
});

test("nothing is filtered on the page: a row the API sends as unpublished breaks the contract, and no row is shown at all", async () => {
  const body = signalsBody();
  body.signals[1]!.published = false;
  const html = await renderSignals(ok(body));
  assert.equal(count(html, '<li class="card">'), 0);
  assert.match(html, /data-state="bad_response"/);
});

test("503 says there is no valid snapshot and shows no list, table or 'none published' line", async () => {
  const html = await renderSignals({ kind: "unavailable", detail: "no valid snapshot" });
  assert.match(html, /no valid snapshot/);
  assert.doesNotMatch(html, /<(ul|li|table|article)\b|No published signals/);
});

test("the stale banner is there exactly when the server says stale", async () => {
  assert.match(await renderSignals(ok(signalsBody({ stale: true }))), /data-state="stale"[^>]*>[^<]*stale[^<]*2026-09-25/);
  assert.doesNotMatch(await renderSignals(ok(signalsBody())), /data-state="stale"/);
});

test("no stop or target element, even when the answer carries extra fields", async () => {
  const body = signalsBody();
  Object.assign(body.signals[0]!, { stop: 91.5, target: 140.25, stop_loss: 91.5 });
  assert.doesNotMatch(await renderSignals(ok(body)), /stop|target|91\.5|140\.25/i);
});

test("served text is shown as text, never as HTML", async () => {
  const bad = '<img src=x onerror="alert(1)">';
  const body = signalsBody();
  Object.assign(body.signals[0]!, { symbol: bad, entry_rule: bad, exit_rule: bad, disclaimer: bad });
  const html = await renderSignals(ok(body));
  assert.doesNotMatch(html, /<img/);
  assert.match(html, /&lt;img src=x onerror=&quot;alert\(1\)&quot;&gt;/);
});
