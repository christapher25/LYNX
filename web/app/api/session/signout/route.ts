import { handleSignOut } from "../../../../lib/session.ts";

export const dynamic = "force-dynamic";

/** Sign out: clears the session cookie. */
export async function POST(req: Request): Promise<Response> {
  return handleSignOut(req, { secure: process.env.NODE_ENV === "production" });
}
