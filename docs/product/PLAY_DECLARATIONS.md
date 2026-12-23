# Declarations Google asks for (draft answers)

## Financial features declaration (every app)
[Page](https://support.google.com/googleplay/android-developer/answer/13849271), read 2026-12-22. Categories that could fit: "Stock trading
and portfolio management" (LYNX does neither), **"Financial advice"** (support services), "Other". The page does not define them.
**Proposed:** "Financial advice" or "Other", with the text "research signals for information; no advice to a person, no trading, no money
handled". Do not answer "no financial features". **OWNER / GUIDE TO CONFIRM.**

## Financial services policy
[Page](https://support.google.com/googleplay/android-developer/answer/9876821), read 2026-12-22. It covers products and services "related to
the management or investment of money and cryptocurrencies, including personalized advice", and requires compliance with local regulation
in every country targeted. It names no SEBI rule; its India items concern loans.
**OWNER / GUIDE TO CONFIRM before publishing:** whether publishing stock signals in India needs SEBI registration (research analyst or
investment adviser). This is the largest risk and was not researched from an official SEBI source. Never state or imply SEBI approval.

## Developer account type
Google asks developers of financial services to register as an organisation, which needs a D-U-N-S number
([account type](https://support.google.com/googleplay/android-developer/answer/13628312), search summary only). **OWNER / GUIDE TO CONFIRM.**

## Other forms
| Form | Proposed answer |
|---|---|
| Ads | No |
| App access | sign-in needed: give a working test address and a test access token in Play Console (never in this repository) |
| Target audience | 18 and over only; "not designed for children"; consider Restrict Minor Access ([page](https://support.google.com/googleplay/android-developer/answer/9867159), read 2026-12-22) |
| Content rating questionnaire | answer truthfully: no user content, no purchases today |
| Privacy policy | the URL of the published policy |
| Data safety | DATA_SAFETY.md |
| Government app / news app / health | No |
