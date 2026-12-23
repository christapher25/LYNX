import Message from "../../components/Message.tsx";
import MetaBlock from "../../components/MetaBlock.tsx";
import StaleBanner from "../../components/StaleBanner.tsx";
import WatchlistTable from "../../components/WatchlistTable.tsx";
import { loadPage } from "../../lib/server.ts";

export const dynamic = "force-dynamic";
export const metadata = { title: "Watchlist - LYNX" };

export default async function WatchlistPage() {
  const model = await loadPage("watchlist");
  if (model.kind !== "watchlist") {
    return (
      <>
        <h1>Watchlist</h1>
        {model.kind === "message" ? <Message model={model} /> : null}
      </>
    );
  }
  const view = model.view;
  return (
    <>
      <h1>Watchlist</h1>
      <StaleBanner stale={view.stale} decisionDate={view.decisionDate} />
      <MetaBlock meta={view} />
      <h2>All rows</h2>
      {view.emptyText ? <p data-state="none-published">{view.emptyText}</p> : null}
      {view.rows.length ? <WatchlistTable rows={view.rows} /> : null}
    </>
  );
}
