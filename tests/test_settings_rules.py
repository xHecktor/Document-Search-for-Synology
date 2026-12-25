"""What the settings file and the saved searches accept, reject and convert when they are read."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from document_search.config import settings as settings_module
from document_search.config.saved_searches import SavedSearches
from document_search.config.settings import Config, SettingsStore
from document_search.errors import ConfigurationError
from document_search.search.filters import Filters
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters

NAS = dict(dsm_url='https://nas.example:5001', username='example')
SECOND = dict(dsm_url='https://second.example:5001', username='example')


def message(call, *arguments):
    try:
        call(*arguments)
    except ConfigurationError as error:
        return str(error)
    return None


class RejectedSettingsTests(unittest.TestCase):
    # In the order in which they are checked: with two faults the first one is reported.
    FAULTS = (
        (dict(schema_version=3), 'The setting schema_version must be between 1 and 2.'),
        (dict(dsm_url=1), 'The setting dsm_url must contain text.'),
        (dict(username=1), 'The setting username must contain text.'),
        (dict(default_mode='other'), 'The default search mode is invalid.'),
        (dict(result_view='other'), 'Invalid display setting.'),
        (dict(download_directory='relative'), 'The download folder must be an absolute path.'),
        (dict(doubleclick_browser='other'), 'The setting doubleclick_browser must be true or false.'),
        (dict(doubleclick_action='other'), 'Invalid double-click action.'),
        (dict(download_destination='other'), 'Invalid download destination.'),
        (dict(external_ocr_directory='relative'), 'The exchange folder must be an absolute path.'),
        (dict(ocr_languages='d'), 'Give OCR languages as language codes, for example deu+eng.'),
        (dict(disabled_thesauri='fr'), 'Invalid language selection for LibreOffice thesauri.'),
        (dict(disabled_translations=['de']), 'Invalid selection of WikDict language pairs.'),
        (dict(document_languages='de'), 'Invalid selection of the languages of your documents.'),
        (dict(photos_show_tags='other'), 'The setting photos_show_tags must be true or false.'),
        (dict(photos_infer_share=49), 'The setting photos_infer_share must be between 50 and 100.'),
        (dict(drive_web_access='other'), 'Invalid access route for the NAS application.'),
        (dict(page_size=0), 'The setting page_size must be between 1 and 100.'),
    )

    def test_each_fault_has_its_message(self):
        for values, expected in self.FAULTS:
            with self.subTest(values):
                self.assertEqual(message(Config.from_settings, values), expected)

    def test_the_first_fault_is_reported(self):
        for (first, expected), (second, _) in zip(self.FAULTS, self.FAULTS[1:]):
            with self.subTest(first=first, second=second):
                self.assertEqual(message(Config.from_settings, {**second, **first}), expected)

    def test_more_values_that_are_rejected(self):
        for values, expected in (
            ([], 'The application settings are invalid.'),
            (dict(username='x' * 513), 'The DSM user name is too long.'),
            (dict(download_destination='folder'), 'First choose a fixed download folder.'),
            (dict(disabled_thesauri=['FR']), 'Invalid language selection for LibreOffice thesauri.'),
            (dict(disabled_translations=['fr-ca']), 'Invalid selection of WikDict language pairs.'),
            (dict(ocr_languages='deu+'), 'Give OCR languages as language codes, for example deu+eng.'),
        ):
            with self.subTest(values):
                self.assertEqual(message(Config.from_settings, values), expected)
        self.assertEqual(message(Config._from_flat, []), 'The application settings are invalid.')

    def test_faults_of_the_account_list(self):
        account = Config.from_settings(NAS).account_id
        missing = 'The main account or the active NAS account is missing.'
        for values, expected in (
            (dict(accounts={}), 'The NAS accounts must be saved as a list.'),
            (dict(accounts=['x']), 'The NAS accounts must be saved as a list.'),
            (dict(accounts=[NAS, NAS], main_account_id=account), 'A NAS account is set up more than once.'),
            (dict(accounts=[NAS]), missing),
            (dict(accounts=[NAS], main_account_id=account, active_account_id='0' * 64), missing),
            (dict(main_account_id=account), missing),
        ):
            with self.subTest(values):
                self.assertEqual(message(Config.from_settings, values), expected)


class AcceptedSettingsTests(unittest.TestCase):
    def test_older_values_are_converted(self):
        for values, field, expected in (
            (dict(doubleclick_browser=True), 'doubleclick_action', 'browser'),
            (dict(doubleclick_browser=True, doubleclick_action='open'), 'doubleclick_action', 'open'),
            ({}, 'download_destination', 'windows'),
            (dict(download_directory=r'C:\Users\example'), 'download_destination', 'folder'),
            (dict(ocr_engine='abbyy'), 'ocr_engine', 'auto'),
            (dict(ocr_default_mode='mixed'), 'ocr_default_mode', 'auto'),
            (dict(ocr_default_mode='redo'), 'ocr_default_mode', 'redo'),
            (dict(photos_map_provider='other'), 'photos_map_provider', 'osm'),
            (dict(photos_map_provider='google'), 'photos_map_provider', 'google'),
            ({}, 'drive_web_access', 'dsm'),
            (dict(drive_web_url='https://nas.example/drive'), 'drive_web_access', 'alias'),
            (dict(disabled_thesauri=['fr', 'en-us', 'fr']), 'disabled_thesauri', ('fr', 'en-us')),
            (dict(disabled_translations=['fr', 'fr']), 'disabled_translations', ('fr',)),
            (dict(preload_results=False), 'load_step', 1000),
        ):
            with self.subTest(values):
                self.assertEqual(getattr(Config.from_settings(values), field), expected)

    def test_no_settings_are_the_defaults(self):
        self.assertEqual(Config.from_settings(None), Config.from_settings({}))
        self.assertEqual(Config._from_flat(None), Config._from_flat({}))

    def test_confirmed_addresses_of_the_active_account_move_to_it(self):
        account = Config.from_settings(NAS).account_id
        names = dict(servers=['nas.example'], not_this_nas=['other.example'])
        config = Config.from_settings(dict(NAS, accounts=[NAS], main_account_id=account, network_shares=names))
        self.assertEqual(config.accounts[0].network_servers, ('nas.example',))
        self.assertEqual(config.accounts[0].network_not_this_nas, ('other.example',))
        kept = dict(NAS, network_shares=dict(servers=['kept.example'], not_this_nas=[]))
        config = Config.from_settings(dict(accounts=[kept], main_account_id=account))
        self.assertEqual(config.accounts[0].network_servers, ('kept.example',))


class SettingsFileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.path = self.folder / 'settings.json'
        self.store = SettingsStore(self.path)

    def write(self, values):
        self.path.write_text(json.dumps(values), encoding='utf-8')
        return self.path.read_bytes()

    def names(self):
        return sorted(item.name for item in self.folder.iterdir())

    def accounts(self, *disabled):
        rows = [dict(NAS, account_disabled=0 in disabled), dict(SECOND, account_disabled=1 in disabled)]
        ids = [Config.from_settings(row).account_id for row in rows]
        return dict(schema_version=2, accounts=rows, main_account_id=ids[0], active_account_id=ids[1]), ids

    def test_the_main_account_is_active_after_reading_unless_it_is_switched_off(self):
        for disabled, active in (((), 0), ((0,), 1), ((0, 1), 0)):
            with self.subTest(disabled):
                values, ids = self.accounts(*disabled)
                raw = self.write(values)
                config = self.store.load()
                self.assertEqual(config.active_account_id, ids[active])
                self.assertEqual(config.main_account_id, ids[0])
                self.assertEqual(self.path.read_bytes(), raw)

    def test_first_version_keeps_one_copy_of_the_original(self):
        raw = self.write({})
        self.store.load()
        self.write(dict(page_size=30))
        self.store.load()
        self.assertEqual((self.folder / 'settings.json.v040.bak').read_bytes(), raw)
        self.assertEqual(self.names(), ['settings.json', 'settings.json.v040.bak'])

    def test_one_account_without_a_list_gets_its_own_folder(self):
        self.write(dict(NAS, schema_version=2))
        (self.folder / 'search-history.json').write_text('[]', encoding='utf-8')
        config = self.store.load()
        saved = json.loads(self.path.read_text(encoding='utf-8'))
        self.assertEqual(saved['main_account_id'], config.account_id)
        self.assertEqual([row['dsm_url'] for row in saved['accounts']], [NAS['dsm_url']])
        self.assertEqual(self.names(), ['.locks', 'accounts', 'settings.json'])
        self.assertTrue((self.folder / 'accounts' / config.account_id / 'search-history.json').exists())

    def test_unreadable_files_have_one_message(self):
        for raw in (b'{', b'\xff', b'[]'):
            with self.subTest(raw):
                self.path.write_bytes(raw)
                expected = ('The application settings are invalid.' if raw == b'[]'
                            else 'The local settings file cannot be read.')
                self.assertEqual(message(self.store.load), expected)
                self.assertEqual(self.names(), ['settings.json'])

    def load_on_windows(self, resolve):
        windows = SimpleNamespace(**{**vars(os), 'name': 'nt'})
        with patch.object(settings_module, 'os', windows), \
                patch('document_search.drive.windows_shares.WindowsShares', lambda: SimpleNamespace(resolve=resolve)):
            return self.store.load()

    def test_drive_letters_of_shares_become_network_paths_on_windows(self):
        values, _ = self.accounts()
        mapping = dict(share_prefix='/example', windows_root='W:\\')
        values['accounts'][0]['smb_mappings'] = [mapping]
        raw = self.write(values)
        config = self.load_on_windows(lambda path: '')
        self.assertEqual([item.windows_root for item in config.smb_mappings], ['W:\\'])
        self.assertEqual(self.names(), ['settings.json'])
        config = self.load_on_windows(lambda path: r'\\nas.example\example')
        self.assertEqual([item.windows_root for item in config.smb_mappings], [r'\\nas.example\example'])
        self.assertEqual((self.folder / 'settings.json.v03910.bak').read_bytes(), raw)
        self.assertEqual(self.names(), ['settings.json', 'settings.json.v03910.bak'])
        self.assertEqual(self.store.load().smb_mappings, config.smb_mappings)

    def test_a_failed_save_leaves_the_file_and_no_temporary_one(self):
        raw = self.write(dict(schema_version=2))
        with patch('os.replace', side_effect=PermissionError), self.assertRaises(PermissionError):
            self.store.save(Config())
        self.assertEqual(self.path.read_bytes(), raw)
        self.assertEqual(self.names(), ['settings.json'])


class SavedSearchFileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'saved-searches.json'
        self.store = SavedSearches(self.path)
        self.old = dict(keyword='invoice', mode='all', filters=Filters().to_dict())
        self.new = json.loads(json.dumps(dict(schema=2, nas_query=NasQuery(text='invoice').to_dict(),
                                              result_filters=ResultFilters().to_dict(save=True))))

    def rejected(self, values):
        raw = values if isinstance(values, bytes) else json.dumps(values).encode()
        self.path.write_bytes(raw)
        self.assertEqual(message(self.store.load), 'Saved searches cannot be read.')
        self.assertEqual(self.path.read_bytes(), raw)

    def accepted(self, values):
        self.path.write_text(json.dumps(values), encoding='utf-8')
        return self.store.load()

    def test_faults_of_the_file(self):
        for values in (b'\xff', b'{', b'[]', b' ' * 512001 + b'{}', b' ' * 1536001 + b'{}',
                       dict(expression_version=99, searches={}), dict(expression_version=1),
                       dict(expression_version=1, searches=[]), dict(expression_version=1, searches={}, other=1),
                       {str(number): self.old for number in range(101)},
                       {'': self.old}, {'x' * 101: self.old}, {'Example': []}):
            with self.subTest(str(values)[:60]):
                self.rejected(values)
        self.assertEqual(self.accepted(dict(expression_version=1, searches={})), {})

    def test_faults_of_an_older_entry(self):
        for change in (dict(other=1), dict(keyword=1), dict(keyword='x' * 1025), dict(mode='other'),
                       dict(keyword=' '), dict(filters=[]), dict(legacy_text=1)):
            with self.subTest(change):
                self.rejected({'Example': {**self.old, **change}})
        self.rejected({'Example': dict(keyword='invoice', mode='all')})
        only_filter = dict(self.old, keyword='', filters=Filters(extensions='pdf').to_dict())
        self.rejected({'Example': only_filter})  # a file type alone is no condition for the NAS
        author = dict(field='SYNOMDAuthors', operator='contains', value='example', end='')
        condition = dict(only_filter, filters=json.loads(json.dumps(Filters(extra_criteria=(author,)).to_dict())))
        self.assertEqual(self.accepted({'Example': condition}), {'Example': condition})

    def test_faults_of_a_newer_entry(self):
        used = dict(last_used_at='', hit_count=None)
        for change in (dict(other=1), dict(nas_query=NasQuery().to_dict()), dict(result_filters=[]),
                       dict(options={}), dict(options=[]), dict(options=dict(include_drive_shared=1)),
                       dict(metadata=[]), dict(metadata={}), dict(metadata=dict(used, other=1)),
                       dict(metadata=dict(used, last_used_at=1)), dict(metadata=dict(used, last_used_at='x' * 51)),
                       dict(metadata=dict(used, hit_count=-1)), dict(metadata=dict(used, hit_count=True))):
            with self.subTest(change):
                self.rejected({'Example': {**self.new, **change}})
        self.rejected({'Example': dict(schema=2, nas_query=self.new['nas_query'])})
        complete = dict(self.new, options=dict(include_drive_shared=True),
                        metadata=dict(used, hit_count=0, used_count=2))
        self.assertEqual(self.accepted(dict(expression_version=1, searches={'Example': complete})), {'Example': complete})

    def test_a_change_during_the_conversion_is_not_overwritten(self):
        self.path.write_text(json.dumps({'Example': dict(self.old, keyword='invoice AND contract',
                                                         filters=Filters(syntax='boolean').to_dict())}), encoding='utf-8')
        read, answers = Path.read_bytes, []

        def changing(path):
            answers.append(read(path) + b' ' * len(answers))
            return answers[-1]
        with patch('document_search.config.saved_searches.migrate_query',
                   lambda query: dict(query, text='converted', legacy_text=query['text'])), \
                patch.object(Path, 'read_bytes', changing):
            self.assertEqual(message(self.store.load), 'Saved searches cannot be read.')
        self.assertEqual(len(answers), 2)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])


if __name__ == '__main__':
    unittest.main()
