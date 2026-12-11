import time,unittest,threading
from unittest.mock import patch,Mock
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtTest import QTest
from document_search.ui.office_preview import begin,defer
from document_search.ui.document_preview import DocumentPreview
from document_search.preview.reader import Preview
from document_search.ui.kit import tokens
class OfficePreview0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_fast_pdf_suppresses_text_and_slow_text_waits(self):
        widget=QWidget();self.addCleanup(widget.close);seen=[];pending=[True]
        begin(widget);defer(widget,lambda:seen.append('text'),lambda:pending[0])
        QTest.qWait(250);self.assertEqual(seen,[]);pending[0]=False
        QTest.qWait(1050);self.assertEqual(seen,[])
        begin(widget);defer(widget,lambda:seen.append('slow'),lambda:True)
        QTest.qWait(1100);self.assertEqual(seen,[]);QTest.qWait(180);self.assertEqual(seen,['slow'])
    def test_office_text_uses_paper_and_resets_for_plain_text(self):
        widget=DocumentPreview();self.addCleanup(widget.close)
        widget.show_preview(Preview('text','Synthetic office text\n'*200,'Seitenansicht wird erstellt …'),'example.docx')
        self.assertTrue(widget.text.page_mode);self.assertTrue(widget.text.numbers.isHidden())
        self.assertGreaterEqual(widget.text.document().documentMargin(),32)
        widget.show_preview(Preview('text','plain',''),'example.txt')
        self.assertFalse(widget.text.page_mode)

    def test_text_match_is_retained_when_pdf_arrives(self):
        from tests.test_pdf_viewer import pages_pdf
        widget=DocumentPreview();self.addCleanup(widget.close);widget.resize(900,650);widget.show()
        widget.content.terms=['needle'];widget.text_part.terms=['needle']
        widget.show_preview(Preview('text','needle\n'*100,'Seitenansicht wird erstellt …'),'example.docx')
        widget.text_part.move_match(1);self.assertEqual(widget.text_part.match_index,1)
        self.app.processEvents();bar=widget.text.verticalScrollBar();bar.setValue(round(bar.maximum()*.6));fraction=bar.value()/bar.maximum()
        widget.pdf.set_layout(continuous=True)
        widget.show_preview(Preview('pdf',pages_pdf([['needle','needle','needle']]*4),''),'example.docx')
        deadline=time.monotonic()+3
        while widget.pdf_part.match_index!=1 and time.monotonic()<deadline:QTest.qWait(10)
        self.assertEqual(widget.pdf_part.match_index,1)
        QTest.qWait(100);bar=widget.pdf.verticalScrollBar()
        self.assertAlmostEqual(bar.value()/bar.maximum(),fraction,delta=.02)

class OfficeWarm0402(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    from tests import test_ui as _fixtures
    setUp=_fixtures.UiTests.setUp
    tearDown=_fixtures.UiTests.tearDown
    wait=_fixtures.UiTests.wait
    def test_first_office_hit_warms_in_background_once(self):
        from pathlib import Path
        from document_search.search.models import SearchHit
        self.assertFalse(self.window._office_warm_requested)
        with patch('document_search.preview.office.find_office',return_value=Path('/synthetic/soffice')),patch('document_search.data_paths.data_root',return_value=Path(self.directory.name)),patch('document_search.preview.office_service.SERVICE.warm',return_value=True) as warm:
            self.window.model.append_rows([(SearchHit('one.docx','/synthetic/one.docx','',False,extension='docx'),None)])
            self.wait(lambda:not self.window.jobs)
            self.window.model.append_rows([(SearchHit('two.docx','/synthetic/two.docx','',False,extension='docx'),None)])
            self.wait(lambda:not self.window.jobs)
            self.assertEqual(warm.call_count,1);self.assertIsNone(self.window.action_id)
