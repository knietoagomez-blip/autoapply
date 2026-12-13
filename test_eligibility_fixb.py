"""Fix B: eligibility.py graduation spans, sentence splitting, evidence quotes, class standing, return
programs, experience maximums, and find_jobs.save_description. Invented firms and posting text only; every
settings dict is built here so nothing depends on one person."""
import hashlib
import os
import stat
import tempfile
import unittest
from pathlib import Path

import dedupe
import eligibility
import find_jobs

# three different people
G28 = {"graduation": "2028-05", "internship_years": [2027], "fulltime_start_from": "2028-06"}
G29 = {"graduation": "2029-05", "internship_years": [2028], "fulltime_start_from": "2029-06"}
G29_RISING_JUNIOR = {"graduation": "2029-05", "internship_years": [2027], "fulltime_start_from": "2029-06"}
G27DEC = {"graduation": "2027-12", "internship_years": [2026], "fulltime_start_from": "2028-01"}

TITLE27 = "Summer 2027 Investment Banking Intern, Acme Capital"
TITLE28 = "Summer 2028 Investment Banking Intern, Acme Capital"


def ev(title, desc, settings=G28):
    return eligibility.assess(title, desc, settings)


class Base(unittest.TestCase):
    def status(self, title, desc, settings=G28):
        return ev(title, desc, settings)["eligibility"]

    def assertStatus(self, want, title, desc, settings=G28):
        got = ev(title, desc, settings)
        self.assertEqual(got["eligibility"], want, f"{desc!r} -> {got}")
        return got


class ClassYear(Base):
    def test_class_of_2028_vs_2029(self):
        self.assertStatus("eligible", TITLE27, "Open to Class of 2028 students.")
        self.assertStatus("ineligible", TITLE27, "Open to Class of 2029 students.")

    def test_other_people(self):
        self.assertStatus("eligible", TITLE28, "Open to Class of 2029 students.", G29)
        self.assertStatus("ineligible", TITLE28, "Open to Class of 2028 students.", G29)
        t = "Summer 2026 Investment Banking Intern, Acme Capital"
        self.assertStatus("eligible", t, "Class of 2027 only.", G27DEC)
        self.assertStatus("ineligible", t, "Class of 2028 only.", G27DEC)


class RangesAndMonthPairs(Base):
    def test_between_range(self):
        self.assertStatus("eligible", TITLE27, "Graduating between December 2027 and June 2028.")
        self.assertStatus("ineligible", TITLE27, "Graduating between December 2028 and June 2029.")

    def test_dash_range(self):
        self.assertStatus("ineligible", TITLE27, "Expected graduation December 2028 - June 2029.")
        self.assertStatus("eligible", TITLE27, "Expected graduation December 2027 - June 2028.")

    def test_range_for_another_person(self):
        self.assertStatus("eligible", TITLE28, "Graduating between December 2028 and June 2029.", G29)
        self.assertStatus("ineligible", TITLE28, "Graduating between December 2027 and June 2028.", G29)

    def test_month_pairs_include_may(self):
        for text in ("Graduating in May/June 2028.", "Graduating May-June 2028.",
                     "Graduating May or June 2028.", "Graduating Dec/May 2028."):
            with self.subTest(text=text):
                self.assertStatus("eligible", TITLE27, text)

    def test_month_pairs_exclude_other_class(self):
        for text in ("Graduating in May/June 2029.", "Graduating May-June 2029.",
                     "Graduating May or June 2029."):
            with self.subTest(text=text):
                self.assertStatus("ineligible", TITLE27, text)

    def test_month_pair_covers_first_month_not_only_second(self):
        # grad May 2028; "May/June 2028" must not read as June only, and a December 2027 grad is in "Dec/May 2028"
        self.assertStatus("eligible", "Summer 2026 Intern, Acme Capital", "Graduating Dec - May 2028.", G27DEC)
        self.assertEqual(eligibility._span("May", 2028, "June"),
                         (eligibility._index(2028, 5), eligibility._index(2028, 6)))
        self.assertEqual(eligibility._span("Dec", 2028, "May", "-"),
                         (eligibility._index(2027, 12), eligibility._index(2028, 5)))

    def test_range_after_another_year_in_the_sentence(self):
        for text in ("Acme Capital was founded in 2019 and is hiring students graduating between December 2027 and June 2028.",
                     "Posted in 2026: students graduating between December 2027 and June 2028 may apply."):
            with self.subTest(text=text):
                self.assertStatus("eligible", TITLE27, text)
        self.assertStatus("ineligible", TITLE27,
                          "Founded in 2019, we want students graduating between December 2028 and June 2029.")

    def test_graduation_verdicts_directly(self):
        grad = eligibility._index(2028, 5)
        self.assertEqual(eligibility.graduation_verdicts("Graduating between December 2027 and June 2028.", grad), [True])
        self.assertEqual(eligibility.graduation_verdicts("Graduating December 2028 - June 2029.", grad), [False])
        self.assertEqual(eligibility.graduation_verdicts("Class of 2018 hosts; graduating May/June 2028.", grad), [True])


class SentenceSplit(Base):
    def test_merged_bullets_split(self):
        parts = eligibility._sentences("Strong reporting. See functions.EducationBachelor degree.")
        self.assertIn("EducationBachelor degree.", parts)

    def test_camelcase_never_splits(self):
        for t in ("3 years of experience with FactSet preferred", "Knowledge of PowerPoint, BlackRock Aladdin a plus",
                  "Experience in McKinsey-style decks preferred"):
            self.assertEqual(len(eligibility._sentences(t)), 1)
            self.assertNotEqual(ev(TITLE27, "Summer analyst program. " + t + ".")["eligibility"], "ineligible")

    def test_brand_names_stay_whole(self):
        joined = " | ".join(eligibility._sentences("Use LinkedIn and ask a McKinsey alum."))
        self.assertIn("LinkedIn", joined)
        self.assertIn("McKinsey", joined)

    def test_merged_bullet_does_not_hide_the_graduation_year(self):
        got = ev(TITLE27, "Tools used in reporting.Class of 2029 students only.")
        self.assertEqual(got["eligibility"], "ineligible", got)


class ClassStanding(Base):
    def test_rising_juniors_only_title(self):
        t = "Rising Juniors Only Intern, Acme Capital"
        got = self.assertStatus("ineligible", t + " Summer 2027", "Join our team.")
        self.assertIn("Rising Juniors", got["eligibility_reason"])
        self.assertStatus("ineligible", t, "Join our team.")  # no year in the title: first internship year
        # grad 2029 recruiting in 2027 is a rising junior: never ineligible for that
        got = ev("Rising Juniors Only Summer 2027 Intern, Acme Capital", "Join our team.", G29_RISING_JUNIOR)
        self.assertNotEqual(got["eligibility"], "ineligible", got)

    def test_rising_juniors_only_in_text(self):
        self.assertStatus("ineligible", TITLE27, "Open to rising juniors only.")
        self.assertNotEqual(self.status(TITLE27, "Open to rising juniors only.", G29_RISING_JUNIOR), "ineligible")

    def test_rising_seniors_welcome_for_a_2028_grad(self):
        self.assertStatus("eligible", TITLE27, "This program is open to rising seniors.")

    def test_mention_without_only_is_review_not_ineligible(self):
        got = self.assertStatus("review", TITLE27, "Open to rising juniors.")
        self.assertIn("rising juniors", got["eligibility_reason"].lower())

    def test_seniors_are_not_rising_juniors(self):
        # a 2028 grad in summer 2027 is a rising senior; same text for a 2029 grad in 2028 (also rising senior)
        self.assertStatus("ineligible", TITLE28, "Open to rising juniors only.", G29)


class DegreeBars(Base):
    def test_mba_required_quote_has_mba(self):
        got = self.assertStatus("ineligible", TITLE27, "MBA candidates required.")
        self.assertIn("MBA", got["eligibility_reason"].split('"')[1])

    def test_mba_title(self):
        self.assertStatus("ineligible", "MBA Summer 2027 Associate Intern, Acme Capital", "Join us.")

    def test_graduate_intern_title_is_review(self):
        self.assertStatus("review", "Graduate Intern, Summer 2027, Acme Capital", "Join our team in New York.")

    def test_undergrad_mention_cancels_master_bar(self):
        self.assertNotEqual(self.status(TITLE27, "Open to bachelor's or master's students."), "ineligible")


class OfferedAndPreferred(Base):
    def test_degree_offered_is_not_a_bar(self):
        for d in ("Eligible master's students must have fewer than two years of relevant, full-time work experience.",
                  "Master's students are also eligible to apply.",
                  "MBA students may apply."):
            self.assertNotEqual(self.status(TITLE27, d), "ineligible", d)

    def test_degree_required_still_a_bar(self):
        self.assertStatus("ineligible", TITLE27, "Candidates must be enrolled in a master's program.")

    def test_graduation_preference_rules_nobody_out(self):
        for d in ("Graduating in 2029 preferred.", "Ideally graduating in 2029.",
                  "Graduating in 2029 is a plus.", "Graduating in 2029 strongly preferred."):
            self.assertNotEqual(self.status(TITLE27, d), "ineligible", d)

    def test_graduation_requirement_still_rules_out(self):
        self.assertStatus("ineligible", TITLE27, "Graduating in 2029.")


class ReturnPrograms(Base):
    def test_return_and_conversion_titles_are_review(self):
        for t in ("Return Intern, Summer 2027, Acme Capital", "Returning Intern Program 2027, Acme Capital",
                  "Intern Conversion Program Summer 2027, Acme Capital"):
            with self.subTest(title=t):
                got = self.assertStatus("review", t, "Join our team in New York.")
                self.assertIn("returning", got["eligibility_reason"])

    def test_never_eligible_even_if_dates_match(self):
        got = ev("Return Intern, Summer 2027, Acme Capital", "Class of 2028 students.")
        self.assertNotEqual(got["eligibility"], "eligible", got)

    def test_open_only_to_former_interns(self):
        got = self.assertStatus("ineligible", TITLE27, "This role is open only to former interns.")
        self.assertIn("former interns", got["eligibility_reason"].split('"')[1])


class FullTimeAndLateInternships(Base):
    def test_fulltime_before_graduation(self):
        got = self.assertStatus("ineligible", "Full-Time Analyst Starting July 2027, Acme Capital",
                                "Full-time analyst role. Start in July 2027.")
        self.assertIn("before you graduate", got["eligibility_reason"])

    def test_fulltime_start_after_graduation_not_barred_for_that(self):
        self.assertNotEqual(self.status("Full-Time Analyst 2029, Acme Capital", "Full-time position.", G29), "ineligible")

    def test_2028_internship_explicitly_accepting_may_2028_grads(self):
        self.assertStatus("eligible", TITLE28, "Open to students graduating May 2028 or earlier. Class of 2028 welcome.",
                          {"graduation": "2028-05", "internship_years": [2027, 2028], "fulltime_start_from": "2028-06"})
        self.assertStatus("eligible", TITLE28, "Recent graduates are welcome to apply.",
                          {"graduation": "2028-05", "internship_years": [2027, 2028], "fulltime_start_from": "2028-06"})
        self.assertStatus("review", TITLE28, "Recent graduates are welcome to apply.")

    def test_2028_internship_that_doesnt_say(self):
        self.assertStatus("review", TITLE28, "Join our team in Chicago and learn the business.")


class Ambiguous(Base):
    def test_ambiguous_wording_is_review(self):
        for d in ("Join our team and learn the business.", "Open to students from all backgrounds.",
                  "Graduate students welcome."):
            with self.subTest(d=d):
                self.assertStatus("review", TITLE27, d)

    def test_no_description_is_review(self):
        self.assertStatus("review", TITLE27, "")


class Evidence(Base):
    def test_quote_contains_match_when_sentence_is_long(self):
        filler = "Our teams value curiosity and collaboration across every office " * 5
        desc = filler + "and all candidates must be pursuing an MBA degree at an accredited school this fall."
        self.assertGreater(desc.index("MBA"), 140)
        got = self.assertStatus("ineligible", TITLE27, desc)
        quote = got["eligibility_reason"].split('"')[1]
        self.assertIn("MBA", quote)
        self.assertLess(len(quote), 200)

    def test_experience_quote_contains_the_years(self):
        filler = "Our teams value curiosity and collaboration across every office " * 5
        desc = filler + "and candidates should have at least 3 years of experience in finance."
        self.assertGreater(desc.index("3 years"), 140)
        got = ev(TITLE27, desc)
        if got["eligibility"] == "ineligible":
            self.assertIn("3 years", got["eligibility_reason"].split('"')[1])

    def test_quote_helper_includes_whole_match_and_ellipses(self):
        s = "a " * 100 + "MBA candidates" + " b" * 100
        m = __import__("re").search("MBA", s)
        q = eligibility._quote(s, m)
        self.assertIn("MBA", q)
        self.assertTrue(q.startswith("...") and q.endswith("..."))

    def test_guard_downgrades_missing_matched_words(self):
        status, reason = eligibility._guard("ineligible", 'requires an MBA: "we are a great firm"', "MBA")
        self.assertEqual(status, "review")
        self.assertTrue(reason.startswith("check by hand: "))

    def test_guard_keeps_good_quote(self):
        status, reason = eligibility._guard("ineligible", 'requires an MBA: "Must hold an  mba degree"', "MBA")
        self.assertEqual(status, "ineligible")
        self.assertFalse(reason.startswith("check by hand"))

    def test_guard_ignores_reasons_without_a_quote_and_other_statuses(self):
        self.assertEqual(eligibility._guard("ineligible", "the title says MBA", None)[0], "ineligible")
        self.assertEqual(eligibility._guard("review", 'x: "y"', "z")[0], "review")


class Experience(Base):
    def test_maximum_is_not_a_minimum(self):
        # through assess, with undergraduates offered so the degree rule stays out of it
        got = ev(TITLE27, "Undergraduates welcome. Eligible master's students must have fewer than two years "
                          "of full-time work experience.")
        self.assertNotEqual(got["eligibility"], "ineligible", got)

    def test_maximum_wordings_are_skipped_by_experience(self):
        for d in ("Candidates must have fewer than two years of full-time work experience.",
                  "Candidates need less than 2 years of professional experience.",
                  "No more than 3 years of work experience.",
                  "Up to 2 years of experience.",
                  "At most 2 years of experience.",
                  "Maximum of 3 years of work experience."):
            with self.subTest(d=d):
                self.assertIsNone(eligibility._experience(d)[0])

    def test_minimum_still_a_bar(self):
        for d in ("2+ years of experience required.", "Minimum of 3 years of experience.",
                  "Candidates must have at least two years of work experience."):
            with self.subTest(d=d):
                self.assertEqual(eligibility._experience(d)[0], "ineligible")
        got = self.assertStatus("ineligible", TITLE27, "Undergraduates welcome. 2+ years of experience required.")
        self.assertIn("2+", got["eligibility_reason"])

    def test_preferred_experience_is_never_a_bar(self):
        self.assertNotEqual(self.status(TITLE27, "3 years of experience preferred."), "ineligible")


class NotRequirements(Base):
    def test_posting_and_deadline_dates_are_not_graduation_dates(self):
        for d in ("Apply by March 2028. Posted 2026. Open to students.",
                  "Applications close in March 2029. Posted in 2026.",
                  "Deadline: December 2027."):
            with self.subTest(d=d):
                self.assertNotEqual(self.status(TITLE27, d), "ineligible")

    def test_preferred_never_rules_out(self):
        for d in ("Bachelor's degree preferred. MBA a plus.", "A master's degree is preferred.",
                  "A PhD is a plus."):
            with self.subTest(d=d):
                self.assertNotEqual(self.status(TITLE27, d), "ineligible")

    def test_associate_or_year_in_title_alone_never_excludes(self):
        for t in ("Associate Summer 2027 Intern, Acme Capital", "2028 Summer Analyst, Acme Capital",
                  "Summer 2027 Associate Intern, Acme Capital"):
            with self.subTest(t=t):
                self.assertNotEqual(self.status(t, "Join our team in Boston."), "ineligible")
        self.assertNotEqual(self.status("Summer Analyst 2028, Acme Capital", "Join our team.", G29), "ineligible")


class SaveDescription(unittest.TestCase):
    URL = "https://jobs.example.com/acme/123?utm_source=linkedin"

    def path_for(self, folder, url):
        name = hashlib.sha1(dedupe.canonical_url(url).encode("utf-8")).hexdigest()[:16] + ".txt"
        return Path(folder) / "descriptions" / name

    def test_writes_url_line_then_text_with_0600(self):
        with tempfile.TemporaryDirectory() as d:
            p = find_jobs.save_description(d, self.URL, "  Acme Capital summer analyst.\nClass of 2028.  ")
            self.assertEqual(p, self.path_for(d, self.URL))
            lines = p.read_text(encoding="utf-8").split("\n", 1)
            self.assertEqual(lines[0], "https://jobs.example.com/acme/123")
            self.assertEqual(lines[1], "Acme Capital summer analyst.\nClass of 2028.")
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)

    def test_same_posting_with_tracking_params_same_file(self):
        with tempfile.TemporaryDirectory() as d:
            a = find_jobs.save_description(d, "https://jobs.example.com/acme/123", "text")
            b = find_jobs.save_description(d, "https://jobs.example.com/acme/123?utm_source=x", "text")
            self.assertEqual(a, b)

    def test_empty_text_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            for text in ("", "   \n", None):
                self.assertIsNone(find_jobs.save_description(d, self.URL, text))
            self.assertFalse((Path(d) / "descriptions").exists() and list((Path(d) / "descriptions").iterdir()))

    def test_size_cap(self):
        with tempfile.TemporaryDirectory() as d:
            p = find_jobs.save_description(d, self.URL, "x" * (500 * 1024))
            self.assertLessEqual(p.stat().st_size, 200 * 1024)
            self.assertGreater(p.stat().st_size, 100 * 1024)
            self.assertEqual(find_jobs.MAX_DESCRIPTION_BYTES, 200 * 1024)

    def test_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            p = find_jobs.save_description(d, self.URL, "Analyst – café role")
            self.assertIn("café", p.read_text(encoding="utf-8"))

    def test_does_not_overwrite_a_larger_file_with_smaller_or_empty(self):
        with tempfile.TemporaryDirectory() as d:
            big = find_jobs.save_description(d, self.URL, "full posting text " * 50)
            before = big.read_bytes()
            find_jobs.save_description(d, self.URL, "short")
            self.assertEqual(big.read_bytes(), before)
            find_jobs.save_description(d, self.URL, "")
            self.assertEqual(big.read_bytes(), before)

    def test_larger_text_replaces_smaller(self):
        with tempfile.TemporaryDirectory() as d:
            p = find_jobs.save_description(d, self.URL, "short")
            find_jobs.save_description(d, self.URL, "a much longer posting text " * 10)
            self.assertIn("much longer", p.read_text(encoding="utf-8"))
            self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)

    def test_multibyte_over_cap_stays_utf8(self):
        with tempfile.TemporaryDirectory() as d:
            p = find_jobs.save_description(d, self.URL, "é€" * (200 * 1024))
            p.read_bytes().decode("utf-8")
            self.assertLessEqual(p.stat().st_size, 200 * 1024)

    def test_descriptions_folder_git_ignored(self):
        ignore = (Path(__file__).parent / ".gitignore").read_text()
        self.assertIn("descriptions/", ignore.split())


class StandingSuppression(Base):
    G28R = {"graduation": "2028-05", "internship_years": [2027], "fulltime_start_from": "2028-06"}

    def test_only_suppressed_when_own_standing_named(self):
        r = ev("Rising Junior and Senior Summer 2027 Internship",
               "Summer analyst program. Only rising juniors may apply to the X track.", self.G28R)
        self.assertNotEqual(r["eligibility"], "ineligible")

    def test_only_other_standing_still_blocks_without_mine(self):
        r = ev(TITLE27, "Only rising juniors may apply.", self.G28R)
        self.assertEqual(r["eligibility"], "ineligible")

    def test_standing_not_eligible_outside_internship_years(self):
        s = {"graduation": "2028-05", "internship_years": [2026], "fulltime_start_from": "2028-06"}
        r = ev(TITLE27, "Open to rising seniors. Summer analyst program.", s)
        self.assertNotEqual(r["eligibility"], "eligible")


class StandingInGradList(Base):
    T = "2027 Summer Internship - Data, Acme Capital"
    D = "Recent college graduate (Class of 2026 or 2027) or rising senior, with a degree in statistics."

    def test_rising_senior_in_list_is_review_not_ineligible(self):
        # the "or rising senior" alternative keeps the person in, as review (check by hand), never eligible
        r = ev(self.T, self.D, G28)
        self.assertEqual(r["eligibility"], "review")
        self.assertIn("class standing", r["eligibility_reason"])

    def test_year_outside_internship_years_is_review(self):
        s = {"graduation": "2028-05", "internship_years": [2026], "fulltime_start_from": "2028-06"}
        self.assertEqual(ev(self.T, self.D, s)["eligibility"], "review")

    def test_other_years_without_standing_stay_ineligible(self):
        d = "Recent college graduate (Class of 2026 or 2027), with a degree in statistics."
        self.assertEqual(ev(self.T, d, G28)["eligibility"], "ineligible")

    def test_other_standing_does_not_rescue(self):
        d = "Class of 2026 or 2027 graduates, or rising juniors."
        self.assertEqual(ev(self.T, d, G28)["eligibility"], "ineligible")


class FirstYearAnalyst(Base):
    def test_job_level_is_not_a_class_year(self):
        for t in ("FinTech Strategy and Business Development First Year Analyst",
                  "1st Year Associate, Strategy", "First-Year Analyst, Acme Capital"):
            r = ev(t + " 2027", "Join our team in New York.", G28)
            self.assertNotIn("freshmen or sophomores", r["eligibility_reason"], t)

    def test_student_wording_still_blocks(self):
        for t in ("First-Year Students Summer 2027 Program", "Freshman Insight Program 2027",
                  "First Year Undergraduate Internship 2027"):
            r = ev(t, "Join our team.", G28)
            self.assertEqual(r["eligibility"], "ineligible", t)


class Round3(Base):
    def test_excluded_standing_never_counts(self):
        for d in ("Class of 2029 only, no rising seniors.",
                  "Only rising juniors may apply. Rising seniors are not eligible.",
                  "Class of 2026 or 2027 graduates, or rising juniors. Rising seniors not eligible."):
            self.assertNotEqual(ev(TITLE27, d, G28)["eligibility"], "eligible", d)
            self.assertEqual(ev(TITLE27, d, G28)["eligibility"], "ineligible", d)

    def test_sophomore_rule_respects_mine_named_elsewhere(self):
        r = ev(TITLE27, "Open to rising sophomores only. Rising seniors may also apply.", G28)
        self.assertNotEqual(r["eligibility"], "ineligible")
        r = ev(TITLE27, "Open to rising sophomores only.", G28)
        self.assertEqual(r["eligibility"], "ineligible")

    def test_direct_graduation_match_needs_configured_year(self):
        s = {"graduation": "2028-05", "internship_years": [2026], "fulltime_start_from": "2028-06"}
        r = ev(TITLE27, "Open to students graduating May 2028.", s)
        self.assertEqual(r["eligibility"], "review")
        self.assertEqual(ev(TITLE27, "Open to students graduating May 2028.", G28)["eligibility"], "eligible")
        s2 = dict(s, internship_years=[])
        self.assertEqual(ev(TITLE27, "Open to students graduating May 2028.", s2)["eligibility"], "eligible")

    def test_month_alternatives_are_separate(self):
        g = {"graduation": "2028-06", "internship_years": [2027], "fulltime_start_from": "2028-07"}
        for t in ("Graduating May or August 2028.", "Graduating May/August 2028."):
            self.assertEqual(ev(TITLE27, t, g)["eligibility"], "ineligible", t)
        self.assertEqual(ev(TITLE27, "Graduating May/June 2028.", g)["eligibility"], "eligible")
        self.assertEqual(ev(TITLE27, "Graduating May - August 2028.", g)["eligibility"], "eligible")

    def test_clause_scoped_exceptions(self):
        r = ev(TITLE27, "Must graduate in 2029, and Excel skills preferred.", G28)
        self.assertEqual(r["eligibility"], "ineligible")
        r = ev(TITLE27, "To be eligible, candidates must be pursuing a PhD.", G28)
        self.assertEqual(r["eligibility"], "ineligible")

    def test_save_description_never_raises(self):
        with tempfile.TemporaryDirectory() as d:
            for bad in ("http://[bad", "https://exa mple.com/\x00", "http://[::1"):
                find_jobs.save_description(d, bad, "text")  # must not raise
            self.assertIsNone(find_jobs.save_description(d, "http://[bad", "text"))
            self.assertIsNone(find_jobs.save_description(None, "https://a.example.com/1", "text"))

    def test_first_line_is_canonical(self):
        with tempfile.TemporaryDirectory() as d:
            p = find_jobs.save_description(d, self.URL, "Summer analyst text.")
            self.assertEqual(p.read_text(encoding="utf-8").split("\n", 1)[0], "https://jobs.example.com/acme/123")

    def test_late_internship_year_gate(self):
        r = ev("Summer 2028 Investment Banking Intern, Acme Capital",
               "Open to students graduating May 2028.", G28)
        self.assertEqual(r["eligibility"], "review", r)
        self.assertIn("isn't a year you recruit for", r["eligibility_reason"])
        both = {"graduation": "2028-05", "internship_years": [2027, 2028], "fulltime_start_from": "2028-06"}
        r = ev("Summer 2028 Investment Banking Intern, Acme Capital", "Open to students graduating May 2028.", both)
        self.assertEqual(r["eligibility"], "eligible", r)

    def test_standing_needs_configured_years(self):
        s = {"graduation": "2028-05", "fulltime_start_from": "2028-06"}
        self.assertEqual(ev(TITLE27, "Open to rising seniors. Summer analyst program.", s)["eligibility"], "review")
        self.assertEqual(ev(TITLE27, "Open to rising seniors. Summer analyst program.", G28)["eligibility"], "eligible")

    def test_negation_must_be_attached(self):
        r = ev(TITLE27, "No prior experience is required for rising seniors.", G28)
        self.assertNotEqual(r["eligibility"], "ineligible", r)
        # a negation in the same sentence makes it a person's call (review), never a wrong ineligible
        self.assertEqual(ev(TITLE27, "Open to rising seniors, not juniors.", G28)["eligibility"], "review")
        for d in ("This role has no rising seniors.", "Excluding rising seniors.", "Rising seniors may not apply."):
            self.assertEqual(ev(TITLE27, d, G28)["eligibility"], "ineligible", d)

    def test_shared_year_ranges(self):
        g = {"graduation": "2028-06", "internship_years": [2027], "fulltime_start_from": "2028-07"}
        for t in ("Graduating May to August 2028.", "Graduating May through August 2028.",
                  "Graduating between May and August 2028."):
            self.assertEqual(ev(TITLE27, t, g)["eligibility"], "eligible", t)
        t = "Graduating May or August 2028 or January 2029 to March 2029."
        self.assertEqual(ev(TITLE27, t, g)["eligibility"], "ineligible", t)
        self.assertEqual(eligibility.graduation_verdicts(t, eligibility._index(2029, 2)), [True])

    URL = "https://jobs.example.com/acme/123?utm_source=linkedin"

    def test_not_open_to_standing(self):
        for d in ("This internship is not open to rising seniors.", "Not available to any rising seniors.",
                  "The program is closed to rising seniors.", "Not intended for rising seniors."):
            self.assertEqual(ev(TITLE27, d, G28)["eligibility"], "ineligible", d)
        self.assertEqual(ev(TITLE27, "This internship is open to rising seniors.", G28)["eligibility"], "eligible")

    def test_date_list_with_comma_and_keeps_last_date(self):
        d = "Eligible graduation dates include December 2027, May 2028, and August 2028."
        for g, want in (("2028-08", "eligible"), ("2027-12", "eligible"), ("2028-05", "eligible"), ("2029-01", "ineligible")):
            st = {"graduation": g, "internship_years": [2026 if g == "2027-12" else 2027], "fulltime_start_from": "2029-06"}
            title = "Summer 2026 Intern, Acme Capital" if g == "2027-12" else TITLE27
            self.assertEqual(ev(title, d, st)["eligibility"], want, g)



class StandingAndWindow(unittest.TestCase):
    """A standing that is a second requirement doesn't override the graduation window."""
    def test_both_required_stays_ineligible(self):
        import eligibility
        st = {"graduation": "2028-05", "internship_years": [2027]}
        r = eligibility.assess("2027 Summer Analyst Intern",
                               "Applicants must be rising seniors graduating between December 2027 and March 2028.", st)
        self.assertEqual(r["eligibility"], "ineligible", r)
        r = eligibility.assess("2027 Summer Analyst Intern", "Applicants must be rising seniors or current juniors and "
                               "must graduate between December 2027 and March 2028.", st)
        self.assertEqual(r["eligibility"], "ineligible", r)
        r = eligibility.assess("2027 Summer Analyst Intern", "Applicants must be rising seniors and either graduate in "
                               "December 2027 or currently be enrolled in a combined degree program.", st)
        self.assertNotEqual(r["eligibility"], "eligible", r)
        r = eligibility.assess("2027 Summer Analyst Intern", "This internship is not open to students graduating in "
                               "December 2027 or rising seniors.", st)
        self.assertNotEqual(r["eligibility"], "eligible", r)
        r = eligibility.assess("2027 Summer Internship - Data",
                               "Recent college graduate (Class of 2026 or 2027) or rising senior, with a degree in Finance.", st)
        self.assertEqual(r["eligibility"], "review", r)
        for d in ("This internship is unavailable to students graduating in December 2027 or rising seniors.",
                  "Students graduating in December 2027 or rising seniors are barred from applying."):
            self.assertNotEqual(eligibility.assess("2027 Summer Analyst Intern", d, st)["eligibility"], "eligible", d)


class ClosingCodexCases(unittest.TestCase):
    def test_three_cases(self):
        import eligibility
        st = {"graduation": "2028-05", "internship_years": [2027]}
        t = "2027 Summer Analyst Intern"
        self.assertEqual(eligibility.assess(t, "Only currently enrolled master's students are eligible. "
                                               "Expected graduation: May 2028.", st)["eligibility"], "ineligible")
        self.assertNotEqual(eligibility.assess(t, "Applicants must graduate in May 2028. Rising juniors only need to "
                                                  "submit an unofficial transcript.", st)["eligibility"], "ineligible")
        self.assertEqual(eligibility.assess(t, "Applicants must graduate by December 2027 with a preferred major in "
                                               "economics. Rising seniors are encouraged to apply.", st)["eligibility"],
                         "ineligible")
        self.assertNotEqual(eligibility.assess(t, "May 2029 graduates preferred.", st)["eligibility"], "ineligible")
        self.assertEqual(eligibility.assess(t, "Eligible applicants must be currently enrolled in a master's program. "
                                               "Expected graduation: May 2028.", st)["eligibility"], "ineligible")
        self.assertEqual(eligibility.assess(t, "Applicants must graduate by December 2027, ideally graduating in May "
                                               "2027. Rising seniors are encouraged to apply.", st)["eligibility"],
                         "ineligible")
        self.assertNotEqual(eligibility.assess(t, "Applicants must graduate in May 2028. Rising juniors only receive "
                                                  "housing assistance if they relocate.", st)["eligibility"], "ineligible")
        self.assertEqual(eligibility.assess(t, "This program is for rising juniors only.", st)["eligibility"], "ineligible")
        self.assertEqual(eligibility.assess(t, "Applicants are eligible to apply if they are currently pursuing a "
                                               "master's degree and expect to graduate in May 2028.", st)["eligibility"],
                         "ineligible")
        self.assertEqual(eligibility.assess(t, "To be eligible for this program, you need to be pursuing a master's "
                                               "degree with an expected graduation date of May 2028.", st)["eligibility"],
                         "ineligible")
        self.assertNotEqual(eligibility.assess(t, "Open to sophomores. Rising seniors interested in future "
                                                  "opportunities should join our talent community.", st)["eligibility"],
                            "eligible")
        self.assertEqual(eligibility.assess(t, "Candidates may apply if currently enrolled in a master's degree program. "
                                               "Expected graduation: May 2028.", st)["eligibility"], "ineligible")
        self.assertNotEqual(eligibility.assess(t, "This internship is open only to rising sophomores. Rising seniors "
                                                  "should apply to our full-time analyst program.", st)["eligibility"],
                            "eligible")
        for d in ("This internship is only open to rising sophomores. Applicants must graduate in May 2028. Rising "
                  "seniors are encouraged to apply.",
                  "This internship is open to sophomores. Rising seniors will mentor interns throughout the program.",
                  "Master's students are welcome to apply if enrolled full-time. Applicants must graduate in May 2028.",
                  "Applicants may have up to 2 years of internship experience and must have at least 3 years of "
                  "full-time work experience. Applicants must graduate in May 2028."):
            self.assertNotEqual(eligibility.assess(t, d, st)["eligibility"], "eligible", d)
        self.assertEqual(eligibility.assess(t, "Open to current juniors. Expected graduation:December 2028.", st)
                         ["eligibility"], "ineligible")
        self.assertNotEqual(eligibility.assess(t, "Applicants who are currently juniors will not be considered.", st)
                            ["eligibility"], "eligible")
        for d in ("Open to rising seniors. Expected graduation:Between December 2027 and March 2028.",
                  "Candidates should graduate between December 2027 and March 2028, preferably in December 2027. "
                  "Open to rising seniors."):
            self.assertNotEqual(eligibility.assess(t, d, st)["eligibility"], "eligible", d)
        self.assertNotEqual(eligibility.assess(t, "Current sophomores are not being considered for this program.",
                                               {"graduation": "2029-05", "internship_years": [2027]})["eligibility"],
                            "eligible")
        self.assertNotEqual(eligibility.assess("2027 Spring Off-Cycle Analyst", "Open to undergraduate students. Expected "
                                               "graduation:Candidates must complete their studies by December 2027.",
                                               st)["eligibility"], "eligible")
        self.assertNotEqual(eligibility.assess(t, "This internship is open to students entering their final year of "
                                                  "undergraduate study. Rising juniors should apply to our Early Insights "
                                                  "Program.", {"graduation": "2029-05", "internship_years": [2027]})
                            ["eligibility"], "eligible")
        for d in ("Applicants must be in their second year of undergraduate study. We are unable to consider "
                  "applicants who are currently juniors.",
                  "Applicants must be in their second year of undergraduate study. Students who are currently juniors "
                  "are encouraged to explore our Summer Analyst Program."):
            self.assertNotEqual(eligibility.assess(t, d, st)["eligibility"], "eligible", d)
        for d in ("Current sophomores are encouraged to apply separately for our Early Insights Program.",
                  "Applicants must be entering the final year of their undergraduate studies. Rising juniors are "
                  "eligible for the firm's early insight program.",
                  "Internship applicants must have completed three years of undergraduate study by the start date. We "
                  "also offer a separate fellowship. Current sophomores are eligible for the fellowship."):
            st29 = {"graduation": "2029-05", "internship_years": [2027]}
            self.assertNotEqual(eligibility.assess(t, d, st29)["eligibility"], "eligible", d)
        for d in ():
            self.assertNotEqual(eligibility.assess(t, d, st)["eligibility"], "eligible", d)
        self.assertNotEqual(eligibility.assess(t, "Candidates must be graduating in May 2028. At least 2 years of "
                                                  "experience in formal or less structured work environments is "
                                                  "required.", st)["eligibility"], "eligible")
        self.assertEqual(eligibility._MAX_AFTER.match(" of relevant experience or less experience with an advanced degree"),
                         None)
        self.assertNotEqual(eligibility.assess(t, "Candidates must be graduating in May 2028. 2 years or less of "
                                                  "experience.", st)["eligibility"], "ineligible")
        self.assertEqual(eligibility.assess(t, "Open to rising seniors. Expected graduation:Fall 2027.", st)
                         ["eligibility"], "ineligible")
        self.assertNotEqual(eligibility.assess(t, "Applicants must be graduating in May 2028. Returning interns only "
                                                  "need to submit an updated resume.", st)["eligibility"], "ineligible")
        self.assertNotEqual(eligibility.assess(t, "Applicants must graduate in May 2028. Rising juniors only: Please "
                                                  "upload an unofficial transcript.", st)["eligibility"], "ineligible")
        self.assertNotEqual(eligibility.assess(t, "Ideally graduating in 2029.", st)["eligibility"], "ineligible")

if __name__ == "__main__":
    unittest.main()
