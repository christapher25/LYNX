import Message from "../../components/Message.tsx";
import MetaBlock from "../../components/MetaBlock.tsx";
import StaleBanner from "../../components/StaleBanner.tsx";
import { loadPage } from "../../lib/server.ts";

export const dynamic = "force-dynamic";
export const metadata = { title: "Summary - LYNX" };

export default async function SummaryPage() {
  const model = await loadPage("summary");
  return (
    <>
      <h1>Summary</h1>
      {model.kind !== "summary" ? (
        model.kind === "message" ? <Message model={model} /> : null
      ) : (
        <SummaryBody view={model.view} />
      )}
    </>
  );
}

function SummaryBody({ view }: { view: import("../../lib/views.ts").SummaryView }) {
  return (
    <>
      <StaleBanner stale={view.stale} decisionDate={view.decisionDate} />
      <MetaBlock meta={view} />
      <h2>Published signals per horizon</h2>
      {view.noneText ? <p data-state="none-published">{view.noneText}</p> : null}
      <table>
        <thead>
          <tr>
            <th scope="col">Horizon (sessions)</th>
            <th scope="col">Published signals</th>
          </tr>
        </thead>
        <tbody>
          {view.counts.map(([h, n]) => (
            <tr key={h}>
              <th scope="row">{h}</th>
              <td>{n}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="disclaimer">{view.disclaimer}</p>
    </>
  );
}
