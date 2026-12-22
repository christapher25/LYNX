import type { SignalView } from "../lib/views.ts";

/** One published signal as the API sent it, with its own disclaimer in full. */
export default function SignalCard({ signal }: { signal: SignalView }) {
  return (
    <li className="card">
      <article aria-label={`${signal.symbol}, horizon ${signal.horizon}`}>
        <h3>{signal.symbol}</h3>
        <dl>
          <dt>Horizon (sessions)</dt>
          <dd>{signal.horizon}</dd>
          <dt>Rank in horizon</dt>
          <dd>{signal.rank}</dd>
          <dt>Percentile</dt>
          <dd>{signal.percentile}</dd>
          <dt>Published</dt>
          <dd>{signal.published ? "yes" : "no"}</dd>
          <dt>Entry rule</dt>
          <dd>{signal.entryRule}</dd>
          <dt>Exit rule</dt>
          <dd>{signal.exitRule}</dd>
        </dl>
        <p className="disclaimer">{signal.disclaimer}</p>
      </article>
    </li>
  );
}
