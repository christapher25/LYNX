# API answers used by the app tests

Real answers of api/main.py (FastAPI test client) to the test-signed snapshot files in tests/fixtures/snapshots. Not edited by hand.

- Captured from commit `cde37657a0a44517ac5fd74871b13958b338d37e`, with the server date fixed at 2027-01-16 (it decides `stale`).
- `normal_week`, `stale_data`, `zero_publish_week`: every data route for every tier, with invented static tokens.
- `errors`: no snapshot, wrong token, rate limit (a stub counter), and `/v1/me` with a stub passkey account, a static token, and passkeys off.
- Not captured: 408, 500, 504 (the tests make those by hand).

Source files (sha256):
- `normal_week.json` `b4e43dacbe3326aaecb062aa55bf471cc96612305793a46a261e2a704cdab4ca`
- `stale_data.json` `6a75f2c90c938a1aecbaaf3a2a030c6ec37b9b6ee821ce57c6d7dab7a609912b`
- `zero_publish_week.json` `8d3b6c3c3a8266409ceb4aa1b07815d2af481f8611d4e9fdc129642abd9f62e0`
