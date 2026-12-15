# Promoter groups: how to fill and verify `PROMOTER_GROUPS_TEMPLATE.csv`

Status: APPROVED with `KG_DESIGN.md` (owner, 2026-12-15). It feeds the `same_promoter_group` edge. v6 §8.2 expects about 35 groups and about 150 listed companies (Tata, Reliance, Adani, Birla, Bajaj, JSW, Vedanta and others).

## Columns
| column | rule |
|---|---|
| group | one fixed name per group, in capitals with underscores (`TATA`, `ADANI`, `ADITYA_BIRLA`). Use the same spelling every time. |
| symbol, isin | the listed company. The ISIN is the key; check it against NSE's listing. |
| valid_from | the first date the company was in the group, from a dated public document. If you cannot find one, leave it **empty**: the build then uses the row only from `verified_on` and never backdates it. |
| valid_to | the date it left the group (a demerger, a sale of the promoter stake). Empty means it is still a member. |
| source_url | a public page that shows the membership: the company's shareholding-pattern filing on NSE or BSE (the "Promoter and Promoter Group" table), an annual report, or the group's own list of companies. Not a news article alone, and not a wiki. |
| source_date | the date of that document |
| evidence_quote | the exact words in the source that show the membership, copied, not paraphrased |
| filled_by, filled_on | your initials, and the date you filled the row |
| verified, verified_by, verified_on | a **second** teammate opens the source URL, checks the quote, ISIN and dates, and sets `verified` to true. You never verify your own row. |
| notes | anything doubtful |

## Rules
1. One row per company per membership span. A company that left and rejoined gets two rows.
2. Membership means the listed company's own promoter-group disclosure names the group's holding company or family. Common directors, a shared brand name or a business relationship are not membership.
3. Only rows with `verified = true` are used by any model. Unverified rows are kept for review.
4. **Pre-filled rows.** An agent may pre-fill rows from public sources. Each such row has `filled_by = AGENT` and `verified = false`, its source URL and quote are left exactly as found, and a human verifies it like any other row. An agent never sets `verified`.
5. Open and save the CSV with a text editor, or with a spreadsheet's import function with every column set to Text. A spreadsheet can otherwise turn ISINs and dates into numbers.
6. Delete the EXAMPLE row before the first commit of real data.
