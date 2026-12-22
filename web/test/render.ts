// Renders the real .tsx pages in node's test runner, with what is already installed: the TSX is compiled by the compiler that ships with Next, and
// lib/server.ts (cookies and the API call) is replaced by a stand-in that returns the model the test sets.
import { readFileSync } from "node:fs";
import { createRequire, registerHooks } from "node:module";
import { fileURLToPath } from "node:url";

import type { ApiState } from "../lib/api.ts";
import { type PageName, pageModel } from "../lib/views.ts";

const require = createRequire(import.meta.url);
const swc = require("next/dist/build/swc") as {
  loadBindings(): Promise<unknown>;
  transformSync(source: string, options: unknown): { code: string };
};
await swc.loadBindings();

const STAND_IN = "data:text/javascript,export async function loadPage() { return globalThis.__lynxModel; }";

registerHooks({
  resolve(specifier, context, nextResolve) {
    if (specifier.endsWith("lib/server.ts")) return { url: STAND_IN, shortCircuit: true };
    return nextResolve(specifier, context);
  },
  load(url, context, nextLoad) {
    if (!url.endsWith(".tsx")) return nextLoad(url, context);
    const { code } = swc.transformSync(readFileSync(fileURLToPath(url), "utf8"), {
      filename: fileURLToPath(url),
      jsc: { parser: { syntax: "typescript", tsx: true }, transform: { react: { runtime: "automatic" } }, target: "es2022" },
      module: { type: "es6" },
    });
    return { format: "module", source: code, shortCircuit: true };
  },
});

const { renderToStaticMarkup } = require("react-dom/server") as { renderToStaticMarkup(node: unknown): string };

/** The signals page's HTML for an API state, through the real pageModel. */
export async function renderSignals(state: ApiState): Promise<string> {
  (globalThis as { __lynxModel?: unknown }).__lynxModel = pageModel("signals" as PageName, state);
  const page = (await import("../app/signals/page.tsx" as string)) as { default: () => Promise<unknown> };
  return renderToStaticMarkup(await page.default());
}
