"""Rules for the OCR models: overview, download, repair, and additions to the PaddleOCR runtime."""
from dataclasses import replace
import hashlib
import io
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from document_search.config.settings import Config
from document_search.errors import ConfigurationError, UserCancelled
from document_search.external_tools import ToolInfo, ToolPlan
from document_search.ocr import tessdata, tool_models
from document_search.ocr.model_inventory import paddle_inventory, tesseract_inventory
from document_search.ocr.paddle_families import DETECTOR, FAMILIES, ORIENTATION
from document_search.ocr.paddle_runtime import json_read
from tests import test_paddle_runtime_278 as runtime
from tests.test_paddle_models_278 import DATA, specs

MODEL = b'synthetic model'


def catalog(*codes, size=len(MODEL)):
    checksum = hashlib.sha1(f'blob {len(MODEL)}\0'.encode() + MODEL).hexdigest()
    return {code: {'name': code, 'size': size, 'git_sha1': checksum} for code in codes}


class LanguageModelTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.own = self.root / 'own'
        self.event = threading.Event()
        for target in (tool_models, tessdata):
            changed = patch.object(target, 'model_directory', return_value=self.own)
            changed.start()
            self.addCleanup(changed.stop)

    def install(self, *codes, data=MODEL, offered=None, **options):
        opener = Mock(open=lambda request, timeout: io.BytesIO(data))
        with patch('document_search.ocr.languages.tesseract_catalog', return_value=offered or catalog('fra', 'ita')):
            return tool_models.install_models(self.event, opener=opener, languages=codes, **options)

    def refused(self, *codes, **options):
        with self.assertRaises(ConfigurationError) as caught:
            self.install(*codes, **options)
        self.assertEqual(list(self.own.glob('*.part')), [])
        return str(caught.exception)

    def test_unknown_and_too_large_languages_are_refused(self):
        self.assertIn('No confirmed', self.refused('xyz'))
        self.assertIn('absolute download limit', self.refused('fra', offered=catalog('fra', size=tool_models.MAX_MODEL + 1)))

    def test_wrong_downloads_are_not_kept(self):
        self.assertIn('exceeds the bound size', self.refused('fra', data=MODEL + b'x'))
        self.assertIn('checksum', self.refused('fra', data=MODEL[:-1]))
        self.assertIn('checksum', self.refused('fra', data=MODEL[::-1]))
        self.assertFalse((self.own / 'fra.traineddata').exists())

    def test_repair_replaces_only_a_model_with_an_origin_record(self):
        self.install('fra')
        model = self.own / 'fra.traineddata'
        model.write_bytes(b'damaged')
        self.assertIn('without a confirmed repair', self.refused('fra'))
        self.install('fra', repair=True)
        self.assertEqual(model.read_bytes(), MODEL)
        model.write_bytes(b'damaged')
        (self.own / 'model-origins.json').unlink()
        self.assertIn('origin record is missing', self.refused('fra', repair=True))
        self.assertEqual(model.read_bytes(), b'damaged')

    def test_a_changed_output_configuration_stays(self):
        self.install('fra')
        config = self.own / 'configs' / 'hocr'
        self.assertEqual(config.read_bytes(), b'tessedit_create_hocr 1\n')
        config.write_bytes(b'own')
        self.assertIn('stays unchanged', self.refused('fra'))
        self.assertEqual(config.read_bytes(), b'own')

    def test_cancelling_leaves_no_partial_file(self):
        with self.assertRaises(UserCancelled):
            self.install('fra', progress=lambda text: self.event.set())
        self.assertEqual([path.name for path in self.own.iterdir()], [])

    def rows(self, provider, **info):
        with patch('document_search.ocr.model_inventory.tesseract_catalog', return_value=catalog('fra', 'ita')), \
                patch('document_search.ocr.languages.tesseract_catalog', return_value=catalog('fra', 'ita')):
            rows = tesseract_inventory(provider, ToolInfo('tesseract', True, **info), self.event)
        return {row.code: row for row in rows}

    def test_system_languages_missing_in_the_own_folder_can_be_adopted(self):
        system = self.root / 'system'
        self.own.mkdir()
        system.mkdir()
        (system / 'ita.traineddata').write_bytes(MODEL)
        listed = f'List of available languages in "{system}" (1):\nita'
        provider = SimpleNamespace(config=Config(ocr_tessdata=str(self.own)), locate=lambda *args: 'program',
                                   call=Mock(return_value=(0, listed)))
        self.assertTrue(self.rows(provider)['ita'].system_missing)
        self.assertEqual(self.rows(provider)['ita'].action_key, 'adopt')
        provider.call.return_value = 1, ''
        self.assertFalse(self.rows(provider)['ita'].present)

    def test_a_changed_own_model_is_an_error_that_can_be_repaired(self):
        self.install('fra')
        provider = SimpleNamespace(config=Config(ocr_tessdata=str(self.own)))
        self.assertEqual(self.rows(provider)['fra'].action_key, 'setup')
        (self.own / 'fra.traineddata').write_bytes(b'damaged')
        row = self.rows(provider, languages=('fra',), functional=True, ready_languages=('fra',))['fra']
        self.assertEqual((row.action_key, row.ready, row.managed), ('repair', False, True))
        self.assertIn('differs from the bound source', row.error)

    def test_a_folder_with_too_many_entries_is_not_read_further(self):
        provider = SimpleNamespace(config=Config(ocr_tessdata=str(self.root)))
        (self.root / 'entry').touch()
        entries = [self.root / 'entry'] * 4097
        with patch.object(Path, 'iterdir', return_value=iter(entries)), self.assertRaises(ConfigurationError):
            self.rows(provider)


class PaddleAdditionTests(unittest.TestCase):
    def setUp(self):
        self.case = runtime.RuntimeTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.provider, self.event = self.case.provider, self.case.event
        self.provider.execute(self.case.plan(), self.event)
        self.root = self.provider.active_root()
        self.present = specs()
        self.new = replace(self.present[0], name=FAMILIES['eslav'].model)
        self.orientation = replace(self.present[0], name=ORIENTATION)

    def add(self, *wanted, root=None):
        plan = ToolPlan(ToolInfo('paddleocr'), ('families', str(root or self.root)), Config(), payload=wanted)
        return self.provider.execute(plan, self.event)

    def refused(self, *wanted, **options):
        receipt = (self.root / 'installed.json').read_bytes()
        with self.assertRaises(ConfigurationError) as caught:
            self.add(*wanted, **options)
        self.assertEqual((self.root / 'installed.json').read_bytes(), receipt)
        self.assertEqual(list(self.provider.base.glob('model-install-*')), [])
        return str(caught.exception)

    def test_an_added_family_is_proved_and_owned(self):
        self.assertTrue(self.add(*self.present, self.new, self.orientation).functional)
        receipt = json_read(self.root / 'installed.json')
        self.assertEqual(set(receipt['families']), {'latin', 'eslav'})
        self.assertTrue(receipt['orientation']['ready'])
        owned = json_read(self.root / 'owned-files.json')['files']
        self.assertIn(f'models/{self.new.name}/inference.yml', owned)

    def test_a_changed_state_is_refused(self):
        self.assertIn('runtime changed', self.refused(*self.present, root=self.root.parent))
        self.assertIn('inventory changed', self.refused(self.present[0], self.new))
        changed = replace(self.present[1], revision='b' * 40)
        self.assertIn('inventory changed', self.refused(self.present[0], changed))

    def test_missing_space_is_refused(self):
        with patch('document_search.ocr.paddle_family_install.shutil.disk_usage', return_value=Mock(free=0)):
            self.assertIn('free space', self.refused(*self.present, self.new))

    def test_a_failed_check_removes_only_the_new_models(self):
        self.case.selftest.side_effect = ConfigurationError('Synthetic failure')
        self.assertEqual(self.refused(*self.present, self.new), 'Synthetic failure')
        self.assertEqual({path.name for path in (self.root / 'models').iterdir()}, {spec.name for spec in self.present})

    def test_a_new_model_with_foreign_files_is_not_removed(self):
        folder = self.root / 'models' / self.new.name

        def fail(root, event):
            (folder / 'note.txt').write_bytes(b'foreign')
            raise ConfigurationError('Synthetic failure')
        self.case.selftest.side_effect = fail
        self.refused(*self.present, self.new)
        self.assertEqual((folder / 'inference.yml').read_bytes(), DATA)
        self.assertTrue((folder / 'note.txt').exists())

    def test_the_overview_marks_a_damaged_package(self):
        rows = [row for row in paddle_inventory(self.provider, None, self.event) if row.family == 'latin']
        self.assertTrue(all(row.ready and row.managed and row.version == 'a' * 40 for row in rows))
        (self.root / 'models' / DETECTOR / 'inference.yml').write_bytes(b'damaged')
        rows = [row for row in paddle_inventory(self.provider, None, self.event) if row.family == 'latin']
        self.assertTrue(all(row.error == 'Model package not confirmed' and not row.ready for row in rows))

    def test_an_expired_proof_can_be_renewed(self):
        plan = ToolPlan(ToolInfo('paddleocr'), ('selftest',), Config(), payload=self.root)
        self.case.selftest.side_effect = ConfigurationError('Synthetic failure')
        with self.assertRaises(ConfigurationError):
            self.provider.execute(plan, self.event)
        self.assertFalse(self.provider.probe(self.event, updates=False).functional)
        self.assertTrue(self.root.is_dir())
        self.case.selftest.side_effect = None
        self.assertTrue(self.provider.execute(plan, self.event).functional)


if __name__ == '__main__':
    unittest.main()
