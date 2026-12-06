"""Optional profile classification, eligibility and duplicate checks, with made-up settings and
companies. With none of them set: discovery is compared with BASE.
"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

import approval
import classify
import dedupe
import eligibility

REPO = Path(__file__).resolve().parent
BASE = "eca0917"
SHARED = yaml.safe_load((REPO / "firms.yaml").read_text())["search"]

ELIGIBILITY = {"graduation": "2028-05", "internship_years": [2027], "fulltime_start_from": "2028-06"}
MINE = {**SHARED, "eligibility": ELIGIBILITY, "dedupe": True,
        "extra_front": [r"fund finance|client solutions|private capital advisory"],
        "extra_middle": [r"underwriting|valuation|\bcontrollers?\b|internal audit|fund accounting|"
                         r"investment operations|rotation(al)? program"],
        "extra_exclude": [r"event fundraising|inventory control"],
        "allow": [r"controllers?", r"fund accounting", r"internal audit", r"investment operations"],
        "relevance_tiers": {1: ["investment bank|private credit|fund finance"], 2: ["underwriting|client solutions"],
                            3: ["controller|accounting|audit|operations"]}}


def kept(title, desc="", s=MINE):
    import find_jobs
    return find_jobs.keep({"title": title, "desc": desc, "location": ""}, s)


class ClassificationTests(unittest.TestCase):
    def test_extra_categories_and_allowed_words(self):
        for title, desk in [("Fund Finance Summer Analyst", "front"), ("Client Solutions Group Intern", "front"),
                            ("Underwriting Intern", "middle"), ("Controllers Summer Analyst", "middle"),
                            ("Fund Accounting Intern", "middle"), ("Internal Audit Summer Program", "middle"),
                            ("Investment Operations Intern", "middle")]:
            with self.subTest(title=title):
                self.assertEqual(classify.categorize(title, "", MINE), desk)

    def test_allow_excuses_only_its_own_words(self):
        for title in ["Investment Operations Software Engineer Intern", "Fund Accounting and Tax Intern",
                      "Internal Audit Technology Intern", "Controllers Marketing Intern",
                      "Branch Operations Intern", "Event Fundraising Intern", "Inventory Controller"]:
            with self.subTest(title=title):
                self.assertIsNone(classify.categorize(title, "", MINE))

    def test_senior_unpaid_and_commission_only_are_dropped(self):
        for title, desc in [("Senior Vice President, Private Credit", ""), ("Director, Investment Banking", ""),
                            ("Senior Credit Analyst", ""),
                            ("Private Credit Intern", "This is an unpaid position."),
                            ("Managing Director, Private Credit", ""), ("Head of Fund Finance", ""),
                            ("Wealth Management Intern", "100% commission.")]:
            with self.subTest(title=title):
                self.assertIsNone(classify.categorize(title, desc, MINE))
        for title in ["Principal Investing Summer Analyst", "Manager Research Investment Analyst",
                      "Private Credit Associate"]:
            with self.subTest(title=title):
                self.assertIsNotNone(classify.categorize(title, "", MINE))

    def test_titles_that_only_suggest_experience_are_kept_for_review(self):
        for title in ["Portfolio Manager", "Credit Analyst II", "Relationship Manager, Commercial Banking",
                      "Investment Principal"]:
            with self.subTest(title=title):
                self.assertIsNotNone(kept(title))
                got = eligibility.assess(title, "Open to the Class of 2028.", ELIGIBILITY)
                self.assertEqual(got["eligibility"], "review", got)
        got = eligibility.assess("Credit Analyst II", "Requires 5+ years of experience.", ELIGIBILITY)
        self.assertEqual(got["eligibility"], "ineligible")

    def test_generic_title_that_cannot_be_judged_goes_to_review_not_the_bin(self):
        filler = "We make furniture and love our customers. " * 12
        for title in ["2027 Summer Analyst", "2027 Summer Intern", "2028 Analyst Program", "Graduate Analyst"]:
            with self.subTest(title=title):
                self.assertEqual(kept(title), "unclear")
                self.assertEqual(kept(title, "Join us."), "unclear")
                self.assertEqual(kept(title, filler + "Supports underwriting."), "unclear")
                self.assertIsNone(kept(title, filler))  # a real description with nothing relevant
                self.assertIsNone(kept(title, s={**MINE, "eligibility": None}))
        for title in ["Marketing Summer Intern", "2027 Nursing Summer Intern", "Software Analyst"]:
            self.assertIsNone(kept(title), title)

    def test_vague_words_alone_are_not_enough(self):
        for title in ["Customer Credit Representative", "Marketing Intern", "Software Engineer Intern"]:
            self.assertIsNone(classify.categorize(title, "investment banking " * 3, MINE))
        self.assertIsNone(classify.categorize("Office Coordinator", "supports our investments team", MINE))

    def test_no_year_or_intern_needed_in_the_title_only_with_eligibility(self):
        for title in ["Investment Banking Analyst Program", "Private Credit Analyst, New Graduate",
                      "Finance Rotational Program", "Credit Analyst"]:
            with self.subTest(title=title):
                self.assertIsNotNone(kept(title))
                self.assertIsNone(kept(title, s=SHARED))
        without = {k: v for k, v in MINE.items() if k != "eligibility"}
        self.assertIsNone(kept("Investment Banking Analyst Program", s=without))

    def test_tiers_rank_and_never_exclude(self):
        self.assertEqual([classify.tier(t, MINE) for t in
                          ("Private Credit Intern", "Underwriting Intern", "Investment Banking Controller",
                           "Treasury Intern")], ["1", "2", "3", ""])
        self.assertEqual(classify.categorize("Treasury Intern", "", MINE), "middle")

    def test_without_profile_settings_the_old_classifier_runs(self):
        for s in (None, {}, SHARED, {**SHARED, "dedupe": True}):
            self.assertIsNone(classify.categorize("Controllers Summer Analyst", "", s))
            self.assertIsNone(classify.categorize("Private Credit Associate", "", s))



class LowConfidenceTests(unittest.TestCase):
    """search: low_confidence: true. Made-up titles, not taken from any tracker."""
    LOW = {**MINE, "low_confidence": True}
    UNPLACED = ["Summer Analyst, Securitized Products Group", "Summer Intern, Liquidity Solutions",
                "2027 Capital Formation Intern", "Summer Intern - Deal Advisory", "2028 Analyst, Loan Syndications"]

    def test_unplaced_finance_titles_get_the_low_desk(self):
        for title in self.UNPLACED:
            with self.subTest(title=title):
                self.assertIsNone(kept(title))  # dropped without the setting
                self.assertEqual(kept(title, s=self.LOW), "low")

    def test_needs_eligibility_so_it_always_lands_in_review(self):
        without = {k: v for k, v in self.LOW.items() if k != "eligibility"}
        for title in self.UNPLACED:
            self.assertIsNone(classify.categorize(title, "", without), title)
        import find_jobs
        status, extra = find_jobs.profile_columns({"title": self.UNPLACED[0], "url": "https://x/1"}, self.LOW, "new")
        self.assertEqual(status, "review")

    def test_word_alone_or_excluded_or_senior_is_still_dropped(self):
        for title in ["Capital Projects Manager", "Credit Card Sales Intern", "Real Estate Agent Intern",
                      "Bank Teller Summer Intern", "Fund Accounting Software Engineer Intern",
                      "Senior Investment Specialist", "Equity, Diversity & Inclusion Intern",
                      "Quantity Surveyor Intern", "Insurance Marketing Intern"]:
            with self.subTest(title=title):
                self.assertIsNone(kept(title, s=self.LOW))
        self.assertIsNone(kept("Credit Analyst Intern", "This is an unpaid position.", s=self.LOW))

    def test_placed_titles_keep_their_desk(self):
        for title, desk in [("Private Credit Intern", "front"), ("Treasury Intern", "middle"),
                            ("2027 Summer Analyst", "unclear")]:
            self.assertEqual(kept(title, s=self.LOW), desk)

    def test_shared_settings_unchanged(self):
        for title in self.UNPLACED:
            self.assertIsNone(kept(title, s=SHARED))
            self.assertIsNone(kept(title, s={**SHARED, "low_confidence": True}))


def verdict(title, desc):
    return eligibility.assess(title, desc, ELIGIBILITY)["eligibility"]


class EligibilityTests(unittest.TestCase):
    ELIGIBLE = [
        ("2027 Investment Banking Summer Analyst",
         "Open to students graduating between December 2027 and June 2028."),
        ("2027 Summer Analyst", "This internship is for current juniors."),
        ("Spring 2027 Off-Cycle Private Equity Intern", "Open to undergraduate students."),
        ("2028 Full-Time Analyst Program", "Program begins July 2028. For May 2028 graduates."),
        ("Graduate Analyst Program", "Starts September 2028. Applicants graduating between "
         "December 2027 and August 2028, including recent graduates."),
        ("Finance Rotational Program", "Starts after May 2028. You are expected to graduate in 2028."),
        ("Summer 2027 Risk Undergraduate Intern", "For students graduating in 2028."),
        ("Credit Analyst Intern, Summer 2027", "Class of 2028."),
    ]
    INELIGIBLE = [
        ("2028 Summer Analyst", "Candidates must be graduating in 2029."),
        ("2028 Summer Analyst", "Our Summer 2028 internship is for students graduating in 2030."),
        ("2028 Summer Analyst", "The 2028 Summer Analyst Program is open to students graduating between "
         "December 2028 and June 2029."),
        ("2028 Summer Internship", "This is for penultimate year students."),
        ("2028 Summer Internship", "Interns must return to school after the internship."),
        ("Spring 2028 Intern", "You must have at least one semester remaining after the internship."),
        ("2027 Sophomore Summer Analyst", "A program for sophomores."),
        ("2027 Summer Analyst", "You must be a current sophomore to apply."),
        ("MBA Summer Associate", "For current MBA candidates."),
        ("Summer Associate 2027", "Applicants must be currently enrolled in an MBA program."),
        ("Private Credit Associate", "Requires at least 3 years of professional experience."),
        ("Investment Associate", "3-5 years of relevant experience required."),
        ("Quantitative Researcher", "Candidates must hold a PhD in a quantitative field."),
        ("Full-Time Analyst", "We need someone to start immediately."),
        ("2027 Full-Time Analyst Program", "Our program starts in summer 2027."),
        ("Summer 2026 Intern", "Join us."),
        ("2027 Summer Analyst", "Must graduate between December 2025 and June 2027."),
    ]
    REVIEW = [
        # after graduation and welcomes graduates, but summer 2028 isn't in internship_years [2027]: a person checks
        ("2028 Summer Analyst", "This summer internship also welcomes recent graduates."),
        ("2027 Summer Analyst", ""),                      # no description
        ("2028 Full-Time Analyst Program", ""),
        ("2027 Summer Analyst", "Work with our deal teams."),
        ("2028 Summer Analyst", "Work with our deal teams."),
        ("Investment Associate", "Support the investment team."),   # Associate alone decides nothing
        ("Private Credit Analyst", "1 year of experience in finance is helpful."),
        ("2027 Summer Analyst", "3 years of experience preferred."),
        ("Investment Analyst Intern 2027", "Our firm has over 25 years of investing experience."),
        ("Full-Time Analyst", "Join our team."),
        ("Investing Fellowship", "For students graduating in 2028."),
        ("Graduate Internship, Summer 2027", "Join our strategy group."),
        ("Financial Analyst", "Analyze budgets."),
        ("2027 Summer Analyst", "Bachelor's or MBA candidates; MBA required for the associate track."),
    ]

    def test_cases(self):
        for want, cases in (("eligible", self.ELIGIBLE), ("ineligible", self.INELIGIBLE), ("review", self.REVIEW)):
            for title, desc in cases:
                with self.subTest(want=want, title=title, desc=desc):
                    got = eligibility.assess(title, desc, ELIGIBILITY)
                    self.assertEqual(got["eligibility"], want, got["eligibility_reason"])
                    self.assertTrue(got["eligibility_reason"])

    def test_graduation_wording(self):
        grad = 2028 * 12 + 4
        for text, want in [
                ("Expected graduation date: Dec. 2027 - Jun. 2028", [True]),
                ("Must graduate in 2029 or 2030.", [False]),
                ("Anticipated graduation of May 2028 or later", [True]),
                ("Graduation no later than December 2027", [False]),
                ("Open to May 2028 graduates.", [True]),
                ("Open to the Class of 2029 and Class of 2030.", [False]),
                ("Must have graduated between May 2026 and December 2027.", [False]),
                ("Students graduating in May 2028 are eligible for our Summer 2027 internship.", [True]),
                ("Join our internship in Summer 2027 if you are graduating in 2028.", [True]),
                # job names are not graduation dates
                ("Summer 2027 Treasury Analyst Undergraduate Intern", []),
                ("Summer 2027 Graduate Internship", []),
                ("Operations Intern - Graduate Internship - Summer 2027", []),
                ("Pricing Graduate Intern (Summer 2027)", []),
                ("2028 Graduate Analyst Program", [])]:
            with self.subTest(text=text):
                self.assertEqual(eligibility.graduation_verdicts(text, grad), want)

    def test_whole_description_is_read(self):
        late = "About us. " * 600 + "Candidates must be graduating in 2030."
        self.assertEqual(verdict("2027 Summer Analyst", late), "ineligible")

    def test_summer_in_a_full_time_title_never_makes_it_an_internship(self):
        for title in ["Full-Time Analyst - Summer 2028 Start", "Summer 2028 Full-Time Investment Banking Analyst",
                      "2028 Analyst Program (Summer Start)", "Summer 2028 Graduate Analyst",
                      "2028 Investment Banking Analyst Program - Summer 2028", "New Grad Analyst, Summer 2028",
                      "Summer 2028 Finance Rotation Program - Full Time"]:
            with self.subTest(title=title):
                kind = eligibility.job_kind(title)
                self.assertIn(kind, approval.MANUAL_KINDS, kind)
        self.assertIn(eligibility.job_kind("Analyst, Summer 2028", "This is a full-time position."),
                      approval.MANUAL_KINDS)
        for title in ["2027 Summer Analyst", "Summer 2027 Investment Banking Analyst",
                      "Summer Analyst, Investment Banking - Summer 2027", "2027 Summer Financial Analyst",
                      "Full-Time Summer Internship"]:
            self.assertEqual(eligibility.job_kind(title), "internship", title)

    def test_job_kinds(self):
        for title, kind in [("2027 Summer Analyst", "internship"), ("Finance Rotation Program Intern", "internship"),
                            ("Off-Cycle M&A Intern", "off_cycle"), ("Spring 2027 Intern", "off_cycle"),
                            ("Part-Time Research Analyst Internship", "part_time"),
                            ("2028 Full-Time Analyst", "full_time"), ("2028 Analyst Program", "full_time"),
                            ("Finance Rotation Program", "rotational"), ("FLDP 2028", "rotational"),
                            ("Investing Fellowship", "fellowship"), ("Spring Insight Program", "early_career"),
                            ("Credit Analyst", "unknown")]:
            with self.subTest(title=title):
                self.assertEqual(eligibility.job_kind(title), kind)


WD = "https://acme.wd5.myworkdayjobs.com"


def job(url, title="2027 Summer Analyst", firm="Acme Capital", location="New York, NY"):
    return {"url": url, "title": title, "firm": firm, "location": location}


class DedupeTests(unittest.TestCase):
    def test_canonical_urls(self):
        same = [("https://www.linkedin.com/jobs/view/summer-analyst-at-acme-4400000001?refId=a&trackingId=b",
                 "https://linkedin.com/jobs/view/4400000001/"),
                (f"{WD}/en-US/Careers/job/NY/Analyst_R123456?source=LinkedIn",
                 f"{WD}/Careers/job/NY/Analyst_R123456/apply/applyManually"),
                ("https://x.com/job?id=5&utm_source=li&gclid=1", "http://X.com/job/?id=5")]
        for a, b in same:
            self.assertEqual(dedupe.canonical_url(a), dedupe.canonical_url(b), a)

    def test_parameters_that_pick_the_job_are_kept(self):
        for a, b in [("https://x.com/job?id=5", "https://x.com/job?id=6"),
                     ("https://x.com/careers?gh_jid=1111", "https://x.com/careers?gh_jid=2222"),
                     ("https://x.com/job?source=a&ref=1", "https://x.com/job?source=a&ref=2"),
                     ("https://x.com/#/job/1", "https://x.com/#/job/2")]:
            self.assertNotEqual(dedupe.canonical_url(a), dedupe.canonical_url(b), a)

    def test_different_requisitions_are_never_merged(self):
        wd = f"{WD}/C/job/NY/Analyst_"
        for a, b in [(wd + "2025-12", wd + "2025-47"), (wd + "R_2025-12", wd + "R_2025-47"),
                     (wd + "R123456", wd + "R123457"), (wd + "R-2025-1", wd + "R-2025-2"),
                     ("https://x.com/job?refid=100", "https://x.com/job?refid=200"),
                     ("https://x.com/job?trk=100", "https://x.com/job?trk=200"),
                     ("https://x.com/jobs#job-1", "https://x.com/jobs#job-2")]:
            with self.subTest(a=a):
                self.assertNotEqual(dedupe.canonical_url(a), dedupe.canonical_url(b))
                self.assertNotEqual(dedupe.match(job(a, title="A"), [job(b, title="B")])[0], "same")
        self.assertEqual(dedupe.requisition(wd + "R123456-1"), dedupe.requisition(wd + "R123456"))

    def test_requisition_ids(self):
        for u, want in [(f"{WD}/en-US/C/job/NY/Analyst_R123456", ("workday:acme", "R123456")),
                        (f"{WD}/C/job/NY/Analyst_JR-20991-1", ("workday:acme", "JR-20991")),
                        ("https://boards.greenhouse.io/acme/jobs/7012345", ("greenhouse", "7012345")),
                        ("https://careers-acme.icims.com/jobs/10683/analyst/job", ("icims:careers-acme.icims.com", "10683")),
                        ("https://linkedin.com/jobs/view/4400000001", None),
                        ("https://acme.com/careers/analyst-2027", None)]:
            self.assertEqual(dedupe.requisition(u), want, u)

    def test_matches(self):
        have = [job(f"{WD}/en-US/C/job/NY/Analyst_R123456")]
        self.assertEqual(dedupe.match(job(f"{WD}/C/job/New-York/Summer-Analyst_R123456?source=x"), have)[0], "same")
        # two requisitions with identical titles stay two jobs
        self.assertIsNone(dedupe.match(job(f"{WD}/C/job/NY/Analyst_R999999"), have)[0])
        # the LinkedIn copy of it can't be proven to be the same one: flagged, not dropped
        self.assertEqual(dedupe.match(job("https://linkedin.com/jobs/view/4400000001", firm="Acme Capital, LLC",
                                          location="New York, NY, United States"), have)[0], "possible")
        for other in (job("https://x.com/1", location="Chicago, IL"), job("https://x.com/1", firm="Other Firm"),
                      job("https://x.com/1", title="2027 Summer Analyst - Credit")):
            self.assertIsNone(dedupe.match(other, have)[0])


class GateTests(unittest.TestCase):
    def rows(self, other_url, other_status, **mine):
        return [{"url": f"{WD}/en-US/C/job/NY/Analyst_R123456", "status": "new", "approved_at": "t", **mine},
                {"url": other_url, "status": other_status, "approved_at": ""}]

    def test_same_job_already_sent_under_another_url_is_refused(self):
        for status in approval.SENT:
            rows = self.rows(f"{WD}/C/job/Newark/Other-Slug_R123456", status)
            self.assertIn("another URL", approval.refusal(rows, rows[0]["url"], "url"))

    def test_other_requisitions_and_unsent_copies_do_not_block(self):
        for other, status in [(f"{WD}/C/job/NY/Analyst_R999999", "submitted"),
                              (f"{WD}/C/job/NY/Analyst_R123456", "review")]:
            rows = self.rows(other, status)
            self.assertIsNone(approval.refusal(rows, rows[0]["url"], "url"))

    def test_unknown_full_time_and_rotational_stay_manual(self):
        for kind in ("full_time", "rotational", "unknown"):
            rows = self.rows("https://x.com/1", "review", job_kind=kind)
            self.assertIn("by hand", approval.refusal(rows, rows[0]["url"], "url"))
        for kind in ("internship", "off_cycle", "part_time", ""):
            rows = self.rows("https://x.com/1", "review", job_kind=kind)
            self.assertIsNone(approval.refusal(rows, rows[0]["url"], "url"), kind)


# ---------- whole discovery runs ----------

# Runs find_jobs.main() from one version of the code, with the network replaced by fixed postings.
DISCOVER = r'''
import json, os, sys, types
code, jobs = sys.argv[1], json.loads(open(sys.argv[2]).read())
sys.path.insert(0, code); sys.argv = ["find_jobs.py", "--profile", "tester"]
os.environ["APIFY_TOKEN"] = "fake"; os.environ["FIRECRAWL_API_KEY"] = "fake"
class Client:
    def __init__(self, token): pass
    def actor(self, name):
        return types.SimpleNamespace(call=lambda run_input: {"defaultDatasetId": run_input["keywords"]})
    def dataset(self, q):
        return types.SimpleNamespace(iterate_items=lambda: iter(jobs["linkedin"]))
sys.modules["apify_client"] = types.SimpleNamespace(ApifyClient=Client)
import requests
class Reply:
    def __init__(self, data): self.data = data
    def raise_for_status(self): pass
    def json(self): return self.data
def get(url, **k):
    return Reply({"jobs": jobs["greenhouse"]} if "greenhouse" in url else jobs["lever"])
def post(url, **k):
    if "firecrawl" in url: return Reply({"data": {"json": {"jobs": jobs["careers"]}}})
    return Reply({"total": len(jobs["workday"]), "jobPostings": jobs["workday"]})
requests.get, requests.post = get, post
import find_jobs
assert find_jobs.__file__.startswith(code)
find_jobs.main()
'''

TITLES = ["2027 Investment Banking Summer Analyst", "Summer Analyst 2027 - Sales and Trading", "Private Equity Intern",
          "2027 Treasury Summer Intern", "2027 Summer Intern", "2027 Operations Summer Analyst",
          "2027 Summer Associate, Private Credit", "2027 Audit Intern", "Controllers Summer Analyst",
          "Full-Time Investment Banking Analyst", "2026 Equity Research Intern", "Credit Analyst",
          "2027 Unpaid Wealth Management Intern", "2027 Risk Management Internship", "Marketing Intern 2027",
          "Fund Finance Summer Analyst 2027", "2028 Analyst Program, Asset Management"]
DESCS = ["", "Summer 2027 program in investment banking.", "x " * 1600 + "2027",
         "Our investments team. Graduating in 2030. 2027"]


def postings():
    linkedin = [{"companyName": f"Firm {i % 5}", "title": t, "location": ["New York, NY", "Chicago, IL"][i % 2],
                 "postedDate": "2026-11-20", "description": DESCS[i % 4],
                 "applyType": "EASY_APPLY" if i % 6 == 0 else "EXTERNAL",
                 "url": f"https://www.linkedin.com/jobs/view/{4000000000 + i}?trk=x"}
                for i, t in enumerate(TITLES * 4)]
    linkedin += [dict(linkedin[0]), dict(linkedin[0], url=linkedin[0]["url"] + "&refId=2"), dict(linkedin[1], url="")]
    return {"linkedin": linkedin,
            "workday": [{"title": t, "locationsText": "New York, NY", "postedOn": "Posted Today",
                         "externalPath": f"/job/NY/x_R{100000 + i}"} for i, t in enumerate(TITLES)],
            "greenhouse": [{"title": t, "location": {"name": "Boston"}, "updated_at": "2026-11-01T00:00:00",
                            "absolute_url": f"https://boards.greenhouse.io/a/jobs/{7000000 + i}"}
                           for i, t in enumerate(TITLES)],
            # no description text here: since Phase 2, Lever and Greenhouse descriptions are kept and also count
            # for the year check, which the base code never saw (tested in test_sources.py)
            "lever": [{"text": t, "categories": {"location": "Remote"}, "hostedUrl": f"https://jobs.lever.co/a/{i}"}
                      for i, t in enumerate(TITLES)],
            "careers": [{"title": t, "location": "Stamford", "url": f"https://pe.example/jobs/{i}"}
                        for i, t in enumerate(TITLES)]}


FIRMS = [{"name": "WD Co", "workday": "https://wdco.wd1.myworkdayjobs.com/en-US/External"},
         {"name": "GH Co", "greenhouse": "a"}, {"name": "Lever Co", "lever": "a"},
         {"name": "PE Co", "careers_page": "https://pe.example/careers"}]

OLD_ROWS = ("firm,desk,title,location,posted,url,status,notes,found\n"
            "Firm 0,front,2027 Investment Banking Summer Analyst,\"New York, NY\",,https://old.example/1,"
            "submitted,\"kept, as is\",2026-10-01\n"
            "Firm 1,front,Old,,,https://www.linkedin.com/jobs/view/4000000001?trk=x,new,,2026-10-01\n")


def discover(code, workdir, search, profile="first_name: T\n", strip_summary=False):
    """One full find_jobs run in a fresh copy of `code`. Returns (printed output, tracker bytes)."""
    box = Path(workdir).resolve()
    for f in Path(code).glob("*.py"):
        (box / f.name).write_bytes(f.read_bytes())
    person = box / "profiles" / "tester"
    person.mkdir(parents=True)
    (person / "profile.yaml").write_text(profile)
    (person / "tracker.csv").write_text(OLD_ROWS)
    (box / "firms.yaml").write_text(yaml.safe_dump({"search": search, "firms": FIRMS}))
    (box / "jobs.json").write_text(json.dumps(postings()))
    r = subprocess.run([sys.executable, "-B", "-c", DISCOVER, str(box), str(box / "jobs.json")], cwd=box,
                       capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise AssertionError(r.stderr[-3000:])
    # the search summary (cost and coverage, added in Phase 3) comes last; compare what came before it
    out = r.stdout.split("\n--- search summary ---")[0]
    # Fix F: the per-run summary lines are new; the rest of the output must still match the base
    if strip_summary:
        out = "\n".join(l for l in out.split("\n") if not re.match(r"  (\d+ postings checked = |Added: )", l))
    return out.replace(str(box), "BOX"), (person / "tracker.csv").read_bytes()


class DiscoveryComparisonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old = Path(cls.tmp.name).resolve() / "base"
        cls.old.mkdir()
        tar = subprocess.run(["git", "archive", BASE], cwd=REPO, capture_output=True, check=True).stdout
        subprocess.run(["tar", "-x", "-C", str(cls.old)], input=tar, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def both(self, search, profile="first_name: T\n"):
        out = []
        for code in (self.old, REPO):
            with tempfile.TemporaryDirectory() as d:
                out.append(discover(code, d, search, profile, strip_summary=True))
        return out

    def test_full_discovery_run_is_identical_to_base_without_the_new_settings(self):
        variants = {"shared settings": SHARED,
                    "location filter": {**SHARED, "locations": ["New York"]},
                    "other year": {**SHARED, "year": "2028", "title_any_of": "analyst"}}
        for name, search in variants.items():
            with self.subTest(name=name):
                (out_a, csv_a), (out_b, csv_b) = self.both(search)
                self.assertEqual(csv_a, csv_b)
                self.assertEqual(out_a, out_b)
                if name != "other year":
                    self.assertGreater(csv_b.count(b"\n"), 10)  # it really added rows (3 are there already)

    def test_classifier_and_filter_match_base_on_every_title_and_description(self):
        code = ("import json,sys;sys.path.insert(0,sys.argv[1]);sys.argv=['find_jobs.py'];import classify,find_jobs\n"
                "titles,descs,s=json.loads(sys.stdin.read())\n"
                "print(json.dumps([[classify.categorize(t,d),find_jobs.keep({'title':t,'desc':d,'location':'NY'},s)]"
                " for t in titles for d in descs]))")
        words = ["Investment Banking", "Operations", "Audit", "Controllers", "Associate", "Full-Time", "MBA",
                 "Director", "Fundraising", "Wealth", "Underwriting", "Treasury", "Technology", "Research"]
        titles = TITLES + [f"2027 {a} {b} Summer Intern" for a in words for b in words]
        results = []
        for d in (self.old, REPO):
            with tempfile.TemporaryDirectory() as box:
                for f in Path(d).glob("*.py"):
                    (Path(box) / f.name).write_bytes(f.read_bytes())
                r = subprocess.run([sys.executable, "-B", "-c", code, str(Path(box).resolve())], cwd=box,
                                   input=json.dumps([titles, DESCS, SHARED]), capture_output=True, text=True,
                                   timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr)
                results.append(r.stdout)
        self.assertEqual(results[0], results[1])
        self.assertGreater(len(json.loads(results[1])), 800)


class ProfileDiscoveryTests(unittest.TestCase):
    def run_new(self, search, profile="require_approval: true\n"):
        import csv
        import io
        with tempfile.TemporaryDirectory() as d:
            out, data = discover(REPO, d, search, profile)
        return out, list(csv.DictReader(io.StringIO(data.decode())))

    def test_new_rows_get_reasons_and_never_enter_the_queue(self):
        for profile in ("require_approval: true\n", "first_name: T\n"):
            with self.subTest(profile=profile):
                out, rows = self.run_new(MINE, profile)
                old, new = rows[:2], rows[2:]
                self.assertEqual([r["status"] for r in old], ["submitted", "new"])  # untouched
                self.assertEqual([r["eligibility"] for r in old], ["", ""])
                self.assertTrue(new)
                self.assertEqual({r["status"] for r in new}, {"review", "ineligible"})
                for r in new:
                    self.assertEqual(r["status"] == "ineligible", r["eligibility"] == "ineligible")
                    self.assertTrue(r["eligibility_reason"] and r["job_kind"] and r["canonical_url"])
                    self.assertEqual(r["approved_at"] if "approved_at" in r else "", "")
                self.assertIn(" duplicates", out)
                self.assertEqual(approval.select(rows, "batch")[0], [])

    def test_no_duplicate_rows_across_urls_and_sources(self):
        _, rows = self.run_new(MINE)
        urls = [dedupe.canonical_url(r["url"]) for r in rows]
        self.assertEqual(len(urls), len(set(urls)))
        # the old tracker row is recognised although LinkedIn now sends a different tracking string
        self.assertEqual(sum("4000000001" in r["url"] for r in rows), 1)
        self.assertTrue(any("possible duplicate of" in r["notes"] for r in rows))


if __name__ == "__main__":
    unittest.main()
