import unittest
from datetime import datetime
from PySide6.QtCore import QCoreApplication, QEvent, QDateTime, Qt
from PySide6.QtWidgets import QApplication, QDateTimeEdit, QComboBox
from document_search.ui.criteria_dialog import CriteriaDialog
from document_search.search.criteria import encode
from document_search.search.nas_query import NasQuery
from tests.test_synology_semantics import REFERENCE, condition


class SynologySemanticsUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, conditions):
        widget = CriteriaDialog(conditions)
        self.addCleanup(self.dispose, widget)
        return widget

    def dispose(self, widget):
        widget.close()
        widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        self.app.processEvents()

    def test_all_40_original_combinations_survive_editors_and_query_roundtrip(self):
        vectors = REFERENCE["vectors"]
        dialog = self.dialog([v["condition"] for v in vectors])
        for vector, result in zip(vectors, dialog.values()):
            with self.subTest(condition=vector["condition"]):
                self.assertEqual(encode(result), vector["expected"])
                self.assertEqual(result, vector["condition"])
        query = NasQuery(extra_criteria=dialog.values())
        self.assertEqual(NasQuery.from_dict(query.to_dict()), query)
        self.assertIn("Synology:", query.summary())

    def test_explicit_operator_change_preserves_legacy_until_user_changes_it(self):
        old = condition("SYNOMDAperture", "2.8", "exact")
        dialog = self.dialog([old])
        self.assertEqual(dialog.values()[0], old)
        combo = dialog.rows()[0].operator
        combo.setCurrentIndex(combo.findData("synology"))
        value = dialog.rows()[0].value
        self.assertIsInstance(value.editor, QComboBox)
        value.editor.setCurrentText("f/2.8")
        self.assertEqual(encode(dialog.values()[0])["value"], "[f/2.8 TO f/2.8]")
        combo.setCurrentIndex(combo.findData("exact"))
        self.assertNotEqual(dialog.rows()[0].value.text(), "f/2.8")
        dialog.reject()  # Original input object is still unchanged.
        self.assertEqual(old["value"], "2.8")

    def test_native_date_time_open_bounds_and_explicit_timezone_are_preserved(self):
        c = condition(
            "SYNOMDFSCreationDate", "", "synology_range", "2026-03-30T00:00:00+02:00"
        )
        dialog = self.dialog([c])
        self.assertEqual(dialog.values()[0], c)
        self.assertTrue(dialog.rows()[0].end.isEnabled())
        editor = dialog.rows()[0].end.content.editor
        self.assertIsInstance(editor, QDateTimeEdit)
        editor.setDateTime(
            QDateTime.fromString(
                "2026-03-31T12:34:56+02:00", Qt.DateFormat.ISODate
            ).toLocalTime()
        )
        value = dialog.values()[0]["end"]
        self.assertIsNotNone(datetime.fromisoformat(value).utcoffset())
        self.assertEqual(encode(dialog.values()[0])["value"], "[0 TO 1774953296]")

    def test_utc_z_suffix_survives_the_date_time_editor(self):
        c = condition(
            "SYNOMDLastUsedDate",
            "2026-01-01T00:00:00Z",
            "synology_range",
            "2026-01-02T00:00:00Z",
        )
        dialog = self.dialog([c])
        self.assertEqual(dialog.values()[0], c)
        self.assertEqual(
            encode(dialog.values()[0])["value"], "[1767225600 TO 1767312000]"
        )

    def test_size_and_duration_display_conversion_reaches_native_encoder(self):
        dialog = self.dialog(
            [
                condition("SYNOMDFSSize", "1048576"),
                condition("SYNOMDDurationSecond", "90"),
            ]
        )
        size = dialog.rows()[0].value
        size.unit.setCurrentIndex(size.unit.findData(1048576))
        self.assertEqual(size.editor.value(), 1)
        self.assertEqual(encode(dialog.values()[0])["value"], "[996147 TO 1101005]")
        duration = dialog.rows()[1].value
        self.assertEqual(duration.editor.value(), 1.5)
        duration.editor.setValue(2)
        self.assertEqual(encode(dialog.values()[1])["value"], "[114 TO 126]")
