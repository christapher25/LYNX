import { apiBaseUrl } from "../lib/api.ts";

export const dynamic = "force-dynamic";

const SIGN_IN_ERRORS: Readonly<Record<string, string>> = Object.freeze({
  invalid: "That access token was not accepted.",
  unavailable: "The LYNX API cannot check access tokens right now (auth not configured).",
  network: "The LYNX API could not be reached. Try again later.",
  not_configured: "API not configured: the LYNX API address is not set on this server.",
  bad_response: "The LYNX API gave an answer the website could not read.",
});

type Props = { searchParams: Promise<Record<string, string | string[] | undefined>> };

export default async function Home({ searchParams }: Props) {
  const raw = (await searchParams).error;
  const error = typeof raw === "string" ? SIGN_IN_ERRORS[raw] : undefined;
  const configured = apiBaseUrl() !== null;
  return (
    <>
      <h1>LYNX research signals</h1>
      <p>
        LYNX is an academic research project. It publishes weekly stock signals for the Indian market from a pre-registered model and a
        selection gate, and records them so their results can be checked later.
      </p>
      <p>
        <strong>LYNX never places trades and does not connect to any brokerage.</strong> This website only shows what the LYNX API returns:
        a summary, the published signals and a watchlist, depending on your plan. It is not investment advice.
      </p>
      <h2>Sign in</h2>
      {!configured ? (
        <p className="message" data-state="not_configured">API not configured: the LYNX API address is not set on this server.</p>
      ) : null}
      {error ? (
        <p className="message" role="alert" data-state="sign-in-error">{error}</p>
      ) : null}
      <form method="post" action="/api/session">
        <div className="field">
          <label htmlFor="token">Access token</label>
          <input id="token" name="token" type="password" autoComplete="off" required maxLength={512} />
        </div>
        <button type="submit">Sign in</button>
      </form>
    </>
  );
}
