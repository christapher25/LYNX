# R24-3 security review (LEAD)
Head SHA: 79014a0. Result: CLEAR.
- Only scripts/rehearse_forward_log.py and tests changed.
- The probe is 2000 rows evenly spaced over the whole sorted panel, deduplicated and independent of input order; the report names the coverage.
- compare_predictions treats NaN vs NaN as equal, and NaN vs a number as different (infinite).
- An interrupted step's row is attached to the exception and appended before the report is written, then the exception is re-raised.
- The header is renamed. No folder-safety, guard or clock code changed.
