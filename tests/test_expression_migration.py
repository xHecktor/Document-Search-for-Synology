"""Versioned storage migration against the known 0.44 Finder requests."""

from dataclasses import replace
from datetime import datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from document_search.config.saved_searches import SavedSearches
from document_search.errors import ConfigurationError
from document_search.search.expression_migration import BACKUP_SUFFIX
from document_search.search.nas_query import NasQuery
from document_search.search.native_time import native_request, native_rewrite
from document_search.search.result_filters import ResultFilters
from document_search.search.suggestions import SearchHistory
from tests.test_saved_requests_0112 import request_for


CASES = (
    ('ODER(test;rein)', 'simple', r'\ODER(test\;rein)', 'ODER(test;rein)', ''),
    ('A OR(B C)', 'simple', 'A OR (B C)', 'A OR(B C)', ''),
    ('A OR(B C)', 'boolean', 'A OR (B C)', '(A || ((B && C)))', ''),
    ('A ODER B', 'simple', r'A \ODER B', 'A ODER B', ''),
    ('A UND B NICHT C', 'simple', r'A \UND B \NICHT C', 'A UND B NICHT C', ''),
    ('A ODER B', 'boolean', 'A ODER B', '(A || B)', ''),
    ('„Vertrag Miete“', 'simple', r'\„Vertrag Miete\“', '„Vertrag Miete“', ''),
    ('“Vertrag Miete”', 'boolean', r'\“Vertrag Miete\”', '(“Vertrag && Miete”)', ''),
    ('( Beispielland; Musterland )', 'simple', r'( Beispielland\; Musterland )', '( Beispielland; Musterland )', ''),
    ('( Beispielland; Musterland )', 'boolean', r'( Beispielland\; Musterland )', '((Beispielland; && Musterland))', ''),
    ('(Rechnung 2024)', 'simple', '(Rechnung ) 2024', '(Rechnung )', '2024'),
    ('(Rechnung 2024)', 'boolean', '(Rechnung ) 2024', '(Rechnung)', '2024'),
    ('Rechnung today', 'simple', 'Rechnung today', 'Rechnung ', 'today'),
    ('Rechnung;2024', 'simple', 'Rechnung;2024', 'Rechnung;', '2024'),
    ('Tom or Jerry', 'simple', 'Tom or Jerry', 'Tom or Jerry', ''),
    ('"Beispielland; Musterland" (Vertrag)', 'simple', '"Beispielland; Musterland" (Vertrag)',
     '"Beispielland; Musterland" (Vertrag)', ''),
)
NOW = datetime(2026, 12, 9, 12)
STAMP = datetime.now(timezone.utc).isoformat()


def finder(query, now=NOW):
    return native_request(query.search_text, query.keyword, query.criteria(), now,
                          legacy=query.legacy_text is not None)


def old_query(text, syntax):
    return {'text': text, 'syntax': syntax}


def history_entry(query):
    return dict(schema=2, nas_query=query, result_filters={'extensions': 'pdf'},
                options={'include_drive_shared': False}, created_at=STAMP, hit_count=4)


class OperatorMigrationTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.saved = SavedSearches(self.directory / 'saved-searches.json')
        self.history = SearchHistory(self.directory / 'search-history.json')

    def write_old(self, path, value):
        raw = json.dumps(value, ensure_ascii=False).encode('utf-8')
        path.write_bytes(raw)
        return raw

    def check_replay(self, query, case):
        _, _, display, keyword, date = case
        criteria = native_rewrite(date, now=NOW)[1] if date else []
        self.assertEqual(query.text, display)
        self.assertEqual(finder(query), (keyword, criteria))

    def test_saved_records_in_both_formats_replay_old_request_once(self):
        for flat in (False, True):
            with self.subTest(flat=flat):
                store = self.saved if not flat else SavedSearches(self.directory / 'flat.json')
                records = {}
                for index, (text, syntax, *_rest) in enumerate(CASES):
                    records[str(index)] = (dict(keyword=text, mode='all', filters={'syntax': syntax}) if flat else
                                           dict(schema=2, nas_query=old_query(text, syntax), result_filters={}))
                raw = self.write_old(store.path, records)
                migrated = store.documents()
                for index, case in enumerate(CASES):
                    with self.subTest(case=case):
                        self.check_replay(NasQuery.from_dict(migrated[str(index)]['nas_query']), case)
                self.assertEqual(store.path.with_name(store.path.name + BACKUP_SUFFIX).read_bytes(), raw)
                after = store.path.read_bytes()
                self.assertEqual(json.loads(after)['expression_version'], 1)
                self.assertEqual(store.documents(), json.loads(json.dumps(migrated)))
                self.assertEqual(store.path.read_bytes(), after)

    def test_history_preserves_parameters_order_and_timestamps(self):
        entries = [history_entry(old_query(text, syntax)) for text, syntax, *_ in CASES]
        raw = self.write_old(self.history.path, dict(schema=4, entries=entries, migrated_at=STAMP))
        migrated = self.history.entries()
        self.assertEqual(len(migrated), len(CASES))
        for entry, original, case in zip(migrated, entries, CASES, strict=True):
            self.check_replay(NasQuery.from_dict(entry['nas_query']), case)
            self.assertEqual({key: value for key, value in entry.items() if key != 'nas_query'},
                             {key: value for key, value in original.items() if key != 'nas_query'})
        backup = self.history.path.with_name(self.history.path.name + BACKUP_SUFFIX)
        self.assertEqual(backup.read_bytes(), raw)
        self.assertEqual(json.loads(self.history.path.read_bytes())['schema'], 5)
        after = self.history.path.read_bytes()
        self.assertEqual(self.history.entries(), migrated)
        self.assertEqual(self.history.path.read_bytes(), after)
        self.history.clear()
        self.assertFalse(backup.exists())

    def test_legacy_strings_and_new_function_queries_are_distinguished(self):
        old_text = '( Beispielland; Musterland )'
        self.write_old(self.history.path, [old_text])
        entry, = self.history.entries()
        self.assertEqual(entry['legacy_text'], r'( Beispielland\; Musterland )')
        self.assertEqual(entry['legacy_source'], old_text)
        new = NasQuery(text='ODER(test;rein)')
        self.history.add_query(new, ResultFilters())
        self.saved.save_query('Neu', new, ResultFilters())
        self.assertEqual(self.history.entries()[0]['nas_query']['text'], new.text)
        self.assertEqual(self.saved.documents()['Neu']['nas_query']['text'], new.text)
        self.assertEqual(finder(new), ('(test || rein)', []))

    def test_replay_preserves_relative_and_future_dates_and_releases_on_edit(self):
        records = {text: dict(schema=2, nas_query=old_query(text, 'simple'), result_filters={})
                   for text in ('(Rechnung today)', '(Rechnung 2030)')}
        self.write_old(self.saved.path, records)
        documents = self.saved.documents()
        for text, date in (('(Rechnung today)', 'today'), ('(Rechnung 2030)', '2030')):
            query = NasQuery.from_dict(documents[text]['nas_query'])
            for moment in (NOW, datetime(2031, 2, 1, 12)):
                keyword, criteria = finder(query, moment)
                expected = native_rewrite(date, now=moment)[1]
                self.assertEqual(criteria, expected)
                self.assertEqual(keyword, '(Rechnung )' if expected else text)
            edited = replace(query, text='ODER(Rechnung; Angebot)')
            self.assertIsNone(edited.legacy_text)
            self.assertEqual(finder(edited), ('(Rechnung || Angebot)', []))

    def test_service_uses_compatibility_source_and_handles_maximum_text_length(self):
        for text in ('ODER(test;rein)', 'ODER(' + 'ü' * 1016 + ';a)'):
            self.write_old(self.saved.path, {'Alt': dict(schema=2, nas_query=old_query(text, 'simple'), result_filters={})})
            query = self.saved.load()['Alt']['nas_query']
            query = NasQuery.from_dict(query)
            self.assertLessEqual(len(query.text), 1024)
            self.assertEqual(json.loads(request_for(query)['keyword']), text)
            self.saved.path.with_name(self.saved.path.name + BACKUP_SUFFIX).unlink()

    def test_failed_replace_leaves_old_file_and_retry_reuses_backup(self):
        path = self.saved.path
        raw = self.write_old(path, {'Alt': dict(schema=2, nas_query=old_query('ODER(test;rein)', 'simple'),
                                                result_filters={})})
        with patch('document_search.config.saved_searches.os.replace', side_effect=PermissionError):
            with self.assertRaises(ConfigurationError):
                self.saved.documents()
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(path.with_name(path.name + BACKUP_SUFFIX).read_bytes(), raw)
        self.assertEqual(self.saved.documents()['Alt']['nas_query']['text'], r'\ODER(test\;rein)')

    def test_returning_to_the_old_format_creates_numbered_backups_for_both_stores(self):
        for store in (self.saved, self.history):
            with self.subTest(store=type(store).__name__):
                path = store.path
                snapshots = []
                for number, text in enumerate(('ODER(a;b)', 'ODER(c;d)', 'ODER(e;f)')):
                    query = old_query(text, 'simple')
                    if store is self.saved:
                        snapshot = self.write_old(path, {'Alt': dict(schema=2, nas_query=query, result_filters={})})
                        read = lambda: store.documents()['Alt']['nas_query']
                    else:
                        snapshot = self.write_old(path, dict(schema=4, entries=[history_entry(query)], migrated_at=STAMP))
                        read = lambda: store.entries()[0]['nas_query']
                    self.assertEqual(read()['legacy_text'], text)
                    serial = f'.{number}' if number else ''
                    snapshots.append((path.with_name(path.name + serial + BACKUP_SUFFIX), snapshot))
                    for backup, expected in snapshots:
                        self.assertEqual(backup.read_bytes(), expected)
                path.write_bytes(snapshots[-1][1])
                self.assertEqual(read()['legacy_text'], 'ODER(e;f)')
                self.assertFalse(path.with_name(path.name + '.3' + BACKUP_SUFFIX).exists())
                if store is self.history:
                    store.clear()
                    self.assertTrue(all(not backup.exists() for backup, _ in snapshots))

    def test_failed_backup_keeps_saved_searches_readable_and_retries_before_writing(self):
        path = self.saved.path
        original = self.write_old(path, {'Alt': dict(keyword='ODER(a;b)', mode='all', filters={})})
        with patch('document_search.config.saved_searches.backup_expression_file', side_effect=PermissionError):
            self.assertEqual(self.saved.load()['Alt']['keyword'], r'\ODER(a\;b)')
            self.assertEqual(self.saved.documents()['Alt']['nas_query']['legacy_text'], 'ODER(a;b)')
            with self.assertRaises(ConfigurationError):
                self.saved.rename('Alt', 'Neu')
            self.assertEqual(path.read_bytes(), original)
        self.assertIn('Alt', self.saved.documents())
        self.assertEqual(path.with_name(path.name + BACKUP_SUFFIX).read_bytes(), original)

    def test_failed_backup_keeps_history_readable_and_retries_before_writing(self):
        path = self.history.path
        original = self.write_old(path, ['ODER(a;b)'])
        with patch('document_search.search.suggestions.backup_expression_file', side_effect=PermissionError):
            self.assertEqual(self.history.load(), [r'\ODER(a\;b)'])
            with self.assertRaises(PermissionError):
                self.history.add('Probe')
            self.assertEqual(path.read_bytes(), original)
        self.history.add('Probe')
        self.assertEqual(self.history.load(), ['Probe', r'\ODER(a\;b)'])
        self.assertEqual(path.with_name(path.name + BACKUP_SUFFIX).read_bytes(), original)
