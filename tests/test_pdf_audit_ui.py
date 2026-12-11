import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import tempfile
import time
import unittest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from document_search.ui.pdf_audit_dialog import PdfAuditDialog
from tests.test_pdf_audit import fixture


class PdfAuditUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_file_context_has_no_columns_and_header_keeps_popup(self):
        from PySide6.QtCore import QPoint
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            dialog=PdfAuditDialog(root/'pdf.sqlite', QSettings(str(root/'layout.ini'),QSettings.Format.IniFormat))
            menu=dialog.result_context_menu()
            menu.popup(QPoint(100,100))
            self.app.processEvents()
            self.assertNotIn('Spalten auswählen',[a.text() for a in menu.actions()])
            columns=dialog.column_menu()
            self.assertTrue(columns.isWindow())
            self.assertFalse(columns.isVisible())
            self.assertFalse(menu.actionGeometry(menu.actions()[0]).isEmpty())
            menu.close()
            dialog.close()
            self.app.processEvents()
            dialog.settings.sync()

    def test_mark_header_ignores_old_width_and_keeps_accessible_column_name(self):
        from document_search.testlauf_sichtung import check_mark_header, mark_header_data
        from document_search.ui.pdf_audit_marks import MARK_COLUMN, FILE_COLUMN

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            settings = QSettings(str(root / 'layout.ini'), QSettings.Format.IniFormat)
            widths = [90, 160, 80, 90, 80, 80, 0, 0, 0, 0, 0, 0, 0, 0]
            settings.setValue('tables/pdf-audit', widths)
            dialog = PdfAuditDialog(root / 'pdf.sqlite', settings)
            try:
                dialog.show()
                dialog.open_section(1)
                self.app.processEvents()
                header = dialog.table.horizontalHeader()
                self.assertGreaterEqual(header.sectionSize(FILE_COLUMN), widths[FILE_COLUMN])
                self.assertLess(header.sectionSize(MARK_COLUMN), widths[MARK_COLUMN])
                check_mark_header(mark_header_data(header))
                interface = QAccessible.queryAccessibleInterface(dialog.table)
                column_names = [child.text(QAccessible.Text.Name)
                                for index in range(interface.childCount())
                                if (child := interface.child(index)).role() == QAccessible.Role.ColumnHeader]
                self.assertEqual(column_names[:2], ['Markierung', 'Datei'])
                dialog.table.reset_column_widths()
                check_mark_header(mark_header_data(header))
            finally:
                dialog.close()

    def test_pdf_workspace_runs_background_inspection_and_filters_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            docs = root / "docs"
            docs.mkdir()
            fixture(docs / "text.pdf", "text")
            fixture(docs / "scan.pdf", "scan")
            settings = QSettings(str(root / "layout.ini"), QSettings.Format.IniFormat)
            dialog = PdfAuditDialog(root / "pdf.sqlite", settings)
            dialog.show()
            dialog.roots.addItem(str(docs))
            dialog.begin()
            deadline = time.monotonic() + 15
            while dialog.worker and time.monotonic() < deadline:
                self.app.processEvents()
                QTest.qWait(5)
            self.assertIsNone(dialog.worker)
            self.assertEqual(dialog.model.rowCount(), 2)
            self.assertEqual(dialog.proxy.rowCount(), 1)
            dialog.filters.choose("status","none")
            self.assertEqual(dialog.proxy.rowCount(),1)
            self.assertEqual(dialog.progress.value(), 2)
            dialog.filters.choose('status','all')
            self.assertEqual(dialog.proxy.rowCount(), 2)
            dialog.close()
            self.app.processEvents()
            dialog.settings.sync()
            self.app.processEvents()

    def test_ocr_runs_in_existing_dialog_background_and_records_validated_copy(self):
        from unittest.mock import patch
        import threading
        from PySide6.QtWidgets import QMessageBox
        from document_search.ui.message_dialog import MessageBox as QMessageBox
        from tests.ocr_fixtures import pdf
        from tests.test_ocr import READY
        from document_search.ocr.engine import process_pdf
        from document_search.pdf_audit.analyzer import analyze

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = pdf(root / "Scan.pdf", scan=True)
            before = source.read_bytes()
            dialog = PdfAuditDialog(
                root / "cache.sqlite",
                QSettings(str(root / "layout.ini"), QSettings.Format.IniFormat),
            )
            dialog.show()
            dialog.model.add(analyze(source))
            dialog.table.selectRow(0)
            self.assertFalse(dialog.ocr_button.isEnabled())
            dialog.mark_selection(True)
            gui_thread = threading.get_ident()

            def process(path, destination, config, tools, event, **kwargs):
                self.assertNotEqual(threading.get_ident(), gui_thread)
                return process_pdf(
                    path,
                    destination,
                    config,
                    tools,
                    event,
                    runner=lambda command, work, *args: pdf(
                        work / "output.pdf", text=True
                    ),
                    analyzer=lambda p, c: analyze(p),
                )

            with (
                patch("document_search.ocr.discovery.probe", return_value=READY),
                patch("document_search.ocr.engine.process_pdf", side_effect=process),
                patch.object(
                    QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
                ),
            ):
                dialog.resize(1080, 900)
                dialog.open_section(2)
                self.app.processEvents()
                self.assertTrue(dialog.ocr_button.isEnabled())
                QTest.mouseClick(dialog.ocr_button, Qt.MouseButton.LeftButton)
                deadline = time.monotonic() + 15
                while dialog.worker and time.monotonic() < deadline:
                    self.app.processEvents()
                    QTest.qWait(5)
                self.assertIsNone(dialog.worker)
                self.assertEqual(dialog.model.rowCount(), 1)
                self.assertEqual(
                    dialog.model.ocr_results[str(source)].status, "created"
                )
            self.assertEqual(source.read_bytes(), before)
            self.assertTrue((root / "Scan_OCR.pdf").is_file())
            dialog.close()
            self.app.processEvents()
            dialog.settings.sync()
            self.app.processEvents()
