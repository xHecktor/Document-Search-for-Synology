"""Synthetic complete tessdata, bounded downloads and pinned family dispatch."""
from contextlib import ExitStack
from dataclasses import replace
import hashlib
import io
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from document_search.config.settings import Config
from document_search.errors import ConfigurationError,UserCancelled
from document_search.ocr import tessdata,tool_models,paddle_models
from document_search.ocr.paddle_families import FAMILIES,select,model_names,ORIENTATION,DETECTOR
from document_search.ocr.options import command_options
from document_search.ocr.discovery import OcrToolchain


class LanguageTests(unittest.TestCase):
    def setUp(self):
        self.contexts=ExitStack();self.addCleanup(self.contexts.close)
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name);self.system=self.root/'system';self.system.mkdir();self.own=self.root/'app'
        self.contexts.enter_context(patch.dict(__import__('os').environ,{'TESSDATA_PREFIX':str(self.system)}))
        self.event=threading.Event();self.codes=('deu','eng','fra','script/Latin','custom')
        for code in self.codes:
            path=self.system/(code+'.traineddata');path.parent.mkdir(exist_ok=True);path.write_bytes(('synthetic '+code).encode())
        self.provider=SimpleNamespace(config=Config(),locate=lambda *a:'synthetic-tesseract',call=self.call)
        self.bad=False
        self.contexts.enter_context(patch.object(tessdata,'model_directory',return_value=self.own))
        self.contexts.enter_context(patch.object(tool_models,'model_directory',return_value=self.own))
    def call(self,command,event,**kwargs):
        root=Path(kwargs['env'].get('TESSDATA_PREFIX',self.system))
        codes=[p.relative_to(root).as_posix().removesuffix('.traineddata') for p in root.rglob('*.traineddata')]
        if self.bad and root==self.own:codes=codes[:-1]
        return 0,'List of available languages in "'+str(root)+'":\n'+'\n'.join(codes)
    def test_copy_keeps_all_languages_and_originals_and_records_ownership(self):
        before={p:p.read_bytes() for p in self.system.rglob('*.traineddata')}
        plan=tessdata.prepare(self.provider,self.event)
        self.assertEqual(plan.size,sum(len(v) for v in before.values()))
        folder=tessdata.copy_models(plan,self.event)
        self.assertEqual(set(tessdata.verify_complete(self.provider,plan,self.event)),set(self.codes))
        self.assertEqual(before,{p:p.read_bytes() for p in before})
        for code in self.codes:self.assertTrue(tessdata.copied_model(self.own/(code+'.traineddata'),code))
        self.assertEqual(self.provider.config.ocr_tessdata,'')
        tool_models.remove_model('custom',self.event)
        self.assertFalse((self.own/'custom.traineddata').exists());self.assertTrue((self.system/'custom.traineddata').exists())
    def test_incomplete_recognition_and_copy_error_do_not_change_config(self):
        plan=tessdata.prepare(self.provider,self.event);tessdata.copy_models(plan,self.event);self.bad=True
        with self.assertRaises(ConfigurationError):tessdata.verify_complete(self.provider,plan,self.event)
        self.assertEqual(self.provider.config.ocr_tessdata,'')
        (self.system/'fra.traineddata').unlink()
        with self.assertRaises((ConfigurationError,OSError)):tessdata.copy_models(plan,self.event)
        self.assertEqual(self.provider.config.ocr_tessdata,'')
    def test_migrated_install_offers_missing_system_models_and_cancel_is_safe(self):
        self.own.mkdir();(self.own/'deu.traineddata').write_bytes(b'app data')
        self.provider.config=Config(ocr_tessdata=str(self.own))
        plan=tessdata.prepare(self.provider,self.event,system=True)
        self.assertEqual({c for c,p,n in plan.files},set(self.codes)-{'deu'})
        self.event.set()
        with self.assertRaises(UserCancelled):tessdata.copy_models(plan,self.event)
        self.assertEqual((self.own/'deu.traineddata').read_bytes(),b'app data')
    def test_catalog_over_eight_mib_uses_exact_bound_and_repairs_only_own(self):
        data=b'x'*(8*1024**2+1);blob=hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()
        spec={'fra':{'name':'Französisch','size':len(data),'git_sha1':blob}}
        with patch('document_search.ocr.languages.tesseract_catalog',return_value=spec):
            opener=Mock(open=lambda *a,**k:io.BytesIO(data))
            tool_models.install_models(self.event,directory=self.own,opener=opener,languages=('fra',))
            target=self.own/'fra.traineddata';target.write_bytes(b'damaged')
            with self.assertRaises(ConfigurationError):tool_models.install_models(self.event,directory=self.own,opener=opener,languages=('fra',))
            tool_models.install_models(self.event,directory=self.own,opener=opener,languages=('fra',),repair=True)
            self.assertEqual(target.read_bytes(),data)
            target.unlink()
            with self.assertRaises(ConfigurationError):tool_models.install_models(self.event,directory=self.own,opener=Mock(open=lambda *a,**k:io.BytesIO(data+b'overflow')),languages=('fra',))
            self.assertFalse(target.exists());self.assertFalse(list(self.own.glob('*.part')))
    def test_untracked_file_inside_app_folder_is_not_repaired_or_overwritten(self):
        self.own.mkdir();target=self.own/'fra.traineddata';target.write_bytes(b'synthetic foreign model')
        opener=Mock()
        with self.assertRaisesRegex(ConfigurationError,'Herkunftsbeleg'):
            tool_models.install_models(self.event,directory=self.own,opener=opener,languages=('fra',),repair=True)
        opener.open.assert_not_called();self.assertEqual(target.read_bytes(),b'synthetic foreign model')

    def test_environment_selected_model_root_is_preserved_and_system_probe_is_explicit(self):
        custom=self.root/'environment-models';custom.mkdir();(custom/'fra.traineddata').write_bytes(b'synthetic')
        with patch.dict(__import__('os').environ,{'TESSDATA_PREFIX':str(custom)}):
            plan=tessdata.prepare(self.provider,self.event)
            self.assertEqual(plan.previous,('fra',));self.assertEqual(plan.files[0][1],custom/'fra.traineddata')
            system=tessdata.prepare(self.provider,self.event,system=True)
            self.assertEqual(set(system.previous),set(self.codes))

    def test_registry_canonical_languages_and_one_family_per_job(self):
        seen={}
        for key,family in FAMILIES.items():
            for code,lang in family.languages:
                if code=='eng':continue
                self.assertNotIn(code,seen);seen[code]=key
        self.assertEqual(select(('deu','eng')),'latin');self.assertEqual(select(('fra',)),'latin')
        self.assertEqual(select(('rus',)),'eslav');self.assertIsNone(select(('deu','rus')))
        self.assertEqual(select(('rus',),('latin',)),None)
        self.assertNotIn('ang',seen);self.assertNotIn('abq',seen)
    def test_bound_family_manifests_have_individual_sizes_shared_models_once(self):
        specs=paddle_models.family_manifest(self.event,('latin','eslav','standard'))
        self.assertEqual(sum(s.name==DETECTOR for s in specs),1)
        self.assertEqual(sum(s.name==ORIENTATION for s in specs),1)
        self.assertGreater(sum(f.size for s in specs if s.name=='PP-OCRv5_server_rec' for f in s.files),64*1024**2)
        paddle_models.validate(specs)
        with self.assertRaises(ConfigurationError):paddle_models.validate((replace(specs[0],files=tuple(replace(f,size=f.size+1) for f in specs[0].files)),))
    def test_missing_glyphs_cannot_create_green_family_proof(self):
        from document_search.ocr.paddle_checks import check_families
        specs=paddle_models.family_manifest(self.event,('korean',))
        with patch('document_search.ocr.paddle_checks.check_family',side_effect=ConfigurationError('Prüfung nicht möglich: Schrift fehlt')):
            result=check_families(self.root,specs,self.event)
        self.assertFalse(result['korean']['ready']);self.assertNotIn('proof',result['korean'])
    def test_migration_keeps_codes_mode_and_defaults_new_job_options(self):
        cfg=Config.from_settings({'ocr_languages':'deu+custom','ocr_default_mode':'redo'})
        self.assertEqual(cfg.ocr_languages,'deu+custom');self.assertEqual(cfg.ocr_default_mode,'redo')
        self.assertTrue(cfg.ocr_rotate_pages);self.assertFalse(cfg.ocr_deskew);self.assertFalse(cfg.ocr_pdfa)
        self.assertEqual(Config.from_settings({}).ocr_default_mode,'auto')
        self.assertEqual(Config.from_settings(cfg.to_settings()),cfg)
    def test_options_apply_only_supported_combinations_and_explain_omissions(self):
        cfg=Config(ocr_rotate_pages=True,ocr_deskew=True,ocr_pdfa=True)
        tools=OcrToolchain('ready','synthetic',orientation_ready=True,ghostscript_ready=True)
        args,notes=command_options(cfg,tools,'mixed')
        self.assertIn('--rotate-pages',args);self.assertIn('--deskew',args);self.assertIn('pdfa',args)
        args,notes=command_options(cfg,tools,'redo');self.assertNotIn('--deskew',args);self.assertIn('nicht angewendet',notes[0])
        with self.assertRaises(ConfigurationError):command_options(cfg,replace(tools,ghostscript_ready=False),'missing')
        args,notes=command_options(replace(cfg,ocr_pdfa=False),replace(tools,orientation_ready=False),'missing')
        self.assertNotIn('--rotate-pages',args);self.assertIn('Modell für Ausrichtung fehlt',notes[0])
        self.assertEqual(command_options(cfg,replace(tools,engine='abbyy'),'redo')[0],())
