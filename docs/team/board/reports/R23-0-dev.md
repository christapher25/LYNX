# R23-0 dev report (DEV-A, 2026-12-09)
Branch row23/security-standard, from main d2fcc95. Head **a62ea6f**. Document only: docs/security/SECURITY_STANDARD.md. No code, and nothing under vanta/, data/ or the paper log.

## Contents
- **Targets:**
  - ASVS 4.0.3 Level 2 (API, web);
  - MASVS L1 plus RESILIENCE basics (mobile);
  - OWASP Top 10 2021 and Mobile Top 10 2024, mapped to our files;
  - DPDP.
- **The proof rule:** each control is proved by a named test that fails without it, written first, with a mutant in each row's report.
- **The baseline already in place**, each item with its existing test: API token hashes and compare_digest, the 401/403/503 behaviour, GET only, no docs, no-store, the CORS allow-list, path-only logs, the web HttpOnly SameSite=Strict cookie and Origin check, the CSP nonce headers, the mobile secure store, no backup, https only, and the background cover.
- **Gaps G1-G9 found while writing it, each assigned to a row:**
  - G1: no committed root .gitignore. .env is ignored only by the local .git/info/exclude.
  - G2: compose publishes Postgres, Redis and Neo4j on all interfaces with default passwords.
  - G3: static, long-lived tokens.
  - G4: no rate limits.
  - G5: no HSTS or Permissions-Policy.
  - G6: unsigned snapshot.
  - G7: no CI scanning.
  - G8: no personal-data controls yet.
  - G9: no FLAG_SECURE or integrity check.
- **The control catalogue** (DATA, AUTH, APP, SUP, MOB, PERF and PAY IDs) with the test that will prove each.
- **The STRIDE tables** for users, admin, API, web server, mobile app, nightly pipeline, database and payment webhooks.
- **The R27 deferrals.**
- **Five decisions for the owner:**
  - token hashing;
  - a password fallback;
  - the launch personal fields;
  - on-device snapshot signature checking;
  - retention limits.

STOPPED for the owner's review before R23-1, as ordered.
