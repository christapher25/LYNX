// lib/refresh.ts: the data screen's request state. One request at a time; a refresh while one is running is refused; a tab change
// supersedes the running request; an answer that arrives after sign-out, a tab change, a background drop or a newer request is
// discarded; a failed refresh replaces the old numbers with its error state.
import assert from "node:assert/strict";
import { test } from "node:test";

import type { ApiState } from "../lib/client.ts";
import { PageLoader, type ScreenState } from "../lib/refresh.ts";
import type { PageName } from "../lib/views.ts";
import { signalsBody, summaryBody } from "./helpers.ts";

type Pending = { page: PageName; resolve: (s: ApiState) => void };

function harness() {
  const pending: Pending[] = [];
  const seen: ScreenState[] = [];
  const fetcher = (page: PageName) => new Promise<ApiState>((resolve) => pending.push({ page, resolve }));
  const loader = new PageLoader(fetcher, (s) => seen.push(s));
  return { pending, seen, loader };
}

const OK_SUMMARY: ApiState = { kind: "ok", body: summaryBody() };
const OK_SIGNALS: ApiState = { kind: "ok", body: signalsBody() };
const tick = () => new Promise((r) => setImmediate(r));

test("the first load starts busy with no model, then shows the answer", async () => {
  const h = harness();
  h.loader.show("summary");
  assert.deepEqual([h.loader.state.page, h.loader.state.model, h.loader.state.busy], ["summary", null, true]);
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  assert.equal(h.loader.state.busy, false);
  assert.equal(h.loader.state.model?.kind, "summary");
});

test("one request at a time: a refresh while busy is refused and sends nothing", async () => {
  const h = harness();
  h.loader.show("summary");
  assert.equal(h.loader.refresh(), false);
  assert.equal(h.pending.length, 1);
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  assert.equal(h.loader.refresh(), true);
  assert.equal(h.pending.length, 2);
});

test("a refresh hides the old numbers while it runs", async () => {
  const h = harness();
  h.loader.show("summary");
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  h.loader.refresh();
  assert.equal(h.loader.state.model, null);
  assert.equal(h.loader.state.busy, true);
});

for (const failed of [{ kind: "network" }, { kind: "unavailable", detail: "no valid snapshot" }, { kind: "bad_response" },
  { kind: "forbidden" }, { kind: "unauthorized" }] as ApiState[]) {
  test(`a failed refresh (${failed.kind}) shows its state and never keeps the old numbers`, async () => {
    const h = harness();
    h.loader.show("summary");
    h.pending[0]!.resolve(OK_SUMMARY);
    await tick();
    h.loader.refresh();
    h.pending[1]!.resolve(failed);
    await tick();
    assert.equal(h.loader.state.model?.kind, "message");
    assert.equal(JSON.stringify(h.loader.state).includes("published_counts"), false);
  });
}

test("a late answer after sign-out is discarded and no request is sent afterwards", async () => {
  const h = harness();
  h.loader.show("summary");
  h.loader.dispose();
  const before = h.seen.length;
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  assert.equal(h.seen.length, before);
  assert.equal(h.loader.state.model, null);
  assert.equal(h.loader.refresh(), false);
  h.loader.show("signals");
  assert.equal(h.pending.length, 1);
});

test("a tab change supersedes the running request: the old page's answer is discarded", async () => {
  const h = harness();
  h.loader.show("summary");
  h.loader.show("signals");
  assert.equal(h.loader.state.page, "signals");
  h.pending[0]!.resolve(OK_SUMMARY);                       // the summary answer arrives late
  await tick();
  assert.equal(h.loader.state.model, null);
  assert.equal(h.loader.state.busy, true);
  h.pending[1]!.resolve(OK_SIGNALS);
  await tick();
  assert.equal((h.loader.state as ScreenState).model?.kind, "signals");
});

test("an older answer arriving after a newer one is discarded", async () => {
  const h = harness();
  h.loader.show("summary");
  h.loader.show("signals");
  h.loader.show("summary");                                 // back to summary: a newer summary request
  h.pending[2]!.resolve({ kind: "network" });
  await tick();
  h.pending[0]!.resolve(OK_SUMMARY);                        // the first summary answer arrives last
  await tick();
  assert.equal(h.loader.state.model?.kind, "message");
});

test("Round 1 (LEAD): pressing the current tab while it is loading sends nothing", async () => {
  const h = harness();
  h.loader.show("summary");
  h.loader.show("summary");
  assert.equal(h.pending.length, 1);
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  assert.equal(h.loader.state.model?.kind, "summary");     // the one request's answer is shown
  h.loader.show("summary");                                 // not busy any more: a new request
  assert.equal(h.pending.length, 2);
});

test("Round 1 (LEAD): another tab may be opened while busy; the old answer is discarded", async () => {
  const h = harness();
  h.loader.show("summary");
  h.loader.show("signals");
  assert.equal(h.pending.length, 2);
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  assert.equal(h.loader.state.model, null);
  assert.equal(h.loader.state.page, "signals");
});

test("drop forgets the data and any running request; reload asks again", async () => {
  const h = harness();
  h.loader.show("signals");
  h.pending[0]!.resolve(OK_SIGNALS);
  await tick();
  h.loader.refresh();
  h.loader.drop();
  assert.equal(h.loader.state.model, null);
  assert.equal(h.loader.state.busy, false);
  h.pending[1]!.resolve(OK_SIGNALS);                        // the answer to the dropped request
  await tick();
  assert.equal(h.loader.state.model, null);
  assert.equal(h.loader.reload(), true);
  assert.equal(h.pending.at(-1)!.page, "signals");
});

test("a fetcher that throws becomes the network state, never an unhandled error", async () => {
  const loader = new PageLoader(() => Promise.reject(new Error("boom")), () => undefined);
  loader.show("summary");
  await tick();
  assert.equal(loader.state.model?.kind, "message");
  assert.equal(loader.state.busy, false);
});
