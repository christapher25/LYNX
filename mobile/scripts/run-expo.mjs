// Runs the local `expo` CLI with telemetry off (works the same on Windows and POSIX; no extra dependency).
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const expoBin = require.resolve("expo/bin/cli");
const r = spawnSync(process.execPath, [expoBin, ...process.argv.slice(2)], {
  stdio: "inherit",
  env: { ...process.env, EXPO_NO_TELEMETRY: "1" },
});
process.exit(r.status ?? 1);
