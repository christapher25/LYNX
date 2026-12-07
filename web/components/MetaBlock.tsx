import type { FullMeta, Meta } from "../lib/views.ts";

/** Snapshot metadata exactly as the API sent it. */
export default function MetaBlock({ meta }: { meta: Meta | FullMeta }) {
  const full = "modelVersion" in meta ? meta : null;
  return (
    <dl className="meta">
      <dt>Decision date</dt>
      <dd>{meta.decisionDate}</dd>
      <dt>Generated (UTC)</dt>
      <dd>{meta.generatedAtUtc}</dd>
      {full ? (
        <>
          <dt>Model version</dt>
          <dd>{full.modelVersion}</dd>
          <dt>Selection gate</dt>
          <dd>q {full.gate.q}, cap {full.gate.cap}, arm {full.gate.arm}</dd>
          <dt>Source</dt>
          <dd>{full.source}</dd>
        </>
      ) : null}
    </dl>
  );
}
