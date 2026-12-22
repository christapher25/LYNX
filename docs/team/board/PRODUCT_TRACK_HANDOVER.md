# Product track handover (LEAD, 2026-12-16, from the owner's product track plan)

**Owner's order (2026-12-16):**
- No new tabs (usage limit).
- From the PRISM smoke run onward, whenever DEV-B is waiting on GPU training, the product rows go to whichever developer is idle, in the order below.
- If a teammate takes the product track instead of a developer, it is handed over using this file.
- **Product work starts no later than 5 January 2027.** If no developer is idle by then, LEAD assigns the first row anyway and says what is delayed.

Whoever takes a row:
- reads this file, the row's brief in `tasks\`, and the reports named for it;
- branches from current main;
- owns only the row's allowed paths;
- reports READY in `reports\<row>-dev.md`.

TESTER reviews every row, and LEAD does the security review and merges. Nobody pushes.

## Order and state

### 1. Real-signal export into the API (snapshot contract v2)
- **Contract:** `docs/contracts/SNAPSHOT_CONTRACT.md` (v2, owner-approved in 73f7aa4), with fixtures under `tests/fixtures/` (committed with it in b3f5970).
- **Built so far:** APP-1, a FastAPI read-only snapshot (merged 3f7418f); the API serves fixtures today.
- **To build:**
  - an exporter that turns a forward-log decision (or the ungated arm) into a snapshot file matching v2 exactly;
  - the API serving the newest verified snapshot.
- **Rules:**
  - no LLM in the decision path;
  - the exporter reads the forward log and never writes it (it must not touch live state);
  - a snapshot that fails validation is refused, never partly served.
- **Brief:** `tasks\P-EXPORT.md` (written 2026-12-16).

### 2. R23-2b rate limits
- **Branch** `row23/rate-limits`, WIP commit 32fb10a. Done so far:
  - limits per IP and per token, with 429 and Retry-After;
  - sign-in fails closed; read-only fails open;
  - 413, 408 and 504 guards and server timeouts;
  - `redis==8.2.0` pinned.
- **Missing:** the READY report and the final checks. See `reports\R23-2b-dev.md` and `tasks\R23-2.md`.
- **Required before any January deployment.**

### 3. R23-2c passkeys
- Passkey sign-in (AUTH-1/3/4/7) plus the R23-1b residuals.
- **Package:** owner AA, 2026-12-10, approved `webauthn` (py_webauthn): current stable, pinned, pip-audit clean, app only. Follows R23-2b.
- **Brief:** `tasks\R23-2.md`; LEAD splits out `tasks\R23-2c.md` before it starts.
- Required before deployment.

### 3b. Passkey enrolment (new row, LEAD 2026-12-16)
- R23-2c gives sign-in for an existing session only; the FIRST passkey needs an enrolment route (single-use enrolment code, from signup or recovery; AUTH-8 email recovery needs an email sender, a separate owner decision). Required before deployment. LEAD writes the brief when R23-2c merges.

### 4. Website charts
- **Built so far:** APP-2, the first Next.js slice (merged c421f1e).
- **To build:** TradingView Lightweight Charts over the snapshot API (v6 architecture), reading only the API with no direct data access.
- **Brief:** LEAD writes it, after row 1 gives real snapshots.

### 5. Mobile real-device test
- **Built so far:** APP-3 and APP-3b, the first React Native + Expo slices.
- **Needs the owner:** a real Android or iOS device and the Expo build. The developer prepares a checklist and the build; the owner runs it on the phone.
- When this row is reached, LEAD records the owner step in OWNER.md.

### 6. Deployment
- **Needs from the owner:** the host and domain choice, and secrets handling. Only after R23-2b and R23-2c are merged.
- **Done when:** a deploy checklist (rollback, ports bound to 127.0.0.1 behind a proxy, no `.env` in the image) is written and approved.
- **Owner decision:** LEAD raises it in OWNER.md when row 4 starts.

## Constraints that do not change
- Product work never runs at the same time as GPU training on this machine if it needs heavy local builds; check RAM first.
- Stage by explicit path (never `git add -A`).
- No secrets in code; config through `config.py`.
- Do not read or write `data/` in the main checkout.
