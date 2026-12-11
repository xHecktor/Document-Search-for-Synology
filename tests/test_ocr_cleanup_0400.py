"""Cleanup locks cannot change OCR results or replace the original failure."""
from pathlib import Path
from types import SimpleNamespace
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from document_search.ocr.engine import process_pdf
from document_search.ocr.private_temp import private_directory, cleanup_directory
from document_search.pdf_audit.analyzer import analyze
from document_search.config.settings import Config
from tests.ocr_fixtures import pdf
from tests.test_ocr import READY


class CleanupTests(unittest.TestCase):
    def test_transient_lock_is_retried_after_body_and_reported_separately(self):
        temporary=Mock();temporary.name='synthetic-private-dir'
        temporary.cleanup.side_effect=[PermissionError('synthetic lock'),None]
        with patch('document_search.ocr.private_temp.tempfile.TemporaryDirectory',return_value=temporary), \
             patch('document_search.ocr.private_temp.protect_directory'), \
             patch('document_search.ocr.private_temp.time.sleep'), \
             patch('document_search.ocr.private_temp.diagnostics.event') as record:
            with private_directory(prefix='sds-test-'):
                temporary.cleanup.assert_not_called()
            self.assertEqual(temporary.cleanup.call_count,2)
        self.assertEqual(record.call_args.args,('private_temp_cleanup',))
        self.assertEqual(record.call_args.kwargs['code'],'recovered')

    def test_permanent_cleanup_failure_preserves_original_exception_and_queues_retry(self):
        temporary=Mock();temporary.name='synthetic-private-dir'
        temporary.cleanup.side_effect=PermissionError('synthetic lock')
        with patch('document_search.ocr.private_temp.tempfile.TemporaryDirectory',return_value=temporary), \
             patch('document_search.ocr.private_temp.protect_directory'), \
             patch('document_search.ocr.private_temp.time.sleep'), \
             patch('document_search.ocr.private_temp.atexit.register') as register, \
             patch('document_search.ocr.private_temp.diagnostics.event') as record:
            with self.assertRaisesRegex(ValueError,'original'):
                with private_directory(prefix='sds-test-'):raise ValueError('original')
            self.assertEqual(temporary.cleanup.call_count,5)
            register.assert_called_once_with(cleanup_directory,temporary,at_exit=True)
            self.assertEqual(record.call_args.kwargs['code'],'locked')
            self.assertFalse(cleanup_directory(temporary,at_exit=True))
            self.assertEqual(register.call_count,1)

    def test_published_pdf_remains_successful_if_private_cleanup_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);source=pdf(root/'synthetic.pdf',scan=True)
            original=source.read_bytes()
            # Use a real private directory; only its final cleanup is locked.
            real_factory=tempfile.TemporaryDirectory
            retained=[]
            def locked_factory(**kwargs):
                temporary=real_factory(**kwargs);retained.append(temporary)
                return SimpleNamespace(name=temporary.name,cleanup=Mock(side_effect=PermissionError('synthetic lock')))
            def runner(command,private_root,*args):pdf(private_root/'output.pdf',text=True)
            try:
                with patch('document_search.ocr.private_temp.tempfile.TemporaryDirectory',side_effect=locked_factory), \
                     patch('document_search.ocr.private_temp.time.sleep'), \
                     patch('document_search.ocr.private_temp.atexit.register'), \
                     patch('document_search.ocr.engine.diagnostics.failure') as failure:
                    result=process_pdf(source,root,Config(),READY,threading.Event(),runner=runner,analyzer=lambda p,c:analyze(p))
                self.assertEqual(result.status,'created',result.message)
                self.assertTrue(Path(result.output).is_file());self.assertEqual(source.read_bytes(),original)
                failure.assert_not_called()
            finally:
                for temporary in retained:temporary.cleanup()
