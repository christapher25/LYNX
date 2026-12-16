CLEAR

Task: R21-7
Role: LEAD (security review, lean mode)
Branch: row21/m3-no-futoi
Head SHA: 92bbf22
Result: CLEAR
Date: 2026-12-08

Reviewed: the full diff of scripts/run_m3.py. No new dependency, network call or secret; writes only under m3_nofutoi/ and logs/m3_report_nofutoi.md; original and datafix tables only read; only fut_oi leaves the model's column list; M3_PREREG.md and vanta/ untouched.
1. LOW: fut_oi_scaling also counts an action that is future-dated and not applied (R20-13). It matters only if an F&O name has one when the diagnostic runs; LEAD checks that before the run.
2. LEAD runs the jobs with the same --end 2026-09-30 as datafix.
