"""Activation and rollback use synthetic executables/models, never real installers."""
from dataclasses import replace,asdict
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
from document_search.config.settings import Config
from document_search.errors import ConfigurationError,UserCancelled
from document_search.external_tools import ToolInfo,ToolPlan
from document_search.ocr.paddle_runtime import PaddleProvider,PINS,SCHEMA,VERSION_COMMAND,binding,canonical_package_name,locked_packages,package_difference_summary,python_file,write_json
from document_search.ocr import paddle_models as models
from tests.test_paddle_models_278 import specs,DATA

class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.base=Path(self.folder.name);self.event=threading.Event();self.commands=[];self.fail=False
        self.metadata={'packages':locked_packages(),'package_names_unique':True,'python':[3,11],'platform':'win32','machine':'AMD64'}
        self.selftest=Mock();self.manifest=Mock(return_value=specs());self.uv=self.base/'uv.exe';self.uv.write_bytes(b'synthetic')
        self.provider=PaddleProvider(Config(),base=self.base/'paddle',manifest=self.manifest,installer=self.install,selftest=self.selftest,
            runner=self.fake_runner,finder=lambda name,configured='':str(self.uv) if name=='uv' else None,
            which=lambda name:None,registry=lambda:[],platform='nt')
    def fake_runner(self,command,event,**options):
        self.commands.append((command,options))
        if '--version' in command:return 0,'uv 0.8.0'
        if VERSION_COMMAND in command:return 0,json.dumps(self.metadata)
        if 'venv' in command:
            root=Path(command[-1]);path=root/'Scripts/python.exe';path.parent.mkdir(parents=True);path.write_bytes(b'synthetic')
            (path.parent/'ocrmypdf.exe').write_bytes(b'synthetic')
        return (1 if self.fail else 0),''
    def install(self,root,selected,event,progress):
        for spec in selected:
            folder=Path(root)/spec.name;folder.mkdir()
            for file in spec.files:(folder/file.name).write_bytes(DATA)
    def plan(self):return ToolPlan(ToolInfo('paddleocr'),('install',str(self.uv)),self.provider.config,payload=specs())
    def old(self):
        self.provider.base.mkdir();write_json(self.provider.base/'active.json',{'generation':'runtime-'+'a'*32})
        return (self.provider.base/'active.json').read_bytes()
    def test_start_probe_never_installs_or_fetches_models(self):
        info=self.provider.probe(self.event)
        self.assertFalse(info.installed);self.manifest.assert_not_called();self.selftest.assert_not_called()
        self.assertTrue(all('--version' in cmd for cmd,options in self.commands))
    def test_only_real_selftest_success_activates_own_generation(self):
        stages=[];info=self.provider.execute(self.plan(),self.event,stages.append)
        self.assertTrue(info.functional);self.selftest.assert_called_once()
        root=Path(dict(info.settings)['paddle_runtime']);self.assertTrue(root.is_dir())
        self.assertEqual(self.provider.active_root(),root)
        self.assertTrue(self.provider.probe(self.event,updates=False).functional)
        installs=[cmd for cmd,opts in self.commands if 'sync' in cmd]
        self.assertEqual(len(installs),1);self.assertIn('--require-hashes',installs[0]);self.assertIn(':all:',installs[0]);self.assertNotIn('tool',installs[0])
        self.assertFalse((root/'building.json').exists());self.assertIn('Checking the synthetic OCR PDF for each model family',stages)
    def test_failed_selftest_keeps_old_pointer_and_removes_failed_generation(self):
        old=self.old();self.selftest.side_effect=ConfigurationError('Synthetic failure')
        with self.assertRaises(ConfigurationError):self.provider.execute(self.plan(),self.event)
        self.assertEqual((self.provider.base/'active.json').read_bytes(),old)
        self.assertEqual(list(self.provider.base.glob('runtime-*')),[])
    def test_cancelled_setup_keeps_old_pointer_and_can_be_repeated(self):
        old=self.old();self.selftest.side_effect=lambda root,event:event.set()
        with self.assertRaises(UserCancelled):self.provider.execute(self.plan(),self.event)
        self.assertEqual((self.provider.base/'active.json').read_bytes(),old)
        self.event.clear();self.selftest.side_effect=None
        self.assertTrue(self.provider.execute(self.plan(),self.event).functional)
    def test_failed_uv_or_model_hash_never_runs_function_proof(self):
        self.fail=True
        with self.assertRaises(ConfigurationError):self.provider.execute(self.plan(),self.event)
        self.selftest.assert_not_called();self.assertFalse((self.provider.base/'active.json').exists())
        self.fail=False;self.provider.installer=Mock(side_effect=ConfigurationError('Invalid hash'))
        with self.assertRaises(ConfigurationError):self.provider.execute(self.plan(),self.event)
        self.selftest.assert_not_called();self.assertEqual(list(self.provider.base.glob('runtime-*')),[])
    def test_diagnostic_lists_mismatch_without_local_paths(self):
        message=package_difference_summary(
            {'required-a':'1.0','required-b':'2.0'},
            {'required-a':'9.0','private/path':'x','unexpected-c':'3.0'})
        self.assertIn('Missing: 1 [required-b]',message)
        self.assertIn('Additional packages: 2',message)
        self.assertIn('Version differences: 1 [required-a (expected 1.0, actual 9.0)]',message)
        self.assertNotIn('private/path',message)
        self.assertLess(len(message),500)
        many=package_difference_summary({}, {f'extra-{i}':'0.1' for i in range(50)})
        self.assertIn('Additional packages: 50',many)
        self.assertLess(len(many),250)

    def test_windows_package_mismatch_fails_closed_and_reports_categories(self):
        del self.metadata['packages']['numpy']
        self.metadata['packages']['unexpected-package']='1.0'
        with self.assertRaises(ConfigurationError) as raised:
            self.provider.execute(self.plan(),self.event)
        message=str(raised.exception)
        self.assertIn('Missing: 1 [numpy]',message)
        self.assertIn('Additional packages: 1 [unexpected-package]',message)
        self.assertIn('Version differences: 0',message)
        self.assertFalse((self.provider.base/'active.json').exists())
        self.assertEqual(list(self.provider.base.glob('runtime-*')),[])
        self.selftest.assert_not_called()

    def test_pep503_aliases_match_locked_packages_and_windows_metadata(self):
        self.assertEqual(canonical_package_name('pdfminer.six'),'pdfminer-six')
        self.assertEqual(canonical_package_name('ruamel_yaml'),'ruamel-yaml')
        self.assertIn('pdfminer-six',locked_packages())
        self.assertIn('ruamel-yaml',locked_packages())
        distributions=[Mock(metadata={'Name':'pdfminer.six'},version='20260107'),
                       Mock(metadata={'Name':'ruamel.yaml'},version='0.19.1')]
        with patch('importlib.metadata.distributions',return_value=distributions),patch('sys.stdout',new_callable=io.StringIO) as output:
            exec(VERSION_COMMAND,{})
        data=json.loads(output.getvalue())
        self.assertEqual(data['packages'],{'pdfminer-six':'20260107','ruamel-yaml':'0.19.1'})
        self.assertTrue(data['package_names_unique'])
        info=self.provider.execute(self.plan(),self.event)
        self.assertTrue(info.functional)
        self.assertNotIn('package_names_unique',self.provider.versions(self.provider.active_root(),self.event))

    def test_ambiguous_distribution_names_fail_closed(self):
        self.metadata['package_names_unique']=False
        with self.assertRaisesRegex(ConfigurationError,'not unique'):
            self.provider.execute(self.plan(),self.event)
        self.assertFalse((self.provider.base/'active.json').exists())
        self.assertEqual(list(self.provider.base.glob('runtime-*')),[])
        self.selftest.assert_not_called()
        distributions=[Mock(metadata={'Name':'pdfminer.six'},version='1.0'),
                       Mock(metadata={'Name':'pdfminer-six'},version='1.0')]
        with patch('importlib.metadata.distributions',return_value=distributions),patch('sys.stdout',new_callable=io.StringIO) as output:
            exec(VERSION_COMMAND,{})
        self.assertFalse(json.loads(output.getvalue())['package_names_unique'])

    def test_ambiguous_lock_names_are_rejected(self):
        duplicate=self.base/'duplicate.lock'
        duplicate.write_text(chr(10).join(('pdfminer.six==1.0','pdfminer-six==1.0')),encoding='utf-8')
        with patch('document_search.ocr.paddle_runtime.lock_file',return_value=duplicate):
            with self.assertRaisesRegex(ConfigurationError,'Ambiguous package names'):
                locked_packages()

    def test_corrupted_models_changed_dependencies_or_missing_proof_deactivate(self):
        info=self.provider.execute(self.plan(),self.event);root=Path(dict(info.settings)['paddle_runtime'])
        data=json.loads((root/'installed.json').read_text(encoding='utf-8'));data['selftest']=False;write_json(root/'installed.json',data)
        info=self.provider.probe(self.event,updates=False)
        self.assertFalse(info.functional);self.assertEqual(info.step,'self_test')
        self.assertTrue(self.provider.execute(self.provider.prepare(self.event),self.event).functional)
        self.metadata['packages']['numpy']='0.0.0'
        self.assertFalse(self.provider.probe(self.event,updates=False).functional)
        self.metadata['packages']=locked_packages()
        model=next((root/'models').rglob('inference.pdiparams'));model.write_bytes(b'corrupt')
        self.assertFalse(self.provider.probe(self.event,updates=False).functional)
    def test_offline_update_keeps_proved_runtime_and_model_revision_update_is_explicit(self):
        self.provider.execute(self.plan(),self.event)
        self.manifest.side_effect=ConfigurationError('Offline')
        info=self.provider.probe(self.event);self.assertTrue(info.functional);self.assertEqual(info.state,'update_unknown');self.assertFalse(info.action)
        self.manifest.side_effect=None;self.manifest.return_value=tuple(replace(spec,revision='b'*40) for spec in specs())
        info=self.provider.probe(self.event);self.assertEqual(info.step,'upgrade');self.assertTrue(info.functional)
    def test_foreign_environment_never_receives_pip_or_automatic_updates(self):
        self.provider.which=lambda name:'synthetic-foreign' if name=='paddleocr' else None
        info=self.provider.probe(self.event)
        self.assertTrue(info.installed);self.assertFalse(info.functional);self.assertEqual(info.state,'foreign_runtime')
        self.assertFalse(any('sync' in cmd for cmd,opts in self.commands))
    def test_pointer_and_runtime_links_cannot_activate(self):
        self.provider.base.mkdir();write_json(self.provider.base/'active.json',{'generation':'../../synthetic-escape'})
        self.assertFalse(self.provider.probe(self.event,updates=False).functional)
    def test_changed_uv_aborts_before_any_package_or_model_install(self):
        plan=self.plan();self.provider.finder=lambda name,configured='':'synthetic-other-uv'
        with self.assertRaises(ConfigurationError):self.provider.execute(plan,self.event)
        self.selftest.assert_not_called();self.assertEqual(list(self.provider.base.glob('runtime-*')),[])
