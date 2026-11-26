"""Browser tests for the "How Did You Hear About Us?" category prompt, on a mock copied from Hyperion's markup.
Runs headless with its own browser. Run: python test_source_picker.py"""
import json
import unittest
from unittest.mock import patch

from playwright.sync_api import sync_playwright

import workday

PREFS = [["LinkedIn"], ["job board", "job site"],
         ["company website", "company site", "career website", "careers website", "career site"],
         ["social media"], ["internet", "online"]]

HYPERION = ["Academia and Campus Events", "Career Websites", "Direct", "External Early Careers Sites and Platforms",
            "External Job Sites", "Offline Engagement", "Other", "Recruitment Agency", "Referral", "Social Media"]

# DATA: a list of options. A string is a selectable option; [name, [...]] is a category.
PAGE = r"""<body>
<ul role="listbox" data-automation-id="selectedItemList"><li role="presentation" data-automation-id="menuItem">
 <div role="option" data-automation-id="selectedItem"><p data-automation-id="promptOption">United States of America (+1)</p></div></li></ul>
<div data-automation-id="formField-source"><label for="source--source">How Did You Hear About Us?<abbr>*</abbr></label>
 <div data-automation-id="multiSelectContainer"><div data-automation-id="multiselectInputContainer">
  <input id="source--source" placeholder="Search" data-uxi-widget-type="selectinput">
  <div data-automation-id="promptAriaInstruction" id="count">0 items selected</div>
  <span data-automation-id="promptIcon">=</span></div><div id="chosen"></div></div></div>
<div id="portal"></div>
<script>
const DATA = __DATA__, OPT = __OPT__;
window.enters = 0; window.clicks = {}; window.picked = [];
const input = document.getElementById('source--source'), portal = document.getElementById('portal');
const close = () => portal.innerHTML = '';
function draw(items) {  // like ReactVirtualized: only rows near the visible area exist
  portal.innerHTML = '<div data-automation-id="activeListContainer" role="listbox" style="height:320px;overflow:auto;width:340px">' +
    `<div style="height:${items.length * 32}px;position:relative"></div></div>`;
  const list = portal.firstChild, inner = list.firstChild;
  const rows = () => {
    inner.innerHTML = '';
    const from = Math.floor(list.scrollTop / 32);
    items.slice(from, from + 11).forEach((item, k) => {
      const name = Array.isArray(item) ? item[0] : item;
      const row = document.createElement('div');
      row.setAttribute('data-automation-id', 'menuItem'); row.setAttribute('role', 'option');
      row.style = `position:absolute;top:${(from + k) * 32}px;height:32px;width:100%`;
      row.innerHTML = `<div data-automation-id="promptLeafNode"><div data-automation-id="promptOption">${name}</div></div>`;
      row.onclick = () => {
        const n = window.clicks[name] = (window.clicks[name] || 0) + 1;
        if (n <= (OPT.ignore || 0)) return;
        if (Array.isArray(item)) return setTimeout(() => draw(item[1]), OPT.delay || 0);
        window.picked.push(name);
        const shown = OPT.wrong || name;
        document.getElementById('chosen').innerHTML = `<ul role="listbox" data-automation-id="selectedItemList"><li data-automation-id="menuItem"><div role="option" data-automation-id="selectedItem"><p data-automation-id="promptOption">${shown}</p></div></li></ul>`;
        document.getElementById('count').innerText = '1 item selected, ' + shown;
      };
      inner.appendChild(row);
    });
  };
  list.onscroll = rows; rows();
}
input.onclick = () => { if (!portal.innerHTML) draw(DATA); };
document.addEventListener('keydown', e => { if (e.key === 'Enter') window.enters++; if (e.key === 'Escape') close(); });
</script>"""


def hyperion(**inside):
    """Hyperion's real top level. Sub-list contents are made up, except Social Media's single option."""
    subs = {"Social Media": ["Social Media"], **{k.replace("_", " "): v for k, v in inside.items()}}
    return [[name, subs.get(name, [name + " A", name + " B"])] for name in HYPERION]


class SourcePickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def run_picker(self, data, prefs=PREFS, **opt):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.set_content(PAGE.replace("__DATA__", json.dumps(data)).replace("__OPT__", json.dumps(opt)))
        workday.NOTES.clear()
        with patch.object(workday, "pause") as pause:
            workday.fill_prompts(page, [{"match": "how did you hear", "answer": "LinkedIn"}], set(), prefs)
        self.assertEqual(page.evaluate("window.enters"), 0)
        self.picked = page.evaluate("window.picked")
        self.clicks = page.evaluate("window.clicks")
        self.chosen = page.locator("#chosen").inner_text().strip()
        return pause

    def assert_picked(self, pause, name):
        pause.assert_not_called()
        self.assertEqual(self.picked, [name])
        self.assertEqual(self.chosen, name)

    def assert_blank_and_paused(self, pause):
        pause.assert_called_once()
        self.assertEqual(self.picked, [])
        self.assertEqual(self.chosen, "")

    def test_hyperion_linkedin_inside_job_sites(self):
        pause = self.run_picker(hyperion(External_Job_Sites=["Glassdoor", "Indeed", "LinkedIn Recruiter", "LinkedIn"]))
        self.assert_picked(pause, "LinkedIn")
        self.assertEqual(self.clicks, {"External Job Sites": 1, "LinkedIn": 1})

    def test_hyperion_dead_ends_fall_back_to_social_media(self):
        pause = self.run_picker(hyperion(External_Job_Sites=["Glassdoor", "Indeed"], Career_Websites=["Alpha", "Beta"]))
        self.assert_picked(pause, "Social Media")
        self.assertEqual(self.clicks, {"External Job Sites": 1, "Career Websites": 1, "Social Media": 2})

    def test_category_with_one_option_is_picked(self):
        self.assert_picked(self.run_picker(hyperion(External_Job_Sites=["Handshake"])), "Handshake")

    def test_every_click_needs_a_second_click(self):
        self.assert_picked(self.run_picker(hyperion(External_Job_Sites=["Indeed", "LinkedIn"]), ignore=1), "LinkedIn")
        self.assertEqual(self.clicks, {"External Job Sites": 2, "LinkedIn": 2})

    def test_gives_up_after_two_clicks(self):
        self.assert_blank_and_paused(self.run_picker(hyperion(), ignore=2))
        self.assertEqual(self.clicks, {"External Job Sites": 2})  # stops; doesn't try other categories

    def test_slow_sub_list_is_not_clicked_twice(self):
        pause = self.run_picker(hyperion(External_Job_Sites=["Indeed", "LinkedIn"]), delay=1200)
        self.assert_picked(pause, "LinkedIn")
        self.assertEqual(self.clicks["External Job Sites"], 1)

    def test_long_sub_list_is_scrolled(self):
        many = [f"Site {i}" for i in range(40)] + ["LinkedIn"] + [f"Site {i}" for i in range(40, 60)]
        self.assert_picked(self.run_picker(hyperion(External_Job_Sites=many)), "LinkedIn")

    def test_top_level_option_wins_without_opening_anything(self):
        self.assert_picked(self.run_picker(["Indeed", "Job Board", "LinkedIn"]), "LinkedIn")
        self.assertEqual(self.clicks, {"LinkedIn": 1})

    def test_preference_order(self):
        self.assert_picked(self.run_picker(["Internet Search", "Social Media", "Company Website", "Online Job Board"]),
                           "Online Job Board")

    def test_nothing_matches_stays_blank_and_records_options(self):
        pause = self.run_picker(["Offline Engagement", "Referral", "Other"])
        self.assert_blank_and_paused(pause)
        self.assertEqual(self.clicks, {})
        self.assertEqual(workday.NOTES[0]["levels"][0]["options"], ["Offline Engagement", "Referral", "Other"])

    def test_wrong_selection_pauses_to_check(self):
        pause = self.run_picker(["LinkedIn"], wrong="Referral")
        pause.assert_called_once()
        self.assertIn("Referral", pause.call_args.args[1])

    def test_keywords_are_whole_words(self):
        self.assertIsNone(workday.source_rank("Offline Engagement", PREFS))
        self.assertIsNone(workday.source_rank("External Early Careers Sites and Platforms", PREFS))
        self.assertEqual(workday.source_rank("External Job Sites", PREFS)[0], 1)
        self.assertEqual(workday.source_rank("Career Websites", PREFS)[0], 2)


if __name__ == "__main__":
    unittest.main()
