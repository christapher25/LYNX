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

const STAND_IN = "data:text/javascript,export async function loadPage(name) { (globalThis.__lynxAsked ??= []).push(name); return globalThis.__lynxModel; } export { loadPage as loadSettings };";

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

/** A page or component file's HTML, with `model` as what the server code would have loaded. */
export async function renderPage(path: string, model: unknown, props?: unknown): Promise<string> {
  (globalThis as { __lynxModel?: unknown }).__lynxModel = model;
  const page = (await import(path)) as { default: (props?: unknown) => unknown };
  return renderToStaticMarkup(await page.default(props));
}

/** The signals page's HTML for an API state, through the real pageModel. */
export const renderSignals = (state: ApiState): Promise<string> => renderPage("../app/signals/page.tsx", pageModel("signals" as PageName, state));
