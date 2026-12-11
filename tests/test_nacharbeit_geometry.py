import unittest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtTest import QTest
from document_search.ui.criteria_dialog import CriteriaDialog
from document_search.ui.workspace_window import WorkspaceDialog

TEXT = dict(field='SYNOMDAuthors', operator='contains', value='synthetisch', end='')
DATE = dict(field='SYNOMDContentModificationDate', operator='range', value='2025-01-01', end='2025-12-31')


class GeometryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_rows_groups_and_hint_use_distinct_full_width_areas(self):
        old_font = QFont(self.app.font())
        font = QFont(old_font)
        font.setPointSize(14)
        self.app.setFont(font)
        dialogs = []
        try:
            for single in (False, True):
                dialog = CriteriaDialog([TEXT] if single else [TEXT, {'group':[TEXT, DATE]}], single=single)
                dialogs.append(dialog)
                dialog.show()
                dialog.show_status('SYNOMDExtension', 'synology')
                for width in (1200, 950, 720, 1400):
                    dialog.resize(width, 800)
                    QTest.qWait(30)
                    dialog.show_hint('Dateityp: Syntax mit Referenzwerten bestätigt. '+('Vollständiger Prüfstand mit zusätzlicher Erklärung. '*8))
                    QTest.qWait(10)
                    self.assertTrue(dialog.status_scroll.isVisible())
                    rows = dialog.rows()
                    for row in rows:
                        controls = [row.field,row.operator,row.value,row.end,row.and_label,row.remove]
                        controls += [getattr(row,k) for k in ('grip','selection') if hasattr(row,k)]
                        boxes = [QRect(w.mapTo(row,QPoint()),w.size()) for w in controls if not w.isHidden()]
                        self.assertTrue(all(row.rect().contains(box) for box in boxes))
                        self.assertFalse(any(a.intersects(b) for i,a in enumerate(boxes) for b in boxes[i+1:]))
                    hint = dialog.status_scroll or dialog.status_hint
                    hint_box = QRect(hint.mapTo(dialog,QPoint()), hint.size())
                    buttons_box = QRect(dialog.buttons.mapTo(dialog,QPoint()),dialog.buttons.size())
                    self.assertFalse(hint_box.intersects(buttons_box))
                    if not single:
                        area = dialog.scroll.viewport()
                        self.assertGreaterEqual(dialog.entries()[0].width(), area.width()-6)
                        self.assertGreaterEqual(dialog.entries()[1].width(), area.width()-6)
                        hint_box = QRect(hint.mapTo(dialog,QPoint()), hint.size())
                        count_box = QRect(dialog.count_label.mapTo(dialog,QPoint()), dialog.count_label.size())
                        self.assertFalse(hint_box.intersects(count_box))
                        self.assertGreater(hint.height(), hint.fontMetrics().lineSpacing())
                    if width == 950:
                        self.assertTrue(rows[0].wide, "Textwert soll vorhandenen Platz in derselben Zeile nutzen")
                    if width == 1200:
                        small_value_width = rows[0].value.width()
                        selector_widths = rows[0].field.width(), rows[0].operator.width()
                    if width == 1400:
                        self.assertGreater(rows[0].value.width(), small_value_width)
                        self.assertEqual((rows[0].field.width(),rows[0].operator.width()),selector_widths)
                        self.assertTrue(rows[0].wide)
        finally:
            for dialog in dialogs:
                dialog.close()
            self.app.setFont(old_font)

    def test_modeless_workspaces_have_window_flags_and_modal_dialogs_stay_owned(self):
        from PySide6.QtWidgets import QDialog
        parent = QWidget()
        workspace = WorkspaceDialog(parent)
        modal = QDialog(parent)
        try:
            self.assertTrue(workspace.isWindow())
            self.assertEqual(workspace.windowModality(), Qt.WindowModality.NonModal)
            self.assertTrue(workspace.windowFlags() & Qt.WindowType.WindowMinimizeButtonHint)
            self.assertIs(workspace.parent(),parent)
            modal.setModal(True)
            self.assertIs(modal.parent(),parent)
            self.assertTrue(modal.isModal())
        finally:
            workspace.close()
            modal.close()
            parent.close()

    def test_windows_workspace_requests_taskbar_style_and_clears_native_owner(self):
        import ctypes
        from unittest.mock import Mock,patch
        library=Mock()
        library.GetWindowLongW.return_value=0x80
        workspace=WorkspaceDialog()
        try:
            with patch('document_search.ui.workspace_window.os.name','nt'), patch.object(QApplication,'platformName',return_value='windows'), patch.object(ctypes,'WinDLL',create=True,return_value=library):
                workspace.show()
                self.app.processEvents()
            style_call=library.SetWindowLongW.call_args.args
            self.assertEqual(style_call[1:],(-20,0x40000))
            setter=library.SetWindowLongPtrW if ctypes.sizeof(ctypes.c_void_p)==8 else library.SetWindowLongW
            self.assertIn(-8,[call.args[1] for call in setter.call_args_list])
            self.assertEqual(setter.call_args.args[1:],(-8,0))
            library.SetWindowPos.assert_called_once()
        finally:
            workspace.close()
