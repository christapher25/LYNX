Task: N1 · Role: DEV-B · Date: 2026-12-16 · Status: discovery probe, nothing saved, ~12 GETs, 3 s apart, all on approved hosts via R26d's session and _http_get

# What the approved hosts offer for index-change history

1. Official lists today: https://nsearchives.nseindia.com/content/indices/ind_<index>list.csv (200, CSV, Company Name, Industry, Symbol, Series, ISIN Code). Nifty 50 and Nifty 500 confirmed; the other five not yet fetched. These are the "today" end of the reverse reconstruction.
2. Circular index: https://www.nseindia.in/api/circulars?fromDate=DD-MM-YYYY&toDate=DD-MM-YYYY (camelCase params; the snake_case from_date/to_date are IGNORED and return the latest ~176 rows). Rows: cirDate, circDepartment, sub (subject), circFilelink, circFilename. Nov 2026 returns 535 rows. Works through R26d's session unchanged.
3. Documents: the circFilelink points at **nsearchives.nseindia.in**, which is NOT in LEAD's N1_ALLOWED_HOSTS. The same file on https://nsearchives.nseindia.com/content/circulars/<name>.pdf returns the PDF (153 KB, %PDF-1.7), so the approved .com host serves it; rewrite the link host, do not fetch .in. (Note: R26d's cert check covers only www.nseindia.in; the N1 module needs its own, per your answer 3.)
4. **Coverage is the problem.** Scanning the subjects of four sample months for index-change wording:
   - 2016-03: 286 circulars, 0 hits; 2020-03: 366, 2 hits ("Change in the Constituents of Indices", dept Futures & Options, 2020-03-13 and 2020-03-16); 2025-09: 714, 0; 2026-03: 558, 0.
   - So the circular feed carries index changes only occasionally (F&O notices about the F&O-eligible indices), not the periodic Nifty 50/100/200/500/Midcap/Smallcap reconstitutions. Those are published by NSE Indices Ltd as press releases and "Replacement" notices on **niftyindices.com** (not approved). I did not fetch it.
5. The press-release API variants I tried on www.nseindia.in (/api/press-release?..., /api/latest-circular) answer {"error":true,"status":500}; no usable press-release feed found on approved hosts yet.

# Consequence
With only approved hosts the change history will be incomplete: the verifier will list many failing (index, date) pairs for every index except possibly Nifty 50 via F&O notices, and by your rule that result stands (nothing patched). The R-GAT would then ship with three edge types unless the owner approves niftyindices.com for N1.

# Documents on niftyindices.com the owner would need to approve (not fetched; URLs not enumerated beyond the pattern I know)
- Periodic reconstitution press releases, semi-annual (March and September) for Nifty 50, Next 50, 100, 200, 500, Midcap 150, Smallcap 250: they list each add and remove with effective date.
- Ad-hoc replacement notices (corporate actions: mergers, delistings, demergers).
- Historical constituent files by index (if provided) would also give the 2015 base directly and make reverse reconstruction unnecessary.
Request to LEAD: take this to the owner: either approve niftyindices.com (read-only, same guards, short ranges first) for N1, or accept the incomplete-history result.

# Next, without waiting
Build the N1 fetch module (separate N1_ALLOWED_HOSTS, https only, exact host, cert organisation check on every new connection to each of the three hosts, no cross-host redirects), the circular-feed discovery for a short range, and the .in -> .com link rewrite, all with fakes in tests. I will not run discovery beyond a few months.
