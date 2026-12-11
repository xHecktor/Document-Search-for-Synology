"""Filter dialog as structure: rows and framed OR groups (round 3)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import unittest

from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from document_search.search.condition_text import describe_conditions
from document_search.search.criteria import encode
from document_search.ui.condition_row import ConditionRow, OrGroup
from document_search.ui.criteria_dialog import MAX_ROWS, CriteriaDialog

AUTHOR = dict(field="SYNOMDAuthors", operator="contains", value="Müller", end="")
TITLE = dict(field="SYNOMDTitle", operator="contains", value="Müller", end="")
PDF = dict(field="SYNOMDExtension", operator="exact", value="pdf", end="")
SIZE = dict(field="SYNOMDFSSize", operator="range", value="1048576", end="20971520")
OWNER = dict(field="SYNOMDOwnerUserID", operator="synology", value="", end="")


class StructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, conditions, **kwargs):
        dialog = CriteriaDialog(conditions, **kwargs)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_round_trip_for_every_shape(self):
        for shape in (
            (),
            (PDF,),
            ({"group": [AUTHOR, TITLE]}, PDF),
            (PDF, {"group": [AUTHOR, TITLE]}, SIZE),
            ({"group": [AUTHOR, TITLE]}, {"group": [PDF, SIZE]}),
        ):
            with self.subTest(shape=shape):
                self.assertEqual(self.dialog(shape).conditions(), shape)

    def test_group_is_a_framed_block_and_rows_read_as_sentences(self):
        dialog = self.dialog(({"group": [AUTHOR, TITLE]}, PDF))
        entries = dialog.entries()
        self.assertIsInstance(entries[0], OrGroup)
        self.assertIsInstance(entries[1], ConditionRow)
        self.assertEqual(len(dialog.rows()), 3)
        self.assertEqual(dialog.title.text(), "Treffer erfüllen alle folgenden Bedingungen")
        self.assertEqual(dialog.count_label.text(), "3 Bedingungen · 1 ODER-Gruppe")
        self.assertFalse(hasattr(dialog, "advanced_check"))
        self.assertFalse(hasattr(dialog, "table"))

    def test_range_shows_inline_and_with_second_field(self):
        dialog = self.dialog((SIZE, PDF))
        dialog.show()
        size, pdf = dialog.rows()
        self.assertTrue(size.and_label.isVisible() and size.end.isVisible())
        self.assertFalse(pdf.and_label.isVisible() or pdf.end.isVisible())

    def test_every_control_of_a_row_has_the_same_height(self):
        dialog = self.dialog((PDF,))
        dialog.show()
        row = dialog.rows()[0]
        height = max(row.field.sizeHint().height(), row.operator.sizeHint().height())
        self.assertGreaterEqual(row.value.editor.minimumHeight(), height)

    def test_removing_one_of_two_members_dissolves_the_group_in_place(self):
        dialog = self.dialog((PDF, {"group": [AUTHOR, TITLE]}, SIZE))
        group = dialog.entries()[1]
        QTest.mouseClick(group.rows()[0].remove, __import__("PySide6.QtCore").QtCore.Qt.MouseButton.LeftButton)
        self.assertEqual(dialog.conditions(), (PDF, TITLE, SIZE))
        self.assertFalse(any("group" in c for c in dialog.conditions()))
        self.assertIsInstance(dialog.entries()[1], ConditionRow)

    def test_removing_the_group_removes_all_members(self):
        dialog = self.dialog(({"group": [AUTHOR, TITLE]}, PDF))
        dialog.entries()[0].remove.click()
        self.assertEqual(dialog.conditions(), (PDF,))

    def test_convert_row_to_group_keeps_property_and_comparison(self):
        dialog = self.dialog((PDF, SIZE))
        label, convert = dialog.rows()[0].menu_actions()[0]
        self.assertEqual(label, "In ODER-Gruppe umwandeln")
        convert()
        group = dialog.entries()[0]
        self.assertIsInstance(group, OrGroup)
        second = group.rows()[1].condition()
        self.assertEqual((second["field"], second["operator"], second["value"]), ("SYNOMDExtension", "exact", ""))
        group.rows()[1].value.editor.setText("docx")
        self.assertEqual(dialog.conditions()[0], {"group": [PDF, dict(PDF, value="docx")]})
        self.assertEqual(dialog.conditions()[1], SIZE)
        # Members offer no further conversion: one level only.
        self.assertNotIn("In ODER-Gruppe umwandeln", [label for label, callback in group.rows()[0].menu_actions()])

    def test_add_group_button_creates_two_default_rows(self):
        dialog = self.dialog(())
        dialog.add_group_button.click()
        group = dialog.entries()[0]
        self.assertEqual(len(group.rows()), 2)
        group.add_button.click()
        self.assertEqual(len(group.rows()), 3)

    def test_ninth_alternative_never_reaches_the_encoder(self):
        dialog = self.dialog(({"group": [AUTHOR] * 8},))
        dialog.entries()[0].add_button.click()
        self.assertIn("höchstens 8 Bedingungen", dialog.status_hint.text())
        encode(dialog.conditions()[0])  # still valid

    def test_sixty_four_rows_including_group_members(self):
        dialog = self.dialog(({"group": [AUTHOR] * 8},) + (PDF,) * (MAX_ROWS - 8))
        self.assertEqual(len(dialog.rows()), MAX_ROWS)
        self.assertIsNone(dialog.add())
        dialog.entries()[0].add_button.click()
        self.assertEqual(len(dialog.rows()), MAX_ROWS)
        self.assertIsNone(dialog.add_group())

    def test_single_editor_shows_one_row_without_remove_button(self):
        dialog = self.dialog((PDF,), single=True)
        self.assertEqual(len(dialog.rows()), 1)
        self.assertFalse(dialog.rows()[0].remove.isVisibleTo(dialog))
        self.assertFalse(dialog.add_group_button.isVisibleTo(dialog))

    def test_legacy_markers_survive_untouched(self):
        legacy = dict(
            field="SYNOMDFSSize", operator="range", value="", end="2048",
            legacy_upper="[* TO 2048]", display_unit_end="1024",
        )
        self.assertEqual(self.dialog(({"group": [legacy, PDF]},)).conditions()[0]["group"][0], legacy)


class OperatorChoiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def items(self, condition, **kwargs):
        dialog = CriteriaDialog((condition,), **kwargs)
        combo = dialog.rows()[0].operator
        items = [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())]
        dialog.deleteLater()
        return items

    def test_meanings_only_without_separator(self):
        items = self.items(dict(field="SYNOMDFSSize", operator="atleast", value="1", end=""))
        self.assertEqual([t for t, d in items], ["ungefähr (±5 %)", "zwischen", "nicht zwischen", "mindestens", "höchstens"])

    def test_stored_variant_after_separator_with_value_kept(self):
        stored = dict(field="SYNOMDFSSize", operator="synology_greater", value="1024", end="")
        items = self.items(stored)
        self.assertIn(("", None), items)  # separator
        self.assertTrue(any(t.startswith("Gespeichert: ") and d == "synology_greater" for t, d in items))
        dialog = CriteriaDialog((stored,))
        self.assertEqual(dialog.conditions(), (stored,))

    def test_technical_mode_offers_every_unrefuted_variant(self):
        items = self.items(dict(field="SYNOMDFSSize", operator="atleast", value="1", end=""), technical=True)
        data = {d for t, d in items}
        self.assertTrue({"exact", "synology_greater", "synology_less"} <= data)


class DirectoryOnDemandTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_one_request_for_owner_rows_and_input_survives(self):
        dialog = CriteriaDialog((PDF,))
        requests = []
        dialog.directory_requested.connect(lambda: requests.append(1))
        QTest.qWait(10)
        self.assertEqual(requests, [])
        dialog.add(OWNER)
        dialog.add(OWNER)
        self.assertEqual(requests, [1])
        owner = dialog.rows()[1]
        self.assertIn("Namen werden geladen", owner.value.editor.lineEdit().placeholderText())
        owner.value.editor.setEditText("1026")
        self.assertEqual(owner.condition()["value"], "1026")
        dialog.rows()[0].value.editor.setText("pd")
        dialog.refresh_directory({"users": [("erika", 1026), ("ben", 1027)]})
        self.assertEqual(dialog.rows()[0].value.editor.text(), "pd")
        self.assertEqual(owner.condition()["value"], "1026")
        self.assertEqual(owner.value.editor.currentText(), "erika")
        dialog.add(OWNER)
        self.assertEqual(requests, [1])
        dialog.deleteLater()


class SentenceTests(unittest.TestCase):
    def test_groups_read_as_brackets(self):
        text = describe_conditions((PDF, {"group": [AUTHOR, TITLE]}))
        self.assertEqual(text, "Endung pdf und (Autor enthält Müller oder Titel enthält Müller)")


if __name__ == "__main__":
    unittest.main()
