"""Search field, plain-language reading, help popup and notice line (0.12.0, phase 2)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import re
from types import SimpleNamespace

from PySide6.QtCore import Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton, QWidget

from document_search.i18n import using_region
from document_search.search.nas_query import NasQuery
from document_search.ui.search_bar import SearchBarTexts
from tests.test_client import hit, page
from tests.test_interpretation import test_texts
from tests.test_saved_requests_0112 import request_for
import unittest

from PySide6.QtWidgets import QApplication

import tests.test_ui as ui_tests



class SearchFieldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    # Reuse the window fixture without collecting UiTests a second time.
    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def type(self, text):
        self.window.search_input.clear()
        self.window.search_input.setFocus()
        QTest.keyClicks(self.window.search_input, text)
        self.app.processEvents()

    def test_brief_example_reads_in_plain_language_after_debounce(self):
        # Erfundene Orte ohne ähnliche Begriffe, wie die früheren Ortsnamen (Auftrag 45 P1).
        self.type("Urlaub AND (Musterstadt OR Musterhausen) NOT Entwurf")
        line = self.window.search_bar.interpretation
        QTest.qWait(320)
        self.app.processEvents()
        self.assertTrue(line.isVisible())
        # Auftrag 44 O2 (1): Formel, oberste Ebene mit „·“, alte Schreibweise in Funktionsform.
        self.assertEqual([link.text_value() for link in line.links()], ['Urlaub', 'Musterstadt', 'Musterhausen', 'Entwurf'])
        self.assertEqual(line.full_text(), 'Urlaub · ODER(Musterstadt; Musterhausen) · NICHT(Entwurf)')
        plain = self.window.search_bar.sentence
        self.assertIn(
            "Searching for: files and folders with “Urlaub” and (“Musterstadt” or "
            "“Musterhausen”) without “Entwurf” in name or content in your files (Universal Search) "
            "and in “Shared with me” (Synology Drive).",
            plain,
        )

    def test_year_is_shown_as_date_filter_with_explanation(self):
        self.enterContext(using_region("de_DE"))
        self.type("Urlaub 2024")
        QTest.qWait(320)
        line = self.window.search_bar.interpretation
        # Teil R7: das Datum ist ein Wort der Zeile; Klick zeigt die Erklärung, der Rest nennt den Filter.
        date = line.link('date:0')
        self.assertIsNotNone(date)
        self.assertIn("2024 → date filter", date.toolTip())
        self.assertIn("2024 → date filter", self.window.search_bar.word_scope)
        date.menu_requested.emit()
        notice = self.window.slow_query_notice
        self.assertTrue(notice.isVisible())
        self.assertIn("01.01.2024", notice.text())
        self.assertIn("Dateiname", notice.text())

    def test_f1_and_question_button_open_the_same_non_modal_help(self):
        popup = self.window.search_help_popup()
        self.assertFalse(popup.isVisible())
        self.window.activateWindow()
        QTest.qWaitForWindowActive(self.window)
        self.window.search_input.setFocus()
        QTest.keyClick(self.window.search_input, Qt.Key.Key_F1)
        self.app.processEvents()
        self.assertTrue(popup.isVisible())
        self.assertIsNone(self.app.activeModalWidget())
        top = self.window.search_input.mapTo(
            self.window, self.window.search_input.rect().bottomLeft()
        ).y()
        self.assertGreaterEqual(popup.y(), top)
        QTest.keyClick(self.window.search_input, Qt.Key.Key_Escape)
        self.assertFalse(popup.isVisible())
        self.window.search_input.help_action.trigger()
        self.assertTrue(popup.isVisible())
        self.window.search_help()
        self.assertFalse(popup.isVisible())

    def test_insert_from_help_places_function_and_selects_argument(self):
        self.window.search_input.setText("Urlaub")
        self.window.search_input.setCursorPosition(6)
        self.window.search_help()
        button = dict(self.window.search_help_popup().insert_buttons)["ODER(invoice; receipt)"]
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        field = self.window.search_input
        self.assertEqual(field.text(), "Urlaub ODER(invoice; receipt)")
        self.assertEqual(field.selectedText(), "receipt")
        QTest.keyClicks(field, "Beispielland")
        self.assertEqual(field.text(), "Urlaub ODER(invoice; Beispielland)")
        field.setCursorPosition(0)
        QTest.mouseClick(
            dict(self.window.search_help_popup().insert_buttons)['"rental contract"'],
            Qt.MouseButton.LeftButton,
        )
        self.assertEqual(field.text(), '"exact phrase" Urlaub ODER(invoice; Beispielland)')
        self.assertEqual(field.selectedText(), "exact phrase")
        self.assertFalse(self.transport.requests)

    def test_operator_help_action_reads_the_displayed_examples(self):
        from document_search.testlauf import validate_plan
        from document_search.testlauf_44_o2 import action

        expected = ['ODER(Rechnung; Quittung)', 'NICHT(Entwurf)', 'UND(Strom; Gas)']
        plan = validate_plan([dict(aktion='operatoren_hilfe', muster=expected)])
        runner = SimpleNamespace(window=self.window, extra={})
        action(runner, plan['schritte'][0])
        self.assertTrue(runner.extra['sichtbar'])
        # The plan names the German examples; the English help shows the examples of the same rows.
        shown = ['ODER(invoice; receipt)', 'NICHT(draft)', 'UND(electricity; gas)']
        self.assertTrue(set(shown) <= set(runner.extra['muster']))
        self.assertTrue(set(shown) <= set(runner.extra['einfuegen']))
        self.assertIn('The previous notation', runner.extra['hinweis'])
        self.assertFalse(self.window.search_help_popup().isVisible())
        self.assertFalse(self.transport.requests)

    def test_help_insert_counts_as_placeholder(self):
        """Auftrag 44 Runde 2 (4): „Begriff“ aus der Suchhilfe ist ein eingefügter Platzhalter wie beim
        Kontextmenü; ``operatoren_hilfe`` meldet die Bereiche mit ``platzhalter``."""
        from document_search.testlauf import validate_plan
        from document_search.testlauf_44_o2 import action

        field = self.window.search_input
        field.setText('Urlaub')
        field.setCursorPosition(6)
        field.insert_pattern('Begriff', 'Begriff')
        self.assertEqual((field.text(), field.inserted_spans()), ('Urlaub Begriff', [(7, 14)]))
        expected = ['ODER(Rechnung; Quittung)']
        plan = validate_plan([dict(aktion='operatoren_hilfe', muster=expected, platzhalter=[[0, 7]])])
        runner = SimpleNamespace(window=self.window, extra={})
        action(runner, plan['schritte'][0])
        # The plan measures the German placeholder "Begriff"; in English the first row inserts "term".
        self.assertEqual((runner.extra['feld'], runner.extra['platzhalter']), ('term', [[0, 4]]))
        self.assertEqual(field.text(), 'Urlaub Begriff')
        self.assertFalse(self.window.search_help_popup().isVisible())
        bad = dict(aktion='operatoren_hilfe', muster=expected, platzhalter=[[3, 1]])
        with self.assertRaises(Exception):
            validate_plan([bad])
        self.assertFalse(self.transport.requests)

    def test_operator_argument_action_tracks_the_innermost_call(self):
        from document_search.testlauf import validate_plan
        from document_search.testlauf_44_o2 import action

        self.window.activateWindow()
        QTest.qWaitForWindowActive(self.window)
        runner = SimpleNamespace(window=self.window, extra={})
        for prefix, suffix, function, bold in (
            ('ODER(Rechnung; ', '', 'ODER', '[Wort2]'),
            ('ODER(Rechnung; NICHT(', '', 'NICHT', 'Wort1'),
            ('💡 ODER("A; ', 'B"; Angebot)', 'ODER', 'Wort1'),
            ('ODER(Rechnung; NICHT(Entwurf)', ')', 'ODER', '[Wort2]'),
            ('UND(a; b; ', 'c)', 'UND', '…'),
            ('A ODER (', 'B C)', '', ''),
            ('OR(Rechnung; Angebot)', '', '', ''),
        ):
            with self.subTest(prefix=prefix, suffix=suffix):
                step = dict(aktion='operatoren_argument', suchtext=prefix + suffix, cursor=len(prefix),
                            funktion=function, fett=bold)
                action(runner, validate_plan([step])['schritte'][0])
                self.assertEqual(runner.extra['sichtbar'], bool(function))
        self.assertEqual(self.window.search_input.text(), '')
        self.assertFalse(self.transport.requests)

    def test_operator_argument_action_brings_the_window_to_front(self):
        from unittest import mock
        from document_search.testlauf import validate_plan
        from document_search.testlauf_44_o2 import action

        step = validate_plan([dict(aktion='operatoren_argument', suchtext='ODER(a; ', cursor=8,
                                   funktion='ODER', fett='[Wort2]')])['schritte'][0]
        other = QWidget()
        other.show()
        other.activateWindow()
        QTest.qWaitForWindowActive(other)
        runner = SimpleNamespace(window=self.window, extra={})
        action(runner, step)
        self.assertTrue(runner.extra['aktiv'])
        self.assertEqual(runner.extra['funktion'], 'ODER')
        other.close()

        runner = SimpleNamespace(window=self.window, extra={})
        with mock.patch.object(self.window, 'isActiveWindow', return_value=False), \
                mock.patch.object(self.window, 'activateWindow'):
            with self.assertRaisesRegex(AssertionError, 'App-Fenster nicht im Vordergrund'):
                action(runner, step)
        self.assertFalse(runner.extra['aktiv'])
        self.assertNotIn('funktion', runner.extra)
        self.assertEqual(self.window.search_input.text(), '')

    def run_line_step(self, **values):
        from document_search.testlauf import validate_plan
        from document_search.testlauf_44_o2 import action

        runner = SimpleNamespace(window=self.window, extra={})
        action(runner, validate_plan([values])['schritte'][0])
        return runner.extra

    def test_formula_line_keeps_words_clickable(self):
        values = self.run_line_step(aktion='operatoren_formel', suchtext='Strom (Rechnung OR Angebot) -Entwurf 2024',
                                    formel='Strom · ODER(Rechnung; Angebot) · NICHT(Entwurf) · 2024',
                                    woerter=['Strom', 'Rechnung', 'Angebot', 'Entwurf', '2024'])
        # Auftrag 44 Nacharbeit (6): Funktionsname als ``function``, „(“ als eigenes Stück.
        self.assertEqual(values['sichtbar'][:4], ['Strom', '·', 'ODER', '('])
        nested = self.run_line_step(aktion='operatoren_formel', suchtext='ODER(Rechnung Strom; NICHT(Entwurf))',
                                    formel='ODER(UND(Rechnung; Strom); NICHT(Entwurf))')
        self.assertEqual(nested['woerter'], ['Rechnung', 'Strom', 'Entwurf'])
        self.assertFalse(nested['gekuerzt'])
        self.assertEqual(self.window.search_input.text(), '')
        self.assertFalse(self.transport.requests)

    def test_long_formula_stops_after_two_lines_with_tooltip(self):
        text = ' '.join(f'ODER(Rechnung{i}; Angebot{i})' for i in range(14))
        values = self.run_line_step(aktion='operatoren_umbruch', suchtext=text, gekuerzt=True)
        self.assertEqual(values['zeilen'], 2)
        self.assertTrue(values['tooltip'].startswith('ODER(Rechnung0; Angebot0) · ODER(Rechnung1'))
        self.assertLess(len(values['woerter']), 28)
        short = self.run_line_step(aktion='operatoren_umbruch', suchtext='ODER(a; b)', gekuerzt=False)
        self.assertEqual((short['zeilen'], short['tooltip']), (1, ''))

    def test_pair_and_legacy_operators_are_highlighted(self):
        values = self.run_line_step(aktion='operatoren_paar', suchtext='ODER(a; "b c") OR d', cursor=5,
                                    paar=[[4, 5], [13, 14]], alte_operatoren=[[15, 17]])
        self.assertEqual(values['platzhalter'], [])
        quotes = self.run_line_step(aktion='operatoren_paar', suchtext='ODER(a; "b c")', cursor=9,
                                    paar=[[8, 9], [12, 13]])
        self.assertEqual(quotes['alte_operatoren'], [])
        self.run_line_step(aktion='operatoren_paar', suchtext='ODER(a; b', cursor=5, paar=[])
        self.assertFalse(self.window.search_input.highlights('pair'))

    def test_placeholders_are_marked_and_never_searched(self):
        values = self.run_line_step(aktion='operatoren_platzhalter', suchtext='ODER(Rechnung; [Wort2]; …) Wort1',
                                    platzhalter=[[15, 22], [24, 25], [27, 32]], formel='ODER(Rechnung)',
                                    woerter=['Rechnung'])
        self.assertEqual((values['anfrage'], values['gesucht']), ('Rechnung', ['Rechnung']))
        only = self.run_line_step(aktion='operatoren_platzhalter', suchtext='ODER(Wort1; [Wort2])',
                                  platzhalter=[[5, 10], [12, 19]], formel='')
        self.assertEqual(only['fehler'], 'Platzhalter durch Suchwörter ersetzen')
        self.assertFalse(self.transport.requests)

    def test_operator_error_action_reads_mark_and_result_heading(self):
        from document_search.testlauf import validate_plan
        from document_search.testlauf_44_o2 import action

        runner = SimpleNamespace(window=self.window, extra={})
        for text, message, marker in (
            ('NICHT(Entwurf; Kopie)', 'NICHT erwartet ein Argument', ';'),
            ('ODER(Rechnung, Angebot)', 'Argumente mit ; trennen', ','),
            ('Strom ODER (Rechnung; Angebot)', 'Klammer direkt nach ODER', ';'),
        ):
            with self.subTest(text=text):
                start = text.index(marker)
                step = dict(aktion='operatoren_fehler', suchtext=text, meldung=message,
                            bereich=[start, start + 1])
                action(runner, validate_plan([step])['schritte'][0])
                self.assertEqual(runner.extra['markierungen'], [[start, start + 1]])
                self.assertEqual(runner.extra['wellig'], [])
                self.assertFalse(self.window.search_input.highlights('error'))
                self.assertNotEqual(self.window.results_heading.pane_header.detail.text(), 'nicht gesucht')
        self.assertFalse(self.transport.requests)

    def test_help_rows_come_from_supported_date_forms(self):
        from document_search.search.native_time import EXAMPLES, SUPPORTED

        patterns = dict(self.window.search_help_popup().insert_buttons)
        for key in SUPPORTED:
            self.assertIn(EXAMPLES[key][0], patterns)
        labels = [w.text() for w in self.window.search_help_popup().findChildren(type(self.window.status))]
        self.assertTrue(any("last week" in text for text in labels))
        self.assertTrue(any("?nvoice" == text for text in labels))

    def test_search_button_needs_a_word_even_with_conditions(self):
        self.window.nas_filters.set_conditions(
            (dict(field="SYNOMDExtension", operator="exact", value="pdf", end=""),)
        )
        self.window.search_input.setText("")
        self.window.prepare_query()
        self.assertFalse(self.window.search_button.isEnabled())
        self.window.start_search()
        self.assertFalse(self.transport.requests)
        self.assertIn("search term", self.window.status.text())
        self.window.search_input.setText("Urlaub")
        self.assertTrue(self.window.search_button.isEnabled())

    def test_certain_syntax_errors_block_and_name_the_cause(self):
        # Auftrag 44 Nacharbeit (3): beim Tippen keine Meldung; das Abschicken sucht nicht und nennt den
        # Grund rot in „Gesucht wird“.
        for text in ("Urlaub)", '""', "Urlaub AND", "NICHT(Entwurf; Kopie)"):
            with self.subTest(text=text):
                self.window.search_input.setText(text)
                self.assertTrue(self.window.search_button.isEnabled())
                self.assertFalse(self.window.slow_query_notice.isVisible())
                self.window.start_search()
                self.assertFalse(self.transport.requests)
                items = self.window.search_bar.word_line.visible_items()
                self.assertEqual([item['kind'] for item in items], ['error'])
                self.assertTrue(self.window.search_bar.syntax_blocked)
        self.window.search_input.setText("E-Mail C++")
        self.assertTrue(self.window.search_button.isEnabled())

    def test_missing_closing_punctuation_keeps_search_available(self):
        for text, expected, message in (
            ('ODER(Urlaub; Beispielland', '(Urlaub || Beispielland)', 'Klammer ergänzt'),
            ('"offen', '"offen"', 'Anführungszeichen ergänzt'),
        ):
            with self.subTest(text=text):
                from document_search.testlauf_44_o2 import show_text
                show_text(self.window, text)
                self.assertTrue(self.window.search_button.isEnabled())
                # Auftrag 44 Nacharbeit (4): grün hinter der Formel statt eigener Zeile.
                self.assertFalse(self.window.slow_query_notice.isVisible())
                items = self.window.search_bar.word_line.visible_items()
                self.assertEqual(items[-1], {'text': message, 'kind': 'notice'})
                self.assertEqual(self.window.prepared_query().keyword(text), expected)

    def test_german_operator_can_be_submitted_directly(self):
        self.window.search_input.setText("Urlaub UND Beispielland")
        self.assertTrue(self.window.search_button.isEnabled())
        self.assertFalse(self.window.slow_query_notice.isVisible())
        query = self.window.prepared_query()
        self.assertEqual(query.keyword(query.text), '(Urlaub && Beispielland)')

    def test_lowercase_operator_hint_explains_the_word_and_offers_correction(self):
        for word, after in (("or", "angebot"), ("not", "entwurf")):
            with self.subTest(word=word):
                self.window.search_input.setText(f"rechnung {word} {after}")
                notice = self.window.slow_query_notice
                replacement = word.upper()
                self.assertIn(
                    f"“{word}” is searched as a word. Write {replacement} to use it as an operator.",
                    notice.text(),
                )
                self.assertIn(f'href="fix:0">Insert {replacement}</a>', notice.text())
                notice.linkActivated.emit("fix:0")
                self.assertEqual(self.window.search_input.text(), f"rechnung {replacement} {after}")
        self.assertFalse(self.transport.requests)

    def test_inserted_pattern_undoes_in_one_step(self):
        """Runde S-c3 (2): Einfügen aus der Hilfe wie Tippen; Strg+Z nimmt es in einem Schritt zurück,
        Strg+Y wiederholt es, getippter Text davor bleibt."""
        field = self.window.search_input
        field.clear()
        field.setFocus()
        QTest.keyClicks(field, "Urlaub")
        edited = []
        field.textEdited.connect(edited.append)
        field.insert_pattern("Rechnung OR Begriff", "Begriff")
        self.assertEqual((field.text(), field.selectedText()), ("Urlaub Rechnung OR Begriff", "Begriff"))
        self.assertEqual(edited, ["Urlaub Rechnung OR Begriff"])
        QTest.keyClick(field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(field.text(), "Urlaub")
        QTest.keyClick(field, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(field.text(), "Urlaub Rechnung OR Begriff")
        field.clear()
        QTest.keyClicks(field, "Urlaub Entwurf")
        # Auftrag 44 Nacharbeit (5): Beschriftung ohne „(NOT)“, Funktionsform.
        {a.text(): a for a in field.operator_actions()}[SearchBarTexts.tr("Exclude")].trigger()
        self.assertEqual(field.text(), "Urlaub NICHT(Entwurf)")
        QTest.keyClick(field, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(field.text(), "Urlaub Entwurf")

    def test_context_menu_operators_change_only_the_text(self):
        field = self.window.search_input
        field.setText("Urlaub Entwurf")
        field.setSelection(7, 7)
        actions = {a.text(): a for a in field.operator_actions()}
        # Auftrag 44 Nacharbeit (5): Beschriftungen ohne „(NOT)“/„(OR)“, Funktionsform, Platzhalter „Begriff“.
        actions[SearchBarTexts.tr("Exclude")].trigger()
        self.assertEqual(field.text(), "Urlaub NICHT(Entwurf)")
        field.setCursorPosition(2)
        {a.text(): a for a in field.operator_actions()}[SearchBarTexts.tr("Add alternative")].trigger()
        term = SearchBarTexts.tr("term", "placeholder for an alternative word")
        self.assertEqual(field.text(), f"ODER(Urlaub; {term}) NICHT(Entwurf)")
        self.assertEqual(field.selectedText(), term)
        field.setText("Urlaub")
        field.setCursorPosition(3)
        {a.text(): a for a in field.operator_actions()}["Word prefix (*)"].trigger()
        self.assertEqual(field.text(), "Urlaub*")
        field.setText("")
        self.assertTrue(all(not a.isEnabled() for a in field.operator_actions()))
        self.assertFalse(self.transport.requests)

    def test_similar_terms_toggle_lives_in_the_mode_menu(self):
        mode = self.window.mode
        self.assertNotIn(self.window.expand_check, mode.menu().actions());self.assertTrue(self.window.expand_check.isCheckable())
        self.window.expand_check.setChecked(True)
        self.assertTrue(self.window.expand_check.isChecked())
        self.assertEqual(self.window.expand_check.text(),"Related terms")
        self.assertTrue(self.window.prepared_query().expand)
        mode.setCurrentIndex(mode.findData("content"))
        self.assertEqual(self.window.prepared_query().mode, "content")

    def test_one_notice_at_a_time_with_fixed_priority(self):
        # Auftrag 44 Nacharbeit (3): Syntaxfehler stehen nach dem Abschicken in „Gesucht wird“, nie hier.
        self.window.search_input.setText("(?rlaub 2024))")
        self.assertFalse(self.window.slow_query_notice.isVisible())
        self.window.search_input.setText("?rlaub 2024")
        self.assertIn("start of a word", self.window.slow_query_notice.text())
        self.window.search_input.setText("Urlaub 2024")
        self.assertIn("date filter", self.window.slow_query_notice.text())
        self.window.nas_filters.set_conditions(
            (dict(field="SYNOMDContentModificationDate", operator="atleast", value="2024-01-01", end=""),)
        )
        self.window.prepare_query()
        self.assertEqual(self.window.slow_query_notice.property("level"), "warning")
        self.assertIn("AND", self.window.slow_query_notice.text())
        visible = [
            w for w in (self.window.slow_query_notice, self.window.few_notice) if w.isVisible()
        ]
        self.assertEqual(len(visible), 1)

    def test_sent_request_is_unchanged_for_every_known_text(self):
        # Time-of-day words would differ between the two computations.
        skip = re.compile(r"now|tonight|night|sec|min|hour", re.IGNORECASE)
        for text in test_texts():
            if skip.search(text) or not text.strip() or len(text) > 1024:
                continue
            reference = request_for(NasQuery(text=text.strip()))
            with self.subTest(text=text):
                self.transport.requests.clear()
                self.transport.responses = [page([hit()])]
                self.window.search_input.setText(text)
                if not self.window.search_button.isEnabled():
                    continue
                self.window.start_search()
                self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending)
                sent = self.transport.requests[0]
                self.assertEqual({k: sent[k] for k in reference}, reference)
