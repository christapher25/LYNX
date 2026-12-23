import { apiBaseUrl } from "../../../../lib/api.ts";
import { COOKIE, signOutEverywhere, tokenFromCookie } from "../../../../lib/session.ts";

export const dynamic = "force-dynamic";

/** Sign out: ends the session at the API and clears the cookies. */
export async function POST(req: Request): Promise<Response> {
  const pair = new RegExp(`(?:^|;\\s*)${COOKIE}=([^;]*)`).exec(req.headers.get("cookie") ?? "");
  return signOutEverywhere(req, { secure: process.env.NODE_ENV === "production", baseUrl: apiBaseUrl(), token: tokenFromCookie(pair?.[1]) });
}
