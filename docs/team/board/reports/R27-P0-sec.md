# R27-P0 security and design review (LEAD)

Head SHA: 47a8234 (r27/prism-prereg; docs/vanta/PRISM_PREREG.md only)
Result: security **CLEAR**; design **CHANGES** (1 change, 1 addition)

## Security
- The document only; no code, no training, no download.
- The corpus checks are read-only (commands listed).
- The SignalForge folder is read only and never written; P1 reaches it through `SIGNALFORGE_OHLCV_DIR` from .env via config.py, never hard-coded.
- No new dependency. MLflow use is conditional, and the manifest chain is the N14 record.
- Yahoo terms (personal use, no redistribution): the data stays local and uncommitted. The use decision is the owner's (D6).
- Boundaries respected: vanta/ results, M1-M4, FORWARD_PREREG and the forward log are untouched. The PRISM forward log is a separate, separately approved item (D5).

## Design
- CHANGE: the per-window normalisation over all 50 patches leaks the masked patches' level and scale into the visible inputs. Compute the statistics from the unmasked patches only (per step), apply them to the whole window, and add a test that masked-only changes leave the visible inputs unchanged.
- ADD to D1: B1's 2027 models used 2026 as their validation year, and 2026 calibration with the 2027 models was owner-approved (item P), so the proposed D1 is stricter than B1. Show the alternative and keep the recommendation.
- Checked and agreed:
  - cutoff = 60 sessions before the test start, window last date strictly before it;
  - US and index windows cut by calendar date;
  - replay drawn only from windows eligible at the previous cutoff;
  - the N14 manifest chain fields;
  - kill criteria fixed before any result;
  - a later fold's budget set as fixed epochs (no curve-peeking);
  - batch size the only value allowed to drop after the smoke run, by amendment.

## Round 2, head 6d63435: CLEAR. My D1 note was wrong.
- Normalisation now takes its statistics from the unmasked patches only, with a test in §6 (v6 gives no rule).
- **Correction (LEAD):** I said D1 is stricter than B1. FORWARD_PREREG §3 L43: "2026 is the validation year of the 2027 fold. B1 uses no early stopping, so no 2026 label or score goes into those models." So D1 (encoder cutoff before 2026) is consistent with B1; the "before 2027" alternative would be looser. DEV-B wrote it that way, verified against the file. Lesson: check a claim about a pre-registration against its text before sending it.
- Sent to TESTER for a fact check (v6 line citations, corpus counts, fold cutoffs).
