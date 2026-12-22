# P-EXPORT: real signals into the API — signed snapshot v2 writer, API moves to v2

Status: QUEUED (product track row 1, owner 2026-12-16; it starts when a developer is idle from the PRISM smoke run onward, and no later than 2027-01-05). Lane: the idle developer. Branch: `app/snapshot-v2` from main.

Authority:
- `docs/contracts/SNAPSHOT_CONTRACT.md`, schema v2 (APPROVED 2026-12-15): this is the spec, and every rule in it is binding.
- `LYNX-team\PRODUCT_TRACK_HANDOVER.md`.
- APP-1 (`api/snapshot.py`, `api/main.py`).
- FORWARD_GOLIVE and FORWARD_PREREG: the forward log is the only source of real decisions.

## Scope

1. **Writer** (`api/snapshot_export.py` or `vanta/snapshot_export.py`; name it in READY):
   - Reads one decided week from the forward log: read-only, never its live state files for writing, and never through anything that appends or locks it.
   - Builds the v2 payload. Entry and exit rules are fixed strings, ranks are consistent with percentiles, and the disclaimer is `api.disclaimer.DISCLAIMER`.
   - Signs the canonical bytes with Ed25519 and writes `config.SIGNAL_SNAPSHOT_PATH` atomically (temp file plus rename).
   - Refuses, writing nothing, on any of: data_through != decision_date, a signal with NaN, a duplicate (symbol, horizon), or a missing key.
2. **Key handling:**
   - The private-key path comes from `.env` through `config.py` and has no default. The key is never logged and never in the repository.
   - The trusted public-key file path comes from `config.py`.
   - A `TEST-` key_id is refused outside the test suite.
   - **Generating the real key is an owner step:** write the exact commands in the READY report; LEAD puts them in OWNER.md.
3. **API moves to v2** (`api/snapshot.py`):
   - Verify the signature first, then validate.
   - Any failure means 503 "no valid snapshot", never a partial or unsigned response.
   - `stale` is computed by the server (10 days). Tiers are unchanged.
   - v1 files are refused once v2 is live; say so in READY.
4. **CLI** `scripts/export_snapshot.py --decision-date D` (loguru only, no print). Do not run it on the real forward log: LEAD runs it after review, through a job LEAD adds.

## Tests first

All three committed v2 fixtures (`tests/fixtures/snapshots/`, TEST key) behave as the contract says. Also:
- a flipped byte in the payload gives 503;
- an unknown key_id gives 503, and a TEST- key outside tests gives 503;
- an extra field at any level makes the file invalid;
- a disclaimer differing by one character makes it invalid;
- NaN refuses with nothing written;
- a crash between the temp write and the rename leaves the old file served;
- the writer does not touch the forward log: hash its folder before and after;
- export then API round-trips byte for byte.

Mutation proofs:
- verifying after validation instead of before;
- serving unsigned on a missing signature;
- writing in place instead of temp plus rename;
- a non-canonical serialisation (sort_keys off).

## Allowed paths

- `api/snapshot.py` and the new writer module;
- `scripts/export_snapshot.py`;
- `config.py`: only the key-path entries, no defaults;
- `tests/test_snapshot_v2*.py` and `tests/invariants/test_snapshot_v2*.py`.

No new packages: `cryptography` is already pinned. Never write under `data/`.
