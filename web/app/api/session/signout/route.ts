import { apiBaseUrl } from "../../../../lib/api.ts";
import { COOKIE, REFRESH_COOKIE, signOutEverywhere, tokenFromCookie } from "../../../../lib/session.ts";
import { behindProxy, createSigninLimiter, visitorAddress } from "../../../../lib/visitor.ts";

export const dynamic = "force-dynamic";

const limiter = createSigninLimiter();

/** Sign out: ends the session at the API and clears the cookies. */
export async function POST(req: Request): Promise<Response> {
  const cookie = (name: string) => tokenFromCookie(new RegExp(`(?:^|;\\s*)${name}=([^;]*)`).exec(req.headers.get("cookie") ?? "")?.[1]);
  return signOutEverywhere(req, {
    baseUrl: apiBaseUrl(), secure: process.env.NODE_ENV === "production", token: cookie(COOKIE), refreshToken: cookie(REFRESH_COOKIE),
    visitor: visitorAddress(req.headers, behindProxy()), limiter,
  });
}
