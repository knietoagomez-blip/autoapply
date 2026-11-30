"""R25: measure first paint and app readiness in the browser with a large tracker."""
import base64
from unittest.mock import patch

import logos
import webext
from test_approval import row, url
from test_web_theme import ThemeBase


ROW_COUNT = 500

INSTRUMENT = r"""(() => {
  const metrics = window.__loadMetrics = {firstPaint: null, firstContentfulPaint: null, ready: null, readyRows: 0};
  let navClicked = false;
  try {
    new PerformanceObserver(list => {
      for (const entry of list.getEntries()) {
        if (entry.name === "first-paint" && metrics.firstPaint === null)
          metrics.firstPaint = entry.startTime;
        if (entry.name === "first-contentful-paint" && metrics.firstContentfulPaint === null)
          metrics.firstContentfulPaint = entry.startTime;
      }
    }).observe({type: "paint", buffered: true});
  } catch (_) {}
  const poll = () => {
    try {
      const nav = document.querySelector('#nav [data-s="apps"]');
      const view = document.querySelector("#view");
      if (typeof S !== "undefined" && S.rowsFor === S.person && S.rows.length === 500 &&
          nav && view && view.childElementCount > 0 && !navClicked) {
        navClicked = true;
        nav.click();
      }
      if (navClicked && S.screen === "apps" && document.querySelector("#view tbody tr")) {
        metrics.readyRows = S.rows.length;
        metrics.ready = performance.now();
        return;
      }
    } catch (_) {}
    requestAnimationFrame(poll);
  };
  requestAnimationFrame(poll);
})();"""


class LoadTimeTests(ThemeBase):
    def test_first_paint_and_ready_with_500_tracker_rows(self):
        # Keep the default logo requests and image rendering in the measured flow, but make the
        # route hermetic: the API returns a tiny PNG and never contacts a company's website.
        tiny_png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+j6HYAAAAASUVORK5CYII="
        )
        logo_requests = []

        def local_logo(_web, _name, args):
            logo_requests.append(args.get("firm", [""])[0])
            return webext.Raw(tiny_png, "image/png")

        patcher = patch.object(logos, "handle", local_logo)
        patcher.start()
        self.addCleanup(patcher.stop)
        rows = []
        for i in range(ROW_COUNT):
            item = row("Example Firm", "new", desk="middle", location="New York", found="2026-11-30")
            item["title"] = f"Role Load{i:03d}"
            item["url"] = url(f"load-{i:03d}")
            rows.append(item)
        page = self.open(rows=rows, init=INSTRUMENT)
        page.wait_for_function(
            "window.__loadMetrics && window.__loadMetrics.ready !== null && "
            "window.__loadMetrics.firstPaint !== null && "
            "window.__loadMetrics.firstContentfulPaint !== null"
        )
        first_paint, fcp, ready, loaded = page.evaluate(
            "[__loadMetrics.firstPaint, __loadMetrics.firstContentfulPaint, "
            "__loadMetrics.ready, __loadMetrics.readyRows]"
        )
        self.assertEqual(loaded, ROW_COUNT)
        print(
            "R25 browser timing (500 rows): "
            f"first paint {first_paint:.0f} ms (nominal 1000 ms, 25% tolerance); "
            f"FCP {fcp:.0f} ms; app ready {ready:.0f} ms "
            "(nominal 2000 ms, 25% tolerance)"
        )
        self.assertLessEqual(first_paint, 1250, f"first paint was {first_paint:.0f} ms")
        self.assertLessEqual(ready, 2500, f"app ready was {ready:.0f} ms")

        # Readiness includes data and rendered navigation; verify its click and filter handlers work.
        page.locator('#nav [data-s="apps"]').click()
        page.locator("#view .flogo img").first.wait_for()
        self.assertIn("Example Firm", logo_requests)
        page.locator("#q").fill("Load499")
        page.locator('#view tbody tr').wait_for()
        self.assertEqual(page.locator('#view tbody tr').count(), 1)
        self.assertIn("Role Load499", page.locator("#view tbody").inner_text())
        self.assertEqual(self.errors, [])
