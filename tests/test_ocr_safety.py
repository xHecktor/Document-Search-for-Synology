"""Synthetic documents and simulated OCR, including transaction failure injection."""
from dataclasses import replace
import io
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from pypdf import PdfReader, PdfWriter
from pypdf.generic import NameObject
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.errors import UserCancelled, ConfigurationError
from document_search.ocr.engine import process_pdf
from document_search.ocr.replacement import replace_original, restore_backup
from document_search.pdf_audit.cache import signature
from document_search.pdf_audit.engine import isolated_analysis
from document_search.pdf_audit.analyzer import analyze
from tests.ocr_fixtures import pdf
from tests.test_ocr import READY


class OcrSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.event = threading.Event()
        self.config = Config()
        self.tools = replace(READY, redo=('--mode','redo'), invalidate_signatures=True)
        self.source = pdf(self.root/'scan.pdf',scan=True)
        self.original = self.source.read_bytes()
        self.commands = []
        self.trash=self.root/'trash';self.trash.mkdir()
        def recycle(temporary,source):
            target=self.trash/temporary.name;temporary.rename(target);return str(target)
        self._recycler=patch('document_search.ocr.recycle.recycle_original',side_effect=recycle)
        self._recycler.start();self.addCleanup(self._recycler.stop)
        available=patch('document_search.ocr.recycle.availability',return_value=(True,'Synthetic trash'));available.start();self.addCleanup(available.stop)

    def tearDown(self):
        self.temp.cleanup()

    def runner(self, command, root, *args):
        self.commands.append(command)
        pdf(root/'output.pdf',text=True)
        self.generated_output = (root/'output.pdf').read_bytes()

    def run_pdf(self, **options):
        return process_pdf(self.source,self.root,self.config,self.tools,self.event,
                           runner=options.pop('runner',self.runner),**options)

    def encrypt(self, password='example-test-only', *, restricted=False):
        writer = PdfWriter(clone_from=self.source)
        writer.encrypt(password, owner_password='example-owner', permissions_flag=4 if restricted else 2147483644)
        buffer = io.BytesIO(); writer.write(buffer); self.source.write_bytes(buffer.getvalue())
        self.original = self.source.read_bytes()

    def test_password_classification_correct_and_wrong_password_isolated(self):
        self.encrypt()
        self.assertEqual(analyze(self.source).protection,'password')
        self.assertEqual(isolated_analysis(self.source,self.event,password='wrong-example').status,'uncheckable')
        result = isolated_analysis(self.source,self.event,password='example-test-only')
        self.assertEqual(result.status,'none')
        self.assertTrue(result.encrypted)
        self.assertNotIn('example-test-only',str(result.to_dict()))

    def test_encrypted_output_requires_explicit_permission_and_does_not_leak_password(self):
        self.encrypt()
        result = self.run_pdf(password='example-test-only')
        self.assertFalse(result.output)
        self.assertEqual(self.commands,[])
        result = self.run_pdf(password='example-test-only',allow_unprotected_output=True)
        self.assertEqual(result.status,'created',result.message)
        self.assertFalse(analyze(result.output).encrypted)
        self.assertNotIn('example-test-only',str(self.commands)+repr(result))
        self.assertEqual(self.source.read_bytes(),self.original)

    def test_permission_restrictions_require_per_file_release(self):
        self.encrypt('',restricted=True)
        inspection = analyze(self.source)
        self.assertTrue(inspection.restricted)
        self.assertEqual(inspection.protection,'permissions')
        result = self.run_pdf(password='',allow_unprotected_output=True)
        self.assertFalse(result.output)
        result = self.run_pdf(password='',allow_unprotected_output=True,allow_restricted=True)
        self.assertEqual(result.status,'created',result.message)
        self.assertEqual(self.source.read_bytes(),self.original)

    def test_signature_field_requires_release_and_retains_original_backup(self):
        pdf(self.source,scan=True,signed=True)
        before = self.source.read_bytes()
        self.assertTrue(analyze(self.source).signed)
        result = self.run_pdf(replace_source=True)
        self.assertFalse(result.output)
        result = self.run_pdf(replace_source=True,allow_signed=True)
        self.assertEqual(result.status,'replaced',result.message)
        self.assertEqual(Path(result.backup).read_bytes(),before)
        self.assertIn('--invalidate-digital-signatures',self.commands[-1])

    def test_certificate_encryption_is_explicitly_unsupported(self):
        writer = PdfWriter(clone_from=self.source)
        writer.encrypt('example-test-only')
        writer._encrypt_entry[NameObject('/Filter')] = NameObject('/Adobe.PubSec')
        with self.source.open('wb') as stream:
            writer.write(stream)
        result = analyze(self.source)
        self.assertEqual(result.protection,'certificate')
        self.assertEqual(result.status,'uncheckable')
        self.assertFalse(self.run_pdf(password='anything-example').output)

    def test_redo_is_supported_only_with_probed_nondestructive_mode(self):
        pdf(self.source,text=True)
        result = self.run_pdf(mode='redo')
        self.assertEqual(result.status,'created',result.message)
        self.assertIn('redo',self.commands[-1])
        self.assertNotIn('--force-ocr',self.commands[-1])
        self.assertNotIn('force',self.commands[-1])
        self.tools = READY
        self.assertFalse(self.run_pdf(mode='redo').output)

    def test_mixed_document_mode_checks_expected_pages(self):
        pdf(self.source,text=True,scan=True)
        self.assertFalse(self.run_pdf().output)
        def two_pages(command,root,*args):
            writer = PdfWriter()
            text = pdf(self.root/'text.pdf',text=True)
            page = PdfReader(text).pages[0]
            writer.add_page(page); writer.add_page(page)
            with (root/'output.pdf').open('wb') as stream:
                writer.write(stream)
        result = self.run_pdf(mode='mixed',runner=two_pages)
        self.assertEqual(result.status,'created',result.message)
        def no_text(command,root,*args):
            pdf(root/'output.pdf',text=True,scan=True)
        self.assertFalse(self.run_pdf(mode='mixed',runner=no_text).output)

    def test_successful_exchange_and_explicit_recovery_preserve_both_versions(self):
        result = self.run_pdf(replace_source=True)
        self.assertEqual(result.status,'replaced',result.message)
        self.assertEqual(result.output,str(self.source))
        self.assertEqual(Path(result.backup).read_bytes(),self.original)
        import hashlib
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),
                         hashlib.sha256(self.generated_output).hexdigest())
        checked = analyze(self.source)
        detail = checked.to_dict()
        if checked.status != 'text':
            detail['isolated'] = isolated_analysis(self.source,self.event).to_dict()
        self.assertEqual(checked.status,'text',detail)
        self.assertEqual(result.journal,'')
        self.assertTrue(Path(result.backup).is_relative_to(self.trash))
        self.assertFalse(list(self.root.glob('.sds-*')))

    def test_source_change_during_ocr_blocks_publication_even_if_timestamps_restored(self):
        def mutate(command,root,*args):
            self.runner(command,root,*args)
            stamp = self.source.stat()
            data = self.source.read_bytes().replace(b'PDF-',b'PDF!',1)
            self.source.write_bytes(data)
            os.utime(self.source,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        result = self.run_pdf(replace_source=True,runner=mutate)
        self.assertFalse(result.output)
        self.assertFalse(list(self.root.glob('*.bak')))

    def test_readonly_source_refuses_exchange_but_allows_a_new_copy(self):
        self.source.chmod(0o444)
        try:
            self.assertFalse(analyze(self.source).writable)
            self.assertFalse(self.run_pdf(replace_source=True).output)
            self.assertEqual(self.run_pdf().status,'created')
        finally:
            self.source.chmod(0o600)
        self.assertEqual(self.source.read_bytes(),self.original)

    def test_bad_output_or_wrong_page_count_never_replaces_original(self):
        for options in (dict(blank=True),dict(text=True,scan=True)):
            def invalid(command,root,*args):
                pdf(root/'output.pdf',**options)
            result = self.run_pdf(replace_source=True,runner=invalid)
            self.assertFalse(result.output)
            self.assertEqual(self.source.read_bytes(),self.original)

    def test_abort_during_ocr_preserves_source_and_cleans_private_storage(self):
        directories = []
        def cancel(command,root,*args):
            directories.append(root)
            self.runner(command,root,*args)
            self.event.set()
        with self.assertRaises(UserCancelled):
            self.run_pdf(replace_source=True,runner=cancel)
        self.assertEqual(self.source.read_bytes(),self.original)
        self.assertTrue(all(not p.exists() for p in directories))

    def test_abort_immediately_before_exchange_preserves_original_and_backup(self):
        import document_search.ocr.replacement as replacement
        real_digest = replacement.digest
        def cancelled_after_backup(path):
            value = real_digest(path)
            if '.pre-ocr-' in Path(path).name:
                self.event.set()
            return value
        with patch.object(replacement,'digest',side_effect=cancelled_after_backup):
            with self.assertRaises(UserCancelled):
                self.run_pdf(replace_source=True)
        self.assertEqual(self.source.read_bytes(),self.original)
        self.assertEqual(len(list(self.root.glob('*.pdf.pre-ocr-*.bak'))),0)
        self.assertFalse(list(self.root.glob('*.tmp')))

    def test_network_or_rename_failure_keeps_original_and_backup(self):
        for failure in (OSError('synthetic filesystem failure'),PermissionError('locked')):
            with patch('document_search.ocr.replacement.atomic_replace',side_effect=failure):
                self.assertFalse(self.run_pdf(replace_source=True).output)
            self.assertEqual(self.source.read_bytes(),self.original)
        self.assertEqual(len(list(self.root.glob('*.pdf.pre-ocr-*.bak'))),2)
        self.assertTrue(all(p.read_bytes()==self.original for p in self.root.glob('*.pdf.pre-ocr-*.bak')))

    def test_exchange_that_does_not_publish_expected_bytes_is_not_reported_successful(self):
        with patch('document_search.ocr.replacement.atomic_replace'):
            result = self.run_pdf(replace_source=True)
        self.assertEqual(result.status, 'error')
        self.assertFalse(result.output)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertEqual(Path(result.backup).read_bytes(), self.original)
        self.assertTrue(Path(result.journal).is_file())
        self.assertFalse(list(self.root.glob('*.tmp')))

    def test_os_error_after_exchange_retains_recoverable_backup_and_journal(self):
        from document_search.ocr.replacement import atomic_replace
        def changed_then_failed(staging, source):
            # Simulate an OS metadata failure after its directory-entry change.
            atomic_replace(staging, source)
            raise OSError('synthetic post-exchange failure')
        with patch('document_search.ocr.replacement.atomic_replace', side_effect=changed_then_failed):
            result = self.run_pdf(replace_source=True)
        self.assertEqual(result.status, 'error')
        self.assertEqual(Path(result.backup).read_bytes(), self.original)
        self.assertTrue(Path(result.journal).is_file())
        ocr_bytes = self.source.read_bytes()
        self.assertNotEqual(ocr_bytes, self.original)
        saved_ocr, _ = restore_backup(result.journal, self.event)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertEqual(Path(saved_ocr).read_bytes(), ocr_bytes)

    def test_smb_replacement_keeps_adjacent_backup_when_share_trash_is_missing(self):
        with patch('document_search.pdf_audit.engine.network_path',return_value=True),patch('document_search.ocr.recycle.availability',return_value=(False,'No share trash')):
            result=self.run_pdf(replace_source=True,allow_smb=True)
        self.assertEqual(result.status,'replaced',result.message)
        self.assertEqual(Path(result.backup).read_bytes(),self.original)
        self.assertEqual(Path(result.backup).parent,self.source.parent)
        self.assertTrue(Path(result.backup).name.startswith(self.source.name+'.pre-ocr-'))

    def test_changed_output_prevents_automatic_recovery(self):
        from document_search.ocr.replacement import atomic_replace
        def interrupted(staging,source):atomic_replace(staging,source);raise OSError('synthetic post-commit failure')
        with patch('document_search.ocr.replacement.atomic_replace',side_effect=interrupted):result=self.run_pdf(replace_source=True)
        self.source.write_bytes(b'new user edits')
        with self.assertRaises(ConfigurationError):restore_backup(result.journal,self.event)
        self.assertEqual(self.source.read_bytes(),b'new user edits')
        self.assertEqual(Path(result.backup).read_bytes(),self.original)

    @unittest.skipIf(os.name=='nt','Unix advisory-lock injection; native Windows locking still requires acceptance')
    def test_locked_source_is_not_replaced(self):
        import fcntl
        with self.source.open('rb') as stream:
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertFalse(self.run_pdf(replace_source=True).output)
        self.assertEqual(self.source.read_bytes(),self.original)

    @unittest.skipUnless(os.name == "nt", "Native Windows sharing-mode test")
    def test_existing_windows_writer_blocks_exchange(self):
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                      ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                      wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.CreateFileW(str(self.source), 0x40000000, 1 | 2 | 4, None, 3, 0, None)
        self.assertNotEqual(handle, wintypes.HANDLE(-1).value)
        try:
            self.assertFalse(self.run_pdf(replace_source=True).output)
        finally:
            kernel.CloseHandle(handle)
        self.assertEqual(self.source.read_bytes(), self.original)
        self.assertFalse(list(self.root.glob('*.bak')))

    @unittest.skipIf(os.name == "nt", "Windows directory read-only attributes are not write permissions; native ACL acceptance pending")
    def test_missing_folder_write_bits_block_exchange(self):
        with patch('document_search.ocr.replacement.preserve_acl',return_value=None):
            self.root.chmod(0o555)
            try:
                self.assertFalse(self.run_pdf(replace_source=True).output)
            finally:
                self.root.chmod(0o700)
        self.assertEqual(self.source.read_bytes(),self.original)

    def test_interrupted_backup_creation_removes_partial_backup(self):
        import document_search.ocr.replacement as replacement
        real_copy = replacement.copy_file
        def fail_copy(source, destination, cancelled, **kwargs):
            if '.pre-ocr-' in Path(destination).name:
                destination.write_bytes(b'incomplete')
                kwargs['on_created']()
                raise OSError('synthetic interrupted backup')
            return real_copy(source,destination,cancelled,**kwargs)
        with patch.object(replacement,'copy_file',side_effect=fail_copy):
            self.assertFalse(self.run_pdf(replace_source=True).output)
        self.assertEqual(self.source.read_bytes(),self.original)
        self.assertFalse(list(self.root.glob('*.bak')))
        self.assertFalse(list(self.root.glob('*.tmp')))

    def test_low_quality_text_is_explicitly_redone_without_force_rasterization(self):
        from pypdf.generic import DecodedStreamObject
        pdf(self.source,text=True)
        writer = PdfWriter(clone_from=self.source)
        text = DecodedStreamObject(); text.set_data(b'BT /F1 12 Tf 10 10 Td (X) Tj ET')
        writer.pages[0][NameObject('/Contents')] = writer._add_object(text)
        with self.source.open('wb') as stream:
            writer.write(stream)
        self.assertTrue(analyze(self.source).sparse)
        result = self.run_pdf(mode='redo')
        self.assertEqual(result.status,'created',result.message)
        self.assertEqual(self.commands[-1][3:5],['--mode','redo'])
