"""The measurement of blocked times runs; on Windows its numbers appear in the log (``scripts/measure_ui.py``)."""

import sys
import unittest

from scripts.measure_ui import child, default_platform, report


class MeasureUiTests(unittest.TestCase):
    def test_every_step_is_measured(self):
        # No limits here: times of a shared runner are no reason for a red test.
        runs = [child(default_platform()) for _ in range(3 if sys.platform == "win32" else 1)]
        print("\n" + "\n".join("MEASURE " + line for line in report(runs).splitlines()), flush=True)
        for step in ("window", "start", "pdf_prepare", "pdf_open", "settings_first", "settings_processing",
                     "settings_again", "typing", "search"):
            self.assertGreaterEqual(runs[0][step]["longest"], 0)


if __name__ == "__main__":
    unittest.main()
