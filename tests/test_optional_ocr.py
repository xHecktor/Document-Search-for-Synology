"""Native OCR setup with fake external processes and synthetic public metadata."""
from contextlib import ExitStack
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch

from document_search.config.settings import Config
from document_search.errors import ConfigurationError,UserCancelled
from document_search.external_tools import ToolInfo,ToolCatalog
from document_search.ocr.discovery import OcrToolchain
from document_search.ocr.tools import TesseractProvider,OcrProvider,TESS_ID,UV_ID,ghostscript
from document_search.ocr import tool_models
from document_search.tool_usage import using


class OcrToolTests(unittest.TestCase):
    def setUp(self):
        self.contexts=ExitStack();self.addCleanup(self.contexts.close)
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name)
        self.tess=self.root/'Tesseract'/'tesseract.exe';self.tess.parent.mkdir();self.tess.write_bytes(b'synthetic')
        self.ocr=self.root/'tools'/'ocrmypdf.exe';self.ocr.parent.mkdir();self.ocr.write_bytes(b'synthetic')
        self.uv=self.root/'manager'/'uv.exe';self.uv.parent.mkdir();self.uv.write_bytes(b'synthetic')
        self.tess_exists=True;self.ocr_exists=True;self.uv_exists=True
        self.tess_version='5.5.0';self.tess_package='5.5.0.20241111';self.available_tess='5.5.3'
        self.tess_listed=None
        self.ocr_version='17.12.0';self.available_ocr='17.13.0';self.pin=''
        self.langs=('deu','eng');self.managed=True;self.code=0;self.calls=[];self.corrupt=set()
        self.config=Config(tesseract_executable=str(self.tess),ocr_executable=str(self.ocr))
        self.event=threading.Event()
        from document_search.ocr.tessdata import ImportPlan
        self.contexts.enter_context(patch('document_search.ocr.tessdata.prepare',side_effect=lambda provider,event:ImportPlan((),tuple(self.langs),0,Path(provider.config.ocr_tessdata) if provider.config.ocr_tessdata else self.root/'app-models')))
        self.contexts.enter_context(patch('document_search.ocr.tessdata.copy_models',side_effect=lambda plan,event,progress:str(plan.root)))
        self.contexts.enter_context(patch('document_search.ocr.tessdata.verify_complete',side_effect=lambda provider,plan,event:tuple(self.langs)))
        self.chain=OcrToolchain('ready','Bereit',str(self.ocr),str(self.tess),self.ocr_version,self.tess_version,('deu','eng'),('--mode','skip'))
        self.probe=patch('document_search.ocr.tools.discovery.probe',return_value=self.chain).start();self.addCleanup(patch.stopall)

    def find(self,name,configured=''):
        return {'tesseract':str(self.tess) if self.tess_exists else None,
                'ocrmypdf':str(self.ocr) if self.ocr_exists else None,'uv':str(self.uv) if self.uv_exists else None}.get(name)

    def which(self,name):return self.find(name) if name in {'uv','tesseract','ocrmypdf'} else 'winget' if name=='winget' else None

    def registry(self):
        return [{'DisplayName':'Tesseract-OCR','Publisher':'Tesseract-OCR community','RegistryKey':'Tesseract-OCR','InstallLocation':str(self.tess.parent),'DisplayVersion':self.tess_package}] if self.tess_exists and self.managed else []

    def runner(self,command,event,**options):
        self.calls.append((tuple(command),options))
        if event.is_set():raise UserCancelled()
        if str(command[0])==str(self.tess):
            if '--version' in command:return 0,'broken' if 'tess' in self.corrupt else 'tesseract '+self.tess_version
            return 0,'List of available languages (2):\n'+'\n'.join(self.langs)
        if str(command[0])==str(self.ocr):return 0,'broken' if 'ocr' in self.corrupt else self.ocr_version
        if str(command[0])==str(self.uv):
            if '--version' in command:return 0,'broken' if 'uv' in self.corrupt else 'uv 0.8.0'
            if 'list' in command:
                if not self.ocr_exists or not self.managed:return 0,'No tools installed'
                return 0,f'ocrmypdf v{self.ocr_version}'+(f' [required: {self.pin}]' if self.pin else '')+f' ({self.root / "environment"})\n- ocrmypdf ({self.ocr})\n'
            if self.code==0:self.ocr_exists=True;self.ocr_version=self.available_ocr;self.pin=''
            return self.code,''
        if command[0]=='winget':
            if 'list' in command:return 0,'Tesseract '+TESS_ID+' '+(self.tess_listed or self.tess_package)+' winget'
            if self.code==0:
                if UV_ID in command:self.uv_exists=True
                else:self.tess_exists=True;self.tess_version=self.available_tess;self.tess_package=self.available_tess
            return self.code,''
        raise AssertionError(command)

    def provider(self,kind='tess',config=None):
        return (TesseractProvider if kind=='tess' else OcrProvider)(config or self.config,runner=self.runner,finder=self.find,
            registry=self.registry,which=self.which,platform='nt',latest=lambda package,event:'0.8.0' if package==UV_ID else self.available_tess,
            ocr_latest=lambda event:self.available_ocr,receipt_validator=lambda folder:True)

    def test_start_missing_tools_does_not_fetch_metadata_or_install(self):
        self.tess_exists=False;self.ocr_exists=False;self.uv_exists=False
        for kind in ('tess','ocr'):
            provider=self.provider(kind,Config())
            provider.latest=Mock(side_effect=AssertionError('Unexpected network'));provider.ocr_latest=provider.latest
            info=provider.probe(self.event)
            self.assertIs(info.installed,False)
            self.assertEqual(info.action,'Installieren' if kind=='tess' else 'uv installieren')
            provider.latest.assert_not_called()
        self.assertFalse(any(options.get('foreign_setup') for _,options in self.calls))

    def test_broken_programs_remain_present_with_no_duplicate_install(self):
        self.corrupt={'tess','ocr'}
        for kind in ('tess','ocr'):
            info=self.provider(kind).probe(self.event)
            self.assertTrue(info.installed)
            self.assertEqual(info.status,'Versionsformat nicht erkannt' if kind=='tess' else 'Fehlerhafte Installation')
            self.assertEqual(info.action,'')

    def test_all_language_combinations_and_custom_path(self):
        self.managed=False
        for langs in ((),('deu',),('eng',),('deu','eng')):
            with self.subTest(languages=langs):
                self.langs=langs;info=self.provider().probe(self.event)
                self.assertEqual(info.languages,langs);self.assertEqual(info.path,str(self.tess))
                self.assertEqual(info.action,'Sprachen ergänzen' if len(langs)<2 else '')
                self.assertIn(info.status,{'Sprachmodelle fehlen','Update nicht prüfbar'})
        self.langs=('deu',)
        info=self.provider(config=replace(self.config,ocr_languages='deu+eng+fra')).probe(self.event)
        self.assertEqual(info.action,'Sprachen ergänzen');self.assertIn('fra',info.message)

    def test_tesseract_version_banners_ignore_leptonica(self):
        from document_search.ocr.tools import tesseract_version
        examples = (
            ('tesseract 5.5.0\n leptonica-1.85.0', '5.5.0'),
            ('tesseract v5.5.0.20241111', '5.5.0.20241111'),
            ('Tesseract Open Source OCR Engine v5.4.1', '5.4.1'),
            ('TESSERACT V5.5.3', '5.5.3'),
            ('leptonica-1.85.0\nother package 3.1.4', ''),
        )
        for banner, expected in examples:
            with self.subTest(expected=expected):
                self.assertEqual(tesseract_version(banner), expected)

    def test_tesseract_nonstandard_banner_is_recognized_by_installation_probe(self):
        original = self.runner
        def banner(command, event, **options):
            if command[0] == str(self.tess) and '--version' in command:
                return 0, 'Tesseract Open Source OCR Engine v5.4.1'
            return original(command, event, **options)
        provider = self.provider()
        provider.runner = banner
        info = provider.probe(self.event, updates=False)
        self.assertEqual(info.version, '5.4.1')
        self.assertTrue(info.validated)
        self.assertNotEqual(info.status, 'Fehlerhafte Installation')
        self.assertIn(('Version', 'Vorhanden'), info.checks)
        self.assertIn(('Sprachpakete', 'Deutsch und Englisch vorhanden'), info.checks)

    def test_tesseract_unknown_version_is_not_reported_as_defective_exe(self):
        self.corrupt.add('tess')
        info = self.provider().probe(self.event, updates=False)
        self.assertTrue(info.installed)
        self.assertFalse(info.validated)
        self.assertEqual(info.status, 'Versionsformat nicht erkannt')
        self.assertEqual(info.action, '')
        self.assertIn(('Ausführbarkeit', 'Bestätigt'), info.checks)
        self.assertIn(('Version', 'Nicht bestätigt'), info.checks)
        self.assertFalse(any('--list-langs' in args for args, _ in self.calls))

    def test_tesseract_failed_version_command_is_still_a_real_exe_error(self):
        original = self.runner
        def failing(command, event, **options):
            if command[0] == str(self.tess) and '--version' in command:
                return 2, 'synthetic process error'
            return original(command, event, **options)
        provider = self.provider()
        provider.runner = failing
        info = provider.probe(self.event, updates=False)
        self.assertEqual(info.status, 'Fehlerhafte Installation')
        self.assertIn(('Ausführbarkeit', 'Nicht bestätigt'), info.checks)

    def test_tesseract_package_build_number_matches_actual_upstream_without_false_reinstall(self):
        info=self.provider().probe(self.event)
        self.assertEqual(info.version,'5.5.0');self.assertEqual(info.package_version,'5.5.0.20241111')
        self.assertEqual(info.source,'WinGet-Zuordnung');self.assertEqual(info.action,'Aktualisieren')
        self.available_tess=self.tess_package
        self.assertEqual(self.provider().probe(self.event).status,'Aktuell')

    def test_official_arp_build_number_can_map_to_three_part_winget_package(self):
        self.tess_version='5.5.3';self.tess_package='5.5.3.20260724';self.tess_listed='5.5.3'
        info=self.provider().probe(self.event)
        self.assertEqual(info.version,'5.5.3');self.assertEqual(info.package_version,'5.5.3')
        self.assertEqual(info.source,'WinGet-Zuordnung');self.assertEqual(info.status,'Aktuell')

    def test_missing_location_can_verify_official_nsis_uninstaller(self):
        self.tess_version='5.5.3';self.tess_package='5.5.3.20260724';self.tess_listed='5.5.3'
        uninstall=self.tess.parent/'tesseract-uninstall.exe';uninstall.write_bytes(b'synthetic')
        row=self.registry()[0];row['InstallLocation']=''
        for icon,command in ((str(uninstall),str(uninstall)),
                             (f'"{uninstall}",0',f'"{uninstall}" /S')):
            with self.subTest(icon_index=',' in icon):
                row['DisplayIcon']=icon;row['UninstallString']=command
                provider=self.provider();provider.registry=lambda:[row]
                info=provider.probe(self.event)
                self.assertEqual(info.source,'WinGet-Zuordnung')
                self.assertEqual(info.package_version,'5.5.3')
                self.assertEqual(info.status,'Aktuell')

    def test_missing_location_rejects_ambiguous_nsis_uninstall_identity(self):
        from document_search.ocr.tools import registry_tesseract_path_matches
        uninstall=self.tess.parent/'tesseract-uninstall.exe';uninstall.write_bytes(b'synthetic')
        row=self.registry()[0];row['InstallLocation']=''
        row['DisplayIcon']=str(uninstall)
        row['UninstallString']=f'"{uninstall}"'
        self.assertTrue(registry_tesseract_path_matches(str(self.tess),row))
        for field,bad in (
            ('DisplayIcon',str(self.tess)),
            ('DisplayIcon',str(self.ocr)),
            ('DisplayIcon',f'"{uninstall}",no'),
            ('UninstallString',str(self.ocr)),
            ('UninstallString',f'"{self.ocr}"'),
            ('UninstallString',f'"{uninstall}" /unknown'),
        ):
            altered=dict(row);altered[field]=bad
            self.assertFalse(registry_tesseract_path_matches(str(self.tess),altered))
            provider=self.provider();provider.registry=lambda row=altered:[row]
            provider.latest=Mock(side_effect=AssertionError('Unexpected network'))
            info=provider.probe(self.event)
            self.assertEqual(info.status,'Update nicht prüfbar')
            self.assertFalse(info.action)
            provider.latest.assert_not_called()
        legacy=self.tess.parent/'unins000.exe';legacy.write_bytes(b'synthetic')
        altered=dict(row,DisplayIcon=str(legacy),UninstallString=str(legacy))
        self.assertFalse(registry_tesseract_path_matches(str(self.tess),altered))
        uninstall.unlink()
        self.assertFalse(registry_tesseract_path_matches(str(self.tess),row))

    def test_custom_registry_identity_is_not_adopted_by_matching_version_alone(self):
        provider=self.provider();rows=self.registry();rows[0]['RegistryKey']='Synthetic-Custom-OCR';provider.registry=lambda:rows
        info=provider.probe(self.event)
        self.assertEqual(info.status,'Update nicht prüfbar');self.assertEqual(info.action,'')
        self.assertEqual(info.path,str(self.tess))

    def test_unknown_management_and_offline_never_claim_current(self):
        self.managed=False
        for kind in ('tess','ocr'):
            info=self.provider(kind).probe(self.event)
            self.assertEqual(info.status,'Update nicht prüfbar');self.assertTrue(info.version);self.assertFalse(info.action)
        self.managed=True
        for kind in ('tess','ocr'):
            provider=self.provider(kind);provider.latest=Mock(side_effect=ConfigurationError('Offline'));provider.ocr_latest=provider.latest
            info=provider.probe(self.event)
            self.assertEqual(info.status,'Update nicht prüfbar');self.assertTrue(info.version)

    def test_missing_winget_does_not_break_readonly_known_version(self):
        provider=self.provider();provider.which=lambda name:None
        info=provider.probe(self.event)
        self.assertEqual(info.version,self.tess_version);self.assertEqual(info.status,'Update nicht prüfbar');self.assertFalse(info.action)

    def test_tesseract_upgrade_rechecks_binary_languages_and_real_ocr_hook(self):
        provider=self.provider();plan=provider.prepare(self.event)
        self.assertIn('upgrade',plan.command);self.assertIn(TESS_ID,plan.command)
        with patch('document_search.ocr.tools.tesseract_test') as single,patch('document_search.ocr.tools.ocr_test',return_value=self.chain) as combined:
            result=provider.execute(plan,self.event)
            self.assertTrue(result.functional);single.assert_called_once();combined.assert_called_once()
            self.assertEqual(result.version,self.available_tess);self.assertIn(('tesseract_executable',str(self.tess)),result.settings)

    def test_custom_tesseract_languages_do_not_run_vendor_setup(self):
        self.managed=False;self.langs=('eng',);provider=self.provider();plan=provider.prepare(self.event)
        model=self.root/'app-models'
        def models(event,**kwargs):self.langs=('deu','eng');return str(model)
        with patch('document_search.ocr.tools.install_models',side_effect=models),patch('document_search.ocr.tools.tesseract_test'),patch('document_search.ocr.tools.ocr_test',return_value=self.chain):
            info=provider.execute(plan,self.event)
        self.assertTrue(info.functional);self.assertIn(('ocr_tessdata',str(model)),info.settings)
        self.assertFalse(any(options.get('foreign_setup') for _,options in self.calls))

    def test_own_ocr_use_blocks_both_updates_and_failing_setup_never_passes(self):
        for kind in ('tess','ocr'):
            provider=self.provider(kind);plan=provider.prepare(self.event)
            before=len(self.calls)
            with using('tesseract','ocrmypdf'),self.assertRaises(ConfigurationError):provider.execute(plan,self.event)
            self.assertEqual(len(self.calls),before)
            self.code=1603
            info=provider.execute(plan,self.event)
            self.assertFalse(info.functional);self.assertIn('nicht bestätigt',info.status)
            self.code=0

    def test_uv_is_separate_explicit_step_not_a_hidden_ocr_install(self):
        self.uv_exists=False;self.ocr_exists=False
        provider=self.provider('ocr',Config(tesseract_executable=str(self.tess)))
        plan=provider.prepare(self.event)
        self.assertEqual(plan.info.action,'uv installieren');self.assertIn(UV_ID,plan.command)
        result=provider.execute(plan,self.event)
        self.assertFalse(result.installed);self.assertFalse(result.functional);self.assertEqual(result.action,'Installieren')
        self.assertFalse(any(command[0]==str(self.uv) and 'install' in command for command,_ in self.calls))

    def test_broken_uv_is_not_reported_as_absent_and_reinstalled(self):
        self.ocr_exists=False;self.corrupt={'uv'}
        result=self.provider('ocr',Config()).probe(self.event)
        self.assertEqual(result.action,'');self.assertIn('uv-Installation prüfen',result.status)

    def test_uv_owned_upgrade_and_old_pin_use_different_confirmed_plans(self):
        for pin in ('','==17.12.0'):
            with self.subTest(pin=pin):
                self.ocr_version='17.12.0';self.pin=pin
                provider=self.provider('ocr');plan=provider.prepare(self.event)
                self.assertIn('install' if pin else 'upgrade',plan.command)
                self.assertNotIn('pip',plan.command);self.assertIn('ocrmypdf',plan.command)
                self.assertIn('https://pypi.org/simple',plan.command);self.assertIn('--no-config',plan.command)
                if pin:self.assertIn('Versionspin',plan.explanation)
                with patch('document_search.ocr.tools.ocr_test',return_value=self.chain) as checked:
                    result=provider.execute(plan,self.event)
                self.assertTrue(result.functional);checked.assert_called_once()
                self.assertEqual(result.version,self.available_ocr)
        self.pin='>=17.0,<18'
        self.assertEqual(self.provider('ocr').probe(self.event).action,'')

    def test_foreign_ocr_program_and_mismatched_uv_entrypoint_stay_manual(self):
        self.managed=False
        provider=self.provider('ocr')
        with self.assertRaises(ConfigurationError):provider.prepare(self.event)
        self.managed=True
        provider.uv_state=lambda uv,event:(self.ocr_version,'',str(self.root/'other'/'ocrmypdf.exe'))
        info=provider.probe(self.event)
        self.assertEqual(info.action,'');self.assertIn('Keine sichere uv-Zuordnung',info.message)

    def test_missing_tesseract_or_language_blocks_ocr_setup_without_implicit_install(self):
        provider=self.provider('ocr')
        self.tess_exists=False
        with self.assertRaisesRegex(ConfigurationError,'Zuerst Tesseract'):provider.prepare(self.event)
        self.tess_exists=True;self.langs=('eng',)
        with self.assertRaisesRegex(ConfigurationError,'Deutsch und Englisch'):provider.prepare(self.event)
        self.assertFalse(any(options.get('foreign_setup') for _,options in self.calls))

    def test_cancel_after_foreign_setup_stops_followup_and_selftest_failure_keeps_version(self):
        provider=self.provider('ocr');plan=provider.prepare(self.event);original=provider.call
        def cancelled(command,event,**options):
            result=original(command,event,**options)
            if options.get('foreign_setup'):event.set()
            return result
        provider.call=cancelled
        with patch('document_search.ocr.tools.ocr_test') as test:
            result=provider.execute(plan,self.event);test.assert_not_called()
        self.assertEqual(result.version,self.available_ocr);self.assertFalse(result.functional)
        self.event.clear();self.ocr_version='17.12.0';provider=self.provider('ocr');plan=provider.prepare(self.event)
        with patch('document_search.ocr.tools.ocr_test',side_effect=ConfigurationError('Synthetic failure')):
            result=provider.execute(plan,self.event)
        self.assertEqual(result.version,self.available_ocr);self.assertFalse(result.functional);self.assertIn('Funktionsprüfung',result.status)

    def test_ghostscript_is_readonly_optional_and_separately_checkable(self):
        result=ghostscript(self.event,finder=lambda name:None,runner=Mock(side_effect=AssertionError()))
        self.assertIn('optional',result)
        runner=Mock(return_value=(0,'10.0.0\n'))
        result=ghostscript(self.event,finder=lambda name:'synthetic-gs',runner=runner)
        self.assertIn('10.0.0',result);self.assertIn('optional',result)
        self.assertEqual(runner.call_args_list[0].args[0],['synthetic-gs','--version']);self.assertIn('-sDEVICE=pdfwrite',runner.call_args.args[0]);self.assertIn('Funktionsprüfung fehlgeschlagen',result)

    def test_language_download_failure_retains_newly_installed_binary_version(self):
        self.langs=('eng',);provider=self.provider();plan=provider.prepare(self.event)
        with patch('document_search.ocr.tools.install_models',side_effect=ConfigurationError('Synthetic offline')):
            result=provider.execute(plan,self.event)
        self.assertEqual(result.version,self.available_tess);self.assertTrue(result.installed)
        self.assertFalse(result.functional);self.assertIn('Sprachprüfung offen',result.status)

    def test_pin_removal_must_be_confirmed_even_when_version_has_increased(self):
        self.pin='==17.12.0';provider=self.provider('ocr');plan=provider.prepare(self.event)
        original=self.runner
        def keep_pin(command,event,**options):
            result=original(command,event,**options)
            if options.get('foreign_setup'):self.pin='==17.12.0'
            return result
        provider.runner=keep_pin
        result=provider.execute(plan,self.event)
        self.assertEqual(result.version,self.available_ocr);self.assertFalse(result.functional)
        self.assertIn('Versionspin noch aktiv',result.status)

    def test_official_pypi_metadata_is_public_bounded_and_has_no_private_token(self):
        from document_search.ocr.tools import latest_ocr
        opener=Mock();opener.open.return_value=io.BytesIO(json.dumps({'info':{'version':'17.13.0'},'urls':[{'yanked':False}]}).encode())
        with patch('urllib.request.build_opener',return_value=opener),patch('document_search.installer_updates.token') as token:
            self.assertEqual(latest_ocr(self.event),'17.13.0');token.assert_not_called()
        request=opener.open.call_args.args[0]
        self.assertEqual(request.full_url,'https://pypi.org/pypi/ocrmypdf/json');self.assertIsNone(request.get_header('Authorization'))

    def test_custom_uv_receipt_never_gets_an_automatic_upgrade(self):
        provider=self.provider('ocr');provider.receipt_validator=lambda folder:False
        info=provider.probe(self.event)
        self.assertEqual(info.version,self.ocr_version);self.assertEqual(info.status,'Update nicht prüfbar');self.assertEqual(info.action,'')
        with self.assertRaises(ConfigurationError):provider.prepare(self.event)

    def test_earlier_app_model_folder_offers_explicit_output_profile_repair(self):
        self.available_tess=self.tess_version
        root=self.root/'app-models';root.mkdir()
        config=replace(self.config,ocr_tessdata=str(root))
        provider=self.provider(config=config)
        with patch('document_search.ocr.tool_models.model_directory',return_value=root):
            info=provider.probe(self.event)
            self.assertEqual(info.action,'Sprachen ergänzen')
            self.assertIn('Modellkonfiguration',info.status)
            plan=provider.prepare(self.event)
            def install(event,**kwargs):
                (root/'configs').mkdir()
                for kind in ('hocr','txt','tsv'):(root/'configs'/kind).write_text('tessedit_create_'+kind+' 1\n', encoding='utf-8')
                return str(root)
            with patch('document_search.ocr.tools.install_models',side_effect=install) as installer,patch('document_search.ocr.tools.tesseract_test'),patch('document_search.ocr.tools.ocr_test',return_value=self.chain):
                result=provider.execute(plan,self.event)
            installer.assert_called_once();self.assertTrue(result.functional)
            self.assertFalse(tool_models.needs_formats(config))

    def test_tesseract_own_check_can_pass_while_combined_ocr_stays_explicitly_open(self):
        provider=self.provider();plan=provider.prepare(self.event)
        with patch('document_search.ocr.tools.tesseract_test'),patch('document_search.ocr.tools.ocr_test',side_effect=ConfigurationError('Synthetic broken OCR')):
            result=provider.execute(plan,self.event)
        self.assertTrue(result.functional);self.assertEqual(result.status,'Bereit');self.assertIn('fehlgeschlagen',result.message)
        self.assertIn(('tesseract_executable',str(self.tess)),result.settings)


class LanguageModelTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name)/'models';self.event=threading.Event()
        self.payload=b'synthetic official model';self.hash=hashlib.sha256(self.payload).hexdigest()
        self.opener=Mock();self.opener.open.side_effect=lambda *args,**kwargs:io.BytesIO(self.payload)

    def test_verified_models_are_atomic_no_overwrite_and_fixed_source(self):
        with patch.dict(tool_models.HASHES,{'deu':self.hash,'eng':self.hash},clear=True),patch('document_search.ocr.languages.tesseract_catalog',return_value={code:{'name':code,'size':len(self.payload),'git_sha1':'a'*40} for code in ('deu','eng')}):
            tool_models.install_models(self.event,directory=self.root,opener=self.opener)
            tool_models.install_models(self.event,directory=self.root,opener=self.opener)
        self.assertEqual(self.opener.open.call_count,2)
        for language in ('deu','eng'):self.assertEqual((self.root/(language+'.traineddata')).read_bytes(),self.payload)
        self.assertFalse(list(self.root.glob('*.part')))
        for kind in ('hocr','txt','tsv'):
            self.assertEqual((self.root/'configs'/kind).read_text(encoding='utf-8'), 'tessedit_create_'+kind+' 1\n')
        for call in self.opener.open.call_args_list:
            self.assertIn('/tesseract-ocr/tessdata_fast/'+tool_models.REVISION+'/',call.args[0].full_url)
            self.assertIsNone(call.args[0].get_header('Authorization'))
        (self.root/'deu.traineddata').write_bytes(b'custom')
        with self.assertRaisesRegex(ConfigurationError,'nicht überschrieben'):
            tool_models.install_models(self.event,directory=self.root,opener=self.opener)
        self.assertEqual((self.root/'deu.traineddata').read_bytes(),b'custom')

    def test_wrong_hash_size_cancellation_and_symlink_publish_nothing(self):
        with self.assertRaises(ConfigurationError):tool_models.install_models(self.event,directory=self.root,opener=self.opener)
        self.assertFalse(list(self.root.glob('*.traineddata')));self.assertFalse(list(self.root.glob('*.part')))
        with patch.object(tool_models,'MAX_MODEL',2),self.assertRaises(ConfigurationError):
            tool_models.install_models(self.event,directory=self.root,opener=self.opener)
        self.event.set()
        with self.assertRaises(UserCancelled):tool_models.install_models(self.event,directory=self.root,opener=self.opener)
        self.assertFalse(list(self.root.glob('*.part')))
        if __import__('os').name!='nt':
            link=self.root.parent/'linked';link.symlink_to(self.root,target_is_directory=True)
            with self.assertRaisesRegex(ConfigurationError,'Verknüpfung'):tool_models.install_models(threading.Event(),directory=link,opener=self.opener)
