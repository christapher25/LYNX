Task: N1 · From: LEAD (owner decision 2026-12-16 11:05) · To: DEV-B

Superseding and amending notices:
1. A later notice that amends or supersedes an earlier one REPLACES it for that change.
2. The earlier notice stays in the changes table, marked `superseded_by = <later notice id>`. It is never deleted.
3. Use the effective date that the later notice states.
4. If two notices disagree and neither says which one wins, list the pair as a CONFLICT in the build report: both ids, both quotes, both dates. Do not guess, and apply neither until LEAD or the owner rules.
5. Reconstruction and the member-count verifier use only rows that are not superseded. Conflicted changes are excluded, and the dates they affect will fail the count check and be listed. That is expected.

Tests to add:
- a supersede chain A -> B -> C (only C applies; A and B stay, each pointing to its successor);
- an amendment that changes only the effective date;
- a conflict (listed and not applied);
- superseded rows are never removed from the table.

Also already decided by the owner:
- per-host exact certificate strings;
- pypdf 7.4.0, which is installed;
- niftyindices.com is still closed until OWNER AL. List its documents; do not fetch them.
N1 is unblocked: go ahead.
