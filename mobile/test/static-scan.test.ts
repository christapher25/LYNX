// Static scan of the app source (not node_modules, dist or the tests): no client-side ordering or filtering, no EXPO_PUBLIC_ variable,
// no external URL, no trading words, no logging, no plain storage, web view or link opening, the API is reached only from
// lib/client.ts, and the configuration allows nothing beyond the brief.
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const APP = join(dirname(fileURLToPath(import.meta.url)), "..");
const SOURCE_DIRS = ["components", "lib", "scripts"];
const SOURCE_FILES = ["App.tsx", "index.ts", "app.json"];

function walk(dir: string): string[] {
  const out: string[] = [];
  for (const name of readdirSync(dir)) {
    const p = join(dir, name);
    if (statSync(p).isDirectory()) out.push(...walk(p));
    else if (/\.(ts|tsx|mjs|js|json)$/.test(name)) out.push(p);
  }
  return out;
}

function sourceFiles(): string[] {
  const files = SOURCE_DIRS.flatMap((d) => walk(join(APP, d)));
  for (const f of SOURCE_FILES) files.push(join(APP, f));
  return files;
}

const read = (f: string) => readFileSync(f, "utf8");
const rel = (f: string) => relative(APP, f).replaceAll("\\", "/");

test("the scan sees the source", () => {
  const names = sourceFiles().map(rel);
  for (const must of ["lib/client.ts", "lib/views.ts", "lib/session.ts", "lib/address.ts", "lib/secureStore.ts", "App.tsx",
    "components/Parts.tsx", "components/DataScreen.tsx", "components/SignInScreen.tsx", "app.json"]) {
    assert.ok(names.includes(must), must);
  }
});

const RULES: Array<[string, RegExp]> = [
  ["no client-side ordering or filtering", /\.(sort|toSorted|filter|reverse|toReversed)\s*\(/],
  ["no EXPO_PUBLIC_ variable", /EXPO_PUBLIC_/],
  ["no external URL (a bare scheme in help text is fine)", /https?:\/\/(?!(127\.0\.0\.1|localhost|10\.0\.2\.2)\b)[a-z0-9]/i],
  ["no trading words", /\b(order|orders|quantity|qty|broker|buy|sell|stop|target|price|prices|execute|trade now)\b/i],
  ["no logging", /\bconsole\.|\balert\s*\(/],
  ["no plain storage", /AsyncStorage|localStorage|sessionStorage|MMKV|expo-file-system|expo-sqlite/],
  ["no web view, link opening or external asset", /WebView|webview|Linking|openURL|<Image|ImageBackground|uri:\s|expo-font|require\(/],
  ["no analytics, ads, notifications or updates", /analytics|firebase|sentry|admob|expo-notifications|expo-updates|eas\b/i],
];

for (const [what, re] of RULES) {
  test(what, () => {
    const hits = sourceFiles().flatMap((f) =>
      read(f).split(/\r?\n/).map((line, i) => [f, i + 1, line] as const).filter(([, , line]) => re.test(line)));
    assert.deepEqual(hits.map(([f, n, line]) => `${rel(f)}:${n}: ${line.trim()}`), []);
  });
}

test("only lib/client.ts calls fetch, and only with GET", () => {
  const callers = sourceFiles().filter((f) => /(?<!typeof )\bfetch\b/.test(read(f)) && !f.endsWith("session.ts")).map(rel);
  assert.deepEqual(callers, ["lib/client.ts"]);
  assert.match(read(join(APP, "lib", "session.ts")), /fetchImpl\?: typeof fetch/);
  assert.doesNotMatch(sourceFiles().map(read).join("\n"), /method:\s*"(POST|PUT|PATCH|DELETE)"/);
});

test("only lib/secureStore.ts uses expo-secure-store, device-only while unlocked", () => {
  const users = sourceFiles().filter((f) => /["']expo-secure-store["']/.test(read(f))).map(rel);
  assert.deepEqual(users.sort(), ["app.json", "lib/secureStore.ts"]);
  const src = read(join(APP, "lib", "secureStore.ts"));
  assert.match(src, /keychainAccessible: SecureStore\.WHEN_UNLOCKED_THIS_DEVICE_ONLY/);
  assert.equal((src.match(/OPTIONS\)/g) ?? []).length, 3);
});

test("the signal card, the watchlist row and the summary render the disclaimer", () => {
  const parts = read(join(APP, "components", "Parts.tsx"));
  assert.match(parts, /<Disclaimer c=\{c\} text=\{signal\.disclaimer\} \/>/);
  assert.match(parts, /<Disclaimer c=\{c\} text=\{row\.disclaimer\} \/>/);
  assert.match(parts, /<Disclaimer c=\{c\} text=\{view\.disclaimer\} \/>/);
  assert.doesNotMatch(parts, /numberOfLines|ellipsizeMode/);
});

test("the sign-in screen says LYNX is informational, not investment advice, and never places trades", () => {
  const src = read(join(APP, "components", "SignInScreen.tsx")).replace(/\s+/g, " ");
  assert.match(src, /LYNX is informational only and is not investment advice\. LYNX never places trades/);
  assert.match(src, /secureTextEntry/);
});

test("the token field can be pasted into: secure entry, no autofill or autocorrect, context menu not hidden", () => {
  const src = read(join(APP, "components", "SignInScreen.tsx"));
  const field = src.slice(src.indexOf('accessibilityLabel="Access token"'));
  const tokenInput = field.slice(0, field.indexOf("/>"));
  for (const must of ["secureTextEntry", 'autoCorrect={false}', 'autoComplete="off"', 'importantForAutofill="no"', 'autoCapitalize="none"']) {
    assert.ok(tokenInput.includes(must), must);
  }
  assert.doesNotMatch(src, /contextMenuHidden/);
});

test("the address check gets the build type from __DEV__", () => {
  assert.match(read(join(APP, "App.tsx")), /const DEV: boolean = __DEV__;/);
});

test("app.json: INTERNET only, no backup, no updates, no address or token", () => {
  const cfg = JSON.parse(read(join(APP, "app.json"))).expo;
  assert.deepEqual(cfg.android.permissions, ["android.permission.INTERNET"]);
  assert.equal(cfg.android.allowBackup, false);
  assert.deepEqual(cfg.updates, { enabled: false });
  assert.deepEqual(cfg.extra, {});
  assert.equal(cfg.owner, undefined);
  assert.equal(JSON.stringify(cfg).includes("projectId"), false);
});

test("package.json: exactly the allowed dependencies, exact versions, telemetry off", () => {
  const pkg = JSON.parse(read(join(APP, "package.json")));
  assert.deepEqual(Object.keys(pkg.dependencies).sort(), ["expo", "expo-secure-store", "react", "react-native"]);
  assert.deepEqual(Object.keys(pkg.devDependencies).sort(), ["@types/node", "@types/react", "typescript"]);
  for (const v of [...Object.values(pkg.dependencies), ...Object.values(pkg.devDependencies)]) assert.match(String(v), /^\d+\.\d+\.\d+$/);
  assert.match(read(join(APP, "scripts", "run-expo.mjs")), /EXPO_NO_TELEMETRY: "1"/);
  for (const s of ["start", "export:android"]) assert.match(pkg.scripts[s], /run-expo\.mjs/);
});

test(".gitignore keeps build output, native folders and .env files out", () => {
  const lines = read(join(APP, ".gitignore")).split(/\r?\n/);
  for (const l of ["node_modules/", ".expo/", "dist/", "android/", "ios/", ".env*"]) assert.ok(lines.includes(l), l);
});

// ---------------------------------------------------------------------------------------------------------------- APP-3b
test("no polling: no interval timer anywhere in the app source", () => {
  assert.doesNotMatch(sourceFiles().map(read).join("\n"), /setInterval/);
});

test("every data screen has pull to refresh and a labelled Refresh button, wired to the one-at-a-time loader", () => {
  const src = read(join(APP, "components", "DataScreen.tsx"));
  assert.match(src, /<RefreshControl/);
  assert.match(src, /label="Refresh"/);
  assert.match(src, /new PageLoader\(/);
  assert.match(src, /loader\.dispose\(\)/);
  assert.doesNotMatch(src, /callApi\(/);                       // requests go through the loader only
});

test("App covers the content when not active and drops the data after 5 minutes away", () => {
  const src = read(join(APP, "App.tsx"));
  assert.match(src, /AppState\.addEventListener\("change"/);
  assert.match(src, /new BackgroundGuard\(/);
  // Round 1: a change to "active" before the listener is attached sends no event, so the state is read again right after attaching.
  const attach = src.indexOf('AppState.addEventListener("change"');
  const recheck = src.indexOf("guard.onAppState(AppState.currentState)");
  assert.ok(attach >= 0 && recheck > attach, "AppState.currentState is applied again after the listener is attached");
  assert.match(src, /accessibilityLabel="LYNX is hidden while the app is in the background"/);
  assert.match(src, /\{covered \?/);
});

test("touch targets are at least 48 dp", () => {
  const styles = read(join(APP, "components", "styles.ts"));
  for (const name of ["button", "input", "tab"]) {
    const m = styles.match(new RegExp(String.raw`\b${name}: \{([^}]*)\}`));
    assert.ok(m, name);
    assert.match(m![1]!, /minHeight: 48\b/, name);
    if (name !== "input") assert.match(m![1]!, /minWidth: 48\b/, name);
  }
  assert.doesNotMatch(styles, /minHeight: 44/);
});

test("text is never cut off or kept from scaling at large sizes", () => {
  const all = sourceFiles().filter((f) => /\.(tsx|ts)$/.test(f)).map(read).join("\n");
  assert.doesNotMatch(all, /numberOfLines|ellipsizeMode|allowFontScaling=\{false\}|maxFontSizeMultiplier|adjustsFontSizeToFit/);
  const styles = read(join(APP, "components", "styles.ts"));
  assert.doesNotMatch(styles, /\b(height|maxHeight|width|maxWidth): \d/);   // min sizes only, never a fixed box
});

test("errors and state changes are announced; busy and selected states are exposed", () => {
  const parts = read(join(APP, "components", "Parts.tsx"));
  assert.match(parts, /accessibilityLiveRegion=\{kind === "error" \? "assertive" : "polite"\}/);   // StateBlock (APP-4)
  assert.match(parts, /announceForAccessibility/);
  const screen = read(join(APP, "components", "DataScreen.tsx"));
  assert.match(screen, /accessibilityState=\{\{ busy: state\.busy \}\}/);
  assert.match(screen, /accessibilityState=\{\{ selected: state\.page === name \}\}/);
  const signIn = read(join(APP, "components", "SignInScreen.tsx"));
  assert.match(signIn, /accessibilityLiveRegion="assertive"/);
});

test("package.json has the iOS bundle script through the telemetry-off wrapper", () => {
  const pkg = JSON.parse(read(join(APP, "package.json")));
  assert.match(pkg.scripts["export:ios"], /run-expo\.mjs export --platform ios/);
});

test("DEVICE_CHECK.md covers every item with invented values only", () => {
  const doc = read(join(APP, "DEVICE_CHECK.md"));
  assert.match(doc, /First launch: content is visible without switching apps\./);
  for (const must of ["Install", "Sign in", "Lite", "Pro", "Max", "401", "403", "503", "network", "Paste", "Large text", "screen reader",
    "Sign out", "background", "Refresh"]) {
    assert.ok(doc.toLowerCase().includes(must.toLowerCase()), must);
  }
  assert.match(doc, /example\.org/);
  assert.doesNotMatch(doc, /https?:\/\/(?!lynx\.example\.org)/);
});
