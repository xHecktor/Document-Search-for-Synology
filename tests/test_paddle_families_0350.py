"""Family installs use immutable generations and preserve shared models and old proof."""
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
import threading
import unittest
from unittest.mock import Mock,patch
from document_search.config.settings import Config
from document_search.errors import ConfigurationError,UserCancelled
from document_search.ocr import paddle_models as models
from document_search.ocr.paddle_families import model_names,DETECTOR,ORIENTATION
from document_search.ocr.paddle_runtime import remove_family,json_read
from document_search.ocr.paddle_checks import ready_keys
from document_search.ocr.engines import Paddle,resolve
from document_search.ocr.discovery import OcrToolchain
from tests import test_paddle_runtime_278 as fixture
from tests.test_paddle_models_278 import DATA,specs


def fake_manifest(event,keys,**options):
    sample=specs()[0]
    return tuple(replace(sample,name=name) for name in model_names(keys))


class FamilyTests(unittest.TestCase):
    def setUp(self):
        self.contexts=ExitStack();self.addCleanup(self.contexts.close)
        self.case=fixture.RuntimeTests();self.case.setUp();self.addCleanup(self.case.doCleanups)
        self.provider=self.case.provider;self.event=threading.Event()
        self.provider.execute(self.case.plan(),self.event)
        self.old=self.provider.active_root()
        self.contexts.enter_context(patch.object(models,'family_manifest',side_effect=fake_manifest))
    def install(self,keys=('eslav',)):
        plan=self.provider.prepare_families(keys,self.event)
        return self.provider.execute(plan,self.event)
    def test_install_another_family_reuses_detector_and_activates_after_proof(self):
        installer=Mock(wraps=self.provider.installer);self.provider.installer=installer
        self.install();root=self.provider.active_root()
        self.assertEqual(root,self.old);self.assertTrue(self.old.is_dir())
        downloaded={spec.name for spec in installer.call_args.args[1]}
        self.assertNotIn(DETECTOR,downloaded);self.assertIn(ORIENTATION,downloaded);self.assertIn('eslav_PP-OCRv5_mobile_rec',downloaded)
        self.assertEqual(sum(path.name==DETECTOR for path in (root/'models').iterdir()),1)
        info=self.provider.probe(self.event,updates=False)
        self.assertTrue({'deu','fra','rus'}<=set(info.ready_languages));self.assertEqual(self.provider.config.ocr_languages,'deu+eng')
    def test_remove_families_preserves_shared_foundations_and_unconfigured_runtime(self):
        self.install();root=self.provider.active_root();remove_family(self.provider,'eslav',self.event)
        self.assertTrue((root/'models'/DETECTOR).is_dir());self.assertTrue((root/'models'/ORIENTATION).is_dir())
        self.assertFalse((root/'models'/'eslav_PP-OCRv5_mobile_rec').exists())
        info=self.provider.probe(self.event,updates=False);self.assertTrue(info.functional);self.assertIn('deu',info.ready_languages);self.assertNotIn('rus',info.ready_languages)
        remove_family(self.provider,'latin',self.event)
        self.assertTrue((root/'models'/DETECTOR).is_dir());self.assertTrue((root/'models'/ORIENTATION).is_dir())
        self.assertTrue(root.is_dir());self.assertFalse(self.provider.probe(self.event,updates=False).functional)
        self.assertEqual(self.provider.probe(self.event,updates=False).languages,())
    def test_failed_or_cancelled_family_install_preserves_old_generation_and_pointer(self):
        original=self.provider.installer
        def bad(root,selected,event,progress):
            original(root,selected,event,progress)
            (Path(root)/selected[-1].name/'inference.pdiparams').write_bytes(b'wrong')
        self.provider.installer=bad
        with self.assertRaises(ConfigurationError):self.install()
        self.assertEqual(self.provider.active_root(),self.old);self.assertTrue(self.provider.probe(self.event,updates=False).functional)
        self.provider.installer=original;self.case.selftest.side_effect=lambda root,event:event.set()
        with self.assertRaises(UserCancelled):self.install()
        self.event.clear();self.assertEqual(self.provider.active_root(),self.old)
        self.assertEqual(list(self.provider.base.glob('runtime-*')),[self.old]);self.assertFalse(list(self.provider.base.glob('model-install-*')))
    def test_foreign_runtime_additions_are_not_copied_into_our_ownership(self):
        (self.old/'runtime'/'foreign-document.txt').write_bytes(b'not app owned')
        plan=self.provider.prepare_families(('eslav',),self.event);self.assertEqual(plan.command[0],'install')
        self.provider.execute(plan,self.event);new=self.provider.active_root()
        self.assertNotEqual(new,self.old);self.assertFalse((new/'runtime'/'foreign-document.txt').exists())
        self.assertEqual((self.old/'runtime'/'foreign-document.txt').read_bytes(),b'not app owned')
    def test_legacy_generation_without_full_inventory_can_add_families_via_fresh_runtime(self):
        (self.old/'owned-files.json').unlink();before=(self.old/'installed.json').read_bytes()
        plan=self.provider.prepare_families(('eslav',),self.event)
        self.assertEqual(plan.command[0],'install');self.assertIn('getrennte',plan.explanation)
        self.provider.execute(plan,self.event)
        self.assertNotEqual(self.provider.active_root(),self.old)
        self.assertEqual((self.old/'installed.json').read_bytes(),before)
        self.assertFalse((self.old/'models'/'eslav_PP-OCRv5_mobile_rec').exists())
        self.assertIn('rus',self.provider.probe(self.event,updates=False).ready_languages)

    def test_dispatch_covers_requested_languages_with_one_ready_family_and_falls_back_explicitly(self):
        self.install()
        with (patch('document_search.ocr.paddle_runtime.PaddleProvider', return_value=self.provider),
              patch('document_search.ocr.paddle_checks.check_family') as check):
            engine = Paddle()
            for languages,family in [('deu+eng','latin'),('fra','latin'),('rus','eslav')]:
                cfg=Config(ocr_languages=languages)
                chain=engine.probe(cfg,self.event);self.assertTrue(chain.ready)
                self.assertEqual(dict(chain.engine_environment)['SDS_PADDLE_FAMILY'],family)
            self.assertEqual([call.args[1] for call in check.call_args_list], ['latin', 'eslav'])
            check.side_effect = ConfigurationError('Synthetischer Prüfungsfehler')
            failed = Paddle().probe(Config(ocr_languages='deu+eng'), self.event)
            self.assertFalse(failed.ready)
            self.assertIn('Sitzungsselbsttest fehlgeschlagen', failed.message)
            chain=Paddle().probe(Config(ocr_languages='deu+rus'),self.event);self.assertFalse(chain.ready)
            tess=Mock();tess.probe.return_value=OcrToolchain('ready','Synthetic Tesseract')
            abbyy=Mock();result=resolve(Config(ocr_languages='deu+rus'),self.event,engines={'paddleocr':Paddle(),'tesseract':tess,'abbyy':abbyy})
            self.assertEqual(result.engine,'tesseract');abbyy.probe.assert_not_called()
