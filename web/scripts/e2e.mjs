// End-to-end check of the website against the real LYNX API (APP-2).
//   node scripts/e2e.mjs [--skip-build]          (LYNX_PYTHON = the Python with the API's packages; default "python")
// 1. temporary dir: the ok snapshot fixture and a token-hash file for three new random tokens (lite, pro, max); nothing under data\.
// 2. the API (api.main.create_app on those two files) with uvicorn on 127.0.0.1; `next build`, then `next start` on 127.0.0.1.
// 3. sign in per tier through the form route, then fetch each page's HTML and check what it shows; headers, Origin refusal, sign-out.
// 4. a real browser (headless Edge or Chrome, DevTools protocol, temporary profile): type a pro token, sign in, /summary, /signals,
//    sign out, /signals says "Not signed in". No browser found = FAIL.
// 5. every process is stopped (process tree) whatever happens. Exit 0 only when every check passed.
import { spawn, spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { copyFileSync, existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const WEB = join(dirname(fileURLToPath(import.meta.url)), "..");
const REPO = join(WEB, "..");
const PY = process.env.LYNX_PYTHON || "python";
const require = createRequire(import.meta.url);

const results = [];
const check = (name, ok, extra = "") => {
  results.push({ name, ok: Boolean(ok) });
  console.log(`${ok ? "PASS" : "FAIL"} ${name}${extra ? ` (${extra})` : ""}`);
};

function freePort() {
  return new Promise((resolve, reject) => {
    const s = createServer();
    s.once("error", reject);
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address();
      s.close(() => resolve(port));
    });
  });
}

function stop(child) {
  if (!child || child.exitCode !== null) return;
  if (process.platform === "win32") spawnSync("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore" });
  else child.kill("SIGTERM");
}

async function waitFor(url, ms = 90000) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try {
      const r = await fetch(url, { redirect: "manual" });
      if (r.status < 500) return true;
    } catch {
      // not up yet
    }
    await new Promise((r) => setTimeout(r, 500));
  }
  return false;
}

const count = (hay, needle) => hay.split(needle).length - 1;

// ------------------------------------------------------------------------------------------------ real browser (DevTools protocol)
// Headless Edge or Chrome already on the machine (LYNX_BROWSER overrides), a temporary profile, driven with Node's built-in WebSocket.
const BROWSERS = [
  process.env.LYNX_BROWSER,
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
  "C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe",
  "/usr/bin/microsoft-edge", "/usr/bin/google-chrome", "/usr/bin/chromium",
].filter(Boolean);

/** Delete a temporary directory; Windows can hold a killed browser's profile files for a few seconds. A leftover is reported, not fatal. */
async function removeLater(dir) {
  for (let i = 0; i < 30; i++) {
    try {
      rmSync(dir, { recursive: true, force: true });
      return;
    } catch {
      await new Promise((r) => setTimeout(r, 500));
    }
  }
  console.log(`WARNING could not remove the temporary directory ${dir}; delete it by hand`);
}

/** Ask the browser to close (Browser.close over DevTools) and wait for it to exit, so it releases its profile; kill the tree if it lingers. */
async function closeBrowser(proc, profile) {
  const exited = new Promise((resolve) => (proc.exitCode !== null ? resolve() : proc.once("exit", resolve)));
  try {
    const port = readFileSync(join(profile, "DevToolsActivePort"), "utf8").split(/\r?\n/)[0];
    const version = await (await fetch(`http://127.0.0.1:${port}/json/version`)).json();
    const b = await devtools(version.webSocketDebuggerUrl);
    b.send("Browser.close").catch(() => {});
    await Promise.race([exited, new Promise((r) => setTimeout(r, 10000))]);
    b.close();
  } catch {
    // fall through to the kill
  }
  stop(proc);
  await Promise.race([exited, new Promise((r) => setTimeout(r, 5000))]);
}

/** LYNX_BROWSER, when set, is the only candidate (a missing path fails); otherwise the first installed Edge or Chrome. */
function findBrowser() {
  const candidates = process.env.LYNX_BROWSER ? [process.env.LYNX_BROWSER] : BROWSERS;
  return candidates.find((p) => existsSync(p)) ?? null;
}

async function devtools(wsUrl) {
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = () => reject(new Error("DevTools WebSocket failed to open"));
  });
  let next = 0;
  const pending = new Map();
  ws.onmessage = (e) => {
    const m = JSON.parse(String(e.data));
    if (m.id && pending.has(m.id)) {
      const { resolve, reject } = pending.get(m.id);
      pending.delete(m.id);
      if (m.error) reject(new Error(m.error.message));
      else resolve(m.result);
    }
  };
  return {
    send(method, params = {}) {
      const id = ++next;
      ws.send(JSON.stringify({ id, method, params }));
      return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
    },
    close() { ws.close(); },
  };
}

async function browserSignIn(web, token) {
  const exe = findBrowser();
  if (!exe) {
    check("real browser found (Edge or Chrome; set LYNX_BROWSER)", false, "no browser found: the browser step cannot run");
    return;
  }
  const profile = mkdtempSync(join(tmpdir(), "lynx-e2e-browser-"));
  const proc = spawn(exe, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
    "--no-default-browser-check", "--disable-extensions", "--disable-sync", "--disable-background-networking", "about:blank"],
  { stdio: "ignore" });
  let client;
  try {
    let port = null;
    for (let i = 0; i < 100 && !port; i++) {
      try {
        port = readFileSync(join(profile, "DevToolsActivePort"), "utf8").split(/\r?\n/)[0];
      } catch {
        await new Promise((r) => setTimeout(r, 200));
      }
    }
    if (!port) throw new Error("the browser did not open its DevTools port");
    const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    const page = targets.find((t) => t.type === "page");
    client = await devtools(page.webSocketDebuggerUrl);
    const evaluate = async (expr) => (await client.send("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true })).result.value;
    const waitUntil = async (expr, ms = 20000) => {
      const end = Date.now() + ms;
      while (Date.now() < end) {
        try {
          if (await evaluate(expr)) return true;
        } catch {
          // navigation in progress
        }
        await new Promise((r) => setTimeout(r, 200));
      }
      return false;
    };
    const ready = (path) => `location.pathname === ${JSON.stringify(path)} && document.readyState === "complete"`;
    await client.send("Page.enable");
    await client.send("Page.navigate", { url: `${web}/` });
    check("browser: home page loads", await waitUntil(`${ready("/")} && !!document.getElementById("token")`));
    await evaluate(`document.getElementById("token").focus()`);
    await client.send("Input.insertText", { text: token });
    await evaluate(`document.querySelector('form[action="/api/session"] button[type="submit"]').click(); true`);
    check("browser: signing in with a pro token lands on /summary with data",
      await waitUntil(`${ready("/summary")} && document.body.innerText.includes("Published signals per horizon")`),
      await evaluate("location.href").catch(() => "?"));
    await client.send("Page.navigate", { url: `${web}/signals` });
    check("browser: /signals shows the published signals", await waitUntil(`${ready("/signals")} && document.querySelectorAll("li.card").length === 3`));
    check("browser: the token is not readable from page JavaScript", !(await evaluate(`document.cookie.includes(${JSON.stringify(token)})`)));
    await evaluate(`document.querySelector('form[action="/api/session/signout"] button').click(); true`);
    check("browser: sign-out goes home", await waitUntil(`${ready("/")} && !!document.getElementById("token")`));
    await client.send("Page.navigate", { url: `${web}/signals` });
    check("browser: after sign-out /signals says Not signed in", await waitUntil(`${ready("/signals")} && document.body.innerText.includes("Not signed in")`));
  } catch (e) {
    check("browser step ran", false, e?.message);
  } finally {
    client?.close();
    await closeBrowser(proc, profile);
    await removeLater(profile);
  }
}

async function main() {
  const tmp = mkdtempSync(join(tmpdir(), "lynx-e2e-"));
  const tokens = Object.fromEntries(["lite", "pro", "max"].map((t) => [t, randomBytes(32).toString("base64url")]));
  const snap = join(tmp, "latest.json");
  const hashes = join(tmp, "tokens.json");
  copyFileSync(join(REPO, "tests", "api", "fixtures", "snapshot_ok.json"), snap);
  writeFileSync(hashes, JSON.stringify(Object.fromEntries(Object.entries(tokens).map(([tier, t]) => [createHash("sha256").update(t).digest("hex"), tier]))));
  const apiPort = await freePort();
  const webPort = await freePort();
  const api = `http://127.0.0.1:${apiPort}`;
  const web = `http://127.0.0.1:${webPort}`;
  let apiProc;
  let webProc;
  const webOutput = [];
  try {
    const code = "import sys, uvicorn\nfrom api.main import create_app\n"
      + "uvicorn.run(create_app(snapshot_path=sys.argv[1], token_hashes_path=sys.argv[2], allowed_origins=[]), host='127.0.0.1', "
      + "port=int(sys.argv[3]), log_level='warning')";
    apiProc = spawn(PY, ["-c", code, snap, hashes, String(apiPort)], { cwd: REPO, env: { ...process.env, PYTHONPATH: REPO }, stdio: ["ignore", "pipe", "pipe"] });
    apiProc.stdout.on("data", (d) => webOutput.push(String(d)));
    apiProc.stderr.on("data", (d) => webOutput.push(String(d)));

    if (!process.argv.includes("--skip-build")) {
      const b = spawnSync(process.execPath, [join(WEB, "scripts", "run-next.mjs"), "build"], { cwd: WEB, stdio: "inherit" });
      check("next build", b.status === 0);
      if (b.status !== 0) return;
    }
    const nextBin = require.resolve("next/dist/bin/next");
    webProc = spawn(process.execPath, [nextBin, "start", "-H", "127.0.0.1", "-p", String(webPort)], {
      cwd: WEB,
      env: { ...process.env, LYNX_API_URL: api, NEXT_TELEMETRY_DISABLED: "1", NODE_ENV: "production" },
      stdio: ["ignore", "pipe", "pipe"],
    });
    webProc.stdout.on("data", (d) => webOutput.push(String(d)));
    webProc.stderr.on("data", (d) => webOutput.push(String(d)));

    check("API up", await waitFor(`${api}/health`));
    check("website up", await waitFor(`${web}/`));

    const disclaimer = (await (await fetch(`${api}/v1/lite/summary`, { headers: { Authorization: `Bearer ${tokens.max}` } })).json()).disclaimer;
    check("API serves the fixture", typeof disclaimer === "string" && disclaimer.length > 40);

    // headers
    const home = await fetch(`${web}/`);
    const homeHtml = await home.text();
    const csp = home.headers.get("content-security-policy") ?? "";
    check("CSP limited to self", csp.includes("default-src 'self'") && csp.includes("frame-ancestors 'none'") && !/https?:/.test(csp), csp);
    check("X-Frame-Options DENY", home.headers.get("x-frame-options") === "DENY");
    check("nosniff", home.headers.get("x-content-type-options") === "nosniff");
    check("Referrer-Policy same-origin", home.headers.get("referrer-policy") === "same-origin");
    check("no x-powered-by", home.headers.get("x-powered-by") === null);
    const nonce = /'nonce-([^']+)'/.exec(csp)?.[1];
    const scripts = [...homeHtml.matchAll(/<script\b[^>]*>/g)].map((m) => m[0]);
    check("every script carries the CSP nonce", scripts.length > 0 && scripts.every((s) => s.includes(`nonce="${nonce}"`)), `${scripts.length} scripts`);
    check("home says LYNX never places trades and has the sign-in form", homeHtml.includes("never places trades") && homeHtml.includes('action="/api/session"'));
    check("no external URL in the HTML", !/(src|href)="https?:/.test(homeHtml));

    // not signed in
    for (const p of ["/summary", "/signals", "/watchlist"]) {
      const h = await (await fetch(`${web}${p}`)).text();
      check(`${p} without a cookie shows "Not signed in"`, h.includes("Not signed in") && !h.includes("AAA"));
    }

    // Origin
    const form = (t) => new URLSearchParams({ token: t }).toString();
    const ctype = { "content-type": "application/x-www-form-urlencoded" };
    const foreign = await fetch(`${web}/api/session`, { method: "POST", redirect: "manual", headers: { ...ctype, origin: "https://evil.example" }, body: form(tokens.max) });
    check("sign-in from a foreign Origin is refused", foreign.status === 403 && !foreign.headers.get("set-cookie"));
    const noOrigin = await fetch(`${web}/api/session`, { method: "POST", redirect: "manual", headers: ctype, body: form(tokens.max) });
    check("sign-in without an Origin is refused", noOrigin.status === 403);
    const bad = await fetch(`${web}/api/session`, { method: "POST", redirect: "manual", headers: { ...ctype, origin: web }, body: form("x".repeat(43)) });
    check("a wrong token goes back to the form", bad.status === 303 && bad.headers.get("location") === "/?error=invalid" && !bad.headers.get("set-cookie"));
    const getSession = await fetch(`${web}/api/session`, { redirect: "manual" });
    check("GET on the session route is not allowed", getSession.status === 405);

    const sizes = [];
    const allHtml = [homeHtml];
    for (const tier of ["lite", "pro", "max"]) {
      const r = await fetch(`${web}/api/session`, { method: "POST", redirect: "manual", headers: { ...ctype, origin: web }, body: form(tokens[tier]) });
      const sc = r.headers.get("set-cookie") ?? "";
      const flags = sc.split(";").map((s) => s.trim().toLowerCase());
      check(`${tier}: sign-in -> /summary with an HttpOnly, SameSite=Strict, Path=/, Secure cookie`,
        r.status === 303 && r.headers.get("location") === "/summary" && ["httponly", "samesite=strict", "path=/", "secure"].every((f) => flags.includes(f)));
      const cookie = sc.split(";")[0];
      const get = async (p) => {
        const res = await fetch(`${web}${p}`, { headers: { cookie } });
        const h = await res.text();
        sizes.push(`${tier} ${p} ${res.status} ${h.length} B`);
        allHtml.push(h);                                   // raw HTML (with Next's inline payload) for the leak checks
        if (process.env.E2E_DUMP) writeFileSync(join(process.env.E2E_DUMP, `${tier}${p.replaceAll("/", "_")}.html`), h);
        return h.replace(/<script\b[^>]*>[\s\S]*?<\/script>/g, "");   // the visible markup for the content checks
      };
      const s = await get("/summary");
      check(`${tier}: summary shows counts, the stale banner with the decision date and the disclaimer`,
        s.includes("Published signals per horizon") && s.includes("These signals are stale") && s.includes("2026-09-25") && count(s, disclaimer) === 1 && !s.includes("AAA"));
      const g = await get("/signals");
      if (tier === "lite") {
        check("lite: signals says the plan does not include it and shows no data", g.includes("Your plan does not include this page.") && !g.includes("AAA") && !g.includes(disclaimer));
      } else {
        const a20 = g.indexOf("AAA, horizon 20"), b20 = g.indexOf("BBB, horizon 20"), a60 = g.indexOf("AAA, horizon 60");
        check(`${tier}: signals shows the published rows in the API's sequence, each with its disclaimer`,
          a20 > 0 && a20 < b20 && b20 < a60 && !g.includes("CCC") && !g.includes("DDD") && count(g, disclaimer) === 3 && count(g, "next session open") === 3);
      }
      const w = await get("/watchlist");
      if (tier === "max") {
        const order = ["AAA", "BBB", "CCC", "AAA", "DDD"];
        const rows = [...w.matchAll(/<th scope="row">([^<]+)<\/th>/g)].map((m) => m[1]);
        check("max: watchlist shows every row in the API's sequence with its disclaimer; no rules on unpublished rows",
          JSON.stringify(rows) === JSON.stringify(order) && count(w, disclaimer) === 5 && count(w, "not sent") === 4 && count(w, "next session open") === 3, JSON.stringify(rows));
      } else {
        check(`${tier}: watchlist says the plan does not include it and shows no data`, w.includes("Your plan does not include this page.") && !w.includes("CCC") && !w.includes(disclaimer));
      }
      const out = await fetch(`${web}/api/session/signout`, { method: "POST", redirect: "manual", headers: { origin: web, cookie } });
      check(`${tier}: sign-out clears the cookie`, out.status === 303 && (out.headers.get("set-cookie") ?? "").toLowerCase().includes("max-age=0"));
    }
    await browserSignIn(web, tokens.pro);
    const leaked = Object.values(tokens).filter((t) => allHtml.some((h) => h.includes(t)) || webOutput.some((o) => o.includes(t)));
    check("no token in any page or in the server output", leaked.length === 0);
    check("no stop, target or quantity field in any page", !allHtml.some((h) => /\b(stop|target|quantity|broker)\b/i.test(h)));
    console.log("page sizes:\n  " + sizes.join("\n  "));
  } finally {
    stop(webProc);
    stop(apiProc);
    rmSync(tmp, { recursive: true, force: true });
  }
}

main()
  .catch((e) => check("e2e script ran", false, e?.message))
  .finally(() => {
    const failed = results.filter((r) => !r.ok);
    console.log(`${results.length - failed.length}/${results.length} checks passed`);
    process.exit(failed.length || !results.length ? 1 : 0);
  });
