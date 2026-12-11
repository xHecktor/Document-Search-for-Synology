"""Synthetic LibreOffice thesaurus installations."""
import os
from pathlib import Path
from threading import Event
from unittest.mock import patch
from tempfile import TemporaryDirectory
import unittest

from document_search.config.settings import Config
from document_search.search.mythes import SpellingDictionary, discover
from document_search.search.related_terms import Thesaurus
from document_search.search import hunspell


class MyThesTests(unittest.TestCase):
    def test_discovers_multiple_installations_and_seeks_byte_offset(self):
        with TemporaryDirectory() as temporary:
            roots = [Path(temporary) / name for name in ('LibreOffice1', 'LibreOffice2')]
            for root, language, term in zip(roots, ('en_US', 'fr_FR'), ('vehicle', 'véhicule')):
                directory = root / 'share' / 'extensions' / ('dict-' + language[:2])
                directory.mkdir(parents=True)
                data = directory / ('th_' + language + '.dat')
                prefix = 'UTF-8\nà|1\n(noun)|ailleurs\n'.encode()
                data.write_bytes(prefix + f'car|1\n(noun)|car|{term}\n'.encode())
                data.with_suffix('.idx').write_text(f'UTF-8\n1\ncar|{len(prefix)}\n', encoding='utf-8')
            english, french = discover(roots)
            self.assertEqual((english.language, french.language), ('en-us', 'fr-fr'))
            self.assertEqual(english.lookup('CAR'), ('vehicle',))
            self.assertEqual(french.lookup('car'), ('véhicule',))
            self.assertEqual(french.lookup('missing'), ())

    def test_languages_affect_only_local_sources_and_english_inflections(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = root / 'share' / 'extensions' / 'dict-demo'
            directory.mkdir(parents=True)
            for language, term in (('en_US', 'urban-area'), ('fr_FR', 'ville')):
                data = directory / f'th_{language}.dat'
                data.write_bytes(f'UTF-8\ncity|1\n(noun)|{term}\n'.encode('utf-8'))
                data.with_suffix('.idx').write_text('UTF-8\n1\ncity|6\n', encoding='utf-8')
            (directory / 'LICENSE.txt').write_text('Synthetic license', encoding='utf-8')
            dictionary = Thesaurus(root / 'OpenThesaurus.txt')
            dictionary.mythes = discover([root])
            self.assertEqual(dictionary.local_terms('city'), {'urban-area': 'en'})
            self.assertEqual(set(dictionary.terms('city')), {'urban-area'})
            self.assertEqual(dictionary.inflections('city'), ('cities',))
            self.assertEqual(dictionary.mythes[0].license_text(), 'Synthetic license')
            config = Config.from_settings({'disabled_thesauri': ['en-us']})
            self.assertEqual(Config.from_settings(config.to_settings()), config)
            dictionary.disabled_thesauri = config.disabled_thesauri
            self.assertEqual(dictionary.terms('city'), ('ville',))
            self.assertEqual(dictionary.inflections('city'), ())


    def test_one_correction_dictionary_per_language(self):
        from types import SimpleNamespace
        from document_search.search.spelling_correction import correction_dictionaries

        dictionaries = tuple(SimpleNamespace(language=code) for code, _ in (
            ('de-AT-frami', True), ('de-CH-frami', True), ('de-DE-frami', True),
            ('en-GB', True), ('en-US', True), ('es-ES', False), ('es-MX', True)))
        self.assertEqual([entry.language for entry in correction_dictionaries(dictionaries, 'de_CH')],
                         ['de-CH-frami', 'en-US', 'es-ES'])
        # Teil R7: Hauptsprache zuerst (hier Englisch), keine feste Bevorzugung von Deutsch.
        self.assertEqual([entry.language for entry in correction_dictionaries(dictionaries, 'en_GB')],
                         ['en-GB', 'de-DE-frami', 'es-ES'])

    def test_known_plural_can_be_attested_by_german_spelling(self):
        from document_search.search.related_terms import word_forms

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            dic, aff = root / 'de_DE.dic', root / 'de_DE.aff'
            dic.write_text('3\nRechnung/S\nUrlaub\nUrlauber\n', encoding='utf-8')
            aff.write_text('SET UTF-8\nSFX S Y 1\nSFX S 0 en .\n', encoding='utf-8')
            dictionary = Thesaurus(root / 'OpenThesaurus.txt')
            dictionary.lookup = {'rechnung': ('Beleg',), 'urlauber': ('Reisender',)}
            dictionary.spelling = (SpellingDictionary('de-de', dic, aff),)
            self.assertFalse(dictionary.has_word('Rechnungen'))
            self.assertEqual(word_forms('Rechnung', dictionary=dictionary), ('Rechnungen',))
            self.assertEqual(word_forms('Urlaub', dictionary=dictionary), ())

    def test_faktura_evidence_distinguishes_source_and_import(self):
        from document_search.testlauf_vocabulary import faktura_evidence

        with TemporaryDirectory() as temporary:
            path = Path(temporary) / 'OpenThesaurus.txt'
            dictionary = Thesaurus(path)
            for marker, accepted in ((' (schweiz., veraltet, österr.)', False), ('', True)):
                text = f'Rechnung;Berechnung;Faktura{marker}\n'
                path.write_text(text, encoding='utf-8')
                dictionary.lookup = dictionary.parse(text)
                result = faktura_evidence(dictionary, Event())
                self.assertEqual(result['rohbestand'], ['Faktura' + marker])
                self.assertIs(result['nach_importregeln'], accepted)
                self.assertIs(result['im_index'], accepted)

    def test_background_indexes_all_sources_and_queries_only_requested_words(self):
        from document_search.search.mythes import MyThes
        from document_search.search.vocabulary_index import OpenThesaurusWords

        with TemporaryDirectory() as directory:
            root = Path(directory)
            open_source = root / 'OpenThesaurus.txt'
            open_source.write_text('Rechnung;Abrechnung;Faktura\n', encoding='utf-8')
            data, idx = root / 'th_en_US.dat', root / 'th_en_US.idx'
            data.write_bytes(b'UTF-8\ncar|1\n(noun)|vehicle\n')
            idx.write_text('UTF-8\n1\ncar|6\n', encoding='utf-8')
            dic, aff = root / 'en_US.dic', root / 'en_US.aff'
            dic.write_text('1\ncar/S\n', encoding='utf-8')
            aff.write_text('SET UTF-8\nSFX S Y 1\nSFX S 0 s .\n', encoding='utf-8')
            dictionary = Thesaurus(open_source, background=True)
            with patch('document_search.search.mythes.discover', return_value=(MyThes('en-us', data, idx),)), \
                    patch('document_search.search.mythes.discover_spelling',
                          return_value=(SpellingDictionary('en-us', dic, aff),)):
                dictionary.mythes, dictionary.spelling, _ = dictionary.load_sources('', Event())
                _, dictionary.lookup, _, _ = dictionary.open_thesaurus_snapshot(Event())
                self.assertIsInstance(dictionary.lookup, OpenThesaurusWords)
                self.assertEqual(dictionary.read_word('Rechnung').synonyms, (('Abrechnung', 'Faktura'),))
                self.assertEqual(dictionary.read_word('car').synonyms, (('vehicle',),))
                if hunspell.library() is not None:
                    self.assertEqual(hunspell.known_in(dictionary.spelling, 'cars'), ['en'])
                original_cache = dictionary.lookup.path
                with patch('document_search.search.vocabulary_index.console_process.popen',
                           side_effect=AssertionError('reuse unchanged sources')):
                    self.assertEqual(dictionary.open_thesaurus_snapshot(Event())[1].path, original_cache)
                    dictionary.load_sources('', Event())
                open_source.write_text('Rechnung;Zahlungsbeleg\n', encoding='utf-8')
                updated = dictionary.open_thesaurus_snapshot(Event())[1]
                self.assertNotEqual(updated.path, original_cache)
                self.assertEqual(updated.senses('rechnung'), (('Zahlungsbeleg',),))

    def test_index_queries_close_the_actual_sqlite_connection(self):
        import sqlite3

        from document_search.search import vocabulary_index

        with TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / 'OpenThesaurus.txt'
            source.write_text('Rechnung;Beleg\n', encoding='utf-8')
            target = root / 'open.sqlite3'
            vocabulary_index.write_index('open', (source,), target)
            connections = []
            connect = sqlite3.connect

            def track(*args, **kwargs):
                connection = connect(*args, **kwargs)
                connections.append(connection)
                return connection

            with patch.object(vocabulary_index.sqlite3, 'connect', side_effect=track):
                index = vocabulary_index.OpenThesaurusWords(target)
                self.assertEqual(index.senses('rechnung'), (('Beleg',),))
                self.assertEqual(list(index), ['beleg', 'rechnung'])
            self.assertTrue(connections)
            for connection in connections:
                with self.assertRaises(sqlite3.ProgrammingError):
                    connection.execute('SELECT 1')

    def test_background_vocabulary_fallback_and_one_language_decision_per_word(self):
        from document_search.search.expansion import SearchExpansionPlanner
        from document_search.search.nas_query import NasQuery

        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            dic, aff = root / 'de_DE.dic', root / 'de_DE.aff'
            dic.write_text('1\nTeam\n', encoding='utf-8')
            aff.write_text('SET UTF-8\n', encoding='utf-8')
            dictionary = Thesaurus(root / 'OpenThesaurus.txt', background=True)
            dictionary.lookup = dictionary.parse('Team;Mannschaft')
            dictionary.spelling = (SpellingDictionary('de-de', dic, aff),)
            with patch('document_search.search.hunspell.known_in', side_effect=AssertionError('foreground disk read')):
                self.assertEqual(dictionary.language('Team'), 'de')
                self.assertEqual(dictionary.terms('Team'), ('Mannschaft',))
                self.assertFalse(dictionary.needs_words(('Team',)))
            dictionary.sources_ready = True
            self.assertTrue(dictionary.needs_words(('Team',)))
            with patch('document_search.search.hunspell.known_in', return_value=['de']) as contains:
                dictionary.publish_words(dictionary.read_words(('Team', 'TEAM'), Event()))
                planner = SearchExpansionPlanner(dictionary=dictionary)
                for _ in range(5):
                    self.assertIn('Mannschaft', [row.related_word for row in planner.plan(NasQuery(text='Team', expand=True))])
                self.assertEqual(contains.call_count, 1)
