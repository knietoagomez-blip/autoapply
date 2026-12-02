"""Profile card (Dec 2): header, read-only sections with Edit, readiness checklist, and section saves that keep other fields."""
import os
import unittest
from unittest import mock

import yaml
from playwright.sync_api import sync_playwright

import secret_store
from test_approval import Base, row

PROFILE = """first_name: "Alex"
last_name: "Rivera"
email: "alex@example.edu"
phone: "555-010-2233"
city: "Newark"
state: "New Jersey"
school: "Hudson University New Brunswick"
major: "Finance"
grad_year: 2028
gpa: "3.7"
linkedin_url: "https://www.linkedin.com/in/alexrivera"
accept_terms: true
essays:
  - keywords: [why]
    answer: "Because."
"""


class ProfileCardTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def setUp(self):
        super().setUp()
        secret_store.use(None)
        patch = mock.patch.dict(os.environ, {"HANDSOFF_NO_KEYCHAIN": "1"})
        patch.start()
        self.addCleanup(patch.stop)

    def open(self, profile=PROFILE):
        box = self.box([row("A", "new")])
        (box.person / "profile.yaml").write_text(profile)
        web = self.web(box)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto(web.base)
        page.locator('#nav [data-s="profile"]').click()
        page.locator(".pc-hero").wait_for()
        return page, box

    def test_header_tabs_and_readiness(self):
        page, _ = self.open()
        self.assertEqual(page.locator('#nav [data-s="profile"]').inner_text().strip(), "Profile")
        hero = page.locator(".pc-hero").inner_text()
        for text in ("Alex Rivera", "Finance · Hudson University New Brunswick · Class of 2028", "GPA 3.7", "in/alexrivera"):
            self.assertIn(text, hero)
        self.assertEqual(page.locator(".pc-av").inner_text(), "AR")
        self.assertIn("1", page.locator('[data-t="essays"]').inner_text())
        # name, school done; address, resume, Apify missing
        self.assertEqual(page.locator(".pc-bar").get_attribute("aria-valuenow"), "40")
        self.assertEqual(page.locator(".pc-todo li.ok").count(), 2)
        self.assertIn("+ Add street address", page.locator('[data-pc-sec="contact"]').inner_text())
        self.assertEqual(page.locator("#basicsForm [data-basic]").count(), 0)  # read-only until Edit
        self.assertEqual(self.errors, [])

    def test_section_edit_saves_one_field_and_keeps_the_rest(self):
        page, box = self.open()
        page.locator('[data-pc-sec="contact"] [data-pc-edit="contact"]').first.click()
        self.assertEqual(page.locator("#basicsForm [data-basic]").count(), 7)
        page.locator('[data-basic="postal_code"]').fill("07102")
        page.locator('[data-pc-sec="contact"] button[type="submit"]').click()
        page.locator('[data-pc-sec="contact"]:not(.pc-editing)').wait_for()
        saved = yaml.safe_load((box.person / "profile.yaml").read_text())
        self.assertEqual(saved["postal_code"], "07102")
        self.assertEqual((saved["first_name"], saved["school"], saved["gpa"], saved["accept_terms"]), ("Alex", "Hudson University New Brunswick", "3.7", True))
        self.assertEqual(saved["essays"][0]["answer"], "Because.")
        self.assertIn("07102", page.locator('[data-pc-sec="contact"]').inner_text())
        self.assertEqual(self.errors, [])

    def test_cancel_and_fix_links(self):
        page, _ = self.open()
        page.locator('[data-pc-fix="contact"]').click()
        self.assertEqual(page.locator('[data-pc-sec="contact"].pc-editing').count(), 1)
        page.locator("[data-pc-cancel]").click()
        self.assertEqual(page.locator(".pc-editing").count(), 0)
        page.locator('[data-pc-fix="key:APIFY_TOKEN"]').click()
        self.assertTrue(page.locator("#secretDlg").evaluate("d => d.open"))
        self.assertEqual(page.locator("#secretTitle").inner_text(), "APIFY_TOKEN")
        self.assertEqual(self.errors, [])

    def test_fresh_profile_opens_every_section_for_editing(self):
        page, box = self.open("first_name: \"\"\n")
        self.assertEqual(page.locator(".pc-hero h1").inner_text(), "Your profile")
        self.assertEqual(page.locator(".pc-editing").count(), 3)
        page.locator('#basicsForm button[type="submit"]').click()
        self.assertIn("needed", page.locator("#basicsStatus").inner_text())
        page.locator('[data-basic="first_name"]').fill("Sam")
        page.locator('[data-basic="last_name"]').fill("Lee")
        page.locator('[data-basic="email"]').fill("sam@example.edu")
        page.locator('#basicsForm button[type="submit"]').click()
        page.locator(".pc-hero h1", has_text="Sam Lee").wait_for()
        self.assertEqual(page.locator(".pc-editing").count(), 0)
        self.assertEqual(yaml.safe_load((box.person / "profile.yaml").read_text())["email"], "sam@example.edu")
        self.assertEqual(self.errors, [])

    def test_linkedin_link_only_for_https(self):
        page, _ = self.open(PROFILE.replace("https://www.linkedin.com/in/alexrivera", "javascript:alert(1)"))
        self.assertEqual(page.locator(".pc-hero a").count(), 0)
        self.assertEqual(page.locator('[data-pc-sec="you"] a').count(), 0)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
