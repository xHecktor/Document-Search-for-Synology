"""Stores of version 0.47.0 with German names: read once, kept without loss, saved with the current names."""
import hashlib
import json
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import patch

from document_search import diagnostics
from document_search.api_diagnostics.reports import load_report, new_report
from document_search.api_diagnostics.store import DiagnosticStore
from document_search.config.legacy_names import DOWNLOAD_MARKERS, OCR_TIMES_FILE, STORAGE_SNAPSHOT_FILE
from document_search.downloads import MARKER, DownloadStore
from document_search.storage_diagnostics import storage_snapshot, write_storage_snapshot

OLD_MARKER = DOWNLOAD_MARKERS[0]
PAYLOAD = b'synthetic payload'


def files(root):
    return sorted(path.relative_to(root).as_posix() for path in Path(root).rglob('*') if path.is_file())


class StoreTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def old_download(self, scope, *, short=False):
        """An entry as 0.47.0 writes it: pointer and version manifest, or the older folder with 16 characters."""
        source, identity, name = 'drive', 'drive:synthetic-old' if short else 'drive:synthetic', 'Example.pdf'
        entry = dict(source=source, identity=identity, name=name, nas_name=name, nas_size=len(PAYLOAD), modified='17',
                     loaded=time.time(), scope=scope, nas_folder='/example', size=len(PAYLOAD),
                     sha256=hashlib.sha256(PAYLOAD).hexdigest())
        if short:
            folder = location = self.root / DownloadStore.legacy_key(source, identity)
        else:
            entry.update(generation='v-' + '1a' * 8, pending=False, last_used=entry['loaded'])
            text = json.dumps([2, scope, source, identity], ensure_ascii=False, separators=(',', ':'))
            folder = self.root / hashlib.sha256(text.encode()).hexdigest()[:32]
            location = folder / entry['generation']
        location.mkdir(parents=True)
        (location / name).write_bytes(PAYLOAD)
        for target in {folder, location}:
            (target / OLD_MARKER).write_text(json.dumps(entry, ensure_ascii=False), encoding='utf-8')
        return entry, location / name

    def test_download_store_keeps_copies(self):
        entry, copy = self.old_download('synthetic-scope')
        old_entry, old_copy = self.old_download('synthetic-scope', short=True)
        for _ in range(2):  # the second start reads the current names
            store = DownloadStore(self.root, scope='synthetic-scope')
            self.assertEqual(store.cached('drive', entry['identity'], size=len(PAYLOAD), modified='17', name='Example.pdf'), copy)
            rows = {row['identity']: row for row in store.entries()}
            self.assertEqual(set(rows), {entry['identity'], old_entry['identity']})
            self.assertEqual({key: rows[entry['identity']][key] for key in entry}, entry)
            self.assertEqual({key: rows[old_entry['identity']][key] for key in old_entry}, old_entry)
            self.assertEqual((copy.read_bytes(), old_copy.read_bytes()), (PAYLOAD, PAYLOAD))
            self.assertFalse(any(name.endswith(OLD_MARKER) for name in files(self.root)))
            self.assertEqual(sum(name.endswith(MARKER) for name in files(self.root)), 3)

    def test_download_store_loads_nothing_again(self):
        entry, copy = self.old_download('synthetic-scope')

        def loader(_target):
            raise AssertionError('The copy must not be loaded again.')

        store = DownloadStore(self.root, scope='synthetic-scope')
        self.assertEqual(store.fetch('drive', entry['identity'], 'Example.pdf', len(PAYLOAD), '17', loader, Event()), copy)
        self.assertTrue(store.remove(copy.parents[1].name))
        self.assertFalse(copy.parents[1].exists())

    def test_download_store_leaves_entries_of_other_accounts(self):
        _entry, copy = self.old_download('other-scope')
        DownloadStore(self.root, scope='synthetic-scope')
        self.assertEqual(copy.read_bytes(), PAYLOAD)
        self.assertIsNotNone(DownloadStore(self.root, scope='other-scope').entries())
        self.assertEqual(len(DownloadStore(self.root, scope='other-scope').entries()), 1)

    def test_ocr_times(self):
        from document_search.ocr import timing

        values = {'tesseract:ocr': {'seconds': 4.25, 'runs': 3}, 'ocr': {'seconds': 4.5, 'runs': 5}}
        (self.root / OCR_TIMES_FILE).write_text(json.dumps(values), encoding='utf-8')
        with patch('document_search.data_paths.data_root', return_value=self.root):
            for _ in range(2):
                self.assertEqual(timing.per_page('tesseract'), (4.25, True))
                self.assertEqual(json.loads(timing.path().read_text(encoding='utf-8')), values)
                self.assertEqual(files(self.root), ['ocr-times.json'])
            timing.record('tesseract', 'ocr', 1, 4.25, 1)
            self.assertEqual(json.loads(timing.path().read_text(encoding='utf-8'))['tesseract:ocr'], {'seconds': 4.25, 'runs': 4})

    def test_storage_snapshot_replaces_the_old_file(self):
        (self.root / STORAGE_SNAPSHOT_FILE).write_text('{"umfang": "x", "geprueft": 0}', encoding='utf-8')
        self.assertTrue(write_storage_snapshot(self.root, storage_snapshot([])))
        self.assertEqual(files(self.root), ['storage-status.json'])
        value = json.loads((self.root / 'storage-status.json').read_text(encoding='utf-8'))
        self.assertEqual((value['checked'], value['undetermined'], value['samples']), (0, 0, []))

    def old_run(self):
        row = dict(field='SYNOMDTitle', operator='exact', status='Bestätigt', native_syntax='Nicht bestätigt',
                   positive=dict(passed=True, note='[entfernt]'))
        return dict(id='ab' * 16, timestamp=time.time(), dsm_version='unbekannt', package_version='1.5.1',
                    filter_validation=dict(rows=[row, dict(row, status='Widersprüchlich'), dict(row, status='Nicht überprüfbar')],
                                           summary={'Bestätigt': 1, 'Widersprüchlich': 1, 'Nicht überprüfbar': 1}),
                    nas_check=dict(lights=dict(connection='grün', filters='gelb', search='rot', photos='grau')))

    def test_diagnostic_runs(self):
        path = self.root / 'diagnostics.sqlite'
        DiagnosticStore(path)
        old = self.old_run()
        database = sqlite3.connect(path)
        database.execute("DELETE FROM local_settings WHERE key='values'")
        columns = [row[1] for row in database.execute('PRAGMA table_info(runs)')]
        values = dict(id=old['id'], timestamp=old['timestamp'], report=json.dumps(old, ensure_ascii=False))
        database.execute(f"INSERT INTO runs ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})",
                         [values.get(name) for name in columns])
        database.commit()
        database.close()
        for _ in range(2):
            run, = DiagnosticStore(path).history()
            rows = run['filter_validation']['rows']
            self.assertEqual([row['status'] for row in rows], ['confirmed', 'contradicted', 'not_verifiable'])
            self.assertEqual((rows[0]['native_syntax'], rows[0]['positive']['note']), ('not_confirmed', '[removed]'))
            self.assertEqual(run['filter_validation']['summary'], dict(confirmed=1, contradicted=1, not_verifiable=1))
            self.assertEqual(run['nas_check']['lights'], dict(connection='green', filters='yellow', search='red', photos='grey'))
            self.assertEqual((run['dsm_version'], run['package_version']), ('unknown', '1.5.1'))
            self.assertEqual((run['id'], run['timestamp']), (old['id'], old['timestamp']))
            text = json.dumps(run, ensure_ascii=False)
            self.assertFalse([word for word in ('Bestätigt', 'Widerspr', 'unbekannt', 'grün', 'entfernt') if word in text])

    def test_exported_report(self):
        report = new_report()
        report.update(dsm_version='unbekannt', package_version='unbekannt')
        path = self.root / 'report.json'
        path.write_text(json.dumps(report, ensure_ascii=False), encoding='utf-8')
        loaded = load_report(path)
        self.assertEqual((loaded['dsm_version'], loaded['package_version'], loaded['id']), ('unknown', 'unknown', report['id']))
        path.write_text(json.dumps(loaded, ensure_ascii=False), encoding='utf-8')
        self.assertEqual(load_report(path), loaded)

    def test_blocked_keep_alive(self):
        from document_search.auth.manager import SessionManager

        path = self.root / 'keepalive.json'
        path.write_text(json.dumps({'blocked': {'version': 'unbekannt', 'timestamp': 17}}), encoding='utf-8')
        manager = SessionManager(SimpleNamespace(config=SimpleNamespace(dsm_idle_minutes=15)))
        manager.configure_keepalive(path)
        self.assertEqual(manager.keepalive_blocked, {'version': 'unknown', 'timestamp': 17})
        manager.observe_version('7.2.1')
        self.assertEqual(manager.keepalive_state(), ('blocked', 17))
        manager.save_keepalive()
        self.assertEqual(json.loads(path.read_text(encoding='utf-8')), {'blocked': {'version': 'unknown', 'timestamp': 17}})
        manager.configure_keepalive(path)
        self.assertEqual(manager.keepalive_blocked['version'], 'unknown')

    def test_pdf_results(self):
        from document_search.config.legacy_names import LEGACY_NOTES, LEGACY_REASONS
        from document_search.pdf_audit.keys import NOTES, REASONS, stored_note, stored_reason

        for table, read, keys in ((LEGACY_REASONS, stored_reason, REASONS), (LEGACY_NOTES, stored_note, NOTES)):
            self.assertEqual(sorted(table.values()), sorted(keys))
            for old, key in table.items():
                self.assertEqual((read(old), read(read(old))), (key, key))


class AccountColorTests(unittest.TestCase):
    def test_settings_of_0470_keep_the_account_colors(self):
        from document_search.config.legacy_names import ACCOUNT_COLORS
        from document_search.config.settings import Config
        from document_search.ui.kit.tokens import ACCOUNT_COLOR_KEYS

        self.assertEqual(set(ACCOUNT_COLORS) | {'orange'}, set(ACCOUNT_COLOR_KEYS))
        settings = Config(dsm_url='https://nas.example.invalid', username='synthetic').with_account_settings().to_settings()
        for color, old in ACCOUNT_COLORS.items():
            row = dict(settings['accounts'][0], color=old)
            with self.subTest(color=old):
                self.assertEqual(Config.from_settings(dict(settings, accounts=[row])).accounts[0].color, color)


class OldLogTests(unittest.TestCase):
    """Log lines of 0.47.0 stay readable on the diagnosis page."""

    def test_recent_errors_read_old_lines(self):
        from document_search.ui.settings_diagnosis import friendly_error

        now = datetime.now().astimezone()
        lines = (
            dict(event='failure', kind='tool_install', exception='ConfigurationError', area='Programme', state='setup',
                 reason='Voraussetzung oder Anfrage konnte nicht bestätigt werden.'),
            dict(event='failure', kind='search', exception='TimeoutError', area='Suche',
                 reason='Netzwerk- oder Dateizugriff fehlgeschlagen.', konto='synthetic'),
            dict(event='share_autoconnect', quelle='start', phase='ende', anzahl=1, ergebnis='fehlgeschlagen'),
        )
        diagnostics.RECENT_ERRORS.clear()
        self.addCleanup(diagnostics.RECENT_ERRORS.clear)
        with tempfile.TemporaryDirectory() as folder:
            text = ''.join(
                f"{now:%Y-%m-%d %H:%M:%S},000 " + json.dumps(
                    dict(line, occurred_at=(now - timedelta(minutes=5 * index)).isoformat()), ensure_ascii=False) + '\n'
                for index, line in enumerate(lines))
            (Path(folder) / 'diagnostics.log').write_text(text, encoding='utf-8')
            diagnostics.configure(folder)
            try:
                rows = diagnostics.recent_errors()
            finally:
                diagnostics.shutdown()
        self.assertEqual(len(rows), 2)
        shown = ' '.join(str(part) for row in rows for part in friendly_error(row)[1:])
        for old in ('Programme', 'Suche', 'Voraussetzung', 'fehlgeschlagen'):
            self.assertNotIn(old, shown)
        for new in ('Programs', 'Search', 'A requirement or request could not be confirmed.', 'Network or file access failed.'):
            self.assertIn(new, shown)


if __name__ == '__main__':
    unittest.main()
