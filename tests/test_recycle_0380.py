import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from document_search.ocr.replacement import replace_original,ReplacementUnconfirmed
from document_search.pdf_audit.cache import signature,AuditCache
from document_search.ocr.recycle import availability,recycle_original

class RecycleTests(unittest.TestCase):
 def test_committed_original_goes_to_trash_and_no_backup_remains(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'original.pdf';source.write_bytes(b'original');output=root/'out.pdf';output.write_bytes(b'OCR');snapshot=root/'snapshot.pdf';snapshot.write_bytes(b'original');trash=root/'trash';trash.mkdir()
   def recycler(temporary,original):
    self.assertEqual(source.read_bytes(),b'OCR');self.assertEqual(temporary.read_bytes(),b'original')
    target=trash/original.name;temporary.rename(target);return str(target)
   backup,journal=replace_original(source,output,snapshot,signature(source.stat()),threading.Event(),recycler=recycler)
   self.assertEqual(Path(backup).read_bytes(),b'original');self.assertEqual(journal,'');self.assertEqual(list(root.glob('*.bak')),[]);self.assertEqual(list(root.glob('.sds-*')),[])
 def test_legacy_without_trash_keeps_backup_after_verified_exchange(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'original.pdf';source.write_bytes(b'original');output=root/'ocr.pdf';output.write_bytes(b'OCR');snapshot=root/'snapshot.pdf';snapshot.write_bytes(b'original')
   backup,journal=replace_original(source,output,snapshot,signature(source.stat()),threading.Event(),recycle=False)
   self.assertEqual(Path(backup).read_bytes(),b'original');self.assertTrue(Path(backup).name.startswith('original.pdf.pre-ocr-'));self.assertEqual(journal,'')
   self.assertEqual(source.read_bytes(),b'OCR');self.assertEqual(list(root.glob('.sds-*')),[])
 def test_failed_exchange_keeps_recoverable_original_and_never_recycles(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'original.pdf';source.write_bytes(b'original');output=root/'ocr.pdf';output.write_bytes(b'OCR');snapshot=root/'snapshot.pdf';snapshot.write_bytes(b'original')
   with patch('document_search.ocr.replacement.atomic_replace',side_effect=OSError('synthetic')),patch('document_search.ocr.recycle.recycle_original') as recycle:
    with self.assertRaises(ReplacementUnconfirmed):replace_original(source,output,snapshot,signature(source.stat()),threading.Event())
    recycle.assert_not_called();self.assertEqual(source.read_bytes(),b'original')
 def test_network_cache_ignores_unstable_file_ids_only(self):
  before=SimpleNamespace(st_dev=1,st_ino=1,st_size=500,st_mtime_ns=100)
  after=SimpleNamespace(st_dev=2,st_ino=9,st_size=500,st_mtime_ns=100)
  with patch('document_search.pdf_audit.engine.network_path',return_value=True):self.assertEqual(signature(before,Path('//nas/share/a.pdf')),signature(after,Path('//nas/share/a.pdf')))
  self.assertNotEqual(signature(before),signature(after))
 def test_network_recycle_moves_only_verified_temporary_copy(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);trash=root/'#recycle';trash.mkdir();temporary=root/'temp.pdf';temporary.write_bytes(b'original');source=root/'original.pdf';source.write_bytes(b'OCR')
   with patch('document_search.pdf_audit.engine.network_path',return_value=True),patch('document_search.ocr.recycle.recycle_root',return_value=trash):
    self.assertTrue(availability(source)[0]);destination=Path(recycle_original(temporary,source))
   self.assertEqual(destination.read_bytes(),b'original');self.assertEqual(source.read_bytes(),b'OCR');self.assertFalse(temporary.exists())

 def test_explicit_no_recycling_preserves_adjacent_backup_even_with_trash(self):
  with tempfile.TemporaryDirectory() as folder:
   root=Path(folder);source=root/'original.pdf';source.write_bytes(b'original');output=root/'out.pdf';output.write_bytes(b'OCR');snapshot=root/'snapshot.pdf';snapshot.write_bytes(b'original')
   with patch('document_search.ocr.recycle.availability', return_value=(True, 'Synthetic trash')), patch('document_search.ocr.recycle.recycle_original') as recycler:
    backup,journal=replace_original(source,output,snapshot,signature(source.stat()),threading.Event(),recycle=False)
    recycler.assert_not_called()
   self.assertEqual(Path(backup).parent,root);self.assertEqual(Path(backup).read_bytes(),b'original');self.assertEqual(source.read_bytes(),b'OCR');self.assertEqual(journal,'')
