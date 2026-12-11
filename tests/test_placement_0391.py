import tempfile,unittest,threading
from pathlib import Path
from dataclasses import replace
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.ocr.placement import target_path,publish_result
from document_search.ui.ocr_placement import PlacementForm
from document_search.errors import ConfigurationError

class PlacementTests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
 def test_four_destinations_collisions_and_same_name_guard(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'Rechnung.pdf';source.write_bytes(b'original');config=Config()
   self.assertEqual(target_path(source,config),root/'Rechnung_OCR.pdf')
   (root/'Rechnung_OCR.pdf').write_bytes(b'existing');self.assertEqual(target_path(source,config).name,'Rechnung_OCR (2).pdf')
   self.assertEqual(target_path(source,replace(config,ocr_placement='replace')),source)
   self.assertEqual(target_path(source,replace(config,ocr_placement='subfolder',ocr_name_suffix='')),root/'OCR/Rechnung.pdf')
   self.assertEqual(target_path(source,replace(config,ocr_placement='folder',ocr_destination_directory=str(root/'other'),ocr_preserve_structure=False)),root/'other/Rechnung_OCR.pdf')
   with self.assertRaises(ConfigurationError):target_path(source,replace(config,ocr_name_suffix=''))
 def test_external_and_internal_publisher_preserve_source_and_existing_results(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'a.pdf';source.write_bytes(b'original');output=root/'output.pdf';output.write_bytes(b'ocr');config=Config()
   first=publish_result(output,source,config,100,threading.Event());second=publish_result(output,source,config,100,threading.Event())
   self.assertEqual(first.name,'a_OCR.pdf');self.assertEqual(second.name,'a_OCR (2).pdf');self.assertEqual(source.read_bytes(),b'original');self.assertEqual(first.read_bytes(),b'ocr')
 def test_job_override_and_restore_do_not_change_default(self):
  form=PlacementForm(Config(),job=True);self.addCleanup(form.close);form.buttons['subfolder'].setChecked(True);self.assertEqual(form.defaults.ocr_placement,'adjacent');self.assertEqual(form.values()['ocr_placement'],'subfolder');self.assertEqual(form.standard.text(),'Für diesen Auftrag geändert');form.restore();self.assertEqual(form.values()['ocr_placement'],'adjacent')

 def test_one_job_keeps_placement_when_switching_routes(self):
  from PySide6.QtCore import QSettings
  from document_search.ui.pdf_audit_dialog import PdfAuditDialog
  with tempfile.TemporaryDirectory() as folder:
   dialog=PdfAuditDialog(Path(folder)/'audit.sqlite',QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat));self.addCleanup(dialog.close)
   dialog.placement.buttons['subfolder'].setChecked(True);dialog.placement.subfolder.setText('Lesbar')
   self.assertEqual(dialog.exchange.placement.values(),dialog.placement.values())
   dialog.exchange.placement.buttons['adjacent'].setChecked(True);dialog.exchange.placement.suffix_changed(dialog.exchange.placement.suffixes[0],'_Text')
   self.assertEqual(dialog.placement.values(),dialog.exchange.placement.values())
   self.assertEqual(dialog.config.ocr_name_suffix,'_OCR')
