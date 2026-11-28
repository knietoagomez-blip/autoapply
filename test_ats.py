"""T50: the job system (ATS) column: detection, the ATS_MAP.md mapping, the backfill, runs, and the web app.
Made-up jobs only. Run: python test_ats.py"""
import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from playwright.sync_api import sync_playwright

import ats
import ats_backfill
import csvstore
import importer
from test_approval import Base, REPO, row, url
from test_web_alerts import Page as WebPage

LI = "https://www.linkedin.com/jobs/view/intern-at-x-1"


class Detect(unittest.TestCase):
    TABLE = [
        ("https://acme.wd1.myworkdayjobs.com/en-US/Ext/job/Intern_R1", "Workday"),
        ("https://wd3.myworkdaysite.com/recruiting/acme/job/1", "Workday"),
        ("https://job-boards.greenhouse.io/acme/jobs/1", "Greenhouse"),
        ("https://job-boards.eu.greenhouse.io/acme/jobs/1?gh_src=x", "Greenhouse"),
        ("https://boards.greenhouse.io/embed/job_app?token=1", "Greenhouse"),
        ("https://grnh.se/abc123", "Greenhouse"),
        ("https://www.acme.com/careers/job?gh_jid=123", "Greenhouse"),
        ("https://jobs.lever.co/acme/1", "Lever"),
        ("https://careers-acme.icims.com/jobs/1/job", "iCIMS"),
        ("https://abcd.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/job/1", "Oracle"),
        ("https://acme.taleo.net/careersection/2/jobdetail.ftl?job=1", "Taleo"),
        ("https://career4.successfactors.com/career?company=acme", "SuccessFactors"),
        ("https://career2.successfactors.eu/career?company=acme", "SuccessFactors"),
        ("https://acme.jobs.sapsf.com/job/1", "SuccessFactors"),
        ("https://jobs.smartrecruiters.com/Acme/1", "SmartRecruiters"),
        ("https://jobs.ashbyhq.com/acme/1", "Ashby"),
        ("https://acme.phenompeople.com/job/1", "Phenom"),
        ("https://www.oncampusnation.com/job/1", "OnCampusNation"),
        ("HTTPS://ACME.WD5.MYWORKDAYJOBS.COM/x", "Workday"),
        ("https://careers.acme.com/job/1?utm_source=linkedin.com", "Other"),
        ("https://www.adzuna.com/details/1", "Other"),
        ("https://notgreenhouse.io/acme", "Other"),                      # a look-alike host
        ("https://example.com/?next=https://jobs.lever.co/acme", "Other"),  # only the host counts
        ("https://greenhouse.io.example.com/x", "Other"),
        (LI, None), ("https://linkedin.com/jobs/view/1", None),
        ("import:abc123", None), ("", None), ("not a link", None), ("http://[bad", None),
    ]

    def test_url_table(self):
        for address, want in self.TABLE:
            with self.subTest(address):
                self.assertEqual(ats.from_url(address), want)
                if want:
                    self.assertIn(want, ats.NAMES)

    def test_support_levels(self):
        got = {n: ats.support(n) for n in ats.NAMES}
        self.assertEqual({n for n, s in got.items() if s == ats.TESTED}, {"Workday", "Greenhouse", "Phenom", "Oracle"})
        self.assertEqual({n for n, s in got.items() if s == ats.PARTIAL}, {"iCIMS"})
        self.assertEqual(len([s for s in got.values() if s == ats.UNTESTED]), len(ats.NAMES) - 5)

    def test_the_web_page_has_the_same_table(self):
        js = (REPO / "webapp" / "app" / "ats.js").read_text()
        table = re.search(r"const ATS_SUPPORT=\{(.*?)\};", js).group(1)
        self.assertEqual(dict(re.findall(r'(\w+):"([^"]+)"', table)), ats.SUPPORT)


class LinkedInMapping(unittest.TestCase):
    def of(self, firm, notes="", address=LI):
        return ats.explain({"firm": firm, "url": address, "notes": notes})

    def test_firms_listed_in_ats_map(self):
        for firm, want in [("Blackstone", "Workday"), ("The Carlyle Group", "Workday"),
                           ("Apollo Global Management, Inc.", "Workday"), ("TD Securities", "Workday"),
                           ("TD Bank", "Workday"), ("KKR", "Greenhouse"), ("FT Partners", "Greenhouse"),
                           ("Duetti", "Lever"), ("JPMorganChase", "Oracle"), ("BNY", "Oracle"),
                           ("RBC Capital Markets", "Phenom"), ("First Citizens Bank", "iCIMS"),
                           ("Citizens Bank", "Oracle"), ("New York Life Investments", "SuccessFactors"),
                           ("Point72", "Greenhouse"), ("Morgan Stanley", "Other"), ("Calvert", "Other"),
                           ("Jefferies", "Other"), ("Goldman Sachs", "Other")]:
            with self.subTest(firm):
                self.assertEqual(self.of(firm), (want, "ATS_MAP.md"))

    def test_names_verified_by_real_applications_match_exactly(self):
        for firm, want in [("Galaxy", "Greenhouse"), ("Galaxy, Inc.", "Greenhouse"), ("Galaxy Digital", "Greenhouse"),
                           ("Commerce Bank", "Phenom")]:
            with self.subTest(firm):
                self.assertEqual(self.of(firm), (want, "ATS_MAP.md"))
        self.assertEqual(self.of("Truist"), ("Workday", "ATS_MAP.md"))  # careers site is Phenom, Apply goes to Workday
        for firm in ("Greystone", "PFM", "Constellation", "CSM Corporation", "StepStone Group", "Alpine Investors"):
            with self.subTest("left unsettled: " + firm):
                self.assertEqual(self.of(firm)[0], "Unknown")
        for firm in ("Galaxy Entertainment", "Commerce Bank of Washington", "Commerce"):
            with self.subTest(firm):
                self.assertEqual(self.of(firm)[0], "Unknown")

    def test_text_after_a_bar_in_a_firm_name_is_ignored(self):
        # job sites add a tagline after "|": only the name in front of it is matched
        for firm, want in [("RRA Capital | CRE Bridge Lender", "Other"), ("RRA Capital|Lender", "Other"),
                           ("Galaxy | Digital Assets | Hiring", "Greenhouse"), ("Blackstone | Careers", "Workday")]:
            with self.subTest(firm):
                self.assertEqual(self.of(firm), (want, "ATS_MAP.md"))
        for firm in ("Made Up Capital | Blackstone", "| Blackstone", "Galaxy Entertainment | Galaxy"):
            with self.subTest(firm):
                self.assertEqual(self.of(firm)[0], "Unknown")  # nothing after the bar can match

    def test_verified_rows_hold_a_name_a_system_and_a_link_only(self):
        text = ats.MAP_FILE.read_text(encoding="utf-8")
        part = text[text.index("## Also verified"):text.index("## No direct feed")]
        rows = [[c.strip() for c in l.strip().strip("|").split("|")] for l in part.splitlines() if l.startswith("| ")]
        rows = [r for r in rows if r[0] != "Name on job sites"]
        self.assertGreater(len(rows), 40)
        for r in rows:
            with self.subTest(r[0]):
                self.assertEqual(len(r), 3)
                self.assertRegex(r[2], r"^https://[^\s?#]+$")

    def test_unlisted_or_unidentified_is_unknown(self):
        for firm in ("Made Up Capital", "", "BlackRock", "Moody's", "Citigroup Imposters", "Area Capital"):
            with self.subTest(firm):
                self.assertEqual(self.of(firm)[0], "Unknown")

    def test_every_employer_row_in_ats_map_is_read(self):
        table = ats.parse_map(ats.MAP_FILE.read_text(encoding="utf-8"))
        self.assertGreater(len(table), 60)
        self.assertTrue(set(table.values()) <= set(ats.NAMES))

    def test_easy_apply_and_an_earlier_runs_address_come_first(self):
        self.assertEqual(self.of("Blackstone", "Easy Apply")[0], "LinkedIn Easy Apply")
        self.assertEqual(self.of("Blackstone", "https://jobs.lever.co/b/1 | submitted"),
                         ("Lever", "company address from an earlier run"))
        # an unrecognised or LinkedIn address in the notes says nothing
        self.assertEqual(self.of("Blackstone", "https://careers.b.com/1 same job as " + LI)[0], "Workday")

    def test_mapping_is_only_for_linkedin_links(self):
        self.assertEqual(self.of("Blackstone", address="import:abc")[0], "Unknown")
        self.assertEqual(self.of("Blackstone", address="https://careers.b.com/1")[0], "Other")


class Landed(unittest.TestCase):
    def after(self, before, address):
        r = {"ats": before}
        ats.landed(r, address)
        return r["ats"]

    def test_real_address_replaces_the_guess(self):
        self.assertEqual(self.after("Unknown", "https://jobs.lever.co/a/1"), "Lever")
        self.assertEqual(self.after("Oracle", "https://a.wd1.myworkdayjobs.com/x"), "Workday")
        self.assertEqual(self.after("", "https://careers.a.com/1"), "Other")
        self.assertEqual(self.after("Unknown", "https://careers.a.com/1"), "Other")

    def test_what_is_known_is_not_lost(self):
        self.assertEqual(self.after("Phenom", "https://careers.a.com/1"), "Phenom")  # a firm's own front page
        self.assertEqual(self.after("Workday", LI), "Workday")
        self.assertEqual(self.after("Workday", "about:blank"), "Workday")

    def test_a_row_without_the_column_stays_without(self):
        r = {"url": LI}
        ats.landed(r, "https://jobs.lever.co/a/1")
        self.assertNotIn("ats", r)


def job(name, **extra):
    return {**row(name, "new"), **extra}


class Backfill(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for who in ("alex", "sam"):
            d = self.root / "profiles" / who
            d.mkdir(parents=True)
            rows = [job("Blackstone", url=LI), job("Made Up", url=LI + "2", status="review"), job("A", my_notes="mine", interviewing="yes"),
                    job("B", url="import:1", status="submitted")]
            csvstore.save_rows(rows, d / "tracker.csv", user_cols=True)
        self.tracker = self.root / "profiles" / "alex" / "tracker.csv"

    def run_main(self, *args):
        old, ats_backfill.ROOT = ats_backfill.ROOT, self.root
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                ats_backfill.main(list(args))
        finally:
            ats_backfill.ROOT = old
        return out.getvalue()

    def files(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_dry_run_counts_every_profile_and_writes_nothing(self):
        before = self.files()
        out = self.run_main()
        self.assertEqual(self.files(), before)
        self.assertIn("== alex: 4 jobs, 4 would change", out)
        self.assertIn("== sam: 4 jobs", out)
        self.assertRegex(out, r"Workday\s+2\s+2\s+Tested to review")
        self.assertRegex(out, r"Unknown\s+2\s+1\s+Untested")
        self.assertIn("ATS_MAP.md 1", out)
        self.assertIn("Dry run: nothing was written", out)

    def test_profiles_are_found_under_handsoff_data_dir(self):
        external = self.root / "external-data"
        person = external / "profiles" / "lee"
        person.mkdir(parents=True)
        csvstore.save_rows([job("Example", url=LI)], person / "tracker.csv")
        with mock.patch.dict("os.environ", {"HANDSOFF_DATA_DIR": str(external)}):
            out = self.run_main()
        self.assertIn("== lee: 1 jobs", out)
        self.assertNotIn("== alex:", out)

    def test_apply_backs_up_and_changes_only_the_new_column(self):
        before = csvstore.load_rows(self.tracker)
        original = self.tracker.read_bytes()
        sam = (self.root / "profiles" / "sam" / "tracker.csv").read_bytes()
        self.run_main("--profile", "alex", "--apply")
        after = csvstore.load_rows(self.tracker)
        self.assertEqual([r.pop("ats") for r in after], ["Workday", "Unknown", "Workday", "Unknown"])
        self.assertEqual(after, before)
        backups = list(self.tracker.parent.glob("tracker.before-ats-*.csv"))
        self.assertEqual([b.read_bytes() for b in backups], [original])
        self.assertEqual((self.root / "profiles" / "sam" / "tracker.csv").read_bytes(), sam)
        again = self.tracker.read_bytes()
        self.assertIn("nothing to change", self.run_main("--profile", "alex", "--apply"))
        self.assertEqual(self.tracker.read_bytes(), again)

    def test_a_filled_value_is_kept_but_unknown_is_worked_out_again(self):
        rows = csvstore.load_rows(self.tracker)
        rows[0]["ats"], rows[2]["ats"] = "Phenom", "Unknown"
        csvstore.save_rows(rows, self.tracker)
        self.run_main("--profile", "alex", "--apply")
        got = [r["ats"] for r in csvstore.load_rows(self.tracker)]
        self.assertEqual((got[0], got[2]), ("Phenom", "Workday"))

    def test_not_written_during_a_run(self):
        import os
        (self.tracker.parent / ".run.lock").write_text(str(os.getpid()))
        before = self.tracker.read_bytes()
        self.assertIn("NOT written", self.run_main("--profile", "alex", "--apply"))
        self.assertEqual(self.tracker.read_bytes(), before)


class Import(unittest.TestCase):
    HEADER = ["Company", "Role", "Status", "Link"]
    TABLE = [["Blackstone", "Intern", "Applied", "https://jobs.lever.co/b/9"]]

    def imported(self, existing):
        p = importer.plan(self.HEADER, self.TABLE, existing=existing, source="mine.csv")
        return p["rows"][-1]

    def test_new_rows_get_a_value_only_when_the_tracker_has_the_column(self):
        self.assertNotIn("ats", self.imported([job("Z")]))
        self.assertEqual(self.imported([job("Z", ats="Workday")])["ats"], "Lever")


class Runs(Base):
    """apply.py (with the sandbox's stand-in form filler)."""

    def test_an_old_tracker_gets_no_column(self):
        b = self.box([row("a", "new")], setting="")
        self.assertEqual(b.apply("--yes").returncode, 0)
        self.assertNotIn(b"ats", b.tracker.read_bytes().splitlines()[0].split(b",")[-1])
        self.assertNotIn("ats", b.rows()[0])

    def test_the_column_survives_a_run_and_a_new_link_gets_a_value(self):
        for setting in ("", "require_approval: true\n"):
            with self.subTest(setting=setting):
                b = self.box([row("a", "new", approved="2026-11-26T10:00:00-05:00", ats="Unknown")], setting=setting)
                self.assertEqual(b.apply("--yes").returncode, 0)
                self.assertEqual((b.rows()[0]["status"], b.rows()[0]["ats"]), ("reviewed", "Unknown"))
        b = self.box([row("a", "submitted", ats="Workday")], setting="")
        self.assertEqual(b.apply("--yes", url("typed")).returncode, 0)
        self.assertEqual([r["ats"] for r in b.rows()], ["Workday", "Workday"])


def rows(with_ats=True):
    made = [job("Alpha", url=url("alpha"), found="2026-11-20"), job("Beta", url=url("beta"), found="2026-11-21"),
            job("Gamma", url=url("gamma"), found="2026-11-22"), job("Delta", url=url("delta"), found="2026-11-23")]
    if with_ats:
        for r, name in zip(made, ("iCIMS", "Workday", "Lever", "")):
            r["ats"] = name
    return made


class WebFilter(WebPage):
    def apps(self, with_ats=True):
        w, page = self.open(rows(with_ats))
        page.click('#nav [data-s="apps"]')
        page.wait_for_selector("#view table")
        return w, page

    def firms(self, page):
        return [t.split(" ·")[0].strip() for t in page.locator("#view tbody td .rowmain .t + .s").all_inner_texts()] \
            or [t.split(" ·")[0].strip() for t in page.locator("#view tbody td .t + .s").all_inner_texts()]

    def test_badge_support_filter_and_sort(self):
        w, page = self.apps()
        line = lambda firm: " ".join(page.locator("#view tbody tr", has_text=firm).locator(".atsline").inner_text().split())
        self.assertEqual(line("Alpha"), "iCIMS Partial")
        self.assertEqual(line("Beta"), "Workday Tested to review")
        self.assertEqual(line("Gamma"), "Lever Untested")
        self.assertEqual(line("Delta"), "Unknown Untested")
        page.select_option("#atsFilter", "Workday")
        self.assertEqual(self.firms(page), ["Beta"])
        self.assertIn("Showing 1 of 4", page.inner_text("#view .tfoot"))
        page.select_option("#atsFilter", "")
        self.assertEqual(len(self.firms(page)), 4)
        page.select_option("#sort", "ats")
        self.assertEqual(self.firms(page), ["Beta", "Alpha", "Gamma", "Delta"])
        self.assertEqual(self.errors, [])

    def test_saved_view_and_reload_keep_the_job_system(self):
        w, page = self.apps()
        page.select_option("#atsFilter", "Lever")
        page.click("#vAdd")
        page.fill("#vName", "Levers")
        page.click('#vForm button[type="submit"]')
        saved = json.loads(page.evaluate("localGet('views_'+S.person)"))
        self.assertEqual(saved[-1]["ats"], "Lever")
        self.assertTrue(all("ats" not in v for v in saved[:-1]))  # older views are stored as before
        page.reload()
        page.wait_for_function("S.rows.length>0 && S.ats==='Lever'")
        page.click('#nav [data-s="apps"]')
        self.assertEqual(self.firms(page), ["Gamma"])
        page.locator(".vc", has_text="Needs a hand").click()
        self.assertEqual(page.evaluate("S.ats"), "")  # a view without one shows every job system
        self.assertEqual(self.errors, [])

    def test_a_tracker_without_the_column_looks_as_before(self):
        w, page = self.apps(with_ats=False)
        self.assertEqual(len(self.firms(page)), 4)
        self.assertEqual(page.locator(".atsline, #atsFilter").count(), 0)
        self.assertEqual(page.locator('#sort option[value="ats"]').count(), 0)
        self.assertNotIn("ats", w.call("/api/tracker")[1]["rows"][0])
        self.assertNotIn("ats", page.evaluate("HO.export.toCsv(S.rows,{}).split('\\r\\n')[0]").split(","))
        self.assertEqual(self.errors, [])


del WebPage  # its own tests run in test_web_alerts.py


if __name__ == "__main__":
    unittest.main()
