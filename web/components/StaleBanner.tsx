/** Shown when the API marks the snapshot stale (older than its staleness limit). */
export default function StaleBanner({ stale, decisionDate }: { stale: boolean; decisionDate: string }) {
  if (!stale) return null;
  return (
    <p className="banner" role="status" data-state="stale">
      These signals are stale: they are from the decision date {decisionDate} and have not been updated since.
    </p>
  );
}
