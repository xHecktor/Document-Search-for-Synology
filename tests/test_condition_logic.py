"""Hints for filters that cannot match or change nothing (round 3, phase 6)."""

import unittest
from datetime import date

from document_search.search.condition_logic import redundancy

TODAY = date(2026, 10, 18)


def day(operator, value="", end="", **extra):
    return dict(field="SYNOMDContentModificationDate", operator=operator, value=value, end=end, **extra)


def size(operator, value="", end=""):
    return dict(field="SYNOMDFSSize", operator=operator, value=value, end=end)


class RedundancyTests(unittest.TestCase):
    def setUp(self):
        from document_search.i18n import using_region

        # Dates in the sentences follow the region; these expectations use a German one.
        region = using_region("de_DE")
        region.__enter__()
        self.addCleanup(region.__exit__, None, None, None)

    def test_contradiction_on_the_top_level(self):
        self.assertEqual(
            redundancy([day("atleast", "2026-10-18"), day("atmost", "2026-10-10")], TODAY),
            ["Modification date: from 18.10.2026 and until 10.10.2026 exclude each other. "
             "The search returns no results."],
        )

    def test_group_without_effect(self):
        hints = redundancy(
            [day("atleast", "2026-10-18"),
             {"group": [day("atleast", "2026-10-17"), day("atleast", "2026-10-16")]}],
            TODAY,
        )
        self.assertEqual(hints, ["The OR group changes nothing: from 18.10.2026 already fulfills it."])

    def test_group_that_narrows_gives_no_hint(self):
        self.assertEqual(
            redundancy([day("atleast", "2026-10-18"),
                        {"group": [day("atleast", "2026-10-20"), day("atleast", "2026-10-16")]}], TODAY),
            [],
        )

    def test_relative_days_are_resolved_against_today(self):
        last_week = day("range", relative_days="7")  # 12.10. to 18.10.
        self.assertEqual(len(redundancy([last_week, day("atmost", "2026-10-01")], TODAY)), 1)
        self.assertEqual(redundancy([last_week, day("atmost", "2026-10-15")], TODAY), [])

    def test_open_bounds(self):
        self.assertEqual(redundancy([size("range", "", "1000"), size("atleast", "500")], TODAY), [])
        self.assertEqual(len(redundancy([size("range", "", "1000"), size("atleast", "2000")], TODAY)), 1)
        # An open top-level interval is not covered by a bounded group member.
        self.assertEqual(
            redundancy([size("atleast", "500"),
                        {"group": [size("range", "100", "900"), size("range", "100", "800")]}], TODAY),
            [],
        )

    def test_mixed_groups_and_text_fields_are_never_judged(self):
        title = dict(field="SYNOMDTitle", operator="contains", value="a", end="")
        self.assertEqual(
            redundancy([day("atleast", "2026-10-18"), {"group": [day("atleast", "2026-10-01"), title]}], TODAY),
            [],
        )
        self.assertEqual(redundancy([title, dict(title, value="b")], TODAY), [])
        self.assertEqual(redundancy([size("synology_greater", "5")], TODAY), [])


if __name__ == "__main__":
    unittest.main()


class DialogHintTests(unittest.TestCase):
    def test_hint_appears_in_the_dialog_without_blocking(self):
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication, QDialogButtonBox
        from document_search.ui.criteria_dialog import CriteriaDialog

        QApplication.instance() or QApplication([])
        dialog = CriteriaDialog(
            [day("atleast", "2026-10-18"),
             {"group": [day("atleast", "2026-10-17"), day("atleast", "2026-10-16")]}]
        )
        self.assertIn("The OR group changes nothing", dialog.status_hint.text())
        self.assertTrue(dialog.buttons.button(QDialogButtonBox.StandardButton.Apply).isEnabled())
        dialog.entries()[1].remove.click()
        dialog.update_count()
        self.assertNotIn("OR group changes nothing", dialog.status_hint.text())
        dialog.deleteLater()
