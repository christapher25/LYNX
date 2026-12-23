// APP-4 b): one set of tokens, enough contrast in light and dark, large text, one heading per screen, shared states. Nothing here has
// looked at a rendered screen.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const APP = join(dirname(fileURLToPath(import.meta.url)), "..");
const source = (f: string) => readFileSync(join(APP, f), "utf8");
const SCREENS = ["App.tsx", ...readdirSync(join(APP, "components")).map((f) => `components/${f}`).filter((f) => f !== "components/styles.ts")];

function palette(name: "LIGHT" | "DARK"): Record<string, string> {
  const body = source("components/styles.ts").match(new RegExp(String.raw`export const ${name}: Palette = \{([^}]*)\}`))![1]!;
  return Object.fromEntries([...body.matchAll(/(\w+): "(#[0-9a-f]{6})"/g)].map((m) => [m[1]!, m[2]!]));
}

function contrast(a: string, b: string): number {
  const luminance = (hex: string) => {
    const [r, g, bl] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r! + 0.7152 * g! + 0.0722 * bl!;
  };
  const [x, y] = [luminance(a), luminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

// [foreground, background]
const TEXT: Array<[string, string]> = [["fg", "bg"], ["fg", "card"], ["muted", "bg"], ["muted", "card"], ["fg", "warn"],
  ["onAccent", "accent"], ["disabledFg", "disabledBg"]];
const EDGES: Array<[string, string]> = [["control", "bg"], ["control", "card"], ["control", "disabledBg"], ["accent", "bg"]];

test("the contrast sum is the standard one", () => {
  assert.equal(Math.round(contrast("#000000", "#ffffff")), 21);
  assert.equal(contrast("#777777", "#777777"), 1);
});

test("text is at least 4.5:1 and control borders 3:1, light and dark, disabled included", () => {
  for (const name of ["LIGHT", "DARK"] as const) {
    const p = palette(name);
    assert.deepEqual(Object.keys(p).sort(), [...new Set([...TEXT, ...EDGES].flat())].sort(), `${name}: every colour has a tested pair`);
    for (const [pairs, least] of [[TEXT, 4.5], [EDGES, 3]] as const) {
      for (const [fg, bg] of pairs) assert.ok(contrast(p[fg]!, p[bg]!) >= least, `${name} ${fg} on ${bg}: ${contrast(p[fg]!, p[bg]!).toFixed(2)}`);
    }
  }
});

test("no colour, size or spacing is written outside components/styles.ts", () => {
  for (const f of SCREENS) {
    const src = source(f);
    assert.doesNotMatch(src, /["'`]#[0-9a-fA-F]{3,8}["'`]|\brgba?\(|\bhsla?\(/, f);
    assert.doesNotMatch(src, /\b(fontSize|fontWeight|lineHeight|borderRadius|borderWidth|borderBottomWidth|gap|padding\w*|margin\w*)\s*:\s*["'\d]/, f);
  }
});

test("a disabled button has its own text and ground, and every control has the control border", () => {
  const parts = source("components/Parts.tsx");
  assert.match(parts, /disabled \? c\.disabledBg : c\.accent/);
  assert.match(parts, /disabled \? c\.disabledFg : c\.onAccent/);
  for (const f of SCREENS) assert.doesNotMatch(source(f), /c\.border\b/, f);
});

test("one heading per screen", () => {
  const count = (f: string) => (source(f).match(/accessibilityRole="header"/g) ?? []).length;
  for (const f of ["components/DataScreen.tsx", "components/DetailScreen.tsx", "components/SignInScreen.tsx"]) assert.equal(count(f), 1, f);
  for (const f of ["components/Parts.tsx", "components/SettingsBody.tsx", "App.tsx"]) assert.equal(count(f), 0, f);
});

test("loading, empty and error states come from one component, which says them aloud", () => {
  const parts = source("components/Parts.tsx");
  const block = parts.slice(parts.indexOf("export function StateBlock"), parts.indexOf("export function StaleBanner"));
  assert.match(block, /useAnnounce\(/);
  assert.match(block, /<ActivityIndicator/);
  assert.match(block, /accessibilityLiveRegion=/);
  for (const f of SCREENS.filter((x) => x !== "components/Parts.tsx")) assert.doesNotMatch(source(f), /ActivityIndicator/, f);
  const screen = source("components/DataScreen.tsx");
  for (const kind of ["loading", "empty"]) assert.match(screen, new RegExp(`<StateBlock[^>]*kind="${kind}"`));
  assert.match(parts, /<StateBlock[^>]*kind="error"/);
  assert.match(source("App.tsx"), /<StateBlock[^>]*kind="loading"/);
});

test("DEVICE_CHECK.md covers the new screens", () => {
  const doc = source("DEVICE_CHECK.md");
  for (const must of ["Settings", "Details", "Not published", "Android back", "focus", "dark", "Too many requests", "Account tier"]) {
    assert.ok(doc.includes(must), must);
  }
});
