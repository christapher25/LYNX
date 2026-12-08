// The LYNX API address typed on the sign-in screen. https:// always. http:// only in a development build, and only for this computer
// (127.0.0.1, localhost) or the Android emulator's alias for it (10.0.2.2). A refused address is never "fixed up".

export type AddressReason = "empty" | "not_url" | "scheme" | "http_release" | "http_host" | "extra_parts" | "too_long";
export type AddressCheck = { ok: true; base: string } | { ok: false; reason: AddressReason };

const MAX_ADDRESS = 512;
const LOCAL_HOSTS: ReadonlySet<string> = new Set(["127.0.0.1", "localhost", "10.0.2.2"]);

export function checkAddress(raw: unknown, dev: boolean): AddressCheck {
  if (typeof raw !== "string" || !raw.trim()) return { ok: false, reason: "empty" };
  const text = raw.trim();
  if (text.length > MAX_ADDRESS) return { ok: false, reason: "too_long" };
  let url: URL;
  try {
    url = new URL(text);
  } catch {
    return { ok: false, reason: "not_url" };
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return { ok: false, reason: "scheme" };
  if (!url.hostname) return { ok: false, reason: "not_url" };
  if (url.username || url.password || url.search || url.hash || text.includes("?") || text.includes("#")) {
    return { ok: false, reason: "extra_parts" };
  }
  if (url.protocol === "http:") {
    if (!LOCAL_HOSTS.has(url.hostname)) return { ok: false, reason: "http_host" };
    if (!dev) return { ok: false, reason: "http_release" };
  }
  return { ok: true, base: `${url.origin}${url.pathname}`.replace(/\/+$/, "") };
}
