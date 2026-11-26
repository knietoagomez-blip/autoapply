# Question bank: things applications may ask that the script can't answer yet

Status key: **NEW FIELD** = needs a new line in profile.yaml, **DEFAULT** = can be a fixed rule, **ASK HER** = her call, **PAUSE** = script should stop and let her type.

---

## 1. Personal info (NEW FIELD)
| Question | Suggested profile.yaml key |
|---|---|
| Middle name / middle initial | `middle_name` |
| Preferred / chosen name ("I have a preferred name" Yes/No) | `preferred_name` (blank = No) |
| Pronouns | `pronouns` (or "Prefer not to say") |
| Address line 2 (apt) | `address2` |
| Date of birth (rare, mostly background-check forms) | ASK HER: pause, don't store |
| Last 4 of SSN | Never automate. PAUSE |
| Personal website / portfolio | `website` |
| Secondary phone, phone type (mobile/home) | DEFAULT: Mobile |
| Text-message consent | DEFAULT: No |
| Permanent address vs. school address | `school_address` (optional) |

## 2. Education (NEW FIELD)
| Question | Key / answer |
|---|---|
| Start date of degree (month/year) | `school_start` e.g. "09/2024" |
| Expected graduation date as a date (MM/YYYY) | build from grad_month + grad_year |
| Class standing (Freshman/Sophomore/Junior/Senior) | `class_year` |
| Minor / second major | `minor`, `second_major` |
| Major GPA, cumulative GPA, GPA scale (4.0) | `gpa_scale: 4.0` |
| Honors / Dean's List / scholarships | `honors` |
| Relevant coursework | `coursework` |
| High school name + graduation year | `high_school`, `hs_grad_year` |
| SAT / ACT scores (banks, PE and hedge funds sometimes ask) | `sat`, `act` (blank = skip if optional) |
| GMAT / GRE | blank = skip |
| Study abroad | `study_abroad` |
| "Are you a transfer student?" | `transfer: No` |
| "Will you be enrolled in school the semester after the internship?" | DEFAULT: Yes |
| "Is this your first internship?" | ASK HER |
| "Are you a first-generation college student?" | `first_gen` |
| Expected degree in Dec vs. May/June | from grad_month |

## 3. Eligibility & legal (mostly DEFAULT)
| Question | Answer |
|---|---|
| Require sponsorship now or in future | No (done) |
| Authorized to work in US | Yes (done) |
| Eligible WITHOUT sponsorship | Yes (done) |
| US citizen / permanent resident / work-status dropdown | ASK HER: `citizenship_status` |
| On F-1 / OPT / CPT | No |
| 18 or older | Yes (done) |
| Criminal / background / academic dishonesty | No (done) |
| Agree to background check, drug test, credit check | Yes (done) |
| Subject to non-compete / non-solicit | No (done) |
| Conflict of interest / outside business | No (done) |
| Related to an employee / board member | No (done) |
| Government official / politically exposed | No (done) |
| Previously employed / interned / applied here | No (done; she should update if true) |
| FINRA registered / Series licenses | No (done) |
| Debarred / sanctioned by a regulator (FINRA, SEC) | DEFAULT: No |
| Bankruptcy / outstanding judgments / liens (FINRA U4-style) | DEFAULT: No |
| Terminated / asked to resign from a job | No (done) |
| Currently in another firm's internship program / accepted offer elsewhere | ASK HER |
| Military / reserves obligations during summer | DEFAULT: No |

## 4. Role preferences (ASK HER, then fixed)
| Question | Key |
|---|---|
| Location preference (rank 1-3 offices) | `locations_ranked: ["New York", "Charlotte", ...]` |
| Division / group preference (IB, S&T, PWM, Risk...) | `division_prefs` |
| Willing to relocate | done |
| Willing to work in office / hybrid | Yes (done) |
| Earliest start date / available dates | `available_from: "06/2027"` |
| Internship length available (10 weeks, full summer) | DEFAULT: full summer |
| Full-time vs. part-time | Summer / Internship (done) |
| Hours available | from job post (done) |
| Desired pay | "standard program compensation" (done) |
| Need housing? | DEFAULT: No (ASK HER) |
| Other firms you're applying to / have offers from | PAUSE or "Prefer not to say" |
| "Have you attended any of our events / spoken with anyone?" | `events_attended` (blank = No) |
| Referral name | blank = No (done) |
| Recruiter name | blank (done) |
| How did you hear | LinkedIn (done). Add rule for "career fair / school / Handshake" options |
| Diversity program interest (SEO, MLT, Early Insights) | ASK HER |

## 5. Skills (NEW FIELD)
| Question | Key |
|---|---|
| Languages spoken + proficiency | `languages: [{lang: Spanish, level: Conversational}]` |
| Excel / PowerPoint / Bloomberg / Capital IQ / Python proficiency | `skills` with levels |
| Certifications (BIWS, WSP, Bloomberg Market Concepts) | `certifications` |

## 6. Self-ID / EEO (ASK HER; defaults are "decline")
Gender, race/ethnicity, Hispanic/Latino, veteran, disability (now No), sexual orientation, gender identity / transgender, pronouns, first-gen, LGBTQ+, "socioeconomic background" (UK-style).
Add separate keys for each so she can answer some and decline others.

## 7. Free-text / essays (PAUSE by default)
Can't be faked well; recommend `essays:` in profile.yaml with her pre-written answers matched by keyword, else pause.
- Why this firm? / Why this division?
- Why finance / why investment banking / why markets?
- Tell us about yourself (300 words)
- Describe a time you showed leadership / teamwork / failed / handled pressure
- A recent deal or market event you followed
- Pitch a stock
- Anything else we should know?
- Cover letter (upload or paste) → `cover_letter_path` exists; add `cover_letter_text`
- "List extracurricular activities" → `activities`
- "Describe your work experience" → "Please see attached resume" (done)

## 8. Assessments that come after submitting (out of scope, just flag)
HireVue, Pymetrics games, SHL / Wonderlic tests, Codility, case studies. The script should mark these "manual" if a link shows up.

---

# Things that could break the script (brainstorm for future fixes)

**Page/flow**
1. Account creation with password rules (special chars, no name in password) on non-Workday sites
2. "Sign in" vs "Create account" choice pages; existing account from a previous run → needs login with saved password
3. Email verification by LINK (not code) → needs Gmail reader to open links
4. SMS verification codes → must pause
5. Multi-page forms that open in a new tab or popup window mid-application
6. Session timeout after ~20-30 min idle (when you step away at a pause)
7. "Save and continue later" pages / resume from a draft application
8. Already-applied page ("You have already applied") → mark as done, don't loop
9. Job closed / no longer accepting applications → mark skipped
10. Application limits (Goldman: max 4 applications per year) → track count per firm
11. Region/language selector or "Choose your country site" splash
12. Duplicate tabs from double-clicking Apply

**Fields**
13. Real date pickers (calendar widgets, type="date", three separate month/day/year dropdowns)
14. Repeatable sections: "Add another education / experience" (needs data from resume, not one profile line)
15. Ranked dropdowns (Location 1, 2, 3 must differ)
16. Multi-select tag boxes (skills, languages)
17. Sliders / star ratings for skill levels
18. Character limits on text boxes (truncate answers)
19. Required file uploads beyond resume (cover letter, writing sample, unofficial transcript as separate)
20. File size/type limits (1MB max like Commerce, PDF only, DOCX only)
21. Resume parsing that overwrites already-filled fields with wrong values
22. Rich-text editors (contenteditable boxes, not textareas)
23. Fields inside shadow DOM (some new ATS widgets)
24. Phone number formats that reject dashes or require +1
25. ZIP+4, state abbreviations vs full names ("NJ" vs "New Jersey")
26. School name typeaheads where "Rutgers" has 5 campus variants
27. Yes/No as toggle switches
28. Questions whose "Yes" means the bad thing (wording flips), e.g. "Do you NOT require sponsorship?"

**Environment**
29. Site blocks automated browsers / Cloudflare challenge
30. LinkedIn logs out mid-run / rate limits after many job views
31. Slow internet → timeouts on big pages
32. Gmail app password revoked → codes stop arriving
33. Laptop sleeps during a long run
34. tracker.csv open in Excel while running (can't save)
