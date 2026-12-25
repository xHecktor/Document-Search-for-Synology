"""Synthetic regressions for the native review behind assignment 21."""
import io,tempfile,unittest,zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtCore import QPoint,QPointF,Qt,QEvent
from PySide6.QtGui import QWheelEvent,QFont
from PySide6.QtWidgets import QApplication
from document_search.i18n import using_region
from document_search.search.related_terms import Thesaurus
from document_search.errors import ConfigurationError

class Review0390Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def archive(self,files):
  raw=io.BytesIO()
  with zipfile.ZipFile(raw,'w') as out:
   for name,text in files:out.writestr(name,text)
  return raw.getvalue()
 def test_official_two_file_dictionary_and_license_are_installed_and_displayed(self):
  from document_search.ui.license_information import LicenseInformation
  with tempfile.TemporaryDirectory() as folder:
   dictionary=Thesaurus(Path(folder)/'OpenThesaurus.txt')
   dictionary.install_zip(self.archive([('OPENTHESAURUS.TXT','Rechnung;Beleg'),('License.txt','Synthetic LGPL license')]))
   self.assertEqual(dictionary.terms('Rechnung'),('Beleg',));self.assertEqual(dictionary.license_path.read_text(encoding='utf-8'),'Synthetic LGPL license')
   dialog=LicenseInformation(dictionary=dictionary);self.addCleanup(dialog.close)
   index=next(i for i in range(dialog.tabs.count()) if dialog.tabs.tabText(i)=='OpenThesaurus')
   self.assertEqual(dialog.tabs.widget(index).toPlainText(),'Synthetic LGPL license')
 def test_missing_dictionary_license_or_foreign_entry_are_rejected_without_changes(self):
  with tempfile.TemporaryDirectory() as folder:
   dictionary=Thesaurus(Path(folder)/'dictionary.txt')
   for files in ([('LICENSE.txt','Synthetic license')],[('openthesaurus.txt','Rechnung;Beleg')],[('openthesaurus.txt','Rechnung;Beleg'),('LICENSE.txt','Synthetic license'),('foreign.dat','foreign')]):
    with self.subTest(files=files):
     with self.assertRaises(ConfigurationError):dictionary.install_zip(self.archive(files))
     self.assertFalse(dictionary.path.exists());self.assertFalse(dictionary.license_path.exists())
 def test_server_confirmation_never_displays_the_locally_estimated_expiry(self):
  self.enterContext(using_region("de_DE"))
  from document_search.ui.credential_panel import confirmed_session_text
  from datetime import datetime
  manager=SimpleNamespace(expires_at=datetime(2026,11,2,8,51).timestamp(),last_verified_at=datetime(2026,11,3,8,2).timestamp())
  text=confirmed_session_text(manager)
  self.assertIn('last confirmed 03.11.2026 08:02',text);self.assertNotIn('02.11.2026',text);self.assertNotIn('aktiv bis',text)
 def test_pdf_and_image_angle_wheels_use_system_lines_and_pixel_deltas_are_exact(self):
  from document_search.ui.pdf_viewer import PdfViewer
  from document_search.ui.image_preview import ImagePreview
  for area in (PdfViewer(),ImagePreview()):
   if isinstance(area,PdfViewer):area.set_layout(continuous=True)
   self.addCleanup(area.close);area.resize(600,400);area.show();self.app.processEvents()
   bar=area.verticalScrollBar();bar.setRange(0,10000);bar.setValue(500)
   def wheel(pixel=0):
    event=QWheelEvent(QPointF(20,20),QPointF(20,20),QPoint(0,pixel),QPoint(0,-120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.ScrollUpdate,False)
    area.wheelEvent(event)
   with patch.object(QApplication,'wheelScrollLines',return_value=3):wheel()
   self.assertEqual(bar.value(),500+3*area.fontMetrics().lineSpacing())
   old=bar.value();wheel(-17);self.assertEqual(bar.value(),old+17)
   old=bar.value()
   with patch.object(QApplication,'wheelScrollLines',return_value=-1):wheel()
   self.assertEqual(bar.value(),old+area.viewport().height())
   font=QFont(area.font());font.setPointSize(17);area.setFont(font)
   self.assertEqual(bar.singleStep(),area.fontMetrics().lineSpacing())
   bar.setSingleStep(1);self.app.sendEvent(area,QEvent(QEvent.Type.DevicePixelRatioChange))
   self.assertEqual(bar.singleStep(),area.fontMetrics().lineSpacing())
