import tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QStyleOptionViewItem
from PySide6.QtGui import QImage,QPainter,QStandardItemModel,QStandardItem
from PySide6.QtCore import Qt,QEvent
from document_search import diagnostics
from document_search.ui.kit import Table
from document_search.ui.result_delegate import SafeResultDelegate
class UIExceptionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_faulty_cell_is_contained_and_reported_once_without_document_data(self):
        with tempfile.TemporaryDirectory() as folder:
            log=diagnostics.configure(folder);table=Table(fill=0)
            model=QStandardItemModel(1,1,table);model.setItem(0,0,QStandardItem('synthetic'));table.setModel(model)
            delegate=SafeResultDelegate(table);image=QImage(200,40,QImage.Format.Format_ARGB32);painter=QPainter(image)
            option=QStyleOptionViewItem();option.rect=image.rect()
            def faulty_cell(*args):raise ValueError('private-document.pdf')
            with patch('document_search.ui.kit.table.KitDelegate.paint',new=faulty_cell):
                for _ in range(2):delegate.paint(painter,option,model.index(0,0))
            painter.end();diagnostics.shutdown();text=log.read_text(encoding='utf-8')
            self.assertEqual(sum(json.loads(line[line.index('{'):])['event']=='ui_exception' for line in text.splitlines()),1);self.assertNotIn('private-document',text);self.assertIn('ValueError',text)
            table.deleteLater();self.app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
