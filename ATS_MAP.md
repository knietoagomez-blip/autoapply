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
Checked on the firm's own careers site or job board; the link is the public evidence. ats.py matches these names **exactly** (ignoring case, punctuation, words like Inc, and anything after a `|`), so a short name can't catch a different firm. These are not in the counts above.

| Name on job sites | System | Evidence link |
|---|---|---|
| Galaxy | Greenhouse | https://job-boards.greenhouse.io/galaxydigitalservices |
| Commerce Bank | Phenom | https://careers.commercebank.com/us/en |
| Lincoln International | Greenhouse | https://job-boards.greenhouse.io/lincolninternational |
| IMA Financial Group, Inc. | Greenhouse | https://job-boards.greenhouse.io/imafinancialgroup |
| Flow Traders | Greenhouse | https://job-boards.greenhouse.io/flowtraders |
| GCM Grosvenor | Greenhouse | https://job-boards.greenhouse.io/gcmgrosvenor |
| NMI | Greenhouse | https://job-boards.greenhouse.io/nmi |
| DV Trading LLC | Greenhouse | https://job-boards.greenhouse.io/dvtrading |
| MongoDB | Greenhouse | https://job-boards.greenhouse.io/mongodb |
| Perpay Inc. | Greenhouse | https://job-boards.greenhouse.io/perpay |
| Acadian Asset Management | Greenhouse | https://www.acadian-asset.com/careers/open-positions |
| Farallon Capital Management | Greenhouse | https://www.faralloncapital.com/privacy-policy-job-applicants |
| EP Wealth Advisors | Lever | https://jobs.lever.co/epwealth |
| Belvedere Trading, LLC | Lever | https://jobs.lever.co/belvederetrading |
| InfiniteQuant | SmartRecruiters | https://jobs.smartrecruiters.com/infinitequant |
| Universal Destinations & Experiences | SmartRecruiters | https://jobs.smartrecruiters.com/NBCUniversal3 |
| Vertex Inc. | Workday | https://www.vertexinc.com/company/careers |
| SouthState Bank | Workday | https://careers.southstatebank.com/us/en |
| BMO U.S. | Workday | https://jobs.bmo.com/us/en |
| First American | Workday | https://careers.firstam.com/ |
| Humana | Workday | https://careers.humana.com/us/en |
| Truist | Workday | https://careers.truist.com/us/en |
| Advance Auto Parts | Workday | https://jobs.advanceautoparts.com/us/en |
| Lowe's Companies, Inc. | Workday | https://talent.lowes.com/us/en |
| Charles Schwab | iCIMS | https://www.schwabjobs.com/ |
| Mansfield Energy Corp | Other (ADP) | https://mansfield.energy/careers/ |
| RRA Capital | Other (Rippling) | https://www.rracapital.com/careers |
| DESRI | Other (Rippling) | https://www.desri.com/careers |
| Advantage Capital | Other (Paylocity) | https://advantagecap.com/careers/ |
| Agile Space Industries | Other (Paylocity) | https://agilespaceindustries.com/careers/ |
| HB Wealth | Other (Paylocity) | https://hbwealth.com/careers/ |

### Lower confidence: Workday from a careers-page link only
The firm's careers site links to a Workday board. The board itself wasn't checked, and no Apply link was followed.

| Name on job sites | System | Evidence link |
|---|---|---|
| Ankura | Workday | https://ankura.com/careers |
| Regeneron | Workday | https://careers.regeneron.com/ |
| GE Vernova | Workday | https://careers.gevernova.com/ |
| Ketjen Corporation | Workday | https://www.ketjen.com/careers/ |
| Santander | Workday | https://www.santander.com/en/careers |
| S&P Global | Workday | https://careers.spglobal.com/jobs |
| Greystar | Workday | https://jobs.greystar.com/ |
| U-Haul | Workday | https://jobs.uhaul.com/ |
| T-Mobile | Workday | https://careers.t-mobile.com/ |
| Highmark Health | Workday | https://careers.highmarkhealth.org/ |
| Arch Insurance Group Inc. | Workday | https://www.archgroup.com/careers/ |
| Federal Reserve Bank of Atlanta | Workday | https://www.atlantafed.org/who-we-are/careers |
| Federal Home Loan Bank of Indianapolis (FHLBI) | Workday | https://www.fhlbi.com/careers/ |
| Target | Workday | https://corporate.target.com/careers |
| Winland Foods | Workday | https://www.winlandfoods.com/careers/ |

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
