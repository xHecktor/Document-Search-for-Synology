"""Synthetic client request tests; no claim about unmeasured NAS matching."""
from datetime import datetime
import json
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from document_search.errors import ConfigurationError
from document_search.search.native_time import native_request, native_rewrite, search_rewrite
from document_search.search.query import compile_query, native_keyword
from document_search.search.interpretation import DATE, blocking_errors, interpret
from tests import test_ui as fixture
from tests.test_client import page

NOW = datetime(2026, 10, 28, 12)
PHRASE = '"Aufzeichnung 2026-10-22 180741"'
PATTERN = 'Aufzeichnung 2026-10-22*'

class LiteralRequestTests(unittest.TestCase):
    def test_free_words_and_dates_keep_native_parity(self):
        for text in ('Begriff Dokument', 'Dokument 2024', 'Dokument March 2024',
                     'today to tomorrow', 'Rechnung-2024', 'a:b:c', '*Begriff',
                     'Dokument && 2024', '3 days ago'):
            with self.subTest(text=text):
                self.assertEqual(native_request(text, str, now=NOW), native_rewrite(text, now=NOW))

    def test_quoted_dates_spaces_and_escapes_remain_literal_in_both_modes(self):
        for text in (PHRASE, '"2024"', '"A: B  2024"', r'"Text \"2024\""',
                     r'"Text \\ 2024"', '  ' + PHRASE + '  '):
            for compiler in (str, compile_query):
                with self.subTest(text=text, mode=compiler):
                    keyword, criteria = native_request(text, compiler, now=NOW)
                    self.assertEqual(criteria, [])
                    self.assertEqual(keyword, compiler(text.strip()))
                    self.assertFalse([s for s in interpret(text, now=NOW) if s.kind == DATE])

    def test_explicit_patterns_extensions_and_date_words_are_not_partially_reparsed(self):
        for text in (PATTERN, 'Aufzeichnung 2026-10-22*.pdf', 'Bericht-2024?.txt',
                     'March 2024*', '2024/05/03*', 'Bericht*2024.pdf', 'today*'):
            with self.subTest(text=text):
                self.assertEqual(native_request(text, str, now=NOW), (text, []))
                self.assertFalse([s for s in interpret(text, now=NOW) if s.kind == DATE])
        # Escaped punctuation remains escaped. It does not turn into a wildcard.
        text = r'Begriff\*'
        self.assertEqual(native_request(text, str, now=NOW), (text, []))
        self.assertEqual(native_request(r'Begriff\"', str, now=NOW), (r'Begriff\"', []))

    def test_mixed_dates_only_move_unprotected_occurrences_and_keep_base_conditions(self):
        base = [{'field': 'SYNOMDExtension', 'value': 'pdf'}]
        text = '2023 "2024" 2025'
        keyword, criteria = native_request(text, str, iter(base), NOW)
        self.assertEqual(keyword, ' "2024" ')
        self.assertEqual(criteria[0], base[0])
        self.assertEqual([c['compound'][3]['value'] for c in criteria[1:]], ['2023', '2025'])
        spans = [s for s in interpret('"2024" 2024', now=NOW) if s.kind == DATE]
        self.assertEqual([(s.start, s.end) for s in spans], [(7, 11)])
        self.assertEqual(base, [{'field': 'SYNOMDExtension', 'value': 'pdf'}])
        # Boolean fallback must preserve the base conditions too.
        query = '"Tag 2024" AND 2025'
        self.assertEqual(native_request(query, compile_query, iter(base), NOW),
                         (compile_query(query), base))
        self.assertFalse([s for s in interpret(query, syntax='boolean', now=NOW) if s.kind == DATE])
        self.assertFalse(blocking_errors(interpret(query, syntax='boolean', now=NOW)))

    def test_empty_quotes_fail_and_missing_closing_quotes_are_completed(self):
        for text in ('""', '"   "', 'Begriff ""'):
            with self.subTest(text=text):
                with self.assertRaises(ConfigurationError):
                    native_request(text, str, now=NOW)
                self.assertTrue(blocking_errors(interpret(text, now=NOW)))
        self.assertEqual(native_request('"offen', native_keyword, now=NOW), ('"offen"', []))
        self.assertEqual(native_request('   ', str, now=NOW), ('', []))
        self.assertEqual(search_rewrite('"2024"', now=NOW)[2], [])

class LiteralSearchUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    setUp = fixture.UiTests.setUp
    tearDown = fixture.UiTests.tearDown
    wait = fixture.UiTests.wait
    search = fixture.UiTests.search

    def test_actual_qt_search_sends_protected_keyword_without_forcing_one_hit(self):
        from tests.test_ui import hit
        for text in (PHRASE, PATTERN):
            self.transport.responses = [page([
                hit('Aufzeichnung 2026-10-22 180741.pdf'),
                hit('Aufzeichnung 2026-10-22 180741.txt')], 2)]
            self.search(text, 'name')
            # Finder's request is checked from the transport at its real boundary.
            search = [v for v in self.transport.requests if v.get('api') == 'SYNO.Finder.FileIndexing.Search'][-1]
            self.assertEqual(json.loads(search['keyword']), text)
            self.assertNotIn('compound', str(json.loads(search.get('criteria', '[]'))))
            self.assertEqual(self.window.model.rowCount(), 2)
            self.assertNotIn('Dateiname ist genau', self.window.search_bar.sentence)

    def test_bad_phrase_disables_new_search_but_still_shows_help(self):
        w = self.window
        # Auftrag 44 Nacharbeit (3): „Suchen“ bleibt bedienbar; erst das Abschicken nennt den Fehler.
        for text in ('""', '"  "'):
            w.search_input.setText(text)
            w.update_slow_query_notice()
            self.assertTrue(w.search_button.isEnabled())
            self.assertFalse(w.search_bar.shown_errors())
            requests = len(self.transport.requests)
            w.start_search()
            self.assertTrue(w.search_bar.shown_errors())
            self.assertEqual(len(self.transport.requests), requests)
        w.search_input.setText(PHRASE)
        w.update_slow_query_notice()
        self.assertTrue(w.search_button.isEnabled())
        w.search_help_popup().toggle_below(w.search_input)
        self.assertTrue(w.search_help_popup().isVisible())
