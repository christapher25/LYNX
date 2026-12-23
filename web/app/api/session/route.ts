import { apiBaseUrl } from "../../../lib/api.ts";
import { handleSignIn } from "../../../lib/session.ts";
import { behindProxy, createSigninLimiter, visitorAddress } from "../../../lib/visitor.ts";

export const dynamic = "force-dynamic";

const limiter = createSigninLimiter();

/** Sign in: the token from the form is checked against the API and kept only in an HttpOnly cookie. */
export async function POST(req: Request): Promise<Response> {
  return handleSignIn(req, {
    baseUrl: apiBaseUrl(), secure: process.env.NODE_ENV === "production", visitor: visitorAddress(req.headers, behindProxy()), limiter,
  });
}
