# P-CHARTS: website charts over the snapshot API (product row 4)

Status: QUEUED for DEV-A after P-ENROL (it needs P-EXPORT merged). Branch `app/web-charts` from main.

Authority:
- v6 architecture (web client: Next.js plus TradingView Lightweight Charts);
- APP-2 (the first web slice, merged);
- SNAPSHOT_CONTRACT v2;
- PRODUCT_TRACK_HANDOVER.md row 4.

## Scope

1. A signals page reading ONLY the API: the v2 snapshot endpoint plus any price-series endpoint the API already offers. If no price-series endpoint exists, STOP and write a NOTE: adding one is an API change LEAD must brief, not a web-side workaround.
2. Per signal:
   - symbol, horizon, percentile, rank, published flag;
   - entry rule and exit rule text exactly as served;
   - the disclaimer exactly as served;
   - the `stale` banner when the server marks the snapshot stale.
3. A chart with Lightweight Charts. Pin the exact version: it is an npm package, so if it is not yet in package.json, the version goes to the owner as a new-package item before you add it.
   - Plot the price series and mark the decision date.
   - Never draw a stop or a target: the contract has none.
4. **Tiers:** show only what the API returns for the user's tier. Never filter on the client.

## Tests

- Component tests on the three v2 fixtures.
- A 503 from the API shows "no valid snapshot", not an empty table.
- The disclaimer is always shown.
- No stop or target UI element exists.
- The stale banner appears.

## Allowed paths

`web/**` only.

If package.json does not already list `lightweight-charts`, write a NOTE first: new npm packages go to the owner.
