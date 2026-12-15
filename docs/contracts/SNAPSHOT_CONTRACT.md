# Signal snapshot contract, schema_version 2 (signed)

Status: PROPOSED by LEAD, 2026-12-15, on the owner's order. **The API today serves schema_version 1** (`api/snapshot.py`, APP-1), which has no signature and no disclaimer field: the server attaches the disclaimer. Version 2 adds the owner's requirements (an explicit version, the disclaimer in the file, an Ed25519 signature with a key id, the data-through date) and keeps every v1 rule. Moving the API to v2 is a separate reviewed task. Until it is merged, v1 stays the served format.

Signals only: the snapshot carries research signals and never an order. There is no stop and no target: the baseline is hold-to-horizon (M3_PREREG §3).

## 1. File layout

One JSON file, `config.SIGNAL_SNAPSHOT_PATH` (one path, from `config.py`), UTF-8:

```json
{
  "payload":   { ...the fields of section 2... },
  "signature": { "alg": "Ed25519", "key_id": "<id>", "sig": "<base64 of 64 bytes>" }
}
```

Extra fields are forbidden at every level, as in v1.

## 2. Payload fields

| field | type | rule |
|---|---|---|
| schema_version | int | exactly `2` |
| decision_date | date `YYYY-MM-DD` | T, the last session of the decided week |
| data_through | date | the newest price date the run read. Must equal decision_date, because the forward log refuses prices after T and refuses stale inputs |
| generated_at_utc | datetime with offset | when the file was written; must carry a time zone |
| model_version | string, non-empty | the model set, e.g. `m4-b1-2027-<hash8>` |
| gate | object | `q` in (0, 1], `cap` int ≥ 1, `arm` non-empty (as v1) |
| source | string, non-empty | which job produced it (`forward_log`, or `fixture` in tests) |
| horizons | list of int, unique, non-empty | e.g. `[20, 60]` |
| disclaimer | string | **must equal `api.disclaimer.DISCLAIMER` byte for byte**; any other text makes the file invalid |
| signals | list of rows | may be empty only when no candidate passed the input checks; see below |

**Signal row** (as v1, unchanged):

| field | type | rule |
|---|---|---|
| symbol | string | NSE symbol |
| horizon | int | one of `horizons` |
| entry_rule | string | exactly `next session open` |
| exit_rule | string | exactly `close of session <h> after entry` for its horizon |
| percentile | float in [0, 1] | the score's percentile; finite |
| published | bool | true when the gate published it |
| rank | int ≥ 1 | unique within a horizon; rank 1 = highest percentile; ranks may not contradict percentiles |

Unique (symbol, horizon). No row carries its own disclaimer, stop, target, price or explanation.

## 3. Signature

- **Algorithm:** Ed25519 (RFC 8032), using the `cryptography` package already pinned for R23-1a.
- **Signed bytes:** the canonical form of `payload`, which is `json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")`.
  - The writer signs exactly these bytes. The verifier parses the file, re-serialises `payload` the same way and verifies.
  - Floats must round-trip, which Python's repr guarantees. Both ends are Python; clients do not verify, the server does.
- **`sig`:** standard base64 of the 64-byte signature. **`key_id`:** names a public key in the server's trusted-key file (path from `config.py`). A `key_id` beginning `TEST-` is refused outside the test suite.
- **Keys:**
  - The private signing key is held only by the job that writes the snapshot, under the same custody rules as the master key (SECURITY_STANDARD DATA-9): outside the repository, path from `.env`, never logged.
  - Rotation adds a new `key_id`. The old public key stays trusted until the last file signed with it is retired.
- **Refusal:** a missing, unknown, test-only (outside tests) or failing signature means **the file is not served** (503 "no valid snapshot"), never served unsigned.

## 4. What the API does with it (unchanged v1 behaviour, plus the signature)

1. Verify the signature, then validate the payload. Any failure: not served at all, never partly.
2. `stale` is computed by the server, not stored: true when `today - decision_date > STALE_AFTER_DAYS` (10 calendar days, `api/main.py`). A stale file is still served, with `"stale": true`.
3. The disclaimer is served from the file and must still equal `api.disclaimer.DISCLAIMER`. The wording is PROVISIONAL (OWNER.md item 01).
4. Tiers decide which rows a client sees (APP-1). The contract does not change that.

## 5. Fixtures (`tests/fixtures/snapshots/`)

All three are signed with the **TEST-ONLY** key: seed = 32 bytes of `0x01`, `key_id` `TEST-ed25519-2026-12`, public key in `TEST_PUBLIC_KEY.json`. The seed is published here on purpose, so the key proves nothing outside tests. Symbols are placeholders (`AAAA` and so on).

| file | decision_date | what it exercises |
|---|---|---|
| `normal_week.json` | 2027-01-08 | h20: 4 rows, 2 published; h60: 3 rows, 1 published |
| `zero_publish_week.json` | 2027-01-15 | the same rows, **none published**: a valid file, which the API serves as "no publication this week" (not a 503) |
| `stale_data.json` | 2026-12-24 | a valid, signed file whose decision date is older than 10 days relative to any test clock set after 2027-01-03: served with `stale: true` |

Tests to write with the v2 task:
- each fixture verifies and validates;
- one changed byte in the payload fails;
- a swapped `key_id` fails;
- a `TEST-` key is refused when not in test mode;
- a disclaimer that differs by one character fails;
- an extra field fails;
- `data_through != decision_date` fails;
- the stale fixture gives `stale: true` with a fixed clock.
