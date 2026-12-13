"""Verified backup retention against refused and falsely successful recyclers."""
import tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from document_search.ocr.replacement import replace_original
from document_search.pdf_audit.cache import signature
from document_search.errors import ConfigurationError
from document_search.ui.replacement_policy import backup_description

class BackupTests(unittest.TestCase):
 def exchange(self,recycler):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'a.pdf';source.write_bytes(b'original');snapshot=root/'snapshot';snapshot.write_bytes(b'original');output=root/'output';output.write_bytes(b'ocr')
   location,journal=replace_original(source,output,snapshot,signature(source.stat()),threading.Event(),recycler=recycler)
   self.assertEqual(Path(location).read_bytes(),b'original');self.assertEqual(source.read_bytes(),b'ocr');self.assertEqual(journal,'')
 def test_refused_trash_keeps_verified_backup(self):
  self.exchange(lambda *_:(_ for _ in ()).throw(ConfigurationError('refused')))
 def test_false_success_cannot_remove_verified_backup(self):
  def recycler(candidate,source):candidate.unlink();return 'Windows-Papierkorb'
  self.exchange(recycler)
 def test_copy_hash_mismatch_never_replaces_original(self):
  from document_search.ocr import replacement
  original_copy=replacement.copy_file
  def broken(source,destination,*args,**kwargs):
   original_copy(source,destination,*args,**kwargs)
   if destination.name.endswith('.bak'):destination.write_bytes(b'corrupt')
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'a.pdf';source.write_bytes(b'original');output=root/'ocr';output.write_bytes(b'ocr')
   with patch.object(replacement,'copy_file',side_effect=broken):
    with self.assertRaisesRegex(ConfigurationError,'backup could not be confirmed'):replace_original(source,output,source,signature(source.stat()),threading.Event())
   self.assertEqual(source.read_bytes(),b'original')
 def test_empty_and_mixed_descriptions(self):
  self.assertEqual(backup_description([]),'Sicherung: Papierkorb, sonst Sicherungsdatei neben dem Original')
  with patch('document_search.ui.replacement_policy.availability',side_effect=lambda path:(path=='local','')):
   self.assertEqual(backup_description(['local','smb']),'Sicherung: 1 in den Papierkorb, 1 als Sicherungsdatei')
   self.assertEqual(backup_description(['local']),'Sicherung: Papierkorb')
   self.assertEqual(backup_description(['smb']),'Sicherung: Sicherungsdatei neben dem Original')

 def test_ui_waits_for_background_probe(self):
  from PySide6.QtTest import QTest
  from PySide6.QtWidgets import QApplication,QLabel
  from document_search.ui.replacement_policy import show_backup_description
  app=QApplication.instance() or QApplication([])
  label=QLabel()
  ui_thread=threading.get_ident()
  thread_ids=[]
  class Cache:
   def availability(self, source):
    thread_ids.append(threading.get_ident())
    return True, ''
  show_backup_description(label, ['C:/synthetic.pdf'], Cache())
  self.assertEqual(label.text(), 'Sicherung: wird geprüft …')
  for _ in range(50):
   if label.text()=='Sicherung: Papierkorb':break
   QTest.qWait(20)
  self.assertEqual(label.text(), 'Sicherung: Papierkorb')
  self.assertEqual(len(thread_ids), 1)
  self.assertNotEqual(thread_ids[0], ui_thread)

 def test_windows_receipt_requires_exact_unique_original_name_and_payload_hash(self):
  import struct
  from document_search.ocr.recycle import windows_recycled_copy
  from document_search.ocr.replacement import digest
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);candidate=root/'unique-candidate.pdf';candidate.write_bytes(b'original');binroot=root/'bin';user=binroot/'synthetic-SID';user.mkdir(parents=True);payload=user/'$Rtoken.pdf';payload.write_bytes(b'original')
   metadata=user/'$Itoken.pdf'
   for version in (1,2):
    name=str(candidate.resolve())+'\0';metadata.write_bytes(struct.pack('<QQQ',version,8,0)+(struct.pack('<I',len(name)) if version==2 else b'')+name.encode('utf-16-le'))
    self.assertEqual(windows_recycled_copy(candidate,8,digest(candidate),root=binroot),payload)
    payload.write_bytes(b'changed!');self.assertIsNone(windows_recycled_copy(candidate,8,digest(candidate),root=binroot));payload.write_bytes(b'original')
   metadata.write_bytes(struct.pack('<QQQ',1,8,0)+(str(root/'other.pdf')+'\0').encode('utf-16-le'));self.assertIsNone(windows_recycled_copy(candidate,8,digest(candidate),root=binroot))
