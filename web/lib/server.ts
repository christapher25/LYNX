// Server-only glue between Next and the plain modules: read the HttpOnly cookie, call the page's endpoint, build the page model.
import { cookies, headers } from "next/headers";

import { ENDPOINTS, apiBaseUrl, callApi } from "./api.ts";
import { COOKIE, tokenFromCookie } from "./session.ts";
import { type PageModel, type PageName, pageModel } from "./views.ts";
import { behindProxy, visitorAddress } from "./visitor.ts";

export async function loadPage(page: PageName): Promise<PageModel> {
  const token = tokenFromCookie((await cookies()).get(COOKIE)?.value);
  const visitor = visitorAddress(await headers(), behindProxy());
  return pageModel(page, await callApi(ENDPOINTS[page], token, { baseUrl: apiBaseUrl(), visitor }));
}
