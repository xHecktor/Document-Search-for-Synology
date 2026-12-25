"""Storage evidence and metadata-only Windows transitions, never a real NAS."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import importlib.util
import stat
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from document_search.config.settings import Config
from document_search.drive.metadata import ONLINE_ATTRIBUTES, FILE_ATTRIBUTE_PINNED, FILE_ATTRIBUTE_UNPINNED
from document_search.drive.paths import Availability, PathMapping, PathResolver, ResolvedPath, access_routes
from document_search.errors import ConfigurationError
from document_search.search.models import SearchHit
from document_search.search.service import DocumentService
from document_search.storage_status import storage_status, status_text
from document_search.downloads import DownloadStore, account_scope


class StorageStatusTests(unittest.TestCase):
    def test_proven_states_and_sources(self):
        rows = [
            (ResolvedPath(r'X:\Drive\Beispiel.pdf', True, Availability.ONLINE), 'online_cloud', 'Online only'),
            (ResolvedPath(r'X:\Drive\Beispiel.pdf', True), 'synology_pinned', 'Always available locally'),
            (ResolvedPath(r'X:\Drive\Beispiel.pdf', True, Availability.PINNED, pin_strategy='attributes_verified',file_attributes=0x80000,drive_mapping=True), 'synology_pinned', 'Always available locally'),
            (ResolvedPath(r'X:\Ablage\Beispiel.pdf', True, Availability.CACHED), 'app_cache', 'Cache'),
            (ResolvedPath('\\\\files.example.invalid\\Beispiele\\Beispiel.pdf', False, smb_verified=True), 'smb_network', 'Network share'),
        ]
        from document_search.ui.icons import thumbnail_badge, result_icon_spec
        for route, icon, text in rows:
            for source in ('universal', 'drive'):
                with self.subTest(icon=icon, source=source):
                    hit = SearchHit('Beispiel.pdf', '/shared-with-me/Beispiel.pdf', '', False, source=source)
                    self.assertEqual(storage_status(route).icon if storage_status(route) else None, icon)
                    self.assertEqual(route.label, text)
                    self.assertEqual(thumbnail_badge(hit, route), icon)
                    self.assertEqual(result_icon_spec(hit, route)[1], icon)
                    self.assertIn(text, status_text(route, detailed=True))

    def test_unknown_unavailable_and_unverified_smb_have_no_badge(self):
        for route in (None, ResolvedPath('', False), ResolvedPath(r'X:\Beispiel.pdf', True, Availability.UNAVAILABLE)):
            self.assertIsNone(storage_status(route))
        self.assertEqual(status_text(None), 'Unknown')
        self.assertNotIn('Online only', status_text(None, detailed=True))

    def test_pin_strategy_is_uniform_and_never_assumes_windows_verification(self):
        for state in (Availability.LOCAL, Availability.PINNED):
            p = ResolvedPath(r'X:\Beispiel.pdf', True, state)
            self.assertEqual(p.label, 'Always available locally')
            self.assertEqual(storage_status(p).icon, 'synology_pinned')
            fallback = replace(p, pin_strategy='local_fallback')
            self.assertEqual(storage_status(fallback).icon, 'synology_pinned')
            self.assertEqual(fallback.label, 'Always available locally')
            self.assertIn('Always available locally', status_text(fallback, detailed=True))
            self.assertTrue(p.content_available)
            self.assertEqual(access_routes(p), frozenset({'local'}))

    def resolver(self, attributes, strategy='unverified'):
        self.lstat = Mock(return_value=SimpleNamespace(st_file_attributes=attributes))
        return PathResolver((PathMapping('/Beispiele', r'X:\Drive'),), stat=self.lstat,
                            canonicalize=lambda p: p, root_probe=lambda _: True, pin_strategy=strategy)

    def test_attribute_transitions_without_content_or_network_io(self):
        resolver = self.resolver(0, 'attributes_verified')
        with patch('builtins.open', side_effect=AssertionError('No hydration')):
            for flags, state, icon in ((0, Availability.LOCAL, 'synology_pinned'),
                (FILE_ATTRIBUTE_PINNED, Availability.PINNED, 'synology_pinned'),
                (FILE_ATTRIBUTE_PINNED | FILE_ATTRIBUTE_UNPINNED, Availability.LOCAL, None),
                (FILE_ATTRIBUTE_UNPINNED, Availability.LOCAL, 'synology_pinned')):
                self.lstat.return_value.st_file_attributes = flags
                route = resolver.resolve('/Beispiele/Beispiel.pdf')
                self.assertEqual(route.availability, state)
                self.assertEqual(storage_status(route).icon if storage_status(route) else None, icon)
            for flag in (0x1000, 0x40000, 0x400000, ONLINE_ATTRIBUTES):
                self.lstat.return_value.st_file_attributes = flag | FILE_ATTRIBUTE_PINNED
                route = resolver.resolve('/Beispiele/Beispiel.pdf')
                self.assertEqual(route.availability, Availability.ONLINE)
                self.assertFalse(route.content_available)
                self.assertEqual(storage_status(route).icon, 'online_cloud')

    def test_missing_flags_and_missing_files_never_pin(self):
        resolver = self.resolver(0, 'attributes_verified')
        self.lstat.return_value = SimpleNamespace()
        self.assertEqual(resolver.resolve('/Beispiele/Beispiel.pdf').availability, Availability.LOCAL)
        self.lstat.side_effect = OSError('synthetic failure')
        self.assertIsNone(resolver.resolve('/Beispiele/Beispiel.pdf'))

    def test_strategy_validation_round_trip_and_service_resolver(self):
        for strategy in ('unverified', 'attributes_verified', 'local_fallback'):
            cfg = Config.from_settings({'storage_pin_strategy': strategy})
            self.assertEqual(Config.from_settings(cfg.to_settings()).storage_pin_strategy, strategy)
            self.assertEqual(DocumentService(cfg).resolver.pin_strategy, strategy)
        self.assertEqual(Config().storage_pin_strategy, 'unverified')
        with self.assertRaises(ConfigurationError):
            Config.from_settings({'storage_pin_strategy': 'guess'})

    def test_local_route_has_priority_over_existing_private_copy(self):
        hit = SearchHit('Beispiel.pdf', '/Beispiele/Beispiel.pdf', '', False, size=4, modified='1')
        store = Mock(scope=account_scope('https://nas.example.invalid', 'synthetic'))
        resolver = self.resolver(FILE_ATTRIBUTE_PINNED, 'attributes_verified')
        service = DocumentService(Config(dsm_url='https://nas.example.invalid', username='synthetic'),
                                  resolver=resolver, download_store=store)
        self.assertEqual(storage_status(service.route(hit)).icon, 'synology_pinned')
        store.peek.assert_not_called()

    def test_cache_isolation_rename_corruption_and_cleanup_remove_badge(self):
        event = threading.Event()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            cfg = Config(dsm_url='https://nas.example.invalid', username='synthetic')
            store = DownloadStore(root, scope=account_scope(cfg.dsm_url, cfg.username))
            hit = SearchHit('Beispiel.pdf', '/Beispiele/Beispiel.pdf', '', False, size=4, modified='1')
            service = DocumentService(cfg, resolver=PathResolver(), download_store=store)
            def load(target):
                target.write_bytes(b'data')
            path = store.fetch(hit.source, hit.share_path, hit.name, 4, '1', load, event)
            self.assertEqual(storage_status(service.route(hit)).icon, 'app_cache')
            other = DocumentService(replace(cfg, username='other-synthetic'), resolver=PathResolver(), download_store=store)
            self.assertIsNone(other.route(hit))
            self.assertIsNone(service.route(replace(hit, name='Umbenannt.pdf')))
            path.chmod(0o600); path.write_bytes(b'xxxx')
            self.assertIsNone(service.route(hit))
            # Repair and then exercise actual cleanup, not just a fabricated route.
            store.fetch(hit.source, hit.share_path, hit.name, 4, '1', load, event)
            expired = store.clock() + 31 * 86400
            store.clock = lambda: expired
            store.cleanup()
            self.assertIsNone(service.route(hit))

    def test_probe_report_contains_only_attributes_and_no_identity(self):
        source = Path(__file__).resolve().parents[1] / 'scripts' / 'probe_drive_storage.py'
        spec = importlib.util.spec_from_file_location('storage_probe', source)
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        samples = []
        for phase, flags in (('online_only', 0x1000), ('locally_available', 0), ('pinned', FILE_ATTRIBUTE_PINNED)):
            report = module.record(r'X:\Private\Never-export.pdf', phase,
                lstat=lambda p: SimpleNamespace(st_file_attributes=flags, st_reparse_tag=0, st_mode=stat.S_IFREG))
            self.assertNotIn('Private', str(report))
            self.assertNotIn('Never-export', str(report))
            samples.append(report)
        self.assertTrue(module.evaluate(samples)['attributes_distinguishable'])
        samples[-1]['pinned_local_by_attributes'] = False
        self.assertFalse(module.evaluate(samples)['attributes_distinguishable'])
