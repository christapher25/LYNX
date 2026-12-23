import { detailHref } from "../lib/detail.ts";
import type { WatchRowView } from "../lib/views.ts";

/** Every watchlist row in the API's sequence. Entry and exit rules appear only when the API sent them; each row's disclaimer is shown in
 * full on the line below it. */
export default function WatchlistTable({ rows }: { rows: WatchRowView[] }) {
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label="Watchlist table">
      <table>
        <caption>Watchlist rows as sent by the LYNX API</caption>
        <thead>
          <tr>
            <th scope="col">Symbol</th>
            <th scope="col">Horizon</th>
            <th scope="col">Rank</th>
            <th scope="col">Percentile</th>
            <th scope="col">Published</th>
            <th scope="col">Entry rule</th>
            <th scope="col">Exit rule</th>
          </tr>
        </thead>
        {rows.map((row, i) => (
          <tbody key={`${row.symbol}-${row.horizon}-${i}`}>
            <tr>
              <th scope="row"><Symbol row={row} /></th>
              <td>{row.horizon}</td>
              <td>{row.rank}</td>
              <td>{row.percentile}</td>
              <td>{row.published ? "yes" : "no"}</td>
              <td>{row.entryRule ?? "not sent"}</td>
              <td>{row.exitRule ?? "not sent"}</td>
            </tr>
            <tr>
              <td className="disclaimer" colSpan={7}>{row.disclaimer}</td>
            </tr>
          </tbody>
        ))}
      </table>
    </div>
  );
}

function Symbol({ row }: { row: WatchRowView }) {
  const href = detailHref("watchlist", row.symbol, row.horizon);
  if (!href) return row.symbol;
  return <a href={href}>{row.symbol}<span className="sr-only">{`, horizon ${row.horizon} sessions, details`}</span></a>;
}
