"use client";

// The one component that runs in the browser: passkeys need it. It holds no token.
import { type FormEvent, useState } from "react";

import { createPasskey, getPasskey, postJson } from "../lib/passkey-browser.ts";

const SAID: Record<string, string> = {
  invalid: "That did not work. Check the code or choose another passkey.",
  rate_limited: "Too many tries. Wait a minute.",
  unavailable: "Sign-in is not available on the server.",
  not_configured: "API not configured on this server.",
};

export default function PasskeyForm() {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  async function run(flow: "login" | "enrol", extra: { code?: string; device_label?: string }) {
    if (!window.PublicKeyCredential) return setNote("This browser has no passkey support.");
    setBusy(true);
    setNote("");
    try {
      const options = await postJson("/api/passkey/options", { flow, code: extra.code });
      if (!options.ok) return setNote(SAID[options.body?.error] ?? "The server could not be reached.");
      const make = flow === "login" ? getPasskey : createPasskey;
      const credential = await make(options.body, navigator.credentials);
      const done = await postJson("/api/passkey/verify", { flow, credential, device_label: extra.device_label });
      if (!done.ok) return setNote(SAID[done.body?.error] ?? "The server could not be reached.");
      window.location.assign("/summary");
    } catch {
      setNote("The passkey step was cancelled or failed.");
    } finally {
      setBusy(false);
    }
  }

  function enrol(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    void run("enrol", { code: String(form.get("code")), device_label: String(form.get("device_label")) });
  }

  return (
    <>
      <p><button type="button" disabled={busy} onClick={() => void run("login", {})}>Sign in with a passkey</button></p>
      <details>
        <summary>First time: set up a passkey with an enrolment code</summary>
        <form onSubmit={enrol}>
          <div className="field">
            <label htmlFor="code">Enrolment code</label>
            <input id="code" name="code" autoComplete="off" required maxLength={128} />
          </div>
          <div className="field">
            <label htmlFor="device_label">Name for this device</label>
            <input id="device_label" name="device_label" required maxLength={200} />
          </div>
          <button type="submit" disabled={busy}>Set up passkey</button>
        </form>
      </details>
      {note ? <p className="message" role="alert">{note}</p> : null}
    </>
  );
}
