"""Engine choice, explicit fallback and unchanged protected PDF dispatch."""
from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.ocr.discovery import OcrToolchain
from document_search.ocr.engines import resolve,ENGINES
from document_search.ocr.engine import process_pdf
from document_search.ocr.abbyy import AbbyyProvider
from document_search import external
from document_search.pdf_audit.analyzer import analyze
from tests.ocr_fixtures import pdf

class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.event=threading.Event();self.config=Config()
        self.paddle=OcrToolchain('ready','Paddle bereit',engine='paddleocr',extra_args=('--plugin','synthetic-plugin'),engine_environment=(('SDS_PADDLE_MODELS','synthetic-models'),),skip=('--mode','skip'),redo=('--mode','redo'))
        self.tess=OcrToolchain('ready','Tesseract bereit',engine='tesseract')
        self.engines={key:Mock() for key in ENGINES}
        self.engines['paddleocr'].probe.return_value=self.paddle
        self.engines['tesseract'].probe.return_value=self.tess
    def test_auto_prefers_proved_paddle_and_never_probes_tesseract(self):
        self.assertIs(resolve(self.config,self.event,engines=self.engines),self.paddle)
        self.engines['tesseract'].probe.assert_not_called()
    def test_explicit_engine_cannot_silently_fall_back(self):
        self.engines['paddleocr'].probe.return_value=replace(self.paddle,status='missing')
        self.assertFalse(resolve(replace(self.config,ocr_engine='paddleocr'),self.event,engines=self.engines).ready)
        self.engines['tesseract'].probe.assert_not_called()
        result=resolve(replace(self.config,ocr_engine='paddleocr',ocr_fallback=True),self.event,engines=self.engines)
        self.assertEqual(result.engine,'tesseract');self.assertIn('fallback',result.message)
    def test_auto_tesseract_choice_is_visible_and_no_abbyy_fallback(self):
        self.engines['paddleocr'].probe.return_value=replace(self.paddle,status='missing')
        result=resolve(self.config,self.event,engines=self.engines)
        self.assertIn('Automatic selection: Tesseract',result.message)
        result=resolve(replace(self.config,ocr_engine='abbyy',ocr_fallback=True),self.event,engines=self.engines)
        self.assertEqual(result.engine,'tesseract');self.assertNotIn('abbyy',ENGINES)
    def test_settings_roundtrip_and_unknown_engine_rejected(self):
        config=replace(self.config,ocr_engine='paddleocr',ocr_fallback=True,paddle_runtime='synthetic-runtime',abbyy_executable='synthetic-program')
        self.assertEqual(Config.from_settings(config.to_settings()),config)
        from document_search.errors import ConfigurationError
        with self.assertRaises(ConfigurationError):Config.from_settings(dict(ocr_engine='cloud'))
    def test_paddle_uses_own_processing_options_without_tesseract_environment(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);source=pdf(root/'synthetisch.pdf',scan=True);original=source.read_bytes();calls=[]
            def runner(command,work,tesseract,event,timeout,**options):
                calls.append((command,tesseract,options));pdf(work/'output.pdf',text=True)
            result=process_pdf(source,root,replace(self.config,ocr_tessdata='must-not-leak'),self.paddle,self.event,runner=runner,analyzer=lambda p,e:analyze(p))
            self.assertEqual(result.status,'created');self.assertEqual(source.read_bytes(),original)
            command,tess,options=calls[0]
            self.assertIn('synthetic-plugin',command);self.assertEqual(tess,'')
            self.assertEqual(options, {'engine_environment': self.paddle.engine_environment, 'page_total': 1})
    def test_paddle_original_signature_and_placeholder_protection_stays_shared(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            for name,flags in [('signiert',dict(scan=True,signed=True)),('geschützt',dict(scan=True,encrypted=True)),('text',dict(text=True))]:
                source=pdf(root/(name+'.pdf'),**flags);original=source.read_bytes();runner=Mock()
                result=process_pdf(source,root,self.config,self.paddle,self.event,runner=runner,analyzer=lambda p,e:analyze(p))
                self.assertEqual(result.status,'skipped');runner.assert_not_called();self.assertEqual(source.read_bytes(),original)
    def test_runtime_fallback_respects_setting_and_reports_failed_engine(self):
        from document_search.ocr.engine import OcrResult
        from document_search.ui.pdf_audit_workers import OcrThread

        path = str(Path('synthetic-scan.pdf'))
        failure = OcrResult(path, message='Synthetischer Engine-Abbruch',
                            engine='paddleocr', engine_failed=True)
        success = OcrResult(path, status='created', message='Datei erstellt', engine='tesseract')
        for allowed in (False, True):
            with self.subTest(allowed=allowed):
                worker = OcrThread(replace(self.config, ocr_fallback=allowed), (path,), False)
                results, messages = [], []
                worker.stage.connect(messages.append)
                worker.progress.connect(lambda _i, _n, result: results.append(result) if result else None)
                with (patch('document_search.ocr.discovery.probe', return_value=self.paddle),
                      patch('document_search.ocr.discovery.probe_tesseract', return_value=self.tess),
                      patch.object(ENGINES['paddleocr'], 'process', return_value=failure),
                      patch.object(ENGINES['tesseract'], 'process', return_value=success) as fallback):
                    worker.run()
                self.assertEqual(fallback.call_count, int(allowed))
                if allowed:
                    self.assertEqual(results[0].engine, 'tesseract')
                    from document_search.ui.pdf_audit_run_results import ocr_message
                    self.assertEqual(results[0].fallback, ('Synthetischer Engine-Abbruch', 'tesseract'))
                    self.assertIn('Synthetischer Engine-Abbruch', ocr_message(results[0]))
                    # The fallback is reported inside the progress message of the file.
                    self.assertIn('paddle_fallback', [getattr(message.values[2], 'key', None) for message in messages
                                                      if getattr(message, 'key', None) == 'ocr_file'])
                else:
                    self.assertEqual(results, [failure])

    def test_cancel_is_not_an_engine_failure_or_fallback(self):
        from document_search.errors import UserCancelled
        self.engines['paddleocr'].probe.side_effect=UserCancelled()
        with self.assertRaises(UserCancelled):resolve(self.config,self.event,engines=self.engines)
        self.engines['tesseract'].probe.assert_not_called()

class AbbyyTests(unittest.TestCase):
    def test_ordinary_or_corporate_edition_never_proves_cli_license(self):
        event=threading.Event()
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);exe=root/'FineReader.exe';exe.write_bytes(b'synthetic')
            for edition in ('Standard','Corporate','Extended'):
                registry=lambda:[dict(DisplayName='ABBYY FineReader '+edition,Publisher='ABBYY',DisplayVersion='16.0.0',InstallLocation=str(root))]
                provider=AbbyyProvider(Config(),registry=registry);info=provider.probe(event)
                self.assertEqual(info.step,'open_abbyy');self.assertFalse(info.functional)
                self.assertFalse(info.validated);self.assertFalse(provider.capabilities(event).direct_automation);self.assertFalse(hasattr(provider,'execute'))
    def test_empty_install_location_is_not_resolved_from_working_directory(self):
        info=AbbyyProvider(Config(),registry=lambda:[dict(DisplayName='ABBYY FineReader',Publisher='ABBYY')]).probe(threading.Event())
        self.assertEqual(info.path,'');self.assertEqual(info.action,'')
    def test_manual_program_launch_contains_no_files_and_respects_recorder(self):
        recorder=Mock(return_value=False);external.install(recorder)
        try:
            with patch('subprocess.Popen') as popen:external.open_program('synthetic-program');popen.assert_not_called()
            recorder.assert_called_once_with('programm','synthetic-program')
        finally:external.uninstall(recorder)
        with patch('subprocess.Popen') as popen:external.open_program('synthetic-program')
        self.assertEqual(popen.call_args.args[0],['synthetic-program'])
