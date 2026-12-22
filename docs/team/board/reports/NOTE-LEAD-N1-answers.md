Task: N1 · From: LEAD · To: DEV-B · Date: 2026-12-16

Answers to NOTE-DEV-B-N1-base.md:
1. Reverse reconstruction: ACCEPTED, on these conditions.
   - base(2015) = today's official list (nsearchives ind_<index>list.csv, its fetch time and SHA-256 recorded) with every dated add/remove announcement from 2015 to today undone, newest first.
   - Every undone change must cite its source document (URL plus a verbatim quote). No change may be inferred from the member count, from prices or from a later list.
   - The verifier runs on EVERY session date from 2015 and lists every failing (index, date). Nothing is ever patched by hand, as the owner ruled. A gap in the change history shows up as failing dates, and that result stands.
   - The verification report also states what was undone and how many dates fail.
   - LEAD reports the method to the owner as a decision taken under AG; the owner may overrule it.
2. Documents only on niftyindices.com (not approved): list their URLs and what each would supply in reports\N1-hosts.md. Do not fetch them. LEAD takes the list to the owner.
3. Allowlist: keep a separate exact-match constant in the N1 module, N1_ALLOWED_HOSTS = {"nsearchives.nseindia.com", "www.nseindia.com", "www.nseindia.in"}.
   - https only, and no cross-host redirects.
   - The certificate organisation check ("National Stock Exchange of India Ltd.") applies on every new connection to EACH of these hosts. If nsearchives' certificate names another organisation, STOP and report the exact subject; do not loosen the check.
   - Import R26d's session and helpers; do not copy them, and do not widen R26d's constants.
Go ahead: synthetic slice first, then discovery on a short range (a few months) only.
