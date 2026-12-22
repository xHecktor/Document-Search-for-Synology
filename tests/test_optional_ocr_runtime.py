"""Synthetic PDF checks exercise the existing copy and output protection pipeline."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch,Mock
from PySide6.QtWidgets import QApplication
from pypdf import PdfReader,PdfWriter
from pypdf.generic import DecodedStreamObject,NameObject,DictionaryObject
from document_search.config.settings import Config
from document_search.errors import ConfigurationError
from document_search.ocr.discovery import OcrToolchain,environment,probe
from document_search.ocr.engine import process_pdf
from document_search.ocr.tool_selftest import ocr_test,tesseract_test
from document_search.pdf_audit.analyzer import analyze
from document_search.tool_usage import updating
from document_search import tool_processes


class OcrRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        self.event=threading.Event();self.config=Config(ocr_engine='tesseract',ocr_tessdata='synthetic-model-selector')
        self.tools=OcrToolchain('ready','Bereit','synthetic-ocr','synthetic-tess','17.13.0','5.5.3',('deu','eng'),('--mode','skip'))

    def runner(self,command,root,tesseract,event,timeout,**options):
        self.commands.append((command,options))
        incoming=Path(command[-2]);outgoing=Path(command[-1])
        source=PdfReader(incoming,strict=True)
        self.assertEqual(len(source.pages),1);self.assertFalse(source.pages[0].extract_text())
        self.assertIn('/Scan',source.pages[0]['/Resources']['/XObject'])
        writer=PdfWriter();page=writer.add_page(source.pages[0])
        font=DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})
        page['/Resources'][NameObject('/Font')]=DictionaryObject({NameObject('/F1'):writer._add_object(font)})
        stream=DecodedStreamObject();stream.set_data(b'BT /F1 18 Tf 72 720 Td (SYNTHETISCHER OCR TEST 4826) Tj ET')
        page[NameObject('/Contents')]=writer._add_object(stream)
        with outgoing.open('wb') as handle:writer.write(handle)

    def test_generated_image_pdf_runs_through_real_protection_pipeline_with_fake_ocr(self):
        self.commands=[]
        def processor(*args,**options):
            return process_pdf(*args,runner=self.runner,analyzer=lambda p,e:analyze(p),**options)
        result=ocr_test(self.config,self.event,probe=lambda c,e:self.tools,processor=processor)
        self.assertIs(result,self.tools);self.assertEqual(len(self.commands),1)
        command,options=self.commands[0]
        self.assertEqual(command[0],'synthetic-ocr');self.assertIn('deu+eng',command);self.assertIn('--mode',command)
        self.assertEqual(options,{'tessdata':'synthetic-model-selector'})
        self.assertFalse(Path(command[-2]).exists());self.assertFalse(Path(command[-1]).exists())

    def test_component_failure_or_unconfirmed_output_never_reports_functional(self):
        broken=replace(self.tools,status='language_missing',message='Sprachmodell fehlt')
        with self.assertRaises(ConfigurationError):ocr_test(self.config,self.event,probe=lambda c,e:broken)
        def bad(*args,**options):return process_pdf(*args,runner=lambda *a,**k:None,analyzer=lambda p,e:analyze(p),**options)
        with self.assertRaises(ConfigurationError):ocr_test(self.config,self.event,probe=lambda c,e:self.tools,processor=bad)

    def test_tesseract_selftest_uses_only_generated_image_and_requires_recognized_marker(self):
        runner=Mock(return_value=(0,'SYNTHETISCHER OCR TEST 4826'))
        tesseract_test('synthetic-tess',self.config,self.event,runner)
        command=runner.call_args.args[0]
        self.assertEqual(command[0],'synthetic-tess');self.assertEqual(command[2:],['stdout','-l','deu+eng'])
        self.assertFalse(Path(command[1]).exists())
        self.assertEqual(runner.call_args.kwargs['env']['TESSDATA_PREFIX'],'synthetic-model-selector')
        with self.assertRaises(ConfigurationError):tesseract_test('synthetic-tess',self.config,self.event,Mock(return_value=(0,'no OCR')))

    def test_models_roundtrip_and_discovery_use_child_only_environment(self):
        self.assertEqual(Config.from_settings(self.config.to_settings()).ocr_tessdata,self.config.ocr_tessdata)
        import os
        before=os.environ.get('TESSDATA_PREFIX')
        env=environment('synthetic-tess','synthetic-models')
        self.assertEqual(env['TESSDATA_PREFIX'],'synthetic-models');self.assertEqual(os.environ.get('TESSDATA_PREFIX'),before)
        output=['17.13.0','--mode {skip,redo} --output-type --optimize --jobs --quiet','tesseract 5.5.3',
                'deu\neng\n', 'textonly_pdf\t0\tCreate PDF with only one invisible text layer\n']
        with patch('document_search.ocr.discovery.find_tool',side_effect=['ocr','tess']),patch('document_search.ocr.discovery.capture',side_effect=output) as capture:
            toolchain = probe(self.config, self.event)
            self.assertTrue(toolchain.ready)
            self.assertTrue(toolchain.textonly_pdf)
            self.assertEqual(capture.call_args.args[0], ['tess', '--print-parameters'])
            self.assertTrue(all(call.args[1]['TESSDATA_PREFIX']=='synthetic-model-selector' for call in capture.call_args_list))

    def test_update_lease_prevents_processing_before_any_input_read(self):
        ready=threading.Event();release=threading.Event()
        def writer():
            with updating('tesseract','ocrmypdf'):ready.set();release.wait(2)
        thread=threading.Thread(target=writer);thread.start();self.assertTrue(ready.wait(1))
        try:
            result=process_pdf('synthetic-unread-file','synthetic-target',self.config,self.tools,self.event)
            self.assertEqual(result.status,'skipped');self.assertIn('being updated',result.message)
            self.assertEqual(probe(self.config,self.event).status,'busy')
        finally:release.set();thread.join(2)

    def test_frozen_process_job_clears_loader_and_keeps_only_needed_selectors(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);job=root/'job.json';result=root/'result.json'
            job.write_text(json.dumps({'command':['synthetic-tool','--version'],'timeout':10,'foreign_setup':False,'environment':{'TESSDATA_PREFIX':'synthetic-models'}}), encoding='utf-8')
            with patch('document_search.ocr.discovery.prepare_external_loader') as loader,patch('document_search.pdf_audit.resource_limit.limit_memory',return_value=True),patch.object(tool_processes,'native_run',return_value=(0,'1.0.0')) as run:
                self.assertEqual(tool_processes.run_job(job,result),0)
            loader.assert_called_once();self.assertEqual(json.loads(result.read_text(encoding='utf-8')),{'code':0,'text':'1.0.0'})
            self.assertEqual(run.call_args.kwargs['env']['TESSDATA_PREFIX'],'synthetic-models')
            self.assertNotIn('PYTHONHOME',run.call_args.kwargs['env'])

    def test_frozen_transport_does_not_serialize_inherited_secrets(self):
        def helper(command,event,**options):
            job=json.loads(Path(command[-2]).read_text(encoding='utf-8'))
            self.assertEqual(job['environment'],{'PATH':'synthetic-path'})
            self.assertEqual(job['language'], 'pseudo')
            Path(command[-1]).write_text(json.dumps({'code':0,'text':'1.0.0'}), encoding='utf-8')
            return 0,''
        with patch('document_search.i18n.interface_language', return_value='pseudo'), \
             patch.object(tool_processes,'native_run',side_effect=helper):
            result=tool_processes.isolated(['synthetic-tool'],self.event,timeout=10,foreign_setup=False,
                env={'PATH':'synthetic-path','SYNTHETIC_ACCESS_SECRET':'synthetic-placeholder'})
        self.assertEqual(result,(0,'1.0.0'))

    def test_uv_receipt_accepts_only_plain_pypi_and_a_simple_version_pin(self):
        import importlib.util
        from document_search.ocr.tools import standard_receipt
        with tempfile.TemporaryDirectory() as folder:
            receipt=Path(folder)/'uv-receipt.toml'
            text='[tool]\nrequirements = [{ name = "ocrmypdf", specifier = "==17.12.0" }]\nentrypoints = [{ name = "ocrmypdf.exe", install-path = "synthetic-tool", from = "ocrmypdf" }]\n'
            receipt.write_text(text, encoding='utf-8')
            if importlib.util.find_spec('tomllib') is None:
                self.assertFalse(standard_receipt(folder));return
            self.assertTrue(standard_receipt(folder))
            receipt.write_text(text+'[tool.options]\nindex-url = "https://pypi.org/simple"\n', encoding='utf-8')
            self.assertTrue(standard_receipt(folder))
            receipt.write_text(text+'[tool.options]\nindex = [{url = "https://pypi.org/simple", default = true, explicit = false, format = "simple", authenticate = "auto"}]\n', encoding='utf-8')
            self.assertTrue(standard_receipt(folder))
            for extra in ('[tool.options]\nindex-url = "https://packages.example.invalid/simple"\n',
                          '[tool.options]\nextra-index-url = ["https://packages.example.invalid/simple"]\n',
                          '[tool.options]\nexclude-newer = "2020-01-01"\n'):
                receipt.write_text(text+extra, encoding='utf-8');self.assertFalse(standard_receipt(folder))

    def test_uv_receipt_custom_requirements_or_malformed_data_are_not_automatically_replaced(self):
        from document_search.ocr.tools import standard_receipt
        with tempfile.TemporaryDirectory() as folder:
            receipt=Path(folder)/'uv-receipt.toml'
            for requirement in ('[{name="ocrmypdf", git="https://source.example.invalid/repo"}]',
                                '[{name="ocrmypdf"},{name="synthetic-extra"}]',
                                '[{name="ocrmypdf", specifier=">=17,<18"}]'):
                receipt.write_text('[tool]\nrequirements='+requirement+'\nentrypoints=[{name="ocrmypdf.exe"}]\n', encoding='utf-8')
                self.assertFalse(standard_receipt(folder))
            receipt.write_text('not valid TOML', encoding='utf-8')
            self.assertFalse(standard_receipt(folder))
