Task: N1
Role: DEV-B
Branch: n1/constituents (from main 2f2124b, no commits yet)
Head SHA: 2f2124b
Result: PLANNING
Date: 2026-12-16

# N1 base-snapshot question (brief item 6): first findings
What I did: two plain GETs (2 s apart, no redirects followed, nothing saved) to the approved host nsearchives.nseindia.com.
- https://nsearchives.nseindia.com/content/indices/ind_nifty50list.csv: 200, text/csv, 3,344 bytes, columns Company Name, Industry, Symbol, Series, ISIN Code.
- https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv: 200, 32,711 bytes, same columns.
So an approved host serves the CURRENT list of each index (no dates, no history). I have NOT found a dated 2015 member list per index on an approved host, and I did not probe further (no crawling before LEAD answers).

Consequence and proposal: a dated 2015 base snapshot may not exist on the approved hosts. An equivalent route, if the change history is complete: base(2015) = TODAY's official list (above) with every announced change from 2015 to today applied in reverse. It needs (a) one list per index today (available), (b) a COMPLETE set of dated add/remove announcements for the 7 indices from 2015 on approved hosts (not yet located: the index-change notices I know of are press releases and circulars; whether nsearchives.nseindia.com or www.nseindia.com/.in lists them by date is what the discovery script must find), and (c) the same verifier (exact official count on every session) which then proves or disproves completeness: any missed change shows as a failing date, listed, never patched.
Questions for LEAD / owner:
1. Is the reverse reconstruction from today's list acceptable instead of a 2015 snapshot? (It keeps the owner's rule that failing dates are listed and never patched.)
2. If the change notices exist only on niftyindices.com (not approved), say so to the owner: I will list the needed document URLs, not fetch them.
3. Discovery needs the host nsearchives.nseindia.com in its own allowlist (R26d's ALLOWED_HOSTS has only www.nseindia.com/.in, and its certificate check covers .in only). I will keep a separate constant in the N1 module (exact-match, https only, no cross-host redirects, certificate organisation check as R26d does) and import R26d's session and _http_get helpers rather than copy them. Tell me if you prefer R26d's constants widened (that file is DEV-A's/shared, not in N1's allowed paths).
Next (this cycle I stop at the probe): schema + reconstruction + verifier with synthetic tests first (no network), then discovery on a SHORT range once you confirm the approach.
