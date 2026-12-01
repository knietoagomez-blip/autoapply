import unittest
from unittest.mock import MagicMock, patch

import workday


class WorkdayTests(unittest.TestCase):
    def run_mock_steps(self, page):
        with (
            patch.object(workday, "start_application"),
            patch.object(workday, "authenticate"),
            patch.object(workday, "fill_page"),
            # the live picture reads the clock too, and one test here counts out the clock's values
            patch.object(workday.live_thumb, "snap"),
        ):
            return workday.run_steps(page, "https://example.com/job", {}, False)

    def test_submit_guard_uses_accessible_name_aria_label_and_value(self):
        for accessible_match, names in (
            (1, []),
            (0, ["Continue", "Submit application", None]),
            (0, ["", None, "Submit"]),
        ):
            with self.subTest(accessible_match=accessible_match, names=names):
                page = MagicMock()
                footer = page.locator.return_value.locator.return_value
                footer.count.return_value = 1
                button = footer.first
                button.and_.return_value.count.return_value = accessible_match
                button.evaluate.return_value = names
                with patch.object(workday, "pause") as pause:
                    self.assertEqual(self.run_mock_steps(page), "reviewed")
                pause.assert_called_once()
                button.click.assert_not_called()
                button.dispatch_event.assert_not_called()
                button.element_handle.assert_not_called()

    def test_prompt_types_and_waits_for_its_own_result_without_enter(self):
        page = MagicMock()
        box, option, other_option = MagicMock(), MagicMock(), MagicMock()
        page.locator.side_effect = {
            '[data-aa-prompt="1"]': MagicMock(first=box),
            "#owned": MagicMock(),
            "#other": MagicMock(),
        }.__getitem__
        box.evaluate.return_value = "#owned"
        owned = page.locator("#owned")
        owned.locator.return_value.locator.return_value.all.side_effect = [[], [option]]
        page.locator("#other").locator.return_value.locator.return_value.all.return_value = [other_option]
        option.evaluate.return_value = False
        option.inner_text.return_value = "LinkedIn"
        page.evaluate.return_value = [
            {"n": 0, "q": "Source", "chosen": ["Other"]},
            {"n": 1, "q": "Source", "chosen": ["LinkedIn"]},
        ]
        with patch.object(workday, "pause") as pause:
            workday.pick_prompt(page, {"n": 1, "q": "Source"}, "LinkedIn")
        box.fill.assert_called_once_with("LinkedIn")
        self.assertEqual(owned.locator.return_value.locator.return_value.all.call_count, 2)
        box.press.assert_called_once_with("Escape", timeout=2000)
        option.click.assert_called_once()
        other_option.click.assert_not_called()
        pause.assert_not_called()

    def test_gender_without_exact_match_pauses_without_checking_radio(self):
        page = MagicMock()
        page.evaluate.return_value = [
            {"q": "Gender", "ids": ["trans-male", "female"], "labels": ["Transgender Male", "Female"]}
        ]
        with patch.object(workday, "pause") as pause:
            workday.fill_radios(page, [{"match": "gender", "answer": "Male"}])
        page.locator.assert_not_called()
        pause.assert_called_once()
        self.assertEqual(workday.best_option(["Transgender Male", "Male"], "Male"), 1)
        self.assertEqual(workday.best_option(["United States (+1)"], "United States"), 0)

    def test_next_pauses_after_two_stalled_clicks(self):
        page = MagicMock()
        footer = page.locator.return_value.locator.return_value
        footer.count.return_value = 0
        button = MagicMock()
        button.and_.return_value.count.return_value = 0
        button.evaluate.return_value = ["Next"]
        handle = button.element_handle.return_value
        page.get_by_role.return_value.all.return_value = [button]
        page.evaluate.return_value = "My Experience"
        page.get_by_text.return_value.locator.return_value.count.return_value = 0

        def end_at_pause(*args):
            self.assertEqual(handle.click.call_count, 2)
            raise StopIteration

        with (
            patch.object(workday.time, "time", side_effect=[0, 16, 17, 33]),
            patch.object(workday, "pause", side_effect=end_at_pause) as pause,
            self.assertRaises(StopIteration),
        ):
            self.run_mock_steps(page)
        self.assertIn("Clicked Next twice", pause.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
