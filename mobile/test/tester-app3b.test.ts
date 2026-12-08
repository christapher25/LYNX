// TESTER edge cases for APP-3b: lib/refresh.ts (PageLoader), lib/background.ts (BackgroundGuard), the two wired together, and the
// sign-out order in App.tsx. Fake fetchers, fake clock and fake timers only.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { BackgroundGuard, DROP_AFTER_MS } from "../lib/background.ts";
import type { ApiState } from "../lib/client.ts";
import { PageLoader, type ScreenState } from "../lib/refresh.ts";
import type { PageName } from "../lib/views.ts";
import { signalsBody, summaryBody } from "./helpers.ts";

const APP = join(dirname(fileURLToPath(import.meta.url)), "..");
const tick = () => new Promise((r) => setImmediate(r));
type Pending = { page: PageName; resolve: (s: ApiState) => void; reject: (e: unknown) => void };

function loaderHarness() {
  const pending: Pending[] = [];
  const seen: ScreenState[] = [];
  const fetcher = (page: PageName) => new Promise<ApiState>((resolve, reject) => pending.push({ page, resolve, reject }));
  return { pending, seen, loader: new PageLoader(fetcher, (s) => seen.push(s)) };
}

function guardHarness(onDrop: () => void = () => {}, onReload: () => void = () => {}) {
  let now = 5_000_000;
  const timers = new Map<number, { at: number; fn: () => void }>();
  let next = 1;
  const log: string[] = [];
  const guard = new BackgroundGuard(
    () => now,
    { set: (fn, ms) => (timers.set(next, { at: now + ms, fn }), next++), clear: (h) => void timers.delete(h as number) },
    {
      cover: (on) => log.push(on ? "cover" : "uncover"),
      drop: () => (log.push("drop"), onDrop()),
      reload: () => (log.push("reload"), onReload()),
    },
  );
  const advance = (ms: number, runTimers = true) => {
    now += ms;
    if (!runTimers) return;
    for (const [h, t] of [...timers]) if (t.at <= now) (timers.delete(h), t.fn());
  };
  return { guard, log, advance, timers };
}

const OK_SUMMARY: ApiState = { kind: "ok", body: summaryBody() };
const OK_SIGNALS: ApiState = { kind: "ok", body: signalsBody() };

// ------------------------------------------------------------------------------------------------------------------ PageLoader
test("a rejected request becomes the network state and the next refresh is allowed (never stuck busy)", async () => {
  const h = loaderHarness();
  h.loader.show("summary");
  h.pending[0]!.reject(new Error("boom"));
  await tick();
  assert.equal(h.loader.state.busy, false);
  assert.equal(h.loader.state.model?.kind, "message");
  assert.equal(h.loader.refresh(), true);
  assert.equal(h.pending.length, 2);
});

test("a late REJECTION after sign-out is discarded too", async () => {
  const h = loaderHarness();
  h.loader.show("summary");
  h.loader.dispose();
  const n = h.seen.length;
  h.pending[0]!.reject(new Error("late"));
  await tick();
  assert.equal(h.seen.length, n);
  assert.equal(h.loader.state.model, null);
});

test("pressing the current tab while it loads sends nothing, and its one answer is still shown (LEAD decision, round 1)", async () => {
  const h = loaderHarness();
  h.loader.show("signals");
  h.loader.show("signals");
  assert.equal(h.pending.length, 1);
  h.pending[0]!.resolve(OK_SIGNALS);
  await tick();
  assert.equal(h.loader.state.model?.kind, "signals");
});

test("another tab while busy, then back to the first: only the newest answer is shown, whatever order they arrive in", async () => {
  const h = loaderHarness();
  h.loader.show("summary");
  h.loader.show("signals");
  h.loader.show("summary");                                       // not the current tab any more (signals is): a third request
  assert.deepEqual(h.pending.map((p) => p.page), ["summary", "signals", "summary"]);
  h.pending[2]!.resolve({ kind: "unavailable", detail: "x" });
  await tick();
  const shown = h.loader.state.model;
  h.pending[1]!.resolve(OK_SIGNALS);
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  assert.equal(h.loader.state.model, shown);
  assert.deepEqual([h.loader.state.page, h.loader.state.model?.kind], ["summary", "message"]);
});

test("after a drop the current tab is no longer busy: pressing it loads again", async () => {
  const h = loaderHarness();
  h.loader.show("watchlist");
  h.loader.drop();
  h.loader.show("watchlist");
  assert.equal(h.pending.length, 2);
});

test("after sign-out nothing is sent and nothing changes: show, refresh, reload and drop are all inert", async () => {
  const h = loaderHarness();
  h.loader.show("summary");
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  h.loader.dispose();
  const n = h.seen.length;
  h.loader.show("signals");
  assert.equal(h.loader.refresh(), false);
  assert.equal(h.loader.reload(), false);
  h.loader.drop();
  assert.equal(h.pending.length, 1);
  assert.equal(h.seen.length, n);
});

test("a refresh of the current tab asks for that tab, not the first one", async () => {
  const h = loaderHarness();
  h.loader.show("summary");
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  h.loader.show("watchlist");
  h.pending[1]!.resolve({ kind: "forbidden" } as ApiState);
  await tick();
  assert.equal(h.loader.refresh(), true);
  assert.equal(h.pending[2]!.page, "watchlist");
});

// ------------------------------------------------------------------------------------------------------------------ BackgroundGuard
test("inactive then background sets ONE timer; the clock is not restarted by the second state", () => {
  const g = guardHarness();
  g.guard.onAppState("inactive");
  g.advance(3 * 60_000, false);
  g.guard.onAppState("background");
  assert.equal(g.timers.size, 1);
  g.advance(2 * 60_000, false);
  g.guard.onAppState("active");
  assert.deepEqual(g.log.filter((x) => x === "drop" || x === "reload"), ["drop", "reload"]);
});

test("one millisecond short of 5 minutes keeps the data; exactly 5 minutes drops it", () => {
  const a = guardHarness();
  a.guard.onAppState("background");
  a.advance(DROP_AFTER_MS - 1, false);
  a.guard.onAppState("active");
  assert.ok(!a.log.includes("drop") && !a.log.includes("reload"));
  const b = guardHarness();
  b.guard.onAppState("background");
  b.advance(DROP_AFTER_MS, false);
  b.guard.onAppState("active");
  assert.deepEqual(b.log.slice(-3), ["drop", "uncover", "reload"]);          // old numbers are gone before the cover lifts
});

test("the timer fired AND the return is late: one drop, one reload", () => {
  const g = guardHarness();
  g.guard.onAppState("background");
  g.advance(DROP_AFTER_MS + 60_000);
  g.guard.onAppState("active");
  assert.equal(g.log.filter((x) => x === "drop").length, 1);
  assert.equal(g.log.filter((x) => x === "reload").length, 1);
});

test("repeated active events while in the foreground never drop or reload", () => {
  const g = guardHarness();
  g.guard.onAppState("active");
  g.advance(DROP_AFTER_MS * 3);
  g.guard.onAppState("active");
  assert.ok(!g.log.includes("drop") && !g.log.includes("reload"));
});

test("an unknown or extension state covers the content like background", () => {
  const g = guardHarness();
  g.guard.onAppState("unknown");
  g.guard.onAppState("extension");
  assert.deepEqual(g.log, ["cover", "cover"]);
});

test("dispose while away: the pending timer never drops and a later return does nothing", () => {
  const g = guardHarness();
  g.guard.onAppState("background");
  g.guard.dispose();
  assert.equal(g.timers.size, 0);
  g.advance(DROP_AFTER_MS * 2);
  g.guard.onAppState("active");
  assert.deepEqual(g.log, ["cover"]);
});

// ------------------------------------------------------------------------------------------------------------------ wired together
test("guard + loader: a request running when the app is dropped is discarded, and return reloads the CURRENT tab", async () => {
  const h = loaderHarness();
  const g = guardHarness(() => h.loader.drop(), () => void h.loader.reload());
  h.loader.show("summary");
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  h.loader.show("signals");                                       // running when the app leaves
  g.guard.onAppState("background");
  g.advance(DROP_AFTER_MS);                                        // timer drop
  assert.equal(h.loader.state.model, null);
  h.pending[1]!.resolve(OK_SIGNALS);                               // arrives while away, after the drop
  await tick();
  assert.equal(h.loader.state.model, null);
  g.guard.onAppState("active");
  assert.equal(h.pending.length, 3);
  assert.equal(h.pending[2]!.page, "signals");
  h.pending[2]!.resolve(OK_SIGNALS);
  await tick();
  assert.equal((h.loader.state as ScreenState).model?.kind, "signals");
});

test("guard + loader: back within 5 minutes keeps the numbers and sends nothing", async () => {
  const h = loaderHarness();
  const g = guardHarness(() => h.loader.drop(), () => void h.loader.reload());
  h.loader.show("summary");
  h.pending[0]!.resolve(OK_SUMMARY);
  await tick();
  const model = h.loader.state.model;
  g.guard.onAppState("inactive");
  g.advance(60_000);
  g.guard.onAppState("active");
  assert.equal(h.loader.state.model, model);
  assert.equal(h.pending.length, 1);
});

// ------------------------------------------------------------------------------------------------------------------ App.tsx
test("launch: after the listener is attached the current AppState is applied once more (no stuck cover)", () => {
  const src = readFileSync(join(APP, "App.tsx"), "utf8");
  const listen = src.indexOf('AppState.addEventListener("change"');
  const reapply = src.indexOf("guard.onAppState(AppState.currentState)");
  assert.ok(listen > 0 && reapply > listen, "the current state must be re-applied after addEventListener");
});

test("sign-out disposes the loader BEFORE the token is deleted", () => {
  const src = readFileSync(join(APP, "App.tsx"), "utf8");
  const fn = src.slice(src.indexOf("async function doSignOut"));
  const dispose = fn.indexOf("loaderRef.current?.dispose()");
  const del = fn.indexOf("await signOut(");
  assert.ok(dispose > 0 && del > 0 && dispose < del, "dispose must come first");
});
