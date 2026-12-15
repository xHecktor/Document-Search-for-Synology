"""Content widths and shared OCR workspace; synthetic data, no NAS access."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt, QPoint, QRect, QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from document_search.ui.criteria_dialog import CriteriaDialog
from document_search.ui.main_window import MainWindow
from document_search.ui.pdf_audit_dialog import PdfAuditDialog
from document_search.ui.theme import apply_application_style, apply_theme
from document_search.search.criteria import encode, FIELDS, field_name
from document_search.search.criteria_structure import MAX_ROWS
from document_search.pdf_audit.analyzer import PdfResult
from tests import test_windows_usability as fixtures

TEXT = dict(field='SYNOMDTitle', operator='contains', value='Müller', end='')
SIZE = dict(field='SYNOMDFSSize', operator='range', value='1048576', end='20971520', display_unit='1048576', display_unit_end='1048576')


class NaturalFilterWidthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_application_style(cls.app)

    def setUp(self):
        self.dialogs = []

    def tearDown(self):
        for dialog in self.dialogs:
            dialog.reject()
        self.app.processEvents()

    def dialog(self, conditions=(), settings=None):
        dialog = CriteriaDialog(conditions, settings=settings)
        self.dialogs.append(dialog)
        apply_theme(dialog)
        dialog.resize(1200, 700)
        dialog.show()
        QTest.qWait(20)
        return dialog

    def widths(self, row):
        self.app.processEvents()
        return tuple(w.width() for w in (row, row.field, row.operator, row.value))

    def assert_contained(self, dialog):
        self.assertEqual(dialog.scroll.horizontalScrollBar().maximum(), 0)
        for row in dialog.rows():
            rects = [QRect(w.mapTo(row, QPoint()), w.size()) for w in
                     (row.field, row.operator, row.value, row.and_label, row.end, row.remove, row.grip, row.selection)
                     if not w.isHidden()]
            for rect in rects:
                self.assertTrue(row.rect().contains(rect), (row.rect(), rect))
            self.assertFalse(any(a.intersects(b) for i, a in enumerate(rects) for b in rects[i+1:]))

    def test_original_controls_stay_compact_from_one_to_limit_and_back(self):
        d = self.dialog()
        self.assertEqual(d.rows(), [])
        d.add(TEXT)
        QTest.qWait(20)
        first = d.rows()[0]
        expected = self.widths(first)
        self.assertGreaterEqual(first.width(), d.scroll.viewport().width() - 4)
        for count in range(2, MAX_ROWS + 1):
            d.add(dict(TEXT, value=str(count)))
            actual = self.widths(first)
            self.assertEqual(actual[1:3], expected[1:3])
            self.assertGreaterEqual(first.width(), d.scroll.viewport().width()-4)
            self.assertLessEqual(first.width(), d.scroll.viewport().width())
        for row in reversed(d.rows()[1:]):
            row.remove.click()
        self.assertEqual(len(d.rows()), 1)
        self.assertEqual(self.widths(first), expected)
        self.assert_contained(d)

    def test_first_group_drag_has_stable_target_with_windows_sized_fonts(self):
        from PySide6.QtGui import QFont
        from tests.test_criteria_structure import AUTHOR, TITLE, PDF
        from tests.test_interactive_criteria import gesture, point
        previous = QFont(self.app.font())
        try:
            for pixels in (12, 13, 16):
                font = QFont(previous)
                font.setPixelSize(pixels)
                self.app.setFont(font)
                d = CriteriaDialog([{'group': [AUTHOR, TITLE]}, PDF])
                self.dialogs.append(d)
                d.resize(1050, 720)
                d.show()
                self.app.processEvents()
                group = d.entries()[0]
                author, title = group.rows()
                gesture(d, title, point(author))
                self.assertEqual(group.condition(), {'group': [TITLE, AUTHOR]}, pixels)
        finally:
            self.app.setFont(previous)

    def test_window_growth_stretches_values_but_keeps_selectors(self):
        d = self.dialog([TEXT])
        expected = self.widths(d.rows()[0])
        d.resize(1800, 900)
        QTest.qWait(20)
        grown = self.widths(d.rows()[0])
        self.assertEqual(grown[1:3], expected[1:3])
        self.assertGreater(grown[0], expected[0])
        self.assertGreater(grown[3], expected[3])

    def test_restored_large_geometry_does_not_stretch_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = QSettings(str(Path(directory)/'layout.ini'), QSettings.Format.IniFormat)
            d = self.dialog([TEXT], settings)
            expected = self.widths(d.rows()[0])
            d.resize(1600, 800)
            d.reject()
            reopened = self.dialog([TEXT], settings)
            self.assertEqual(self.widths(reopened.rows()[0]), expected)

    def test_groups_are_content_sized_and_do_not_resize_other_rows(self):
        d = self.dialog([TEXT, {'group': [TEXT, dict(TEXT, value='B')]}])
        first, group = d.entries()
        expected = self.widths(first)
        self.assertGreaterEqual(group.width(), d.scroll.viewport().width() - 4)
        for i in range(3):
            group.add_member(dict(TEXT, value=str(i)))
            self.app.processEvents()
            self.assertEqual(self.widths(first), expected)
        self.assert_contained(d)

    def test_ranges_long_values_and_code_keep_identical_semantics_when_wrapped(self):
        conditions = [SIZE, dict(TEXT, value='Ein langer vollständig bearbeitbarer Wert ' * 8),
                      dict(field='SYNOMDContentModificationDate', operator='range', value='2026-10-01', end='2026-10-21')]
        d = self.dialog(conditions)
        longest = max((key for key, (_, kind) in FIELDS.items() if kind == 'text'), key=lambda key: len(field_name(key)))
        d.add(dict(TEXT, field=longest))
        d.add(dict(SIZE, value='9007199254740993', end='9007199254740995'))
        self.assertEqual(d.rows()[-2].field.toolTip(), d.rows()[-2].field.currentText() + '\n' + 'not in ‘Shared with me’')
        encoded = [encode(c) for c in d.conditions()]
        self.assertTrue(d.rows()[0].wide, (d.width(), d.rows()[0].width(), d.rows()[0].one_line_width()))
        for width in (1200, 640, 1600, 640):
            d.resize(width, 360 if width == 640 else 700)
            QTest.qWait(20)
            self.assertLessEqual(d.width(), width)
            self.assert_contained(d)
            date = d.rows()[2]
            for editor in (date.value.editor, date.end.content.editor):
                self.assertGreaterEqual(editor.width(), editor.minimumSizeHint().width())
            self.assertEqual([encode(c) for c in d.conditions()], encoded)
        d.view_selector.setCurrentIndex(1)
        self.assertEqual(json.loads(d.native_preview.toPlainText()), encoded)
        d.view_selector.setCurrentIndex(0)
        self.assertEqual(d.rows()[1].value.editor.text(), conditions[1]['value'])


class SharedOcrLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    setUp = fixtures.PdfUsabilityTests.setUp
    tearDown = fixtures.PdfUsabilityTests.tearDown
    wait = fixtures.PdfUsabilityTests.wait  # tearDown wartet seit Auftrag 44 S auf den Prüfthread

    def populate(self):
        d = self.dialog
        for i in range(12):
            d.model.add(PdfResult(f'C:/Synthetic/{i:02}.pdf', 'none' if i%2 else 'partial', 2, (1,), (), (1,)))
        d.refresh_result_count()
        d.resize(1050, 800)
        d.present_results()
        QTest.qWait(20)
        return d

    def test_ocr_route_reserves_only_its_content_and_free_height_goes_to_results(self):
        d=self.populate();d.ocr_route.setCurrentIndex(0);d.sections[0].set_expanded(False);d.resize(1400,1000);d.fit_steps();QTest.qWait(30)
        self.assertEqual(d.ocr_stack.sizeHint(),d.internal_ocr.sizeHint())
        before=d.sections[2].height();results=d.sections[1].height();d.resize(1400,1250);QTest.qWait(30)
        # 0398: step 3 has its content height; only results consume surplus.
        self.assertEqual(d.sections[2].height(),before)
        self.assertGreaterEqual(d.sections[1].height(),results)

    def test_results_and_options_coexist_and_manual_disclosure_survives_selection(self):
        d = self.dialog
        self.assertEqual([s.expanded for s in d.sections], [True, True, True])
        d = self.populate()
        self.assertEqual([s.expanded for s in d.sections], [False, True, True])
        self.assertTrue(d.table.isVisible())
        self.assertTrue(d.ocr_controls.isVisible())
        from document_search.ui.kit import Form
        form=d.ocr_controls.findChild(Form)
        self.assertIsNotNone(form)
        self.assertEqual(form.label_width,200)
        self.assertTrue(d.placement.isVisible());self.assertTrue(d.placement.buttons['adjacent'].isVisible());self.assertFalse(d.ocr_destination.isVisible())
        d.table.selectAll()
        self.assertIn('0 PDF(s)',d.sections[2].title_label.text())
        d.mark_selection(True)
        self.assertIn('12', d.sections[2].title_label.text())
        self.assertTrue(d.mark_selected.isVisible())
        d.sections[2].toggle.click()
        d.table.clearSelection()
        from PySide6.QtCore import QItemSelectionModel
        d.table.selectionModel().select(d.proxy.index(0,0), QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows)
        self.assertFalse(d.sections[2].expanded)
        self.assertFalse(hasattr(d,'selection_actions'))
        self.assertIn('12',d.sections[2].title_label.text())
        d.sections[1].toggle.click()
        d.sections[1].toggle.click()
        self.assertEqual(len(d.table.selectionModel().selectedRows()), 1)

    def test_control_shift_keyboard_and_filtered_select_all_map_to_visible_files(self):
        d = self.populate()
        table = d.table
        table.sortByColumn(1, Qt.SortOrder.AscendingOrder)
        def click(row, modifiers=Qt.KeyboardModifier.NoModifier):
            index = d.proxy.index(row, 1)
            table.scrollTo(index)
            QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, modifiers, table.visualRect(index).center())
        click(0)
        click(2, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(table.selectionModel().selectedRows()), 2)
        click(2)
        click(5, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual({r.row() for r in table.selectionModel().selectedRows()}, {2,3,4,5})
        table.setFocus()
        QTest.keyClick(table, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(table.selectionModel().selectedRows()), 12)
        d.filters.choose('status','none')
        QTest.keyClick(table, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        selected = table.selectionModel().selectedRows()
        self.assertEqual(len(selected), 6)
        self.assertTrue(all(r.data(Qt.ItemDataRole.UserRole).status == 'none' for r in selected))
        paths = {r.data(Qt.ItemDataRole.UserRole).path for r in selected}
        table.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        self.assertEqual({r.data(Qt.ItemDataRole.UserRole).path for r in table.selectionModel().selectedRows()}, paths)


class PreviewStartTests(unittest.TestCase):
    from tests import test_ui as _fixture
    wait = _fixture.UiTests.wait

    def test_available_window_space_selects_useful_preview_and_small_starts_hidden(self):
        self.assertEqual(MainWindow.initial_preview_layout(1920,1080), ('right',True))
        self.assertEqual(MainWindow.initial_preview_layout(1280,720), ('right',True))
        self.assertEqual(MainWindow.initial_preview_layout(900,1000), ('right',False))
        self.assertEqual(MainWindow.initial_preview_layout(640,360), ('right',False))
        self.assertEqual(MainWindow.initial_preview_layout(1000,720), ('right',False))
        # Simulate the native size constraint arriving during first mapping.
        # The first displayed geometry matters; later user resizes do not.
        from document_search.config.settings import Config, SettingsStore
        from document_search.ui.demo import DemoService
        self.app = QApplication.instance() or QApplication([])
        screen = type('Screen', (), {'availableGeometry': lambda self: QRect(0,0,1920,1080)})()
        self.directory = tempfile.TemporaryDirectory()
        config = Config()
        with patch.object(QApplication, 'primaryScreen', return_value=screen):
            self.window = MainWindow(config, SettingsStore(Path(self.directory.name)/'settings.json'),
                                     service=DemoService(config), demo=True)
        w = self.window
        try:
            self.assertTrue(w.preview_button.isChecked())
            w.show()
            w.resize(1280,720)
            self.app.processEvents()
            self.assertTrue(w.preview_button.isChecked())
            w.resize(1920,1080)
            self.app.processEvents()
            self.assertTrue(w.preview_button.isChecked())
        finally:
            self._fixture.UiTests.tearDown(self)


class MainPolishTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    from tests import test_ui as _fixture
    setUp = _fixture.UiTests.setUp
    tearDown = _fixture.UiTests.tearDown
    wait = _fixture.UiTests.wait

    def test_saved_preview_visibility_position_and_column_width_survive_restart(self):
        w = self.window
        w.resize(1280,720)
        w.set_preview_position('bottom')
        w.preview_button.setChecked(True)
        w.table.setColumnWidth(0, 333)
        w.resize(640,360)
        self.assertEqual(w.preview_position,'bottom')
        self.assertTrue(w.preview_button.isChecked())
        store = w.settings_store
        self._fixture.UiTests.close_window(self, w)
        self.window = MainWindow(self.config,store,service=self.service)
        self.window.show()
        self.assertEqual(self.window.preview_position,'bottom')
        self.assertTrue(self.window.preview_button.isChecked())
        self.assertEqual(self.window.table.columnWidth(0),333)
        self.assertEqual(self.transport.requests,[])

    def test_connection_information_does_not_invent_a_successful_check(self):
        w = self.window
        w.refresh_connection_information()
        self.assertIn('nas.example.invalid',w.connection_information[1].text())
        self.assertIn('Not yet checked',w.connection_information[2].text())
        w.set_connection_status('connected')
        w.refresh_connection_information()
        self.assertIn('Not yet checked',w.connection_information[2].text())
        w.last_connection_check = 1792533600
        w.refresh_connection_information()
        self.assertNotIn('Not yet checked',w.connection_information[2].text())
        self.assertTrue(all(not action.isEnabled() for action in w.connection_information))
        self.assertEqual(self.transport.requests,[])
