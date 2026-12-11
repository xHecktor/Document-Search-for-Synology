"""OR groups across fields (brief 0.12.0, 3.7 / phase 4)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import tests.test_ui as ui_tests
from document_search.api.client import DsmClient
from document_search.errors import ConfigurationError
from document_search.search.criteria import MAX_GROUP, encode
from document_search.search.local_match import condition_predicate
from document_search.search.models import SearchHit
from document_search.search.nas_query import NasQuery
from tests.test_client import hit, page

AUTHOR = dict(field="SYNOMDAuthors", operator="contains", value="Müller", end="")
TITLE = dict(field="SYNOMDTitle", operator="contains", value="Müller", end="")
PDF = dict(field="SYNOMDExtension", operator="exact", value="pdf", end="")


class GroupEncoderTests(unittest.TestCase):
    def test_group_becomes_native_compound(self):
        self.assertEqual(
            encode({"group": [AUTHOR, TITLE]}),
            {"compound": [{"field": "SYNOMDAuthors", "value": "Müller"},
                          {"field": "SYNOMDTitle", "value": "Müller"}]},
        )
        DsmClient.validate_query("x", "all", [encode({"group": [AUTHOR, TITLE, PDF]})])

    def test_limits_and_no_nesting(self):
        with self.assertRaises(ConfigurationError):
            encode({"group": [AUTHOR]})
        with self.assertRaises(ConfigurationError):
            encode({"group": [dict(PDF, value=str(i)) for i in range(MAX_GROUP + 1)]})
        encode({"group": [dict(PDF, value=f"e{i}") for i in range(MAX_GROUP)]})
        with self.assertRaises(ConfigurationError):
            encode({"group": [AUTHOR, {"group": [TITLE, PDF]}]})
        with self.assertRaises(ConfigurationError):
            encode({"group": [AUTHOR, TITLE], "field": "SYNOMDTitle"})

    def test_query_round_trip_summary_and_hash(self):
        query = NasQuery(text="x", extra_criteria=[{"group": [AUTHOR, TITLE]}, PDF])
        self.assertEqual(NasQuery.from_dict(json.loads(json.dumps(query.to_dict()))), query)
        hash(query)
        texts = [item.text for item in query.summary_items()]
        self.assertEqual(texts[0], "eines von: Autor enthält Müller · Titel enthält Müller")
        self.assertEqual(query.criteria()[1], {"field": "SYNOMDExtension", "value": "pdf"})

    def test_group_predicate_is_any_of_its_members(self):
        predicate = condition_predicate({"group": [PDF, dict(PDF, value="docx")]})
        self.assertTrue(predicate(SearchHit("a.pdf", "/a.pdf", "", False, "pdf")))
        self.assertTrue(predicate(SearchHit("b.docx", "/b.docx", "", False, "docx")))
        self.assertFalse(predicate(SearchHit("c.txt", "/c.txt", "", False, "txt")))
        self.assertIsNone(
            condition_predicate({"group": [PDF, dict(field="SYNOMDTitle", operator="not", value="x", end="")]})
        )


class GroupUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def chips(self):
        return self.window.chip_bar.chips

    def test_ctrl_click_and_context_menu_join_chips_into_one_group(self):
        for condition in (AUTHOR, TITLE, PDF):
            self.window.nas_filters.add(condition)
        bar = self.window.chip_bar
        QTest.mouseClick(self.chips()[0].label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)
        QTest.mouseClick(self.chips()[1].label, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(bar.selected_indices, {0, 1})
        self.assertTrue(self.chips()[0].selected)
        actions = {label.split(" (")[0]: (enabled, callback) for label, enabled, callback in bar.menu_actions(self.chips()[0])}
        enabled, join = actions["Als ODER-Gruppe verbinden"]
        self.assertTrue(enabled)
        join()
        texts = [chip.item.text for chip in self.chips()]
        self.assertEqual(texts, ["eines von: Autor enthält Müller · Titel enthält Müller", "Endung: pdf"])
        self.assertEqual(bar.selected_indices, set())
        self.transport.responses = [page([hit()])]
        self.window.search_input.setText("Rechnung")
        self.window.start_search()
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending, 10)
        sent = json.loads(self.transport.requests[0]["criteria_list"])
        self.assertIn(
            {"compound": [{"field": "SYNOMDAuthors", "value": "Müller"}, {"field": "SYNOMDTitle", "value": "Müller"}]},
            sent,
        )
        ungroup = {label: callback for label, enabled, callback in bar.menu_actions(self.chips()[0])}
        ungroup["Gruppe auflösen"]()
        self.assertEqual(len(self.chips()), 3)

    def test_single_chip_cannot_form_a_group_and_keyboard_selects(self):
        for condition in (AUTHOR, TITLE):
            self.window.nas_filters.add(condition)
        bar = self.window.chip_bar
        label, enabled, _ = bar.menu_actions(self.chips()[0])[2]
        self.assertFalse(enabled)
        self.assertIn("Strg+Klick", label)
        QTest.keyClick(self.chips()[1], Qt.Key.Key_Space, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(bar.selected_indices, {1})

    def test_all_filters_dialog_shows_groups_as_rows_joined_by_or(self):
        self.window.nas_filters.set_conditions([{"group": [AUTHOR, TITLE]}, PDF])
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QDialogButtonBox

        seen = []

        def accept():
            dialog = self.app.activeModalWidget()
            from document_search.ui.condition_row import ConditionRow, OrGroup

            entries = dialog.entries()
            seen.append(len(entries))
            seen.append([type(e).__name__ for e in entries])
            seen.append(len(entries[0].rows()))
            QTest.mouseClick(dialog.buttons.button(QDialogButtonBox.StandardButton.Apply), Qt.MouseButton.LeftButton)

        QTimer.singleShot(0, accept)
        self.window.edit_all_filters()
        self.assertEqual(seen, [2, ["OrGroup", "ConditionRow"], 2])
        self.assertEqual(
            self.window.nas_filters.extra_criteria, ({"group": [AUTHOR, TITLE]}, PDF)
        )


if __name__ == "__main__":
    unittest.main()
