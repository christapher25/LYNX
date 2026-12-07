import { apiBaseUrl } from "../../../lib/api.ts";
import { handleSignIn } from "../../../lib/session.ts";

export const dynamic = "force-dynamic";

/** Sign in: the token from the form is checked against the API and kept only in an HttpOnly cookie. */
export async function POST(req: Request): Promise<Response> {
  return handleSignIn(req, { baseUrl: apiBaseUrl(), secure: process.env.NODE_ENV === "production" });
}
