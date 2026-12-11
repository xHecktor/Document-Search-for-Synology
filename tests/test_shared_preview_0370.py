"""Actual PDF, image and text navigation through the one shared component."""
from pathlib import Path
import tempfile
import time
import unittest
from PySide6.QtCore import Qt,QSettings,QPointF,QPoint
from PySide6.QtGui import QImage,QPainter,QPdfWriter,QFont,QWheelEvent
from PySide6.QtWidgets import QApplication,QVBoxLayout
from PySide6.QtPdf import QPdfDocument
from PySide6.QtTest import QTest
from document_search.preview.reader import Preview
from document_search.ui.document_preview import DocumentPreview
from document_search.ui.pdf_text_layer import text_layer
from document_search.ui.text_preview import display_text
from document_search.ui.theme import apply_application_style,apply_theme


def synthetic_table(path):
    writer=QPdfWriter(str(path));writer.setResolution(72)
    painter=QPainter(writer)
    for page in range(2):
        if page:writer.newPage()
        font=QFont();font.setPointSize(7);painter.setFont(font)
        painter.drawText(20,25,'Kopfzeile Synthetisch')
        font.setPointSize(11);painter.setFont(font)
        painter.drawRect(20,60,240,80);painter.drawLine(140,60,140,140)
        painter.drawText(30,90,'Tabelle A');painter.drawText(150,90,'Tabelle B')
    painter.end();del writer
    return path


class PreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([]);apply_application_style(cls.app)
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        settings=QSettings(str(self.root/'main-layout.ini'),QSettings.Format.IniFormat)
        self.pane=DocumentPreview(settings=settings);self.pane.resize(1000,900);apply_theme(self.pane);self.pane.show()
        self.addCleanup(self.pane.close)
    def wait(self,predicate):
        end=time.monotonic()+5
        while not predicate() and time.monotonic()<end:self.app.processEvents();QTest.qWait(5)
        self.assertTrue(predicate())
    def visible(self,widget):
        return any(self.pane.toolbar.widgetForAction(action) is widget and action.isVisible() for action in self.pane.toolbar.actions())
    def test_image_tools_zoom_rotate_wheel_and_pan_without_changing_source(self):
        image=QImage(800,400,QImage.Format.Format_RGB32);image.fill(Qt.GlobalColor.white)
        self.pane.show_preview(Preview('image',image),'Synthetisch.png');self.app.processEvents()
        self.assertFalse(self.visible(self.pane.page_input));self.assertFalse(self.visible(self.pane.local_search))
        self.assertTrue(self.visible(self.pane.zoom_percent));self.assertEqual(self.pane.page_indicator.text(),'')
        before=self.pane.image_view.source.cacheKey()
        self.pane.image_view.actual();self.assertEqual(self.pane.image_view.factor,1)
        self.pane.image_view.rotate();self.assertEqual(self.pane.image_view.rotated.size(),image.size().transposed())
        self.pane.image_view.set_zoom(4);self.app.processEvents()
        area=self.pane.image_view
        initial=area.factor
        wheel=QWheelEvent(QPointF(20,20),QPointF(20,20),QPoint(),QPoint(0,120),Qt.MouseButton.NoButton,
                          Qt.KeyboardModifier.ControlModifier,Qt.ScrollPhase.NoScrollPhase,False)
        self.app.sendEvent(area.viewport(),wheel);self.assertGreater(area.factor,initial)
        area.horizontalScrollBar().setValue(200)
        QTest.mousePress(area.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(80,80))
        QTest.mouseMove(area.viewport(),QPoint(30,80));QTest.mouseRelease(area.viewport(),Qt.MouseButton.LeftButton,pos=QPoint(30,80))
        self.assertGreater(area.horizontalScrollBar().value(),200)
        self.assertEqual(area.source.cacheKey(),before)
    def test_text_is_formatted_only_for_display_with_line_numbers_and_inline_matches(self):
        original='{"synthetic": [1, 2], "text": "Rechnung"}'
        path=self.root/'synthetic.json';path.write_text(original, encoding='utf-8')
        self.pane.terms=['Rechnung'];self.pane.show_preview(Preview('text',path.read_text(encoding='utf-8')),path.name)
        self.assertEqual(path.read_text(encoding='utf-8'),original)
        self.assertGreater(self.pane.text.blockCount(),1);self.assertTrue(self.pane.text.numbers.isVisible())
        self.assertTrue(self.visible(self.pane.local_search));self.assertFalse(self.visible(self.pane.zoom_percent))
        self.assertTrue(self.pane.text_matches)
        self.assertTrue(self.pane.info.fundstelle.isHidden())
        self.pane.text_wrap.setChecked(False);self.pane.font_size.setValue(16)
        self.assertEqual(self.pane.text.lineWrapMode(),self.pane.text.LineWrapMode.NoWrap)
        self.assertEqual(self.pane.text.document().defaultFont().pointSize(),16)
        from document_search.ui.kit import set_theme
        set_theme(self.pane,'dark');self.app.processEvents()
        self.assertEqual(self.pane.text.document().defaultFont().pointSize(),16)
        self.assertIn('\n',display_text('<root><synthetic/></root>','synthetic.xml'))
    def test_other_file_does_not_offer_removed_preview_open_action(self):
        self.pane.show_preview(Preview('message','Extern öffnen.'),'Synthetisch.bin')
        self.assertNotIn('Öffnen',[action.text() for action in self.pane.toolbar.actions() if action.isVisible()])
    def test_technical_fields_are_disclosed_separately_and_do_not_reset_the_document(self):
        from document_search.search.models import SearchHit
        hit=SearchHit('Synthetisch.txt','/Synthetisch/Synthetisch.txt','',False,metadata=(('Besitzer-ID','synthetic-user'),))
        self.pane.metadata.expanded=False
        self.pane.show_details(hit,None,'synthetisch')
        self.pane.show_preview(Preview('text','Synthetisch'),hit.name)
        self.assertTrue(self.pane.metadata.isRowHidden(self.pane.metadata.group_row+1))
        self.assertTrue(any(self.pane.metadata.item(row,0).text()=='Besitzer-ID' for row in range(self.pane.metadata.rowCount())))
        self.pane.metadata.toggle_group(self.pane.metadata.item(self.pane.metadata.group_row,0))
        self.assertEqual(self.pane.text.toPlainText(),'Synthetisch')
        other=DocumentPreview(settings=self.pane.metadata.settings);self.addCleanup(other.close)
        self.assertTrue(other.metadata.expanded)
    def test_main_and_audit_share_pdf_tools_and_small_header_and_table_text(self):
        from document_search.ui.pdf_audit_dialog import PdfAuditDialog
        from document_search.pdf_audit.analyzer import analyze
        path=synthetic_table(self.root/'synthetic-table.pdf')
        self.pane.show_preview(Preview('pdf',path.read_bytes()),path.name)
        settings=QSettings(str(self.root/'layout.ini'),QSettings.Format.IniFormat)
        audit=PdfAuditDialog(self.root/'audit.sqlite',settings);self.addCleanup(audit.close)
        audit.resize(1400,1000);audit.open_section(1);audit.show()
        preview=audit.page_preview
        audit.filters.choose('status','all')
        audit.model.add(analyze(path));audit.table.selectRow(0)
        self.wait(lambda:not preview.tasks and preview.document.status()==QPdfDocument.Status.Ready)
        self.assertIsInstance(preview.preview,DocumentPreview)
        for page in range(2):
            main_text=self.pane.document.getAllText(page).text()
            audit_text=preview.document.getAllText(page).text()
            self.assertEqual(main_text,audit_text)
            self.assertIn('Kopfzeile',main_text);self.assertIn('Tabelle',main_text)
            self.assertEqual(text_layer(self.pane.document,page),text_layer(preview.document,page))
            self.assertTrue(text_layer(self.pane.document,page))
        self.pane.pdf.set_layout(continuous=True)
        self.pane.pdf.setZoomFactor(.25);self.pane.pdf_display.setCurrentIndex(2)
        self.pane.grab();self.app.processEvents()
        self.assertGreaterEqual(len(self.pane.pdf._visible_pages),2)
        self.assertEqual(set(self.pane.pdf._text_layers),self.pane.pdf._visible_pages)
        from document_search.ui.pdf_audit_marks import MarkHeader,MarkInput
        self.assertIsInstance(preview.pages.horizontalHeader(),MarkHeader)
        self.assertIsInstance(preview.pages.mark_input,MarkInput)
        self.assertEqual(preview.pages.count(),preview.document.pageCount())
        preview.viewer.go_to(1);self.app.processEvents()
        self.assertEqual(preview.pages.source.current,1)
        self.assertFalse(hasattr(preview,'page_mark'))
