import type { PageModel } from "../lib/views.ts";

type MessageModel = Extract<PageModel, { kind: "message" }>;

/** One state (not signed in, 401, 403, 503, network, not configured, unusable answer): its own text and no data. */
export default function Message({ model }: { model: MessageModel }) {
  return (
    <section className="message" role={model.key === "signed_out" ? undefined : "alert"} aria-labelledby="message-title" data-state={model.key}>
      <h2 id="message-title">{model.title}</h2>
      <p>{model.text}</p>
      {model.key === "unauthorized" ? (
        <form method="post" action="/api/session/signout">
          <button type="submit">Sign out</button>
        </form>
      ) : null}
      {model.key === "signed_out" ? <p><a href="/">Go to sign-in</a></p> : null}
    </section>
  );
}
