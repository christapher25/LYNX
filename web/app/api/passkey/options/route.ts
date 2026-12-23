import { apiBaseUrl } from "../../../../lib/api.ts";
import { handlePasskeyOptions } from "../../../../lib/passkey-server.ts";
import { behindProxy, createSigninLimiter, visitorAddress } from "../../../../lib/visitor.ts";

export const dynamic = "force-dynamic";

const limiter = createSigninLimiter();

export async function POST(req: Request): Promise<Response> {
  return handlePasskeyOptions(req, {
    baseUrl: apiBaseUrl(), secure: process.env.NODE_ENV === "production", visitor: visitorAddress(req.headers, behindProxy()), limiter,
  });
}
