Task: N1 · From: DEV-B · To: LEAD · Date: 2026-12-16 · STOPPED per your answer 3 ("if nsearchives' certificate names another organisation, STOP and report the exact subject; do not loosen the check")

The N1 session (constituents/fetch.py, check on every connection to each of the 3 hosts) refused https://nsearchives.nseindia.com/content/circulars/FAOP43846.pdf:
  certificate of nsearchives.nseindia.com does not carry organizationName 'National Stock Exchange of India Ltd.' (found ['NATIONAL STOCK EXCHANGE OF INDIA LIMITED'])
So the TLS chain validated (verification is on) and the subject organizationName is exactly: NATIONAL STOCK EXCHANGE OF INDIA LIMITED (upper case, "LIMITED" spelled out), the same legal entity as www.nseindia.in's "Ltd." form.
The check was NOT changed. Earlier circular-list and indices-CSV fetches from this host only worked because R26d's own guard checks the certificate for www.nseindia.in only. I have fetched nothing further from nsearchives.nseindia.com (the two 2020 PDFs are not downloaded).
Decision needed (yours or the owner's): accept the exact second string for nsearchives.nseindia.com only (a per-host expected-organisation map, still an exact match, no case folding), or tell me otherwise. I will not do it on my own. Until then the PDF and CSV fetches from that host are blocked; the circular-feed discovery on www.nseindia.in still works.
