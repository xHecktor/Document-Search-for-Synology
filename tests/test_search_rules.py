"""Rules of the search modules that the other tests do not reach: dictionary files, limits of a condition,
values of a result, the table of a downloaded dictionary and the entries of the search history."""
from contextlib import closing
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from document_search.errors import ConfigurationError, UserCancelled
from document_search.search.condition_logic import interval
from document_search.search.local_match import condition_predicate, matches, metadata, narrowing
from document_search.search.mythes import SpellingDictionary
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.search.suggestions import SearchHistory
from document_search.search.wikdict import WikDict

SIZE, MODIFIED = 'SYNOMDFSSize', 'SYNOMDContentModificationDate'


class DictionaryFileTests(unittest.TestCase):
    def parsed(self, affix, words, *, spellings=None, encoding='utf-8'):
        with tempfile.TemporaryDirectory() as folder:
            dictionary, rules = Path(folder, 'xx.dic'), Path(folder, 'xx.aff')
            dictionary.write_text('\n'.join(['9', *words]), encoding=encoding)
            rules.write_text('\n'.join(affix), encoding=encoding)
            found, affixes, restrictions = SpellingDictionary('xx', dictionary, rules).parse_lexicon(spellings=spellings)
            return {word: set(flags) for word, flags in found.items()}, affixes, restrictions

    def test_flags_are_letters_pairs_or_numbers(self):
        for mode, flags, expected in (((), 'AB', {'A', 'B'}), (('FLAG long',), 'AxBy', {'Ax', 'By'}),
                                      (('FLAG num',), '12,7', {'12', '7'})):
            with self.subTest(mode=mode):
                self.assertEqual(self.parsed(['SET UTF-8', *mode], [f'Haus/{flags}'])[0], {'haus': expected})

    def test_aliases_replace_the_flags_only_for_known_numbers(self):
        words, _, _ = self.parsed(['AF 2', 'AF AB', 'AF C'], ['Haus/1', 'Baum/2', 'Tor/3', 'Uhr'])
        self.assertEqual(words, {'haus': {'A', 'B'}, 'baum': {'C'}, 'tor': {'3'}, 'uhr': set()})

    def test_restricted_entries_do_not_hide_the_free_spelling(self):
        spellings = {}
        words, _, restrictions = self.parsed(['FORBIDDENWORD X', 'NEEDAFFIX Y'], ['Haus/A', 'haus/X', 'Rest/Y', 'km\\/h', ' '],
                                             spellings=spellings)
        self.assertEqual(words, {'haus': {'A'}, 'rest': {'Y'}, 'km/h': set()})
        self.assertEqual(spellings, {'haus': {'Haus'}, 'km/h': {'km/h'}})
        self.assertEqual(restrictions, {'FORBIDDENWORD': 'X', 'NEEDAFFIX': 'Y'})

    def test_affix_rules_and_compound_rules(self):
        _, affixes, restrictions = self.parsed(
            ['FLAG long', 'SFX Aa Y 2', 'SFX Aa e En/Bb [^x]', 'SFX Aa 0 0 .', 'PFX Bb N 1', 'PFX Bb 0 Un .', 'SFX kurz',
             'COMPOUNDRULE 1', 'COMPOUNDRULE AB*'], ['Haus'])
        self.assertEqual(affixes, (('SFX', 'Aa', 'e', 'en', '[^x]$', True), ('SFX', 'Aa', '', '', '.$', True),
                                   ('PFX', 'Bb', '', 'un', '^.', False)))
        self.assertEqual(restrictions, {'COMPOUNDRULE': ['AB*'], 'FLAG': 'long'})

    def test_encoding_of_the_affix_file_and_unreadable_files(self):
        self.assertEqual(self.parsed(['SET ISO8859-1'], ['Tür'], encoding='latin-1')[0], {'tür': set()})
        self.assertEqual(self.parsed(['SET unknown-code'], ['Haus']), ({}, (), {}))
        missing = SpellingDictionary('xx', Path('missing.dic'), Path('missing.aff'))
        self.assertEqual(missing.parse_lexicon(), ({}, (), {}))


class ConditionLimitTests(unittest.TestCase):
    def test_limits_by_comparison(self):
        for operator, value, end, expected in (
                ('exact', '5', '', (Decimal(5), Decimal(5))), ('exact', '', '7', None),
                ('atleast', '5', '9', (Decimal(5), None)), ('atleast', '', '', None),
                ('atmost', ' 5 ', '', (None, Decimal(5))), ('atmost', '', '', None),
                ('range', '5', '', (Decimal(5), None)), ('range', '', '9', (None, Decimal(9))),
                ('range', '', '', None), ('range', 'x', '9', None), ('contains', '5', '', None)):
            with self.subTest(operator=operator, value=value, end=end):
                self.assertEqual(interval(dict(field=SIZE, operator=operator, value=value, end=end)), expected)

    def test_dates_groups_and_unknown_fields(self):
        self.assertEqual(interval(dict(field=MODIFIED, operator='atleast', value='2026-01-02T10:00:00', end='')),
                         ('2026-01-02', None))
        self.assertIsNone(interval(dict(field=MODIFIED, operator='atleast', value='x', end='')))
        self.assertIsNone(interval(dict(group=[])))
        self.assertIsNone(interval(dict(field='SYNOMDTitle', operator='exact', value='5', end='')))
        relative = dict(field=MODIFIED, operator='range', value='', end='', relative_days='x')
        self.assertIsNone(interval(relative, date(2026, 5, 5)))


class LocalValueTests(unittest.TestCase):
    def test_unusable_values_are_refused(self):
        for field, value in ((SIZE, None), (SIZE, True), (SIZE, ''), (SIZE, {}), (SIZE, 'x'), (SIZE, 'nan'), (SIZE, -1),
                             ('SYNOMDTitle', []), ('SYNOMDTitle', [5]), ('SYNOMDTitle', ' '), ('SYNOMDTitle', 'x' * 513),
                             ('SYNOMDExtension', 'a b'), ('SYNOMDOwnerUserID', '10.5'), ('SYNOMDOwnerUserID', '²'),
                             (MODIFIED, 32503680001)):
            with self.subTest(field=field, value=str(value)[:9]), self.assertRaises(ValueError):
                metadata({field: value}, field)

    def test_usable_values(self):
        for field, value, expected in ((SIZE, '7,5', Decimal('7.5')), ('SYNOMDExtension', '.PDF', ('pdf',)),
                                       ('SYNOMDTitle', ['A', 'b'], ('A', 'b')), ('SYNOMDAperture', 'f/2.8', ('f/2.8',)),
                                       ('SYNOMDAperture', '2.8', Decimal('2.8')), ('SYNOMDOwnerUserID', '1026', Decimal(1026))):
            with self.subTest(field=field):
                self.assertEqual(metadata({field: value}, field), expected)

    def test_values_against_clauses(self):
        for field, kind, expression, value, expected in (
                (SIZE, 'size', '[5 TO *]', Decimal(5), True), (SIZE, 'size', '[* TO 5]', Decimal(6), False),
                (SIZE, 'size', '(5)', Decimal(5), True),
                ('SYNOMDAperture', 'number', '[f/2.0 TO *]', ('f/2.8',), True),
                ('SYNOMDAperture', 'number', '[* TO f/2.0]', Decimal('2.8'), False),
                ('SYNOMDExposureTimeString', 'text', '["1/60 sec." TO "1/60 sec."]', ('1/60',), True),
                ('SYNOMDAperture', 'number', '[* TO *]', ('f/x',), True),
                ('SYNOMDTitle', 'text', '("a\\ b")', ('x A B y',), True), ('SYNOMDTitle', 'text', '* && !a', ('A',), False),
                ('SYNOMDTitle', 'text', '!*a*', ('b',), True),
                ('SYNOMDExtension', 'extensions', 'pd', ('pdf',), False)):
            with self.subTest(field=field, expression=expression):
                self.assertIs(matches(dict(field=field, value=expression), value, kind), expected)

    def test_narrower_interval_is_applied_locally_and_a_wider_one_is_not(self):
        def query(value):
            return NasQuery(text='rechnung', extra_criteria=(dict(field=SIZE, operator='atleast', value=value, end=''),))

        self.assertEqual([item['value'] for item in narrowing(query('5'), query('9'))], ['9'])
        self.assertIsNone(narrowing(query('9'), query('5')))
        self.assertIsNone(condition_predicate(dict(group=[], negated=True)))


class WikDictImportTests(unittest.TestCase):
    def imported(self, statements, *, cancelled=False):
        event = threading.Event()
        if cancelled:
            event.set()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, 'words.sqlite3')
            with closing(sqlite3.connect(path)) as source:
                for statement, rows in statements:
                    source.executemany(statement, rows) if rows else source.execute(statement)
                source.commit()
            with closing(sqlite3.connect(':memory:')) as output:
                output.execute('CREATE TABLE senses (source, word, text, score, position, number, sense, importance, good)')
                WikDict.import_direction(output, path, 'de-en', event)
                return output.execute('SELECT * FROM senses').fetchall()

    def test_unusable_rows_are_left_out_and_missing_columns_are_empty(self):
        rows = self.imported([
            ('CREATE TABLE translation (written_rep, trans_list, score)', None),
            ('INSERT INTO translation VALUES (?, ?, ?)',
             [('Haus', 'house', 2.5), ('Baum', 'tree', 'x'), (5, 'x', 1), ('Tor', '', 1), ('x' * 81, 'x', 1)])])
        self.assertEqual(rows, [('de-en', 'haus', 'house', 2.5, 1, None, '', None, None),
                                ('de-en', 'baum', 'tree', 0, 2, None, '', None, None)])

    def test_meaning_columns(self):
        rows = self.imported([
            ('CREATE TABLE translation (written_rep, trans_list, score, sense_num, sense, importance, is_good)', None),
            ('INSERT INTO translation VALUES (?, ?, ?, ?, ?, ?, ?)', [('Haus', 'house', 1, '1', 'a home', 0.5, 7), ('Tor', 'gate', 1, '2', 5, 'x', 0)])])
        self.assertEqual([row[5:] for row in rows], [('1', 'a home', 0.5, 1), ('2', '', None, 0)])

    def test_unusable_files_and_cancellation(self):
        table = ('CREATE TABLE translation (written_rep, trans_list, score)', None)
        for statements in ([('CREATE TABLE other (x)', None)], [('CREATE VIEW translation AS SELECT 1', None)], [table],
                           [('CREATE TABLE translation (other)', None)]):
            with self.subTest(statements=statements[0][0]), self.assertRaises(ConfigurationError):
                self.imported(statements)
        with self.assertRaises(UserCancelled):
            self.imported([table, ('INSERT INTO translation VALUES (?, ?, ?)', [('Haus', 'house', 1)])], cancelled=True)


class HistoryEntryTests(unittest.TestCase):
    CREATED = '2026-12-01T10:00:00+00:00'

    def entry(self, **changes):
        return dict(dict(schema=2, nas_query=NasQuery(text='rechnung').to_dict(), result_filters={},
                         options=dict(include_drive_shared=True), created_at=self.CREATED), **changes)

    def test_valid_entries(self):
        for entry in (self.entry(), self.entry(last_used_at=self.CREATED, used_count=1, hit_count=0),
                      dict(schema=1, legacy_text='rechnung', created_at='')):
            with self.subTest(schema=entry['schema']):
                SearchHistory.validate(entry)

    def test_refused_entries(self):
        for entry in (None, {}, dict(schema=True), self.entry(schema=3), self.entry(extra=1), self.entry(created_at=''),
                      self.entry(created_at='2026-12-01T10:00:00'), self.entry(last_used_at='2026-12-01T10:00:00'),
                      self.entry(used_count=0), self.entry(used_count=True), self.entry(hit_count=-1),
                      self.entry(nas_query=5), self.entry(nas_query=dict(unknown=1)), self.entry(nas_query=NasQuery().to_dict()),
                      self.entry(result_filters=dict(unknown=1)), self.entry(options={}),
                      self.entry(options=dict(include_drive_shared=1)),
                      dict(schema=1, legacy_text='rechnung', created_at=self.CREATED), dict(schema=1, legacy_text=5, created_at=''),
                      dict(schema=1, legacy_text='rechnung', legacy_source='other', created_at='')):
            with self.subTest(entry=str(entry)[:60]), self.assertRaises(ValueError):
                SearchHistory.validate(entry)

    def test_result_filters_saved_before_the_correction_are_dropped(self):
        def read(created, filters):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder, 'history.json')
                path.write_text(json.dumps(dict(schema=3, migrated_at=self.CREATED, entries=[
                    self.entry(created_at=created, result_filters=filters)])), encoding='utf-8')
                _, entries, _, changed = SearchHistory(path)._document()
                return entries[0]['result_filters'], changed

        filters = json.loads(json.dumps(ResultFilters(min_kb=5).to_dict(save=True)))
        self.assertEqual(read('2026-11-01T10:00:00+00:00', filters), ({}, True))
        self.assertEqual(read('2026-11-01T10:00:00+00:00', dict(min_kb='x')), ({}, True))
        self.assertEqual(read(self.CREATED, filters), (filters, False))

    def test_refused_files(self):
        valid = dict(schema=5, entries=[], migrated_at=self.CREATED)
        for content in (5, ['x'] * 21, [5], dict(valid, schema=6), dict(valid, schema='5'), dict(valid, extra=1),
                        dict(schema=2, entries=[self.entry()] * 21), dict(valid, entries={}), dict(valid, migrated_at='')):
            with self.subTest(content=str(content)[:50]), tempfile.TemporaryDirectory() as folder:
                path = Path(folder, 'history.json')
                path.write_text(json.dumps(content), encoding='utf-8')
                with self.assertRaises(ValueError):
                    SearchHistory(path)._document()
                self.assertEqual(SearchHistory(path).entries(), [])


if __name__ == '__main__':
    unittest.main()
