# Personal-data register (DATA-1)

Authority: `docs/security/SECURITY_STANDARD.md`, owner decision 3 (2026-12-09). At launch the register holds exactly three fields. Any other
personal field needs the owner's approval first, and a model field that looks personal but is not listed here fails `test_every_personal_field_is_registered`.
The machine-readable copy is `api/privacy/register.py`; `test_the_markdown_register_and_the_code_register_agree` pins that the two agree.

| Field | Purpose | Retention |
|---|---|---|
| `email` | Sign-in recovery and service notices | Purged within 30 days after the account is deleted |
| `payment_reference` | Order and payment identifier from the payment provider, for refunds and accounts | Kept for the statutory accounting period (a configuration value the owner confirms with an accountant) |
| `device_label` | Name the user gives a registered device, so they can recognise and revoke it | Purged within 30 days after the account is deleted |

How each field is held: AES-256-GCM per value under a per-version data key wrapped by the master key (`api/privacy/crypto.py`); the email also has a blind
index (HMAC-SHA256 of the trimmed, lowercased address under a separate key) so an account can be found without decrypting. Logs are scrubbed of all
three fields and of tokens, card-like numbers and phone numbers (`api/privacy/scrubber.py`). No password exists anywhere (DATA-5); API tokens are stored
only as SHA-256 hashes.

The accounting retention period (years) is not set here: the owner confirms it with an accountant before launch (DATA-7, R23-1b). Until it is set the
purge job refuses to run in production.

The period is the configuration value `ACCOUNTING_RETENTION_YEARS` (no default; `LYNX_ENV=production` refuses to purge while it is unset). When an
account is deleted, its email, device label, blind-index row and its own data key are erased at once; the payment reference (re-encrypted under the
current version key, so rotation reaches it) and the consent entries (what, version, times) move to the table `accounting_record` with the pseudonymous
user id and a `retained_until` date of the deletion plus that many years. With the value unset `retained_until` stays empty and the purge never deletes
those rows; it reports their count. The purge job deletes an account 30 days after its deletion request and log files older than 90 days.
