// Sign-in and sign-out. The address and token typed on the sign-in screen are checked (the token once, with GET /v1/lite/summary) and
// kept only in the secure store passed in (expo-secure-store in the app, see lib/secureStore.ts; a fake in the tests). Sign-out deletes
// them. Nothing here logs, and no result or text carries the token.
import { type AddressReason, checkAddress } from "./address.ts";
import { ENDPOINTS, callApi } from "./client.ts";
import { own } from "./views.ts";

export const SESSION_KEY = "lynx_session";
const MAX_TOKEN = 512;
const TOKEN_RE = /^[\x21-\x7e]+$/;          // printable ASCII, no spaces or control characters

export type SecureStoreLike = {
  getItemAsync(key: string): Promise<string | null>;
  setItemAsync(key: string, value: string): Promise<void>;
  deleteItemAsync(key: string): Promise<void>;
};

export type Session = { address: string; token: string };
export type SignInError = "address" | "invalid" | "unavailable" | "network" | "bad_response" | "storage" | "rate_limited" | "try_again";
export type SignInResult = { ok: true; session: Session } | { ok: false; error: SignInError; text: string };
export type SignInDeps = { store: SecureStoreLike; dev: boolean; fetchImpl?: typeof fetch };

const ADDRESS_TEXT: Readonly<Record<AddressReason, string>> = Object.freeze({
  empty: "Enter the LYNX API address.",
  not_url: "That is not a web address.",
  scheme: "The address must start with https://.",
  http_release: "The address must start with https://.",
  http_host: "http:// is allowed only for 127.0.0.1, localhost or 10.0.2.2 in a development build; use https://.",
  extra_parts: "The address must not contain a user name, password, query or fragment.",
  too_long: "That address is too long.",
});

const ERROR_TEXT: Readonly<Record<string, string>> = Object.freeze({
  invalid: "That access token was not accepted.",
  unavailable: "The LYNX API cannot check access tokens right now (auth not configured).",
  network: "The LYNX API could not be reached. Check the address and the connection.",
  bad_response: "The LYNX API gave an answer the app could not read.",
  storage: "The access token could not be saved in this device's secure storage.",
  rate_limited: "Too many requests. Wait a moment, then sign in again.",
  try_again: "The LYNX API could not answer. Try again.",
});

function fail(error: Exclude<SignInError, "address">): SignInResult {
  return { ok: false, error, text: own(ERROR_TEXT, error) ?? "" };
}

export function validToken(t: unknown): t is string {
  return typeof t === "string" && t.length > 0 && t.length <= MAX_TOKEN && TOKEN_RE.test(t);
}

export async function signIn(addressRaw: unknown, tokenRaw: unknown, deps: SignInDeps): Promise<SignInResult> {
  const addr = checkAddress(addressRaw, deps.dev);
  if (!addr.ok) return { ok: false, error: "address", text: ADDRESS_TEXT[addr.reason] };
  const token = typeof tokenRaw === "string" ? tokenRaw.trim() : tokenRaw;
  if (!validToken(token)) return fail("invalid");
  const state = await callApi(ENDPOINTS.summary, token, addr.base, deps.fetchImpl);
  switch (state.kind) {
    case "ok":
      break;
    case "unavailable":
      // the API checks the token before the snapshot: "no valid snapshot" means the token was accepted
      if (state.detail !== "no valid snapshot") return fail("unavailable");
      break;
    case "unauthorized":
    case "forbidden":
      return fail("invalid");
    case "network":
      return fail("network");
    case "rate_limited":
    case "try_again":
      return fail(state.kind);
    default:
      return fail("bad_response");
  }
  const session: Session = { address: addr.base, token };
  try {
    await deps.store.setItemAsync(SESSION_KEY, JSON.stringify(session));
  } catch {
    return fail("storage");
  }
  return { ok: true, session };
}

/** The stored session, or null. A stored value that is unusable (or no longer allowed in this build) is deleted. */
export async function loadSession(store: SecureStoreLike, dev: boolean): Promise<Session | null> {
  let raw: string | null;
  try {
    raw = await store.getItemAsync(SESSION_KEY);
  } catch {
    return null;
  }
  if (raw === null) return null;
  try {
    const v: unknown = JSON.parse(raw);
    if (v && typeof v === "object" && !Array.isArray(v)) {
      const { address, token } = v as { address?: unknown; token?: unknown };
      const addr = checkAddress(address, dev);
      if (addr.ok && validToken(token)) return { address: addr.base, token };
    }
  } catch {
    // unusable: deleted below
  }
  await signOut(store);
  return null;
}

/** Deletes the stored session. False when the store could not delete it (the app still forgets it in memory). */
export async function signOut(store: SecureStoreLike): Promise<boolean> {
  try {
    await store.deleteItemAsync(SESSION_KEY);
    return true;
  } catch {
    return false;
  }
}
