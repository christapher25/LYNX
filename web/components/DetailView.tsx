import { type ListName, detailOf, detailQuery } from "../lib/detail.ts";
import type { PageModel } from "../lib/views.ts";
import Message from "./Message.tsx";
import StaleBanner from "./StaleBanner.tsx";

type Props = { list: ListName; model: PageModel | null; params: Record<string, string | string[] | undefined> };

/** One row in full, or why it cannot be shown. The values of the address are never echoed. */
export default function DetailView({ list, model, params }: Props) {
  const back = <p><a className="action" href={`/${list}`}>Back to the {list}</a></p>;
  const query = detailQuery(params);
  const detail = model && query ? detailOf(model, query) : null;
  if (model?.kind === "message") {
    return (
      <>
        <h1>Details</h1>
        <Message model={model} />
        {back}
      </>
    );
  }
  if (!detail || (model?.kind !== "signals" && model?.kind !== "watchlist")) {
    return (
      <>
        <h1>Details</h1>
        <p className="message" role="alert" data-state="no-row">This row is not in the current answer.</p>
        {back}
      </>
    );
  }
  return (
    <>
      <h1>{detail.symbol}</h1>
      <StaleBanner stale={model.view.stale} decisionDate={model.view.decisionDate} />
      <article className="card">
        <p>{detail.publishedText}</p>
        {detail.note ? <p>{detail.note}</p> : null}
        <dl>
          {detail.fields.map(([label, value]) => (
            <div className="pair" key={label}>
              <dt>{label}</dt>
              <dd>{value}</dd>
            </div>
          ))}
        </dl>
        <p className="disclaimer">{detail.disclaimer}</p>
      </article>
      {back}
    </>
  );
}
