// APP-4 d): the Settings screen. The tier is what /v1/me says and nothing else; a sign-in it does not know is not signed out.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { ENDPOINTS, callApi } from "../lib/client.ts";
import { PageLoader, apiFetcher } from "../lib/refresh.ts";
import { PLAN_NOT_REPORTED, type PageName, pageModel, staleNotice } from "../lib/views.ts";

const HERE = dirname(fileURLToPath(import.meta.url));
const source = (f: string) => readFileSync(join(HERE, "..", f), "utf8");
const load = (name: string) => JSON.parse(readFileSync(join(HERE, "fixtures", `${name}.json`), "utf8"));
const NORMAL = load("normal_week"), ERRORS = load("errors");

const serve = (a: any) => (async () => new Response(a.body === null ? "" : JSON.stringify(a.body), { status: a.status })) as typeof fetch;
const me = async (a: any) => pageModel("settings", await callApi(ENDPOINTS.settings, "t", "https://lynx.example.org", serve(a)));
const settle = () => new Promise((r) => setTimeout(r, 10));

test("the settings screen asks /v1/me and shows the tier it says", async () => {
  assert.equal(ENDPOINTS.settings, "/v1/me");
  const m = await me(ERRORS.me_passkey);
  assert.deepEqual(m, { kind: "settings", tier: ERRORS.me_passkey.body.tier, note: null });
  assert.doesNotMatch(JSON.stringify(m), /example-user/);
  assert.equal(staleNotice(m), null);
});

test("a 401 or 503 from /v1/me does not sign the user out and names no tier", async () => {
  for (const a of [ERRORS.me_static_token, ERRORS.me_passkeys_off]) {
    const m = await me(a);
    assert.deepEqual(m, { kind: "settings", tier: null, note: PLAN_NOT_REPORTED });
  }
  assert.equal(PLAN_NOT_REPORTED, "Your plan is not reported for this kind of sign-in.");
});

test("any other failure of /v1/me keeps the screen, with no tier and no sign-in-again", async () => {
  for (const status of [403, 429, 500, 404]) {
    const m = await me({ status, body: null });
    assert.equal(m.kind, "settings");
    assert.equal(m.kind === "settings" && m.tier, null);
    assert.ok(m.kind === "settings" && m.note);
  }
  for (const body of [{}, { tier: 3 }, { tier: "" }, []]) {
    const m = await me({ status: 200, body });
    assert.equal(m.kind === "settings" && m.tier, null);
  }
});

test("the disclaimer is the text the API last sent in this session, unchanged, and none is invented", async () => {
  const answers: Record<string, any> = {
    "/v1/lite/summary": NORMAL["lite:summary"], "/v1/pro/signals": NORMAL["pro:signals"],
    "/v1/max/watchlist": { status: 403, body: null }, "/v1/me": ERRORS.me_static_token,
  };
  const session = { address: "https://lynx.example.org", token: "t" };
  const fetchAll = (async (url: any) => serve(answers[new URL(String(url)).pathname])(url)) as typeof fetch;
  const real = globalThis.fetch;
  const loader = new PageLoader(apiFetcher(session), () => {});
  globalThis.fetch = fetchAll;
  try {
    const open = async (page: PageName) => { loader.show(page); await settle(); };
    await open("settings");
    assert.equal(loader.disclaimer, null);
    await open("summary");
    assert.equal(loader.disclaimer, NORMAL["lite:summary"].body.disclaimer);
    answers["/v1/pro/signals"] = JSON.parse(JSON.stringify(NORMAL["pro:signals"]));
    for (const row of answers["/v1/pro/signals"].body.signals) row.disclaimer = "A later wording.";
    await open("signals");
    assert.equal(loader.disclaimer, "A later wording.");
    await open("watchlist");                                  // refused: nothing new was sent
    loader.drop();
    await open("settings");
    assert.equal(loader.disclaimer, "A later wording.");
  } finally {
    globalThis.fetch = real;
  }
});

test("Settings is a fourth tab with tier, app version from app.json, disclaimer and sign out; the wording is not copied", () => {
  const screen = source("components/DataScreen.tsx");
  assert.match(screen, /\["settings", "Settings"\]/);
  assert.match(screen, /<SettingsBody[^>]*disclaimer=\{/);
  assert.match(screen, /label="Sign out"/);
  const body = source("components/SettingsBody.tsx");
  assert.match(body, /from "\.\.\/app\.json"/);
  assert.match(body, /expo\.version/);
  assert.match(body, /No disclaimer has been received from the LYNX API in this session\./);
  assert.doesNotMatch(body + screen, /not investment advice|recommendation to buy/i);
});
