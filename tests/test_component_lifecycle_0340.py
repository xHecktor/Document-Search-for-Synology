"""Removal and model ownership regression tests, entirely synthetic processes."""
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from document_search.tool_states import has_status

from document_search.component_lifecycle import prepare_removal,execute_removal,remember_install,owned_uv,owned_paddle
from document_search.config.settings import Config
from document_search.errors import ConfigurationError,UserCancelled
from document_search.external_tools import ToolInfo
from document_search.ocr import tool_models
from document_search.ocr.languages import languages,tesseract_catalog
from document_search.ocr.paddle_runtime import remove_managed_model
from document_search.tool_usage import using
from tests import test_paddle_runtime_278 as runtime_fixture


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.event=threading.Event();self.calls=[];self.code=0;self.remove=True;self.abort=False
        self.path=self.root/'synthetisches_programm.exe';self.path.write_bytes(b'synthetic')
        self.config=Config(ocr_engine='tesseract',tesseract_executable=str(self.path))
        self.info=ToolInfo('tesseract',True,'5.5.0',str(self.path),source='WinGet-Zuordnung',validated=True)
        def runner(command,event,**options):
            self.calls.append((tuple(command),options))
            if self.remove:self.path.unlink(missing_ok=True)
            if self.abort:event.set()
            return self.code,''
        def probe(event,**options):
            if event.is_set():raise UserCancelled()
            return self.info if self.path.exists() else ToolInfo(self.info.identifier,False)
        self.provider=SimpleNamespace(config=self.config,probe=probe,runner=runner)

    def test_system_uninstall_uses_only_exact_package_not_registry_command(self):
        plan=prepare_removal(self.provider,self.event)
        self.assertEqual(plan.method,'winget');self.assertIn('--exact',plan.command)
        self.assertNotIn('UninstallString',plan.command)
        result=execute_removal(self.provider,plan,self.event)
        self.assertFalse(result.installed);self.assertTrue(has_status(result,'uninstalled'))
        self.assertTrue(self.calls[0][1]['foreign_setup']);self.assertEqual(len(self.calls),1)

    def test_failed_cancelled_or_still_installed_is_never_success(self):
        for code,abort,remove in ((1602,False,False),(0,True,False),(0,False,False),(1602,False,True)):
            with self.subTest(code=code,abort=abort,remove=remove):
                self.path.write_bytes(b'synthetic');self.event.clear();self.code=code;self.abort=abort;self.remove=remove
                result=execute_removal(self.provider,prepare_removal(self.provider,self.event),self.event)
                self.assertFalse(has_status(result,'uninstalled'));self.assertFalse(result.functional)

    def test_changed_identity_and_busy_tool_prevent_uninstaller(self):
        plan=prepare_removal(self.provider,self.event)
        self.info=replace(self.info,version='5.6.0')
        with self.assertRaises(ConfigurationError):execute_removal(self.provider,plan,self.event)
        self.assertFalse(self.calls)
        self.info=plan.info
        with using('tesseract'):
            with self.assertRaises(ConfigurationError):execute_removal(self.provider,plan,self.event)
        self.assertFalse(self.calls)

    def test_foreign_unknown_or_abbyy_only_offers_windows_settings(self):
        for key,source,validated in (('tesseract','Manuell',True),('libreoffice','WinGet-Zuordnung',False),('abbyy','Vorhandene ABBYY-Installation',True),('ocrmypdf','Manuell, pip oder pipx',True)):
            self.info=replace(self.info,identifier=key,source=source,validated=validated)
            plan=prepare_removal(self.provider,self.event);self.assertEqual(plan.method,'windows')
            with self.assertRaises(ConfigurationError):execute_removal(self.provider,plan,self.event)
        self.assertFalse(self.calls);self.assertTrue(self.path.is_file())

    def test_uv_removal_requires_our_new_install_receipt_and_keeps_shared_packages(self):
        self.info=replace(self.info,identifier='ocrmypdf',source='Isoliertes uv-Tool',functional=True)
        self.provider.uv_path=lambda event:'synthetic-uv'
        with patch('document_search.component_lifecycle.receipt_path',return_value=self.root/'components.json'):
            self.assertEqual(prepare_removal(self.provider,self.event).method,'windows')
            remember_install(self.info,ToolInfo('ocrmypdf',True));self.assertFalse(owned_uv(self.info))
            remember_install(self.info,ToolInfo('ocrmypdf',False));self.assertTrue(owned_uv(self.info))
            plan=prepare_removal(self.provider,self.event)
            self.assertEqual(plan.command,('synthetic-uv','--no-config','tool','uninstall','ocrmypdf'))
            self.assertFalse(execute_removal(self.provider,plan,self.event).installed)
        self.assertNotIn('pip',self.calls[0][0]);self.assertNotIn('uv',self.calls[0][0][3:])

    def runtime(self):
        runtime=runtime_fixture.RuntimeTests();runtime.setUp();self.addCleanup(runtime.doCleanups)
        runtime.provider.execute(runtime.plan(),runtime.event)
        return runtime.provider

    def test_paddle_owned_generation_only_and_foreign_extra_file_protected(self):
        provider=self.runtime();root=owned_paddle(provider)
        foreign=root/'runtime'/'privates_dokument.pdf';foreign.write_bytes(b'synthetic')
        with self.assertRaises(ConfigurationError):owned_paddle(provider)
        self.assertTrue(foreign.exists());foreign.unlink()
        result=execute_removal(provider,prepare_removal(provider,self.event),self.event)
        self.assertFalse(result.installed);self.assertFalse(root.exists())

    def test_paddle_legacy_runtime_needs_inventory_but_known_models_can_be_removed(self):
        provider=self.runtime();root=provider.active_root();(root/'owned-files.json').unlink()
        self.assertEqual(prepare_removal(provider,self.event).method,'windows')
        from document_search.ocr.paddle_models import MODELS
        with self.assertRaisesRegex(ConfigurationError,'Base components'):
            remove_managed_model(provider,MODELS[0],self.event)
        remove_managed_model(provider,MODELS[1],self.event)
        self.assertTrue((root/'models'/MODELS[0]).exists());self.assertFalse((root/'models'/MODELS[1]).exists())
        self.assertFalse(provider.probe(self.event,updates=False).functional)

    def test_model_cannot_delete_external_or_modified_or_reparse_data(self):
        data=b'synthetic model';expected=hashlib.sha256(data).hexdigest()
        owned=self.root/'models';owned.mkdir();target=owned/'deu.traineddata';target.write_bytes(data)
        with patch.object(tool_models,'model_directory',return_value=owned),patch.dict(tool_models.HASHES,{'deu':expected},clear=True):
            target.write_bytes(b'foreign')
            with self.assertRaises(ConfigurationError):tool_models.remove_model('deu',self.event)
            self.assertTrue(target.exists());target.unlink()
            external=self.root/'external';external.write_bytes(data);target.symlink_to(external)
            with self.assertRaises(ConfigurationError):tool_models.remove_model('deu',self.event)
            self.assertTrue(external.exists());target.unlink();target.write_bytes(data)
            self.event.set()
            with self.assertRaises(UserCancelled):tool_models.remove_model('deu',self.event)
            self.assertTrue(target.exists());self.event.clear()
            tool_models.remove_model('deu',self.event);self.assertFalse(target.exists())

    def test_additional_model_install_is_pinned_no_overwrite_and_abort_cleans_part(self):
        data=b'synthetic french model'
        spec={'fra':{'name':'Französisch','size':len(data),'git_sha1':hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()}}
        response=Mock();response.open=lambda request,timeout:io.BytesIO(data)
        with patch('document_search.ocr.languages.tesseract_catalog',return_value=spec):
            folder=Path(tool_models.install_models(self.event,directory=self.root/'models',opener=response,languages=('fra',)))
            self.assertEqual((folder/'fra.traineddata').read_bytes(),data)
            response.open=Mock(side_effect=AssertionError('No repeated network'))
            tool_models.install_models(self.event,directory=folder,opener=response,languages=('fra',))
            (folder/'fra.traineddata').write_bytes(b'foreign')
            with self.assertRaises(ConfigurationError):tool_models.install_models(self.event,directory=folder,opener=response,languages=('fra',))
            self.assertEqual((folder/'fra.traineddata').read_bytes(),b'foreign')
            self.assertFalse(list(folder.glob('*.part')))

    def test_language_support_and_readiness_are_separate_and_legacy_codes_survive(self):
        self.assertEqual(len(tesseract_catalog()),125)
        state=ToolInfo('tesseract',True,languages=('deu','eng','fra'),functional=False)
        entries={x.code:x for x in languages('tesseract',{'tesseract':state},'deu+eng+xyz')}
        self.assertTrue(entries['fra'].installed);self.assertFalse(entries['fra'].ready)
        self.assertFalse(entries['xyz'].supported)
        paddle=ToolInfo('paddleocr',True,languages=('deu','eng'),functional=True)
        entries={x.code:x for x in languages('paddleocr',{'paddleocr':paddle},'fra+deu')}
        self.assertTrue(entries['deu'].ready);self.assertTrue(entries['fra'].supported);self.assertFalse(entries['fra'].ready)
        entries=languages('auto',{'paddleocr':paddle},'deu+eng')
        self.assertGreater(len(entries),125);self.assertTrue({'deu','eng','fra'}<={x.code for x in entries})

    def test_removing_selected_old_paddle_generation_reports_preserved_active_generation(self):
        provider=self.runtime();old=provider.active_root()
        provider.execute(runtime_fixture.ToolPlan(ToolInfo('paddleocr'),('install',str(provider.uv_path(self.event))),provider.config,payload=runtime_fixture.specs()),self.event)
        active=provider.active_root();self.assertNotEqual(old,active)
        provider.config=replace(provider.config,paddle_runtime=str(old))
        result=execute_removal(provider,prepare_removal(provider,self.event),self.event)
        self.assertTrue(result.installed);self.assertTrue(has_status(result,'runtime_removed_other'))
        self.assertEqual(result.settings,(('paddle_runtime',''),));self.assertFalse(old.exists());self.assertTrue(active.exists())
