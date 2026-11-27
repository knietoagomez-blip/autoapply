"""T12: work history "Add another" outside Workday (generic.py). Made-up jobs. Workday's own tests are test_experience.py."""
import unittest

from playwright.sync_api import sync_playwright

import experience
import generic

PROFILE = {"first_name": "Test", "last_name": "User", "experience": [
    {"title": "Analyst Intern", "company": "Example Capital", "location": "New York, NY", "from": "06/2026",
     "to": "08/2026", "current": False, "description": "Built models."},
    {"title": "Research Assistant", "company": "Sample University", "from": "09/2025", "current": True},
]}

PAGE = """
<h2>Education</h2>
<label for="sch">School</label><input id="sch">
<button type="button" onclick="return false">Add another</button>
<h2>Work Experience</h2>
<div id="jobs"></div>
<button type="button" id="add" onclick="addJob()">+ Add another</button>
<script>
let n = 0;
function addJob() {
  const i = n++;
  document.getElementById('jobs').insertAdjacentHTML('beforeend', `<div class="job">
    <label for="t${i}">Job Title</label><input id="t${i}">
    <label for="c${i}">Company</label><input id="c${i}">
    <label for="l${i}">Location</label><input id="l${i}">
    <label for="s${i}">Start Date</label><input id="s${i}" placeholder="MM/YYYY">
    <label for="e${i}">End Date</label><input id="e${i}" placeholder="MM/YYYY">
    <label><input type="checkbox" id="cur${i}"> I currently work here</label>
    <label for="d${i}">Role Description</label><textarea id="d${i}"></textarea></div>`);
}
addJob();
</script>
"""


class Experience(unittest.TestCase):
    def run_page(self, profile, html=PAGE, prefill=None):
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page()
            page.set_content(html)
            if prefill:
                page.fill("#t0", prefill)
            done = set()
            experience.fill_experience(page, profile, generic.LABEL_JS, done)
            experience.fill_experience(page, profile, generic.LABEL_JS, done)  # fill_all runs twice
            count = page.locator(".job").count()
            v = {i: page.locator(f"#{i}").input_value() for i in ("t0", "c0", "l0", "s0", "e0", "d0") }
            v1 = {i: page.locator(f"#{i}").input_value() for i in ("t1", "c1", "s1", "e1")} if count > 1 else {}
            cur = [page.locator(f"#cur{i}").is_checked() for i in range(count)]
            b.close()
        return count, v, v1, cur

    def test_adds_one_entry_per_job_and_fills(self):
        count, v, v1, cur = self.run_page(PROFILE)
        self.assertEqual(count, 2)
        self.assertEqual(v, {"t0": "Analyst Intern", "c0": "Example Capital", "l0": "New York, NY",
                             "s0": "06/2026", "e0": "08/2026", "d0": "Built models."})
        self.assertEqual(v1, {"t1": "Research Assistant", "c1": "Sample University", "s1": "09/2025", "e1": ""})
        self.assertEqual(cur, [False, True])

    def test_keeps_autofilled_values(self):
        count, v, _, _ = self.run_page(PROFILE, prefill="Summer Analyst")
        self.assertEqual(v["t0"], "Summer Analyst")
        self.assertEqual(v["c0"], "Example Capital")

    def test_no_experience_no_change(self):
        count, v, _, _ = self.run_page({"first_name": "Test"})
        self.assertEqual(count, 1)
        self.assertEqual(v["t0"], "")

    def test_kind_of(self):
        self.assertEqual(experience.kind_of("Job Title*"), "title")
        self.assertEqual(experience.kind_of("Employer"), "company")
        self.assertIsNone(experience.kind_of("School name"))
        self.assertIsNone(experience.kind_of("Preferred office location"))


if __name__ == "__main__":
    unittest.main()
