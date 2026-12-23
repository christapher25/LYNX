// An unknown 503 text is never shown.
import assert from "node:assert/strict";
import { test } from "node:test";

import { MESSAGES, pageModel } from "../lib/views.ts";

test("an unknown 503 text is never shown", () => {
  for (const detail of ["unknown", "Traceback: db at 10.0.0.5", "<b>x</b>", ""]) {
    const m = pageModel("summary", { kind: "unavailable", detail });
    assert.equal(m.kind === "message" && m.text, MESSAGES.unavailable.text);
  }
});
