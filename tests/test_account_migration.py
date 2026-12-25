import unittest
from pathlib import Path

from document_search.auth.credentials import CredentialVault, legacy_namespace
from document_search.errors import CredentialError
from document_search.testlauf import load_plan
from document_search.testlauf_0440 import account_bindings_step, account_data_step, account_routes_step, account_sessions_step
from tests.fakes import MemoryStore


class AccountMigrationTests(unittest.TestCase):
    def test_generated_accounts_and_legacy_data(self):
        path = Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0440-auftrag-42.json'
        self.assertEqual(load_plan(path)['schritte'][0]['aktion'], 'konten_bestand')
        self.assertEqual(account_data_step()['uebernommene_dateien'], 2)

    def test_session_failure_stops_recovery_and_nas_limit_is_shared(self):
        result = account_sessions_step()
        self.assertEqual(result['anmeldeversuche'], 1)
        self.assertEqual(result['gleichzeitige_anfragen'], 4)

    def test_generated_drive_tasks_and_smb_metadata(self):
        result = account_bindings_step()
        self.assertEqual(result['drive_aufgaben'], 2)
        self.assertEqual(result['smb_ziele'], 2)

    def test_routes_prefer_drive_then_smb_then_https(self):
        result = account_routes_step()
        self.assertEqual(result['gepruefte_wege'], 3)
        self.assertTrue(result['ocr_kontobindung_fortgesetzt'])
        self.assertEqual(result['ocr_zielpruefungen'], 1)

    def test_parallel_account_paging_merge_and_filter(self):
        from document_search.testlauf_0440 import account_search_step

        result = account_search_step()
        self.assertEqual(result['nativ_gemeldet'], 4)
        self.assertEqual(result['eindeutige_dateien'], 3)
        self.assertEqual(result['zusammengefuehrt'], 2)

    def test_secondary_account_report_does_not_publish_private_values(self):
        from document_search.testlauf_0440 import account_report_step

        self.assertEqual(account_report_step()['geschwaerzte_werte'], 3)

    def test_ocr_permission_denial_precedes_creating_a_destination(self):
        from tempfile import TemporaryDirectory
        from threading import Event

        from document_search.config.settings import Config
        from document_search.errors import ConfigurationError
        from document_search.ocr.placement import publish_result

        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'output.pdf'
            output.write_bytes(b'%PDF-1.7\nsynthetic fixture\n')
            config = Config(ocr_placement='subfolder', ocr_subfolder='OCR')
            checked = []

            def deny(target):
                checked.append(target)
                raise ConfigurationError('Synthetic write denial')

            with self.assertRaisesRegex(ConfigurationError, 'Synthetic write denial'):
                publish_result(output, root / 'source.pdf', config, 1024, Event(), authorize_write=deny)
            self.assertEqual(checked, [root / 'OCR'])
            self.assertFalse((root / 'OCR').exists())

    def test_browser_launch_lines_use_the_configured_account_and_profile(self):
        from document_search.testlauf_0440 import account_browser_step

        result = account_browser_step()
        self.assertEqual(set(result['browser_aufrufe']), {'chrome', 'edge', 'firefox'})
        self.assertTrue(result['ersatzhinweis'])

    def test_browser_registry_and_firefox_alias_selection(self):
        from contextlib import nullcontext
        from types import SimpleNamespace

        from document_search.drive.browser_profiles import CLIENTS, installed_browsers

        commands = {
            (1, CLIENTS + r'\Chrome\shell\open\command'): r'"C:\Browser Folder\chrome.exe" --synthetic',
            (2, CLIENTS + r'\Edge\shell\open\command'): r'C:\Edge\msedge.exe %1',
            (2, CLIENTS + r'\IE\shell\open\command'): r'C:\IE\iexplore.exe',
        }
        clients = {1: ['Chrome'], 2: ['Edge', 'IE']}

        def open_key(hive, path):
            if path == CLIENTS:
                return nullcontext(clients[hive])
            if (hive, path) in commands:
                return nullcontext(commands[hive, path])
            raise FileNotFoundError(path)

        registry = SimpleNamespace(HKEY_CURRENT_USER=1, HKEY_LOCAL_MACHINE=2, OpenKey=open_key,
                                   EnumKey=lambda root, index: root[index], QueryInfoKey=lambda root: (len(root),),
                                   QueryValueEx=lambda key, name: (key, 0))
        found = installed_browsers(registry, local_data='C:/Synthetic', exists=lambda _: True)
        self.assertEqual(found['chrome'], r'C:\Browser Folder\chrome.exe')
        self.assertEqual(found['edge'], r'C:\Edge\msedge.exe')
        self.assertIn('WindowsApps', found['firefox'])
        self.assertEqual(set(found), {'chrome', 'edge', 'firefox'})

    def test_failed_verification_keeps_old_credential(self):
        class FailedWrite(MemoryStore):
            def write(self, target, value):
                if target == legacy:
                    super().write(target, value)

        nas, user = 'https://nas.example.invalid', 'synthetic'
        legacy = legacy_namespace(nas, user) + '/password'
        store = FailedWrite()
        store.write(legacy, 'synthetic-value')
        vault = CredentialVault(store, nas, user)
        with self.assertRaises(CredentialError):
            vault.migrate_legacy()
        self.assertEqual(store.read(legacy), 'synthetic-value')


class AccountWindowTests(unittest.TestCase):
    def test_switch_uses_other_service_without_cancelling_transfers(self):
        from dataclasses import replace
        from unittest.mock import patch

        from document_search.config.accounts import Account
        from document_search.config.settings import Config
        from document_search.search.service import DocumentService
        from tests.main_parts_fixture import composition

        window = composition(self)
        config = Config(dsm_url='https://synthetic.example.invalid', username='first').with_account_settings()
        second = Account.from_config(replace(config, username='second'), color='gruen')
        config = replace(config, accounts=(*config.accounts, second))
        service = DocumentService(config, store=MemoryStore())
        window.config, window.service = config, service
        window._runtime.service_factory = lambda selected: DocumentService(selected, store=MemoryStore())
        window.account_controls.refresh()
        path = window.search_history.path

        with patch.object(window.transfers, 'cancel') as cancel:
            self.assertTrue(window.account_controls.switch(second.id))
            self.assertEqual(window.service.account_id, second.id)
            self.assertNotEqual(window.search_history.path, path)
            self.assertEqual(window.account_controls.button.account, second.color)
            self.assertTrue(window.account_controls.switch(config.account_id))
            self.assertIs(window.service, service)
            cancel.assert_not_called()


    def test_removing_browser_profiles_preserves_unowned_profiles(self):
        from tempfile import TemporaryDirectory

        from document_search.drive.browser_profiles import delete_profiles

        with TemporaryDirectory() as directory:
            root = Path(directory)
            identifier = 'a' * 64
            owned = root / identifier / 'firefox'
            unowned = root / identifier / 'edge'
            owned.mkdir(parents=True)
            unowned.mkdir()
            (owned / '.sds-profile').touch()
            (unowned / 'preserve.txt').touch()
            delete_profiles(root, identifier)
            self.assertFalse(owned.exists())
            self.assertTrue((unowned / 'preserve.txt').exists())
