"""Role labels and outcomes the person can set on a job (web app, /api/annotate and /api/prefs).

The page guesses a role from the title and desk (webapp/app/jobextras.js); the tracker's `role` column only holds
a label the person picked by hand. `outcome` is what happened after applying. Both are person-owned columns
(csvstore.USER_COLS), so a run never changes them. Keep these lists equal to ROLES / OUTCOMES in jobextras.js
(test_job_extras.py checks).
"""
ROLES = ("IB", "S&T", "PE", "AM", "Research", "Credit", "Risk", "Quant", "Corp Dev", "Consulting", "SWE", "Other")
OUTCOMES = ("assessment", "first_round", "superday", "offer", "rejected")
