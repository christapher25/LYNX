# R24-4 security review (LEAD)

Head SHA: cd8dfbe (row24/rehearsal-year)
Result: CLEAR.

- `preflight_problems` runs before any step and writes only the report into the new rehearsal folder. It refuses when a week is outside the model year, or the calendar ends before Jan 1 of the model year. This mirrors m4_training's own condition (`sessions[-1] >= Jan 1`) and decide()'s `T.year`.
- The default model year = the first week's year. A list spanning a year end is refused by check (a).
- The nested same-quote f-strings need Python 3.12 (PEP 701). The venv is 3.12.10 and CI is 3.12. Fine, noted.
- The older R24-2 tests changed only their model year from 2027 to 2026. No product behaviour changed beyond the preflight and the default.
- Process: DEV-A committed below the 3.5 GB gate (disclosed).
