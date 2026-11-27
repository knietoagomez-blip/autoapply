# Employer job systems (checked Nov 26, 2026)

76 employers checked. Each employer's careers page was found, then the job system it links to.

**Verified** means the board itself loaded and listed jobs. Workday boards were loaded as pages. Greenhouse and Lever boards were read from their public job APIs. Nothing here was guessed.

## Direct feeds: 28 employers on 27 boards
These are in `firms.watchlist.yaml`, ready to copy into a person's firms.yaml.

| Employer | System | Jobs when checked | Notes |
|---|---|---|---|
| AIG | Workday | 7 | 2027 underwriting summer |
| Apollo | Workday | 53 | all roles |
| Ares | Workday | 225 | all roles; US internships link here |
| Barings | Workday | 45 | |
| Blackstone | Workday | 14 | campus board, 2027 summer analysts |
| Brookfield | Workday | 132 | |
| Carlyle | Workday | 60 | |
| Cerberus | Workday | 3 | |
| CIBC | Workday | 682 | big, use queries |
| Houlihan Lokey | Workday | 50 | campus board, 2027 summer analysts |
| Howden | Workday | 323 | global, use queries |
| Invesco | Workday | 2 | early careers board |
| KeyBank | Workday | 624 | big, use queries |
| Link Logistics | Workday | 16 | |
| Mondelez | Workday | 1416 | big, use queries |
| MUFG Americas | Workday | 24 | early careers board |
| Piper Sandler | Workday | 45 | |
| Raymond James | Workday | 9 | early careers board |
| Salesforce | Workday | 31 | new grad / intern board |
| TD Bank and TD Securities | Workday | 1814 | big, use queries |
| Berkshire Group | Greenhouse | 76 | 3 interns |
| Fanatics | Greenhouse | 33 | no interns today |
| FT Partners | Greenhouse | 23 | 2028 IB summer analyst |
| Galaxy Digital | Greenhouse | 53 | 2027 S&T, FP&A, treasury interns |
| KKR | Greenhouse (token `staged`) | 10 | 2027 summer analyst, off-cycle PE |
| Pharo | Greenhouse | 8 | no interns today |
| Duetti | Lever | 11 | 2027 summer internships |

## Also verified (added Nov 27, 2026)
Proof from real applications instead of a loaded board. ats.py matches these names **exactly** (ignoring case, punctuation and words like Inc), so a short name can't catch a different firm. These are not in the counts above.

| Name on job sites | System | Evidence |
|---|---|---|
| Galaxy | Greenhouse | LinkedIn's name for Galaxy Digital (board above). The application confirmation "Thank you for applying to Galaxy" came from no-reply@us.greenhouse-mail.io (Nov 10, 2026) |
| Commerce Bank | Phenom | A real run filled the application through to the review page (CLAUDE.md, Status) |

## No direct feed: use LinkedIn search or careers_page
`find_jobs.py` reads Workday, Greenhouse and Lever only. These employers use something else, so their jobs come in through LinkedIn (`search_queries`). A `careers_page:` entry is also possible, but it's read by Firecrawl, which costs credits on every run.

| System | Employers |
|---|---|
| Oracle Recruiting | BDO, BNY, Cantor Fitzgerald, Citizens Bank, DTCC, Grant Thornton, JPMorgan Chase, Schroders |
| TalentLink (tal.net) | Bank of America, Jefferies, Moelis (students) |
| Eightfold | Citi, Morgan Stanley, Calvert (Morgan Stanley) |
| Phenom | RBC Capital Markets |
| iCIMS | First Citizens Bank |
| SuccessFactors | New York Life Investments |
| ADP | EverBank, Sumitomo Mitsui Trust |
| Avature | William Blair |
| Recsolu | SMBC, WTW |
| Rippling | Graham Partners, Pzena |
| Own site | Goldman Sachs (higher.gs.com), Microsoft, Credit Agricole CIB |
| TalentBrew front end, system not shown | Moody's, Santander US, S&P Global (Jibe) |
| Other | EY (Yello), Nomura, Tikehau (Talentview) |
| Greenhouse, token not shown | Point72 (apply links use grnh.se) |
| Not identified | 400 Capital, Aflac Global Investments, Alvarez & Marsal, BlackRock, Bloomberg, BNP Paribas, Fidelity, Kroll, National Bank of Canada, Rockefeller Capital, Rothschild & Co, Societe Generale, Susquehanna, ZS Associates |

Apply-side support is a separate question: Oracle, Phenom and iCIMS forms work in generic.py today, whatever the discovery source.

## Worth building next
**An Oracle Recruiting feed.** It would cover 8 employers, with JPMorgan and BNY the biggest. Oracle Candidate Experience has a public JSON search, like Workday's. Build it only after testing it against one real site.
