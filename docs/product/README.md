# Play pack (drafts, 2026-12-22)

Documents for a Google Play release of the LYNX app. Nothing is submitted and no account exists. Every line marked **OWNER / GUIDE TO
CONFIRM** is a legal or business point that code cannot settle.

| File | What it is |
|---|---|
| STORE_LISTING.md | name and store text |
| DATA_SAFETY.md | answers for Google's Data safety form, taken from the code |
| PRIVACY_POLICY_DRAFT.md | privacy policy for users in India, with blanks |
| PLAY_DECLARATIONS.md | financial features, financial services, audience, ads, access |
| CLOSED_TEST.md | the 14-day closed test and what testers are told |

## Not ready to publish: fix or decide first
1. **No way to create or delete an account outside the code.** `create_user` and `request_deletion` exist (api/privacy/userstore.py:230, :301)
   but no command, route or screen calls them; the command line has only `create-tables` and `purge` (:445, :447).
2. **No consent is recorded.** `record_consent` (api/privacy/userstore.py:268) has no caller.
3. **The server's access log holds IP addresses.** api/server.py:14 does not turn off uvicorn's access log (on by default).
4. **Nothing schedules the purge** (90-day logs, 30-day accounts): it is a command someone must run.
5. **Indian rules for stock signals** (SEBI) are not settled. **OWNER / GUIDE TO CONFIRM.**
6. **Organisation or personal developer account** (PLAY_DECLARATIONS.md). **OWNER / GUIDE TO CONFIRM.**

## Sources
"read" = the official page was opened on 2026-12-22 through a page reader; quotes are as it reported them. "search summary only" = not opened.
None of the Google pages showed a publication date.
