// lib/background.ts: the content is covered whenever the app is not active; after 5 minutes away the data in memory is dropped (by a
// timer if the platform runs it, and in any case on return) and loaded again on return. Fake clock and fake timers.
import assert from "node:assert/strict";
import { test } from "node:test";

import { BackgroundGuard, DROP_AFTER_MS } from "../lib/background.ts";

function harness() {
  let now = 1_000_000;
  const timers = new Map<number, { at: number; fn: () => void }>();
  let next = 1;
  const log: string[] = [];
  const guard = new BackgroundGuard(
    () => now,
    {
      set: (fn, ms) => {
        timers.set(next, { at: now + ms, fn });
        return next++;
      },
      clear: (h) => void timers.delete(h as number),
    },
    { cover: (on) => log.push(on ? "cover" : "uncover"), drop: () => log.push("drop"), reload: () => log.push("reload") },
  );
  const advance = (ms: number, runTimers = true) => {
    now += ms;
    if (!runTimers) return;
    for (const [h, t] of [...timers]) {
      if (t.at <= now) {
        timers.delete(h);
        t.fn();
      }
    }
  };
  return { guard, log, advance, timers };
}

test("DROP_AFTER_MS is five minutes", () => {
  assert.equal(DROP_AFTER_MS, 5 * 60 * 1000);
});

test("inactive and background cover the content; active uncovers it", () => {
  const h = harness();
  h.guard.onAppState("inactive");
  h.guard.onAppState("background");
  h.guard.onAppState("active");
  assert.deepEqual(h.log, ["cover", "cover", "uncover"]);
});

test("back within 5 minutes: nothing dropped, nothing reloaded, the timer is cleared", () => {
  const h = harness();
  h.guard.onAppState("background");
  h.advance(DROP_AFTER_MS - 1);
  h.guard.onAppState("active");
  assert.deepEqual(h.log, ["cover", "uncover"]);
  assert.equal(h.timers.size, 0);
});

test("the timer drops the data at 5 minutes; return reloads once", () => {
  const h = harness();
  h.guard.onAppState("background");
  h.advance(DROP_AFTER_MS);
  assert.deepEqual(h.log, ["cover", "drop"]);
  h.guard.onAppState("active");
  assert.deepEqual(h.log, ["cover", "drop", "uncover", "reload"]);
});

test("the platform never ran the timer: the drop still happens on return, before the cover is lifted and before the reload", () => {
  const h = harness();
  h.guard.onAppState("background");
  h.advance(DROP_AFTER_MS + 60_000, false);
  h.guard.onAppState("active");
  assert.deepEqual(h.log, ["cover", "drop", "uncover", "reload"]);
});

test("Round 1: on return after 5 minutes the old data is never uncovered (drop comes before uncover)", () => {
  for (const runTimers of [true, false]) {
    const h = harness();
    h.guard.onAppState("inactive");
    h.advance(DROP_AFTER_MS, runTimers);
    h.guard.onAppState("active");
    const drop = h.log.indexOf("drop");
    const uncover = h.log.indexOf("uncover");
    assert.ok(drop >= 0 && uncover > drop, `${runTimers}: ${h.log.join(",")}`);
  }
});

test("time is counted from leaving active, through inactive and background", () => {
  const h = harness();
  h.guard.onAppState("inactive");
  h.advance(DROP_AFTER_MS - 1000, false);
  h.guard.onAppState("background");                       // does not restart the clock
  h.advance(1000, false);
  h.guard.onAppState("active");
  assert.ok(h.log.includes("drop") && h.log.at(-1) === "reload");
});

test("a second trip starts a new clock", () => {
  const h = harness();
  h.guard.onAppState("background");
  h.advance(DROP_AFTER_MS);
  h.guard.onAppState("active");
  h.log.length = 0;
  h.guard.onAppState("background");
  h.advance(1000);
  h.guard.onAppState("active");
  assert.deepEqual(h.log, ["cover", "uncover"]);
});

test("dispose clears the timer and ignores later changes", () => {
  const h = harness();
  h.guard.onAppState("background");
  h.guard.dispose();
  assert.equal(h.timers.size, 0);
  h.advance(DROP_AFTER_MS);
  h.guard.onAppState("active");
  assert.deepEqual(h.log, ["cover"]);
});
