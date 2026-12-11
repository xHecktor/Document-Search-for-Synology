"""User-sized step cards keep scrollable bodies and stable marking controls."""
import tempfile,unittest
from pathlib import Path
from PySide6.QtCore import Qt,QSettings,QPoint
from PySide6.QtWidgets import QApplication,QLineEdit
from document_search.ui.pdf_audit_dialog import PdfAuditDialog
from document_search.ui.kit import Form,tokens
from document_search.ui.theme import apply_theme

class AuditLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def dialog(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup);root=Path(folder.name)
        dialog=PdfAuditDialog(root/'audit.sqlite',QSettings(str(root/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(dialog.close)
        dialog.resize(1440,1160);dialog.show();apply_theme(dialog)
        for _ in range(5):self.app.processEvents()
        dialog.fit_steps();return dialog
    def test_result_handle_grows_only_results_and_page_scrolls(self):
        dialog=self.dialog();before=[card.height() for card in dialog.sections]
        dialog.set_result_height(before[1]+300);self.app.processEvents()
        self.assertGreater(dialog.sections[1].height(),before[1]);self.assertEqual(dialog.sections[0].height(),before[0]);self.assertEqual(dialog.sections[2].height(),before[2])
        self.assertGreater(dialog.workspace_scroll.verticalScrollBar().maximum(),0)
        dialog.sections[2].set_expanded(False);self.app.processEvents();dialog.fit_steps();self.assertTrue(dialog.sections[2].body.isHidden())
        dialog.sections[2].set_expanded(True);dialog.fit_steps();self.app.processEvents();self.assertFalse(dialog.sections[2].body.isHidden())
    def test_filter_chips_wrap_above_left_aligned_mark_buttons(self):
        dialog=self.dialog();row=dialog.mark_row;before=row.mapTo(dialog.sections[1].body,QPoint()).x()
        dialog.filters.choose('protection','protected');dialog.filters.choose('folder','/synthetic/'+('a-long-folder/'*6));dialog.filters.choose('marked','marked')
        for _ in range(3):self.app.processEvents()
        self.assertEqual(row.mapTo(dialog.sections[1].body,QPoint()).x(),before);self.assertEqual(before,0)
        self.assertGreaterEqual(row.mapTo(dialog.sections[1].body,QPoint()).y(),dialog.filters.geometry().bottom())
        self.assertTrue(all(button.parentWidget() is row.buttons(0) for button in (dialog.mark_selected,dialog.unmark,dialog.mark_all)))
    def test_selectors_are_left_and_input_rows_have_frame_clearance(self):
        dialog=self.dialog();dialog.ocr_route.setCurrentIndex(1);dialog.fit_steps();self.app.processEvents()
        self.assertEqual(dialog.ocr_route.mapTo(dialog.sections[2].body,QPoint()).x(),0)
        self.assertEqual(dialog.exchange.method.x(),dialog.exchange.layout().contentsMargins().left())
        for placement in (dialog.placement,dialog.exchange.placement):
            for mode in placement.forms:
                placement.buttons[mode].setChecked(True);self.app.processEvents()
                for form in placement.findChildren(Form):
                    for entry in form.rows:
                        if not entry.field.isVisibleTo(placement):continue
                        index=form.grid.indexOf(entry.field);grid_row=form.grid.getItemPosition(index)[0]
                        self.assertGreaterEqual(form.grid.rowMinimumHeight(grid_row),tokens.HEIGHT_CONTROL+4)
        tools=dialog.page_preview.preview.tools;tools.configure('pdf',pdf=True)
        self.assertEqual(set(tools.visibility_actions),{'view','zoom','layout','tool','page','search','more'})
        for action in tools.visibility_actions.values():action.setChecked(True)
        self.assertFalse(tools.groups['layout'].isHidden());self.assertFalse(tools.groups['page'].isHidden());self.assertFalse(tools.groups['search'].isHidden())
