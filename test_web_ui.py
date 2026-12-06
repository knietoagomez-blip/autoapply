"""The approval controls, clicked in a real headless browser against a throwaway copy (see test_approval.py)."""
import unittest

from playwright.sync_api import sync_playwright

from test_approval import YES, Base, row, url


class WebUiTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, rows, **kw):
        self.sandbox = self.box(rows, **kw)
        web = self.web(self.sandbox)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        self.errors, self.dialogs, self.accept = [], [], True
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("dialog", lambda d: (self.dialogs.append(d.message), d.accept() if self.accept else d.dismiss()))
        page.goto(web.base)
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        return page

    def rows(self):
        return {r["firm"]: (r["status"], bool(r.get("approved_at"))) for r in self.sandbox.rows()}

    def menu(self, page, name):
        tr = page.locator("tbody tr", has_text=f"Role {name}")
        tr.locator("summary").click()
        return tr.locator(".menu")

    def tick(self, page, *names):
        for n in names:
            page.get_by_role("checkbox", name=f"Select {n}", exact=True).check()

    def test_app_name_and_favicon(self):
        page = self.open([row("A", "new")])
        self.assertEqual(page.title(), "HandsOff")
        self.assertEqual(page.locator(".brand b").inner_text(), "HandsOff")
        r = page.request.get(page.url.split("#")[0].rstrip("/") + "/favicon.png")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.headers["content-type"], "image/png")
        self.assertTrue(r.body().startswith(b"\x89PNG"))
        self.assertEqual(page.locator('link[rel="icon"]').get_attribute("href"), "/favicon.png")

    def test_wordmark_font(self):
        page = self.open([row("A", "new")])
        self.assertEqual(page.locator(".brand b .off").inner_text(), "Off")  # coral half
        r = page.request.get(page.url.split("#")[0].rstrip("/") + "/fonts/montserrat-800.woff2")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.headers["content-type"], "font/woff2")
        self.assertTrue(r.body().startswith(b"wOF2"))
        for part in ("cloud", "burst"):  # sidebar logo, cut out of the icon and inlined (no server route needed)
            mask = page.eval_on_selector(f".brand .logo .{part}", "e => getComputedStyle(e).webkitMaskImage || getComputedStyle(e).maskImage")
            self.assertIn("data:image/png;base64", mask)
        self.assertTrue(page.locator(".brand .logo").is_visible())
        self.assertNotIn("internships", page.locator(".brand").inner_text().lower())
        page.evaluate("document.fonts.ready")
        self.assertTrue(page.evaluate('document.fonts.check(\'800 33px "HandsOff Brand"\')'))
        self.assertEqual(page.request.get(page.url.split("#")[0].rstrip("/") + "/fonts/../web.py").status, 403)

    def test_headline_rotates(self):
        self.sandbox = self.box([row("A", "new")])
        web = self.web(self.sandbox)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.clock.install()
        page.goto(web.base)
        h = page.locator("#headline")
        h.wait_for()
        seen = [h.inner_text()]
        for _ in range(10):
            page.clock.run_for(10500)
            seen.append(h.inner_text())
        self.assertEqual(len(set(seen[:10])), 10)  # ten different lines, one every 10 seconds
        self.assertEqual(seen[10], seen[0])  # then it starts over
        self.assertTrue(all(t.endswith(".") for t in seen))

    def headlines_for(self, greeting, n):
        self.sandbox = self.box([row("A", "new")])
        if greeting:
            with open(self.sandbox.person / "profile.yaml", "a") as f:
                f.write(f"greeting: {greeting}\n")
        web = self.web(self.sandbox)
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.clock.install()
        page.goto(web.base)
        h = page.locator("#headline")
        h.wait_for()
        seen = []
        for _ in range(n):
            seen.append(h.inner_text())
            page.clock.run_for(10500)
        return seen

    def test_headline_greeting_only_for_that_profile(self):
        seen = self.headlines_for('"You got this."', 11)
        self.assertEqual(len(set(seen)), 11)  # 10 usual lines + one extra
        self.assertEqual(seen[10], "You got this.")
        self.assertEqual(sum(t == "You got this." for t in seen), 1)
        others = self.headlines_for("", 13)
        self.assertFalse(any(t == "You got this." for t in others))
        self.assertEqual(len(set(others)), 10)

    def test_single_approve_asks_first(self):
        page = self.open([row("a", "review"), row("b", "new")])
        menu = self.menu(page, "a")
        self.assertTrue(menu.locator("[data-one]").is_disabled())
        self.assertEqual(menu.locator('[data-v="new"]').count(), 0)  # no back door in the status list
        self.accept = False
        menu.locator("[data-approve]").click()
        page.wait_for_timeout(500)
        self.assertEqual(self.rows()["a"], ("review", False))
        self.accept = True
        menu = page.locator("tbody tr", has_text="Role a").locator(".menu")
        if not menu.is_visible():
            menu = self.menu(page, "a")
        menu.locator("[data-approve]").click()
        page.locator("tbody tr", has_text="Role a").locator(".p-new").wait_for()
        self.assertEqual(self.rows(), {"a": ("new", True), "b": ("new", False)})
        self.assertIn('Approve "Role a" at a?', self.dialogs[-1])
        self.assertFalse(self.menu(page, "a").locator("[data-one]").is_disabled())
        self.assertEqual(self.errors, [])

    def test_unapproved_new_rows_show_as_needs_review_and_buttons_are_off(self):
        page = self.open([row("a", "new"), row("b", "new")])
        self.assertEqual(page.locator("tbody .p-review").count(), 2)
        self.assertTrue(page.locator("#go").is_disabled())
        page.locator('#nav [data-s="overview"]').click()
        self.assertTrue(page.locator("#next5").is_disabled())
        self.assertEqual(page.locator("[data-one]:not([disabled])").count(), 0)

    def test_bulk_approve_then_bulk_apply_sends_only_approved_rows(self):
        page = self.open([row("a", "review"), row("b", "review"), row("c", "review"), row("d", "submitted", YES)])
        self.assertTrue(page.get_by_role("checkbox", name="Select d", exact=True).is_disabled())
        self.tick(page, "a", "b")
        page.locator("#bulkApprove").click()
        page.locator("tbody .p-new").nth(1).wait_for()
        self.assertEqual(self.rows(), {"a": ("new", True), "b": ("new", True), "c": ("review", False),
                                       "d": ("submitted", True)})
        self.tick(page, "a", "c")
        self.assertEqual(page.locator("#go").inner_text().strip(), "Apply to 1 selected")
        page.locator("#go").click()
        for _ in range(100):
            if self.sandbox.applied():
                break
            page.wait_for_timeout(100)
        self.assertEqual(self.sandbox.applied(), [url("a")])
        self.assertEqual(self.errors, [])

    def test_bulk_and_single_ineligible_and_skipped(self):
        page = self.open([row(n, "review") for n in "abc"] + [row("d", "new", YES)])
        page.locator('.tabsbar [data-f="all"]').click()  # Active hides ineligible and skipped rows
        self.tick(page, "a", "b")
        page.locator('[data-mark="ineligible"]').click()
        page.locator("tbody .p-ineligible").nth(1).wait_for()
        self.tick(page, "c", "d")
        page.locator('[data-mark="skipped"]').click()
        page.locator("tbody .p-skipped").nth(1).wait_for()
        self.assertEqual(self.rows(), {"a": ("ineligible", False), "b": ("ineligible", False),
                                       "c": ("skipped", False), "d": ("skipped", False)})
        self.menu(page, "c").locator('[data-v="ineligible"]').click()
        page.locator("tbody .p-ineligible").nth(2).wait_for()
        self.assertEqual(self.rows()["c"], ("ineligible", False))
        self.assertTrue(self.menu(page, "a").locator("[data-approve]").is_disabled())
        self.assertEqual(self.errors, [])

    def test_damaged_tracker_shows_a_lasting_error_and_recovers(self):
        page = self.open([row("a", "review")])
        good = self.sandbox.tracker.read_text()
        self.sandbox.tracker.write_text(good + ",".join("x" * 20) + "\n")
        page.reload()
        banner = page.locator("#trackerError")
        banner.wait_for()
        self.assertIn("line 3:", banner.inner_text())
        page.wait_for_timeout(4000)  # longer than a toast lasts
        self.assertTrue(banner.is_visible())
        self.sandbox.tracker.write_text(good)
        banner.wait_for(state="detached", timeout=15000)  # the 8 second refresh picks up the fix
        self.assertEqual(self.errors, [])

    def test_eligibility_reason_shows_only_for_rows_that_have_it(self):
        page = self.open([row("a", "review", "", job_kind="off_cycle", relevance_tier="1", eligibility="review",
                              eligibility_reason="no job description to check <b>x</b>"), row("b", "review", "")])
        lines = page.locator("tbody .why")
        self.assertEqual(lines.count(), 1)
        self.assertEqual(lines.inner_text(),
                         "Tier 1 \u00b7 off cycle \u00b7 review: no job description to check <b>x</b>")
        self.assertEqual(self.errors, [])

    def test_no_new_controls_when_off(self):
        page = self.open([row("a", "new", None)], setting="")
        for sel in ("#bulkApprove", "[data-mark]", "[data-approve]"):
            self.assertEqual(page.locator(sel).count(), 0, sel)
        menu = self.menu(page, "a")
        self.assertFalse(menu.locator("[data-one]").is_disabled())
        # the seven old statuses plus "Probably submitted" and "Check if sent" (known everywhere now)
        self.assertEqual(menu.locator("[data-st]").count(), 9)
        self.assertEqual(menu.locator('[data-v="submitted?"], [data-v="check"]').count(), 2)
        self.assertEqual(page.locator(".tabsbar .tab").count(), 8)  # Active, All, the old five, plus Interviewing (a flag, not a status)
        self.assertEqual(self.errors, [])

    def test_possibly_sent_rows_cannot_be_applied_to_when_off(self):
        page = self.open([row("a", "submitted?", None), row("b", "check", None)], setting="")
        self.assertTrue(self.menu(page, "a").locator("[data-one]").is_disabled())
        for name in ("a", "b"):
            self.assertTrue(page.locator(f'[data-u$="/{name}"]').is_disabled(), name)
        self.assertEqual(self.errors, [])


if __name__ == "__main__":
    unittest.main()
