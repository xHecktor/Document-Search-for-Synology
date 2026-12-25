import unittest
from dataclasses import replace
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from document_search.search.nas_query import NasQuery
from document_search.search.criteria import FIELDS, encode
from document_search.search.criteria_migration import unified
from document_search.ui.nas_query_dialog import NasQueryDialog


class NasEditorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_lossless_legacy_wire_migration_and_generated_duplicates_only(self):
        extra = dict(field="SYNOMDExtension", operator="exact", value="pdf", end="")
        old = NasQuery(
            extensions="pdf",
            date_from="2025-01-01",
            min_kb=128,
            extra_criteria=(extra, extra),
        )
        migrated = unified(old)
        self.assertEqual(migrated.extensions, "")
        self.assertEqual(migrated.date_from, "")
        self.assertEqual(
            migrated.criteria(),
            [item for item in old.criteria() if item["field"] != "SYNOMDExtension"]
            + [encode(extra), encode(extra)],
        )
        self.assertEqual(unified(migrated), migrated)
        self.assertEqual(NasQuery.from_dict(migrated.to_dict()), migrated)

    def test_all_fields_search_and_cancel_apply_roundtrip(self):
        query = unified(NasQuery(extensions="pdf", date_from="2025-01-01"))
        dialog = NasQueryDialog(query)
        dialog.show()
        self.app.processEvents()
        field = dialog.rows()[0].field
        self.assertEqual(field.count(), 28)
        self.assertEqual({field.itemData(i) for i in range(field.count())}, set(FIELDS))
        field.lineEdit().setText("camera")
        field.completer().setCompletionPrefix("camera")
        self.assertEqual(field.completer().completionCount(), 2)
        field.restore_label()
        self.assertEqual(dialog.query(), query)
        dialog.reject()
        self.assertEqual(dialog.result(), 0)
        another = NasQueryDialog(query)
        another.validate()
        self.assertEqual(another.result(), 1)
        restored = NasQueryDialog(another.query())
        self.assertEqual(restored.query(), query)
        for item in (dialog, another, restored):
            item.close()

    def test_duration_is_minutes_but_wire_value_is_seconds(self):
        condition = dict(
            field="SYNOMDDurationSecond", operator="atleast", value="90", end=""
        )
        dialog = NasQueryDialog(NasQuery(extra_criteria=(condition,)))
        value = dialog.rows()[0].value
        self.assertEqual(value.editor.value(), 1.5)
        self.assertEqual(dialog.values()[0], condition)
        value.editor.setValue(2)
        self.assertEqual(encode(dialog.values()[0])["value"], "[120.0 TO *]")
        dialog.close()

    def test_size_unit_survives_reopen_and_changing_unit_preserves_bytes(self):
        condition = dict(
            field="SYNOMDFSSize",
            operator="atleast",
            value="2097152",
            end="",
            display_unit="1048576",
        )
        dialog = NasQueryDialog(NasQuery(extra_criteria=(condition,)))
        value = dialog.rows()[0].value
        self.assertEqual(value.editor.value(), 2)
        self.assertEqual(value.unit.currentText(), "MiB")
        self.assertEqual(dialog.values()[0], condition)
        value.unit.setCurrentIndex(value.unit.findData(1024))
        self.assertEqual(value.editor.value(), 2048)
        self.assertEqual(value.text(), "2097152")
        reopened = NasQueryDialog(dialog.query())
        self.assertEqual(reopened.rows()[0].value.unit.currentText(), "KiB")
        self.assertEqual(reopened.rows()[0].value.editor.value(), 2048)
        dialog.close()
        reopened.close()

    def test_v061_and_v071_saved_files_are_backed_up_and_migrated_idempotently(self):
        import tempfile, json
        from pathlib import Path
        from document_search.config.saved_searches import SavedSearches

        for version in ("061", "071"):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as folder:
                source = (
                    Path(__file__).parent
                    / "fixtures"
                    / f"legacy-searches-v{version}.json"
                )
                path = Path(folder) / "saved-searches.json"
                path.write_bytes(source.read_bytes())
                before = json.loads(path.read_text(encoding='utf-8'))
                original = {
                    name: NasQuery(**entry["nas_query"]).criteria()
                    for name, entry in before.items()
                }
                store = SavedSearches(path)
                after = store.documents()
                for name, entry in after.items():
                    query = NasQuery.from_dict(entry["nas_query"])
                    self.assertEqual(
                        sorted(query.criteria(), key=str),
                        sorted(original[name], key=str),
                    )
                    self.assertEqual(query.extensions, "")
                    self.assertEqual(query.date_from, "")
                self.assertEqual(
                    path.with_name(path.name + ".v071.bak").read_bytes(),
                    source.read_bytes(),
                )
                normalized = path.read_bytes()
                store.documents()
                self.assertEqual(normalized, path.read_bytes())

    def test_footer_remains_accessible_on_small_logical_screen_with_advanced_fields(
        self,
    ):
        from unittest.mock import patch
        from PySide6.QtCore import QRect

        with patch(
            "document_search.ui.criteria_dialog.available_geometry",
            return_value=QRect(0, 0, 640, 360),
        ):
            dialog = NasQueryDialog(
                unified(NasQuery(extensions="pdf", date_from="2025-01-01"))
            )
        dialog.show()
        self.app.processEvents()
        self.assertLessEqual(dialog.width(), 640)
        self.assertLessEqual(dialog.height(), 360)
        button = dialog.buttons.button(QDialogButtonBox.StandardButton.Apply)
        self.assertTrue(button.isVisible())
        self.assertLessEqual(
            button.mapTo(dialog, button.rect().bottomRight()).y(), dialog.height()
        )
        self.assertEqual(dialog.count_label.text(), "2 condition(s)")
        for widget in (dialog.add_button, dialog.add_group_button):
            self.assertTrue(widget.isVisible())
            self.assertLessEqual(
                widget.mapTo(dialog, widget.rect().bottomRight()).y(), dialog.height()
            )
        dialog.close()

    def test_reset_clears_metadata_and_content_but_keeps_search_text(self):
        dialog = NasQueryDialog(
            NasQuery(
                text="synthetic",
                kind="files",
                syntax="boolean",
                content_all="example",
                content_none="other",
                exact_terms=("example",),
                extra_criteria=(
                    dict(
                        field="SYNOMDExtension", operator="exact", value="pdf", end=""
                    ),
                ),
            )
        )
        QTest.mouseClick(
            dialog.buttons.button(QDialogButtonBox.StandardButton.Reset),
            Qt.MouseButton.LeftButton,
        )
        # The result type is a normal editor row now. Legacy content/syntax fields
        # and fixed terms remain unchanged outside this metadata editor.
        self.assertEqual(
            dialog.query(),
            NasQuery(
                text="synthetic",
                kind="all",
                syntax="boolean",
                content_all="example",
                content_none="other",
                exact_terms=("example",),
            ),
        )
        dialog.close()
