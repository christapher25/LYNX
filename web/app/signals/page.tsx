import Message from "../../components/Message.tsx";
import MetaBlock from "../../components/MetaBlock.tsx";
import SignalCard from "../../components/SignalCard.tsx";
import StaleBanner from "../../components/StaleBanner.tsx";
import { loadPage } from "../../lib/server.ts";

export const dynamic = "force-dynamic";
export const metadata = { title: "Signals - LYNX" };

export default async function SignalsPage() {
  const model = await loadPage("signals");
  if (model.kind !== "signals") {
    return (
      <>
        <h1>Signals</h1>
        {model.kind === "message" ? <Message model={model} /> : null}
      </>
    );
  }
  const view = model.view;
  return (
    <>
      <h1>Signals</h1>
      <StaleBanner stale={view.stale} decisionDate={view.decisionDate} />
      <MetaBlock meta={view} />
      <h2>Published signals</h2>
      {view.emptyText ? (
        <p data-state="none-published">{view.emptyText}</p>
      ) : (
        <ul className="cards">
          {view.signals.map((s, i) => (
            <SignalCard key={`${s.symbol}-${s.horizon}-${i}`} signal={s} />
          ))}
        </ul>
      )}
    </>
  );
}
