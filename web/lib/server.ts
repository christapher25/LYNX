// Server-only glue between Next and the plain modules: read the HttpOnly cookie, call the page's endpoint, build the page model.
import { cookies } from "next/headers";

import { ENDPOINTS, apiBaseUrl, callApi } from "./api.ts";
import { COOKIE, tokenFromCookie } from "./session.ts";
import { type PageModel, type PageName, pageModel, settingsModel } from "./views.ts";

export async function loadPage(page: PageName): Promise<PageModel> {
  const token = tokenFromCookie((await cookies()).get(COOKIE)?.value);
  return pageModel(page, await callApi(ENDPOINTS[page], token, { baseUrl: apiBaseUrl() }));
}

export async function loadSettings(): Promise<PageModel> {
  const token = tokenFromCookie((await cookies()).get(COOKIE)?.value);
  const opts = { baseUrl: apiBaseUrl() };
  const [me, summary] = await Promise.all([callApi(ENDPOINTS.settings, token, opts), callApi(ENDPOINTS.summary, token, opts)]);
  return settingsModel(me, summary);
}
