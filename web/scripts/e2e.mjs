// End-to-end check of the website against the real LYNX API (APP-2).
//   node scripts/e2e.mjs [--skip-build]          (LYNX_PYTHON = the Python with the API's packages; default "python")
// 1. temporary dir: the ok snapshot fixture and a token-hash file for three new random tokens (lite, pro, max); nothing under data\.
// 2. the API (api.main.create_app on those two files) with uvicorn on 127.0.0.1; `next build`, then `next start` on 127.0.0.1.
// 3. sign in per tier through the form route, then fetch each page's HTML and check what it shows; headers, Origin refusal, sign-out.
// 4. both processes are stopped (process tree) whatever happens. Exit 0 only when every check passed.
import { spawn, spawnSync } from "node:child_process";
import { createHash, randomBytes } from "node:crypto";
import { copyFileSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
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
    check("Referrer-Policy no-referrer", home.headers.get("referrer-policy") === "no-referrer");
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
