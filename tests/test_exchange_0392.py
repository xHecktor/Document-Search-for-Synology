"""Completion cases and the visible queue use the same finished population."""
import tempfile
import unittest
from pathlib import Path
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from document_search.ocr.exchange import ReturnRow
from document_search.ui.pdf_audit_dialog import PdfAuditDialog
from document_search.ui.pdf_audit_exchange import completion_summary


class ExchangeTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_three_summaries_with_and_without_automatic_filing(self):
  pending=ReturnRow('a.pdf','unchanged')
  for automatic in (False,True):
   with self.subTest(automatic=automatic):
    self.assertEqual(completion_summary([pending]*5,automatic),'0 von 5 fertig.')
    finished=ReturnRow('b.pdf','imported')
    self.assertEqual(completion_summary([finished]*2+[pending]*3,automatic),'2 von 5 fertig, '+('automatisch abgelegt.' if automatic else 'abgelegt.'))
    self.assertEqual(completion_summary([finished,ReturnRow('c.pdf','ready')]+[pending]*3,automatic),'2 von 5 fertig, 1 warten auf „Ergebnisse ablegen“.')
 def test_queue_words_reasons_and_completed_rows_survive_poll_without_duplicates(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);dialog=PdfAuditDialog(root/'audit.sqlite',QSettings(str(root/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(dialog.close)
   panel=dialog.exchange
   rows=tuple(ReturnRow(str(i)+'.pdf',state,'Grund',source=str(i),result='/Ablage/a.pdf',job='job') for i,state in enumerate(('unchanged','found','ready','imported','conflict','error')))
   panel.show_rows(rows);panel.show_rows(rows)
   self.assertEqual(panel.table.rowCount(),6)
   texts=[panel.table.item(i,2).text() for i in range(6)]
   self.assertEqual(set(texts),{'beim Programm','wird geprüft','fertig, geprüft','abgelegt','Problem'})
   self.assertFalse(any(word in ' '.join(texts).casefold() for word in ('übernehm','export')))
   self.assertEqual(panel.table.item(0,3).text(),'/Ablage/a.pdf')
   panel.auto_file.setChecked(False)
   self.assertEqual(panel.status.text(),'2 von 6 fertig, 1 warten auf „Ergebnisse ablegen“.')
