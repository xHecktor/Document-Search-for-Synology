"""Optional office updates with fake processes, real ownership/lease decisions."""
from dataclasses import replace
import io
from pathlib import Path
import tempfile
import threading
import unittest
from document_search.tool_messages import message_key
from document_search.tool_states import has_action, has_source, has_status
from unittest.mock import patch,Mock
import zipfile

from document_search.config.settings import Config
from document_search.errors import ConfigurationError,UserCancelled
from document_search.external_tools import OfficeProvider,OFFICE_ID,ToolCatalog,office_managed,version
from document_search.tool_usage import using,updating


class OfficeUpdateTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)/'LibreOffice'
        self.path=self.root/'program'/'soffice.exe'
        self.path.parent.mkdir(parents=True);self.path.write_bytes(b'synthetic binary')
        self.actual='24.2.0.3';self.available='25.2.0.3'
        self.exists=True;self.foreign=False;self.result=0
        self.calls=[]
        self.config=Config(office_executable=str(self.path))
        self.provider=OfficeProvider(self.config,platform='nt',runner=self.fake_process,
            latest=lambda package,event:self.available,registry=self.registry,
            finder=lambda selected:self.path if self.exists else None,which=lambda name:'winget')
        self.self_test=Mock()
        self.provider.self_test=self.self_test

    def registry(self):
        if not self.exists:return []
        return [{'Publisher':'The Document Foundation','DisplayName':'LibreOffice',
            'DisplayVersion':self.actual,'InstallLocation':str(self.root)}]

    def fake_process(self,command,event,**kwargs):
        self.calls.append((tuple(command),kwargs))
        if event.is_set():raise UserCancelled()
        if command[0]==str(self.path):return 0,'LibreOffice '+self.actual+' synthetic'
        if command[0]=='tasklist':return 0,'"soffice.bin","1234","Console"' if self.foreign else 'INFO: No matching tasks.'
        if command[1]=='list':return 0,'LibreOffice '+OFFICE_ID+' '+self.actual+' winget'
        if self.result==0:
            self.actual=self.available;self.exists=True
        return self.result,''

    def test_missing_is_optional_and_does_not_query_latest_at_start(self):
        self.exists=False
        self.provider.latest=Mock(side_effect=AssertionError('Unexpected network'))
        info=self.provider.probe(threading.Event())
        self.assertIs(info.installed,False)
        self.assertTrue(has_action(info,'install'))
        self.assertTrue(has_status(info,'not_installed'))
        self.provider.latest.assert_not_called()
        self.assertEqual(self.calls,[])

    def test_current_newer_custom_missing_winget_and_offline_are_distinct(self):
        event=threading.Event()
        self.assertTrue(has_action(self.provider.probe(event),'upgrade'))
        self.available=self.actual
        self.assertTrue(has_status(self.provider.probe(event),'current'))
        self.provider.registry=lambda:[]
        info=self.provider.probe(event)
        self.assertEqual(info.version,self.actual)
        self.assertTrue(has_source(info,'manual'))
        self.assertTrue(has_status(info,'update_unknown'))
        self.assertEqual(info.action,'')
        self.provider.registry=self.registry
        self.provider.which=lambda name:None
        self.assertTrue(has_status(self.provider.probe(event),'update_unknown'))
        self.provider.which=lambda name:'winget'
        self.provider.latest=Mock(side_effect=ConfigurationError('Offline'))
        info=self.provider.probe(event)
        self.assertEqual(info.version,self.actual)
        self.assertEqual(info.path,str(self.path))
        self.assertTrue(has_status(info,'update_unknown'))

    def test_invalid_version_is_present_but_not_reported_as_missing(self):
        self.provider.runner=lambda *args,**kwargs:(0,'not a version')
        info=self.provider.probe(threading.Event())
        self.assertIs(info.installed,True)
        self.assertTrue(has_status(info,'broken'))
        self.assertEqual(info.action,'')

    def test_registered_other_path_or_version_is_never_the_active_installation(self):
        rows=self.registry()
        self.assertTrue(office_managed(self.path,self.actual,rows))
        self.assertFalse(office_managed(self.path.with_name('other.exe').parent.parent/'other'/'soffice.exe',self.actual,rows))
        self.assertFalse(office_managed(self.path,'23.0.0',rows))
        self.assertEqual(version('25.2'),version('25.2.0.0'))

    def test_registered_unlocated_program_is_not_silently_reinstalled(self):
        rows=self.registry()
        self.exists=False
        self.provider.registry=lambda:rows
        info=self.provider.probe(threading.Event())
        self.assertTrue(info.installed)
        self.assertEqual(info.action,'')
        self.assertTrue(has_status(info,'path_not_found'))
        with self.assertRaises(ConfigurationError):self.provider.prepare(threading.Event())

    def test_exact_winget_source_versions_are_used_without_github_or_setup(self):
        from document_search.external_tools import latest_winget
        for package in (OFFICE_ID,'tesseract-ocr.tesseract','astral-sh.uv'):
            with self.subTest(package=package):
                runner=Mock(return_value=(0,'Gefunden: '+package+'\nVersion\n-------\n24.8.2\n25.2.0.3\n'))
                with patch('document_search.installer_updates.token') as token:
                    self.assertEqual(latest_winget(package,threading.Event(),runner=runner),'25.2.0.3')
                    token.assert_not_called()
                command=runner.call_args.args[0]
                self.assertEqual(command[:4],('winget','show','--id',package))
                self.assertEqual(command[4:8],('--exact','--source','winget','--versions'))
                self.assertIn('--disable-interactivity',command)
                self.assertIn('--accept-source-agreements',command)
                self.assertNotIn('install',command)
                self.assertNotIn('upgrade',command)
                self.assertEqual(runner.call_args.kwargs['timeout'],20)

    def test_unavailable_or_unreadable_winget_source_blocks_preparation(self):
        from document_search.external_tools import latest_winget
        for code,output in ((1,'Fehler 0x8a15000f'),(0,'Kein Paket gefunden'),
                            (0,'Version\n---\n25.0-beta'),(0,'')):
            with self.subTest(code=code,output=output):
                runner=Mock(return_value=(code,output))
                with self.assertRaisesRegex(ConfigurationError,'WinGet'):
                    latest_winget(OFFICE_ID,threading.Event(),runner=runner)
                self.assertEqual(runner.call_count,1)
        runner=Mock(return_value=(0,'12.0.0\n'))
        with self.assertRaisesRegex(ConfigurationError,'Unknown package'):
            latest_winget('astral-sh.uv --install',threading.Event(),runner=runner)
        runner.assert_not_called()
        event=threading.Event();event.set()
        with self.assertRaises(UserCancelled):
            latest_winget(OFFICE_ID,event,runner=runner)
        runner.assert_not_called()

    def test_real_upgrade_plan_fixed_source_version_then_postcheck_and_layout(self):
        event=threading.Event()
        plan=self.provider.prepare(event)
        self.assertEqual(plan.command[:2],('winget','upgrade'))
        self.assertIn(OFFICE_ID,plan.command)
        self.assertIn(self.available,plan.command)
        self.assertIn('MSIRESTARTMANAGERCONTROL=DisableShutdown',plan.command[-1])
        stages=[]
        info=self.provider.execute(plan,event,stages.append)
        self.assertEqual(info.version,self.available)
        self.assertTrue(info.functional)
        self.self_test.assert_called_once()
        self.assertIn('checking_result',[message_key(stage) for stage in stages])
        installs=[call for call in self.calls if len(call[0])>1 and call[0][1]=='upgrade']
        self.assertEqual(len(installs),1)
        self.assertTrue(installs[0][1]['foreign_setup'])

    def test_new_install_does_not_downgrade_a_program_appearing_after_confirmation(self):
        self.exists=False
        plan=self.provider.prepare(threading.Event())
        self.assertEqual(plan.command[1],'install')
        self.exists=True
        with self.assertRaisesRegex(ConfigurationError,'installation state'):
            self.provider.execute(plan,threading.Event())
        self.assertFalse(any(c[0][1]=='install' for c in self.calls if len(c[0])>1))

    def test_foreign_office_or_own_conversion_defers_without_forcing_close(self):
        plan=self.provider.prepare(threading.Event())
        self.foreign=True
        with self.assertRaisesRegex(ConfigurationError,'still open'):
            self.provider.execute(plan,threading.Event())
        self.foreign=False
        with using('libreoffice'):
            with self.assertRaisesRegex(ConfigurationError,'processing'):
                self.provider.execute(plan,threading.Event())
        self.assertFalse(any(c[0][1]=='upgrade' for c in self.calls if len(c[0])>1))
        self.assertFalse(any(c[0][0]=='taskkill' for c in self.calls))

    def test_failed_setup_or_no_version_increase_never_claims_success(self):
        plan=self.provider.prepare(threading.Event())
        self.result=1603
        info=self.provider.execute(plan,threading.Event())
        self.assertFalse(info.functional)
        self.assertEqual(info.version,self.actual)
        self.assertIn('1603',info.message)
        self.assertTrue(has_status(info,'setup_unfinished'))
        self.self_test.assert_not_called()

    def test_layout_failure_keeps_actual_new_version_visible(self):
        plan=self.provider.prepare(threading.Event())
        self.self_test.side_effect=ConfigurationError('synthetic PDF validation failure')
        info=self.provider.execute(plan,threading.Event())
        self.assertEqual(info.version,self.available)
        self.assertTrue(info.installed)
        self.assertFalse(info.functional)
        self.assertTrue(has_status(info,'preview_check_failed'))

    def test_cancelled_foreign_setup_stops_following_steps_without_forced_kill(self):
        event=threading.Event();plan=self.provider.prepare(event)
        original=self.provider.runner
        def runner(command,current,**kwargs):
            result=original(command,current,**kwargs)
            if kwargs.get('foreign_setup'):event.set()
            return result
        self.provider.runner=runner
        info=self.provider.execute(plan,event)
        self.assertEqual(info.version,self.available)
        self.assertFalse(info.functional)
        self.self_test.assert_not_called()
        self.assertEqual(message_key(info.message),'setup_not_stopped')

    def test_synthetic_odt_has_no_macros_or_links_and_pdf_is_actually_parsed(self):
        from tests.test_pdf_viewer import pages_pdf
        pdf=pages_pdf([['Synthetische Vorschau']])
        with patch('document_search.preview.office.convert_pdf',return_value=pdf) as converter:
            OfficeProvider.self_test(str(self.path),threading.Event())
        data,extension,executable,event=converter.call_args.args
        self.assertEqual(extension,'.odt')
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            self.assertIn('META-INF/manifest.xml',package.namelist())
            self.assertIn('Synthetische',package.read('content.xml').decode())
            self.assertNotIn('script',package.read('content.xml').decode())
        with patch('document_search.preview.office.convert_pdf',return_value=b'%PDF-not valid'):
            with self.assertRaises(ConfigurationError):OfficeProvider.self_test(str(self.path),threading.Event())


class ToolProcessTests(unittest.TestCase):
    def test_probe_output_and_output_limit_are_bounded(self):
        import sys
        from document_search.tool_processes import run
        code,text=run([sys.executable,'-c',"print('synthetic 1.0')"],threading.Event())
        self.assertEqual(code,0)
        self.assertIn('synthetic 1.0',text)
        with self.assertRaisesRegex(ConfigurationError,'too large'):
            run([sys.executable,'-c',"print('x'*2000000)"],threading.Event())

    def test_probe_cancel_and_timeout_terminate_only_the_owned_child(self):
        import sys
        from document_search.tool_processes import run
        event=threading.Event();event.set()
        with patch('subprocess.Popen') as start:
            with self.assertRaises(UserCancelled):run(['synthetic'],event)
            start.assert_not_called()
        with self.assertRaisesRegex(ConfigurationError,'time limit'):
            run([sys.executable,'-c','import time;time.sleep(5)'],threading.Event(),timeout=.1)

    def test_foreign_setup_cancel_does_not_terminate_the_child(self):
        import os
        import sys
        from types import SimpleNamespace
        from document_search import tool_processes

        event = threading.Event()
        process = Mock(returncode=0)

        def poll():
            if event.is_set():
                return process.returncode
            event.set()
            return None

        process.poll.side_effect = poll
        console = SimpleNamespace(popen=Mock(return_value=process))
        with (patch.object(tool_processes, 'os', SimpleNamespace(name='posix', fstat=os.fstat)),
              patch.object(tool_processes, 'console_process', console)):
            result = tool_processes.native_run([sys.executable], event, timeout=None, foreign_setup=True)
        self.assertEqual(result, (0, ''))
        self.assertTrue(event.is_set())
        process.terminate.assert_not_called()
        process.kill.assert_not_called()
