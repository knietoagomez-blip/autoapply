"""T39: bulk skip / mark sent / retry later with Undo, saved views, CSV export."""
import csv
import io
import unittest

from playwright.sync_api import sync_playwright

from test_approval import YES, Base, row, url, echo_page_problems


class Fake:
    done = False


class BulkApiTests(Base):
    def setUp(self):
        self.box_ = self.box([row("a", "new", None), row("b", "reviewed", None), row("c", "submitted", None),
                              row("d", "check", None), row("e", "manual", None)], setting="")
        self.web_ = self.web(self.box_)

    def status(self):
        return {r["firm"]: r["status"] for r in self.box_.rows()}

    def bulk(self, action, *names, **kw):
        return self.web_.call("/api/bulk", {"action": action, "urls": [url(n) for n in names], **kw})

    def test_skip_sent_retry_change_the_right_rows(self):
        code, j = self.bulk("skip", "a", "b")
        self.assertEqual((code, j["done"], j["refused"]), (200, 2, []))
        self.assertEqual(self.status()["a"], "skipped")
        self.assertEqual(self.status()["b"], "skipped")
        self.assertEqual(j["counts"]["skipped"], 2)  # the tracker reply comes back too
        self.bulk("sent", "a")
        self.assertEqual(self.status()["a"], "submitted")
        self.bulk("retry", "b", "e")
        self.assertEqual((self.status()["b"], self.status()["e"]), ("retry_later", "retry_later"))
        self.assertEqual(self.status()["c"], "submitted")  # untouched

    def test_sent_rows_are_refused_for_skip_and_retry(self):
        for action in ("skip", "retry"):
            code, j = self.bulk(action, "c", "d")
            self.assertEqual((j["done"], len(j["refused"])), (0, 2), action)
            self.assertIn("already be sent", j["refused"][0]["why"])
        self.assertEqual((self.status()["c"], self.status()["d"]), ("submitted", "check"))

    def test_mark_sent_from_check_works_and_refuses_already_submitted(self):
        code, j = self.bulk("sent", "d", "c", "nope")
        self.assertEqual(j["done"], 1)
        self.assertEqual(self.status()["d"], "submitted")
        self.assertEqual({x["why"] for x in j["refused"]}, {"already marked sent", "not in the tracker"})

    def test_bad_requests(self):
        for body in ({"action": "burn", "urls": [url("a")]}, {"action": "skip", "urls": []},
                     {"action": "skip", "urls": "x"}, {"action": "skip", "urls": [1]}, {"action": "restore", "items": []}):
            self.assertEqual(self.web_.call("/api/bulk", body)[0], 400, body)
        self.assertEqual(self.status()["a"], "new")

    def test_refused_during_a_run(self):
        self.web_.m.RUNS["tester"] = Fake()
        code, j = self.bulk("skip", "a")
        self.assertEqual(code, 400)
        self.assertEqual(self.status()["a"], "new")

    def test_undo_restores_only_untouched_rows(self):
        code, j = self.bulk("skip", "a", "b")
        undo = j["undo"]
        self.assertEqual([u["status"] for u in undo], ["new", "reviewed"])
        self.bulk("sent", "b")  # a later change to b
        code, j = self.web_.call("/api/bulk", {"action": "restore", "items": undo})
        self.assertEqual(j["done"], 1)
        self.assertEqual((self.status()["a"], self.status()["b"]), ("new", "submitted"))

    def test_other_columns_survive(self):
        self.web_.call("/api/annotate", {"url": url("a"), "my_notes": "hi", "interviewing": True})
        self.bulk("skip", "a")
        r = self.box_.rows()[0]
        self.assertEqual((r["status"], r["my_notes"], r["interviewing"]), ("skipped", "hi", "yes"))


class BulkApprovalTests(Base):
    def setUp(self):
        self.box_ = self.box([row("ok", "new", YES), row("un", "new", ""), row("rl", "retry_later", YES),
                              row("rn", "retry_later", ""), row("sub", "submitted", YES)])
        self.web_ = self.web(self.box_)

    def by(self):
        return {r["firm"]: r for r in self.box_.rows()}

    def bulk(self, action, *names):
        return self.web_.call("/api/bulk", {"action": action, "urls": [url(n) for n in names]})

    def test_skip_removes_approval_and_undo_gives_it_back(self):
        code, j = self.bulk("skip", "ok")
        self.assertEqual((self.by()["ok"]["status"], self.by()["ok"]["approved_at"]), ("skipped", ""))
        self.web_.call("/api/bulk", {"action": "restore", "items": j["undo"]})
        self.assertEqual((self.by()["ok"]["status"], self.by()["ok"]["approved_at"]), ("new", YES))

    def test_retry_needs_approval_and_keeps_it(self):
        code, j = self.bulk("retry", "ok", "un")
        self.assertEqual(j["done"], 1)
        self.assertEqual(j["refused"][0]["why"], "Approve it first")
        self.assertEqual((self.by()["ok"]["status"], self.by()["ok"]["approved_at"]), ("retry_later", YES))
        self.assertEqual(self.by()["un"]["status"], "new")

    def test_sent_keeps_approval_and_sent_rows_still_refused(self):
        self.bulk("sent", "un")
        self.assertEqual((self.by()["un"]["status"], self.by()["un"]["approved_at"]), ("submitted", ""))
        self.assertEqual(self.bulk("skip", "sub")[1]["done"], 0)


class BulkPageTests(Base):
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
        self.web_ = self.web(self.sandbox)
        ctx = self.browser.new_context(accept_downloads=True)
        self.addCleanup(ctx.close)
        page = ctx.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        echo_page_problems(page, self)
        page.on("dialog", lambda d: (self.errors.append("dialog: " + d.message), d.dismiss()))
        page.goto(self.web_.base)
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()
        return page

    def tick(self, page, *names):
        for n in names:
            page.locator("tbody tr", has_text=f"Role {n}").locator("[data-u]").check()

    def status(self):
        return {r["firm"]: r["status"] for r in self.sandbox.rows()}

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def test_tick_skip_undo_and_selection_clears(self):
        page = self.open([row("a", "new", None), row("b", "new", None), row("c", "reviewed", None)], setting="")
        self.assertEqual(page.locator("#bkSkip").count(), 0)  # nothing ticked
        self.tick(page, "a", "b")
        page.locator("#bkSkip").click()
        page.locator(".bulktoast").wait_for()
        self.assertIn("2 skipped", page.locator(".bulktoast").inner_text())
        self.assertEqual((self.status()["a"], self.status()["b"], self.status()["c"]), ("skipped", "skipped", "reviewed"))
        self.assertEqual(page.locator("#bkSkip").count(), 0)  # selection cleared
        page.locator(".bulktoast button").click()
        page.wait_for_function("document.querySelectorAll('.bulktoast').length===0")
        page.wait_for_function("S.rows.filter(r=>r.status==='new').length===2")
        self.assertEqual((self.status()["a"], self.status()["b"]), ("new", "new"))

    def test_mark_sent_asks_before_doing_it(self):
        page = self.open([row("a", "new", None), row("b", "new", None)], setting="")
        self.tick(page, "a", "b")
        page.locator("#bkSent").click()
        self.assertIn("Mark 2 as sent?", page.locator("#bkSent").inner_text())
        self.assertEqual(self.status()["a"], "new")  # the first click changes nothing
        page.locator("#bkSent").click()
        page.locator(".bulktoast").wait_for()
        self.assertEqual((self.status()["a"], self.status()["b"]), ("submitted", "submitted"))

    def test_changing_the_selection_cancels_the_ask(self):
        page = self.open([row("a", "new", None), row("b", "new", None)], setting="")
        self.tick(page, "a")
        page.locator("#bkSent").click()
        self.tick(page, "b")
        self.assertIn("Mark 2 sent", page.locator("#bkSent").inner_text())

    def test_approval_mode_shows_only_sent_and_retry(self):
        page = self.open([row("a", "new", YES), row("b", "retry_later", YES)])
        self.tick(page, "a")
        self.assertEqual(page.locator("#bkSkip").count(), 0)
        self.assertEqual((page.locator("#bkSent").count(), page.locator("#bkRetry").count()), (1, 1))
        page.locator("#bkRetry").click()
        page.locator(".bulktoast").wait_for()
        self.assertEqual(self.status()["a"], "retry_later")

    def test_buttons_disabled_during_a_run(self):
        page = self.open([row("a", "new", None)], setting="")
        self.tick(page, "a")
        self.web_.m.RUNS["tester"] = Fake()
        page.evaluate("S.run={done:false};render()")
        self.assertTrue(page.locator("#bkSkip").is_disabled())

    def reload(self, page):
        page.reload()
        page.locator('#nav [data-s="apps"]').click()
        page.locator("tbody tr").first.wait_for()

    def views(self, page):
        return page.locator(".vchip .vc").all_inner_texts()

    def test_views_presets_save_apply_remove_reload(self):
        page = self.open([row("a", "new", None), row("b", "skipped", None), row("c", "submitted", None)], setting="")
        self.assertEqual(self.views(page), ["Front office to apply", "Needs a hand", "Sent"])
        page.locator(".vc", has_text="Sent").click()
        self.assertEqual(page.evaluate("S.filter"), "submitted")
        self.assertEqual(page.locator("tbody tr").count(), 1)
        self.assertEqual(page.locator(".vchip.on").inner_text().replace("×", "").strip(), "Sent")
        # save a view of the Skipped tab
        page.locator('.tab[data-f="skipped"]').click()
        page.locator("#vAdd").click()
        page.locator("#vName").fill("Old stuff")
        page.locator("#vName").press("Enter")
        self.assertEqual(self.views(page)[-1], "Old stuff")
        page.locator('.tab[data-f="all"]').click()
        page.locator(".vc", has_text="Old stuff").click()
        self.assertEqual((page.evaluate("S.filter"), page.locator("tbody tr").count()), ("skipped", 1))
        # duplicate name is refused, empty too
        page.locator("#vAdd").click()
        page.locator("#vName").fill("old STUFF")
        page.locator("#vName").press("Enter")
        self.assertIn("already have", page.locator(".verr").inner_text())
        page.locator("#vCancel").click()
        # survives reload, with the last filter remembered
        self.reload(page)
        self.assertIn("Old stuff", self.views(page))
        self.assertEqual(page.evaluate("S.filter"), "skipped")
        # remove
        page.locator('[aria-label="Remove view Old stuff"]').click()
        self.assertNotIn("Old stuff", self.views(page))
        self.reload(page)
        self.assertNotIn("Old stuff", self.views(page))
        self.assertEqual(len(self.views(page)), 3)

    def test_bad_saved_json_resets_and_limit_of_12(self):
        page = self.open([row("a", "new", None)], setting="")
        page.evaluate("localStorage.setItem('aa_views_tester','{not json')")
        self.reload(page)
        self.assertEqual(len(self.views(page)), 3)
        page.evaluate("localStorage.setItem('aa_views_tester',JSON.stringify(Array.from({length:12},(_, i)=>({name:'v'+i,filter:'all',q:'',sort:'found'}))))")
        self.reload(page)
        self.assertEqual(len(self.views(page)), 12)
        self.assertEqual(page.locator("#vAdd").count(), 0)

    def test_search_and_sort_are_saved_in_a_view(self):
        page = self.open([row("alpha", "new", None), row("beta", "new", None)], setting="")
        page.locator("#q").fill("beta")
        page.locator("#sort").select_option("firm")
        page.locator("#vAdd").click()
        page.locator("#vName").fill("Just beta")
        page.locator("#vName").press("Enter")
        page.locator("#q").fill("")
        self.assertEqual(page.locator("tbody tr").count(), 2)
        page.locator(".vc", has_text="Just beta").click()
        self.assertEqual((page.locator("tbody tr").count(), page.locator("#q").input_value()), (1, "beta"))

    def download(self, page, item):
        if not page.locator(item).count():
            page.locator("#expBtn").click()
        with page.expect_download() as d:
            page.locator(item).click()
        dl = d.value
        raw = open(dl.path(), "rb").read()
        return dl.suggested_filename, raw

    def test_export_this_view_and_everything(self):
        rows = [row("a", "new", None, notes="x", location="NYC, NY"), row("b", "submitted", None),
                row("=evil", "new", None), row("q", "new", None)]
        rows[2]["title"], rows[3]["title"] = "-1+1", 'He said "hi"\nline2'
        page = self.open(rows, setting="")
        page.locator('.tab[data-f="submitted"]').click()
        page.locator("#expBtn").click()
        self.assertIn("This view (1 job)", page.locator("#expView").inner_text())
        self.assertIn("Everything (4 jobs)", page.locator("#expAll").inner_text())
        name, raw = self.download(page, "#expView")
        self.assertRegex(name, r"^handsoff-[a-z0-9-]+-\d{4}-\d{2}-\d{2}\.csv$")
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        got = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
        self.assertEqual(got[0], "firm,title,location,desk,status,status_label,interviewing,posted,found,sent_on,closes,url,notes,my_notes".split(","))
        self.assertEqual(len(got), 2)
        self.assertEqual((got[1][0], got[1][4], got[1][5]), ("b", "submitted", "Submitted"))
        self.assertIn(b"\r\n", raw)
        name, raw = self.download(page, "#expAll")
        got = {r[0]: r for r in csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""))}
        self.assertEqual(len(got), 5)
        self.assertEqual(got["'=evil"][1], "'-1+1")  # formula guard on firm and title
        self.assertEqual(got["q"][1], 'He said "hi"\nline2')
        self.assertEqual(got["a"][2], "NYC, NY")
        self.assertTrue(got["b"][9])  # sent_on filled from history

    def test_export_works_during_a_run(self):
        page = self.open([row("a", "new", None)], setting="")
        page.evaluate("S.run={done:false};render()")
        name, raw = self.download(page, "#expAll")
        self.assertIn(b"Role a", raw)


if __name__ == "__main__":
    unittest.main()
