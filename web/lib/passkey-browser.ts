// The only code that runs in the visitor's browser: the browser's own WebAuthn calls, and posts to this site's own two passkey routes.
// No token passes through here: the server keeps them in HttpOnly cookies.

export function fromB64url(s: string): Uint8Array<ArrayBuffer> {
  const bin = atob(s.replace(/-/g, "+").replace(/_/g, "/"));
  const out = new Uint8Array(new ArrayBuffer(bin.length));
  for (let i = 0; i < bin.length; i += 1) out[i] = bin.charCodeAt(i);
  return out;
}

export function toB64url(data: ArrayBuffer | Uint8Array): string {
  let bin = "";
  for (const b of new Uint8Array(data)) bin += String.fromCharCode(b);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

type Options = Record<string, any>;
export type Credentials = { create(o: any): Promise<any>; get(o: any): Promise<any> };

const ids = (list: Options[] | undefined) => list?.map((c) => ({ ...c, id: fromB64url(c.id) }));

function answer(c: any, parts: string[]): Record<string, unknown> & { response: Record<string, string> } {
  const response: Record<string, string> = {};
  for (const name of parts) if (c.response[name]) response[name] = toB64url(c.response[name]);
  return { id: c.id, rawId: toB64url(c.rawId), type: c.type, clientExtensionResults: c.getClientExtensionResults(), response };
}

export async function createPasskey(o: Options, credentials: Credentials) {
  const made = await credentials.create({ publicKey: {
    ...o, challenge: fromB64url(o.challenge), user: { ...o.user, id: fromB64url(o.user.id) }, excludeCredentials: ids(o.excludeCredentials),
  } });
  return answer(made, ["clientDataJSON", "attestationObject"]);
}

export async function getPasskey(o: Options, credentials: Credentials) {
  const got = await credentials.get({ publicKey: { ...o, challenge: fromB64url(o.challenge), allowCredentials: ids(o.allowCredentials) } });
  return answer(got, ["clientDataJSON", "authenticatorData", "signature", "userHandle"]);
}

/** POST to this site. The answer's status and JSON; never a token. */
export async function postJson(path: "/api/passkey/options" | "/api/passkey/verify", body: unknown): Promise<{ ok: boolean; status: number; body: any }> {
  try {
    const res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return { ok: res.ok, status: res.status, body: await res.json() };
  } catch {
    return { ok: false, status: 0, body: null };
  }
}
