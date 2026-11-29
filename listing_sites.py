"""Sites that list other employers' jobs. For now only their names, as they show up in a posting's company
field, for dedupe.repost's flags. Stdlib only.

Exact names after the same clean-up as dedupe.employer(), never single words, so a real firm with a
similar name isn't caught."""

BOARD_NAMES = ("Adzuna", "BioSpace", "eFinancialCareers", "Jobgether", "JobLeads", "Jobright", "Jobright.ai",
               "Jobs via Dice", "Jooble", "Lensa", "SimplyHired", "Talent.com", "TheLadders", "WhatJobs",
               "ZipRecruiter", "BeBee", "Learn4Good")
