// Static scan of the web source (not node_modules, .next or the tests): no client-side ordering or filtering, no NEXT_PUBLIC_ variable, no
// external URL, no trading words, one client component (passkeys, WEB-3), and the API is reached
// only from lib/api.ts.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const SOURCE_DIRS = ["app", "components", "lib"];
const SOURCE_FILES = ["proxy.ts", "next.config.ts"];

function walk(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...walk(p));
    else if (/\.(ts|tsx|css|mjs|js)$/.test(name)) out.push(p);
  }
  return out;
}

export function sourceFiles(): string[] {
  const files = SOURCE_DIRS.flatMap((d) => walk(join(WEB, d)));
  for (const f of SOURCE_FILES) files.push(join(WEB, f));
  return files;
}

const read = (f: string) => readFileSync(f, "utf8");
const rel = (f: string) => relative(WEB, f).replaceAll("\\", "/");

test("the scan sees the source", () => {
  const names = sourceFiles().map(rel);
  for (const must of ["lib/api.ts", "lib/views.ts", "lib/session.ts", "proxy.ts", "next.config.ts", "app/layout.tsx"]) {
    assert.ok(names.includes(must), must);
  }
});

const RULES: Array<[string, RegExp]> = [
  ["no client-side ordering or filtering", /\.(sort|toSorted|filter|reverse|toReversed)\s*\(/],
  ["no NEXT_PUBLIC_ variable", /NEXT_PUBLIC_/],
  ["no external URL", /https?:\/\/(?!127\.0\.0\.1)/],
  ["no trading words", /\b(order|orders|quantity|qty|broker|buy|sell|stop|target|price|prices|execute|trade now)\b/i],
  ["no external font, script or image", /next\/font|next\/script|next\/image|<script|<img|@import/],
  ["no raw HTML", /dangerouslySetInnerHTML|innerHTML/],
  ["no browser storage", /localStorage|sessionStorage|document\.cookie/],
];

for (const [what, re] of RULES) {
  test(what, () => {
    const hits = sourceFiles().flatMap((f) =>
      read(f).split(/\r?\n/).map((line, i) => [f, i + 1, line] as const).filter(([, , line]) => re.test(line)));
    assert.deepEqual(hits.map(([f, n, line]) => `${rel(f)}:${n}: ${line.trim()}`), []);
  });
}

test("the only client component is the passkey form", () => {
  const found = sourceFiles().filter((f) => /["']use client["']/.test(read(f))).map(rel);
  assert.deepEqual(found, ["components/PasskeyForm.tsx"]);
});

// lib/passkey-browser.ts runs in the browser and may post to this site's own two passkey routes only; it never reaches the API.
test("only lib/api.ts reaches the API", () => {
  const callers = sourceFiles().filter((f) => /(?<!typeof )\bfetch\b/.test(read(f))).map(rel);
  assert.deepEqual(callers, ["lib/api.ts", "lib/passkey-browser.ts"]);
  const browser = read(join(WEB, "lib", "passkey-browser.ts"));
  assert.equal(browser.match(/(?<!typeof )\bfetch\b/g)!.length, 1);
  assert.doesNotMatch(browser, /api\.ts|\/v1\/|LYNX_API_URL/);
});

test("the only non-GET handlers are the two session and the two passkey POST routes", () => {
  const routes = sourceFiles().filter((f) => /route\.ts$/.test(f));
  const exported = routes.flatMap((f) => [...read(f).matchAll(/export\s+(?:async\s+)?function\s+(\w+)/g)].map((m) => `${rel(f)} ${m[1]}`));
  assert.deepEqual(exported, ["app/api/passkey/options/route.ts POST", "app/api/passkey/verify/route.ts POST", "app/api/session/route.ts POST",
    "app/api/session/signout/route.ts POST"]);
});

test("the signal card and the watchlist row render the disclaimer", () => {
  assert.match(read(join(WEB, "components", "SignalCard.tsx")), /\{signal\.disclaimer\}/);
  assert.match(read(join(WEB, "components", "WatchlistTable.tsx")), /\{row\.disclaimer\}/);
  assert.match(read(join(WEB, "app", "summary", "page.tsx")), /\{view\.disclaimer\}/);
});

test("package.json: exactly the allowed dependencies, exact versions, telemetry off", () => {
  const pkg = JSON.parse(read(join(WEB, "package.json")));
  assert.deepEqual(Object.keys(pkg.dependencies).sort(), ["next", "react", "react-dom"]);
  assert.deepEqual(Object.keys(pkg.devDependencies).sort(), ["@types/node", "@types/react", "@types/react-dom", "typescript"]);
  for (const v of [...Object.values(pkg.dependencies), ...Object.values(pkg.devDependencies)]) assert.match(String(v), /^\d+\.\d+\.\d+$/);
  assert.match(read(join(WEB, "scripts", "run-next.mjs")), /NEXT_TELEMETRY_DISABLED: "1"/);
  for (const s of ["dev", "build", "start"]) assert.match(pkg.scripts[s], /run-next\.mjs/);
});

test("Referrer-Policy is same-origin (no-referrer makes browsers send Origin: null on form posts)", () => {
  const proxy = read(join(WEB, "proxy.ts"));
  const layout = read(join(WEB, "app", "layout.tsx"));
  assert.match(proxy, /"Referrer-Policy": "same-origin"/);
  assert.match(layout, /referrer: "same-origin"/);
  assert.doesNotMatch(proxy + layout, /no-referrer/);
});

test("dev and start listen on 127.0.0.1 only", () => {
  const pkg = JSON.parse(read(join(WEB, "package.json")));
  for (const s of ["dev", "start"]) assert.match(pkg.scripts[s], /\s-H 127\.0\.0\.1(\s|$)/, s);
});
