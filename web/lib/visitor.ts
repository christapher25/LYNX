// Who is visiting, for rate limits only (never logged, never stored beyond the current window). Next gives a route no socket address, and
// a browser can send any X-Forwarded-For it likes. So the header is read only when the operator says a proxy is in front and replaces it
// (LYNX_WEB_BEHIND_PROXY=1, server-only). Without that, as in development, no address is known: all visitors share one allowance and the
// API is told nothing, so it counts the web server itself.
import { isIP } from "node:net";

export function behindProxy(): boolean {
  return process.env.LYNX_WEB_BEHIND_PROXY === "1";
}

/** The one address the proxy named, or undefined (no proxy, a list, a second header, a port, a zone, anything else). */
export function visitorAddress(headers: Headers, proxied: boolean): string | undefined {
  if (!proxied) return undefined;
  const value = headers.get("x-forwarded-for");          // several headers arrive joined by ", " and then are not an address
  return value && !value.includes("%") && isIP(value) ? value : undefined;
}

/** The eight 16-bit groups of an IPv6 address that isIP accepted. */
function groups(address: string): number[] {
  const dotted = /^(.*:)(\d+)\.(\d+)\.(\d+)\.(\d+)$/.exec(address);
  const text = dotted
    ? `${dotted[1]}${((+dotted[2]! << 8) | +dotted[3]!).toString(16)}:${((+dotted[4]! << 8) | +dotted[5]!).toString(16)}`
    : address;
  const [head, tail] = text.split("::") as [string, string?];
  const parse = (part: string) => (part ? part.split(":").map((g) => parseInt(g, 16)) : []);
  const a = parse(head);
  if (tail === undefined) return a;
  const b = parse(tail);
  return [...a, ...Array<number>(8 - a.length - b.length).fill(0), ...b];
}

/** What is counted: an IPv4 address; for IPv6 its /64, because one subscriber usually holds a whole /64 and could rotate within it. */
export function visitorBucket(address: string | undefined): string {
  if (!address) return "direct";
  if (isIP(address) !== 6) return address;
  const g = groups(address);
  if (g.slice(0, 5).every((x) => x === 0) && g[5] === 0xffff) return `${g[6]! >> 8}.${g[6]! & 255}.${g[7]! >> 8}.${g[7]! & 255}`;
  return `${g[0]!.toString(16)}:${g[1]!.toString(16)}:${g[2]!.toString(16)}:${g[3]!.toString(16)}::/64`;
}

/** A fixed window per visitor in this process's memory (one web server). The number of visitors remembered is bounded: the oldest goes. */
export function createSigninLimiter({ cap = 10, windowMs = 60_000, maxKeys = 10_000, clock = Date.now } = {}) {
  const seen = new Map<string, { window: number; count: number }>();
  return {
    allow(key: string): boolean {
      const window = Math.floor(clock() / windowMs);
      let entry = seen.get(key);
      if (!entry || entry.window !== window) {
        if (!entry && seen.size >= maxKeys) seen.delete(seen.keys().next().value!);
        entry = { window, count: 0 };
        seen.set(key, entry);
      }
      entry.count += 1;
      return entry.count <= cap;
    },
    size: () => seen.size,
  };
}
export type SigninLimiter = ReturnType<typeof createSigninLimiter>;
