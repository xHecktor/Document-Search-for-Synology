"""Auftrag 44, Nacharbeit nach der Sichtprüfung, Teil App (Zweig V)."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import unittest

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

import tests.test_ui as ui_tests
from document_search.i18n import using_language
from document_search.search.expression import parse_expression
from document_search.ui.search_operator_hint import completion_at, operator_hint_at


class CompletionRuleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(using_language(self.app, 'de'))

    def names(self, text, cursor=None):
        cursor = len(text) if cursor is None else cursor
        return completion_at(text, cursor, parse_expression(text).tokens)[0]

    def test_only_uppercase_words_outside_quotes_get_names(self):
        self.assertEqual(self.names('O'), ('ODER',))
        self.assertEqual(self.names('Strom N'), ('NICHT',))
        self.assertEqual(self.names('U'), ('UND',))
        # Runde 2 (3): ein vollständiger Name bekommt keine Liste.
        for text in ('ODER', 'Strom UND', 'NICHT'):
            with self.subTest(text=text):
                self.assertEqual(self.names(text), ())
        self.assertEqual(self.names('OD'), ('ODER',))
        self.assertEqual(self.names('NIC'), ('NICHT',))

    def test_cursor_behind_the_text_is_clamped(self):
        # Runde 2 (2): Cursor aus einem neueren, längeren Stand als der Text (0480/2).
        text = 'qy zor reifn rechung '
        self.assertEqual(completion_at(text, len(text) + 1, parse_expression(text).tokens)[0], ())
        for text in ('o', 'Od', 'oder', 'Strom n', '"O', '"Strom O', 'X', 'ODER(', 'Strom ', 'A1O'):
            with self.subTest(text=text):
                self.assertEqual(self.names(text), ())
        self.assertEqual(self.names('"a" O'), ('ODER',))
        self.assertEqual(self.names('ODER(a)', 2), ())

    def test_hint_is_anchored_at_the_innermost_name(self):
        text = 'Strom ODER(Rechnung; NICHT('
        hint, anchor = operator_hint_at(parse_expression(text).tokens, len(text))
        self.assertEqual((hint, anchor), ('NICHT(<b>Wort1</b>)', text.index('NICHT')))
        hint, anchor = operator_hint_at(parse_expression('ODER(a; ').tokens, 8)
        self.assertEqual((hint, anchor), ('ODER(Wort1; <b>[Wort2]</b>; …)', 0))
        self.assertEqual(operator_hint_at(parse_expression('a b').tokens, 3), ('', None))


class SearchBarPopupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def focus(self):
        self.window.activateWindow()
        QTest.qWaitForWindowActive(self.window)
        field = self.window.search_input
        field.clear()
        field.setFocus()
        self.app.processEvents()
        return field

    def geometry(self):
        bar, filters = self.window.search_bar, self.window.search_bar.word_line
        return (bar.mapTo(self.window, bar.rect().topLeft()).y(), bar.height(),
                filters.mapTo(self.window, filters.rect().topLeft()).y())

    def test_hint_floats_without_moving_the_search_bar(self):
        field = self.focus()
        before = self.geometry()
        QTest.keyClicks(field, 'Strom ODER(Rechnung; ')
        self.app.processEvents()
        state = field.popup_state()
        self.assertTrue(state['sichtbar'])
        self.assertEqual(state['hinweis'], 'ODER(Word1; [Word2]; …)')
        self.assertFalse(hasattr(self.window.search_bar, 'operator_hint'))
        self.assertEqual(self.geometry(), before)
        QTest.keyClicks(field, 'NICHT(')
        self.assertEqual(field.popup_state()['hinweis'], 'NICHT(Word1)')
        self.assertEqual(self.geometry(), before)

    def test_uppercase_word_lists_names_and_enter_inserts_the_call(self):
        field = self.focus()
        before = self.geometry()
        QTest.keyClicks(field, 'Strom N')
        self.app.processEvents()
        self.assertEqual(field.popup_state()['liste'], ['NOT'])
        QTest.keyClick(field, Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertEqual(field.text(), 'Strom NOT(')
        self.assertEqual(field.cursorPosition(), len('Strom NOT('))
        state = field.popup_state()
        self.assertEqual((state['liste'], state['hinweis']), ([], 'NOT(Word1)'))
        self.assertEqual(self.geometry(), before)
        self.assertFalse(self.transport.requests)

    def test_older_signal_text_after_a_replaced_word_does_not_crash(self):
        """Runde 2 (2, 0480/2): Leertaste nach „rechung“; ein früher verbundener Empfänger ersetzt das Wort,
        dann kommt der ältere Text aus ``textEdited`` mit dem Cursor des neuen, längeren Texts."""
        field = self.focus()
        bar = self.window.search_bar
        field.setText('qy zor reifn Rechnung ')
        field.setCursorPosition(len(field.text()))
        bar.update_function_names('qy zor reifn rechung ')
        self.assertEqual(field.completions(), [])
        field.textEdited.connect(lambda _text: field.text().endswith('rechung ') and field.setText(
            'qy zor reifn Rechnung '))
        field.clear()
        QTest.keyClicks(field, 'qy zor reifn rechung ')
        self.assertEqual(field.text(), 'qy zor reifn Rechnung ')
        QTest.keyClicks(field, 'O')
        self.assertEqual(field.completions(), ['OR'])

    def test_full_name_has_no_list_and_enter_searches(self):
        field = self.focus()
        QTest.keyClicks(field, 'Strom UND')
        self.app.processEvents()
        self.assertEqual(field.popup_state()['liste'], [])
        QTest.keyClick(field, Qt.Key.Key_Return)
        # Enter schickt ab (hier mit der Meldung zum fehlenden Suchbegriff), statt einen Namen einzusetzen.
        self.wait(lambda: self.window.search_bar.shown_errors(), timeout=10)
        self.assertEqual(field.text(), 'Strom UND')

    def test_lowercase_or_quoted_words_never_list_names(self):
        field = self.focus()
        for text in ('Strom o', '"O'):
            with self.subTest(text=text):
                field.clear()
                QTest.keyClicks(field, text)
                self.assertEqual(field.popup_state()['liste'], [])

    def test_tab_and_arrows_choose_a_name(self):
        field = self.focus()
        QTest.keyClicks(field, 'O')
        self.assertEqual(field.completions(), ['OR'])
        QTest.keyClick(field, Qt.Key.Key_Tab)
        self.assertEqual(field.text(), 'OR(')
        self.assertIs(QApplication.focusWidget(), field)

    def test_set_text_drops_the_list(self):
        field = self.focus()
        QTest.keyClicks(field, 'O')
        field.setText('Rechnung')
        self.assertEqual(field.completions(), [])


class SubmitErrorTests(unittest.TestCase):
    """Nacharbeit 3, 4 und 6: Fehler erst beim Abschicken, „Klammer ergänzt“, Funktionsnamen."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def show(self, text):
        from document_search.testlauf_44_o2 import show_text
        show_text(self.window, text)
        return self.window.search_bar.word_line.visible_items()

    def test_typing_an_unfinished_call_shows_no_error(self):
        items = self.show('ODER(Rechnung; ')
        line = self.window.search_bar.word_line
        self.assertEqual(items, [])
        from document_search.ui.search_bar import SearchBarTexts
        self.assertEqual(line.empty.text(), SearchBarTexts.tr('(no search yet)'))
        self.assertEqual(self.window.search_input.highlights('error'), [])
        self.assertFalse(self.window.slow_query_notice.isVisible())
        self.assertTrue(self.window.search_button.isEnabled())
        self.assertNotEqual(self.window.results_heading.pane_header.detail.text(), 'not searched')

    def test_submit_shows_the_error_in_the_line_and_clears_results(self):
        from tests.test_client import hit, page
        self.transport.responses = [page([hit()], 1)]
        ui_tests.UiTests.search(self, 'Strom')
        self.assertEqual(self.window.model.rowCount(), 1)
        text = 'NICHT(Entwurf; Kopie)'
        self.show(text)
        self.assertEqual(self.window.search_input.highlights('error'), [])
        requests = len(self.transport.requests)
        QTest.keyClick(self.window.search_input, Qt.Key.Key_Return)
        self.wait(lambda: self.window.search_bar.shown_errors())
        items = self.window.search_bar.word_line.visible_items()
        self.assertEqual([item['kind'] for item in items], ['error'])
        self.assertIn('NICHT expects one argument', items[0]['text'])
        self.assertFalse([link for link in self.window.search_bar.word_line.links() if link.isVisible()])
        start = text.index(';')
        self.assertEqual(self.window.search_input.highlights('error'), [(start, start + 1)])
        self.assertEqual(self.window.model.rowCount(), 0)
        self.assertEqual(self.window.results_heading.pane_header.detail.text(), 'not searched')
        self.assertEqual(len(self.transport.requests), requests)
        self.assertFalse(self.window.slow_query_notice.isVisible())
        QTest.keyClicks(self.window.search_input, ' ')
        self.assertEqual(self.window.search_input.highlights('error'), [])
        self.assertNotEqual(self.window.results_heading.pane_header.detail.text(), 'not searched')

    def test_completed_bracket_is_a_notice_after_the_formula(self):
        items = self.show('ODER(Rechnung; Angebot')
        self.assertEqual(items[-1], {'text': 'Closing parenthesis added', 'kind': 'notice'})
        self.assertEqual(items[0], {'text': 'OR', 'kind': 'function'})
        self.assertEqual(items[1], {'text': '(', 'kind': 'syntax'})
        self.assertFalse(self.window.slow_query_notice.isVisible())
        self.assertEqual(self.window.search_bar.word_line.full_text(), 'OR(Rechnung; Angebot)')

    def test_function_names_are_highlighted_and_legacy_keeps_operator(self):
        field = self.window.search_input
        self.show('Strom ODER(a; b) c OR d')
        self.assertEqual(field.highlights('function'), [(6, 10)])
        self.assertEqual(field.highlights('operator'), [(19, 21)])
        items = self.window.search_bar.word_line.visible_items()
        self.assertEqual([item['text'] for item in items if item['kind'] == 'function'], ['OR', 'AND', 'OR'])


class PlaceholderTests(unittest.TestCase):
    """Nacharbeit 5: Kontextmenü fügt Funktionen ein; „Begriff“ ist eingefügter Platzhalter."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def action(self, label):
        field = self.window.search_input
        return next(action for action in field.operator_actions() if action.text() == label)

    def term(self):
        from document_search.ui.search_bar import SearchBarTexts
        return SearchBarTexts.tr('term', 'placeholder for an alternative word')

    def test_menu_labels_and_exclude(self):
        field = self.window.search_input
        field.setText('Strom Entwurf')
        field.setCursorPosition(8)
        labels = [action.text() for action in field.operator_actions()]
        self.assertNotIn('(OR)', ' '.join(labels))
        self.assertNotIn('(NOT)', ' '.join(labels))
        from document_search.ui.search_bar import SearchBarTexts
        self.action(SearchBarTexts.tr('Exclude')).trigger()
        self.assertEqual(field.text(), 'Strom NOT(Entwurf)')
        self.assertEqual(field.inserted_spans(), [])

    def add_alternative(self):
        from document_search.ui.search_bar import SearchBarTexts
        field = self.window.search_input
        field.setText('Strom Rechnung')
        field.setCursorPosition(8)
        self.action(SearchBarTexts.tr('Add alternative')).trigger()
        return field

    def test_alternative_inserts_a_selected_placeholder(self):
        field = self.add_alternative()
        term = self.term()
        self.assertEqual(field.text(), f'Strom OR(Rechnung; {term})')
        start = field.text().index(term)
        self.assertEqual(field.selectedText(), term)
        self.assertEqual(field.inserted_spans(), [(start, start + len(term))])
        self.assertIn((start, start + len(term)), field.highlights('placeholder'))
        self.assertEqual(self.window.search_bar.search_text(), 'Strom OR(Rechnung)')
        QTest.keyClicks(field, 'Angebot')
        self.assertEqual(field.text(), 'Strom OR(Rechnung; Angebot)')
        self.assertEqual(field.inserted_spans(), [])
        self.assertEqual(self.window.search_bar.search_text(), field.text())

    def test_typed_placeholder_word_is_searched(self):
        field = self.window.search_input
        term = self.term()
        field.setText(f'Strom OR(Rechnung; {term})')
        self.assertEqual(field.inserted_spans(), [])
        self.assertEqual(self.window.prepared_query().text, field.text())

    def test_unchanged_placeholder_is_not_searched_and_named(self):
        from tests.test_client import hit, page
        field = self.add_alternative()
        term = self.term()
        start = field.text().index(term)
        field.setCursorPosition(0)
        QTest.keyClicks(field, 'X ')
        start += 2
        self.assertEqual(field.inserted_spans(), [(start, start + len(term))])
        self.transport.responses = [page([hit()], 1)]
        QTest.mouseClick(self.window.search_button, Qt.MouseButton.LeftButton)
        self.wait(lambda: not self.window.jobs and not self.window.prefetch_pending, timeout=30)
        self.assertTrue(self.transport.requests)
        keyword = str(self.transport.requests[0])
        self.assertNotIn(term, keyword)
        self.assertIn('Rechnung', keyword)
        self.assertEqual(field.highlights('error'), [(start, start + len(term))])
        items = self.window.search_bar.word_line.visible_items()
        self.assertEqual(items[-1]['kind'], 'error')
        self.assertIn(term, items[-1]['text'])
        words = [link.text_value() for link in self.window.search_bar.word_line.links()
                 if link.isVisibleTo(self.window.search_bar.word_line)]
        self.assertEqual(words, ['X', 'Strom', 'Rechnung'])
        field.setCursorPosition(0)
        QTest.keyClicks(field, 'Y')
        self.assertEqual(field.highlights('error'), [])


class ScopeTests(unittest.TestCase):
    """Nacharbeit 8: Umfang sichtbar nur bei Abweichung, voller Umfang immer im Tooltip."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def tooltip(self):
        """Text, den das Tooltip-Ereignis über „Gesucht wird:“ anzeigt."""
        from PySide6.QtCore import QEvent, QPoint
        from PySide6.QtGui import QHelpEvent
        from PySide6.QtWidgets import QToolTip
        label = self.window.search_bar.word_line.label
        QToolTip.hideText()
        QApplication.sendEvent(label, QHelpEvent(QEvent.Type.ToolTip, QPoint(2, 2), label.mapToGlobal(QPoint(2, 2))))
        text = QToolTip.text() if QToolTip.isVisible() else ''
        QToolTip.hideText()
        return text

    def test_default_scope_is_only_in_the_tooltip(self):
        from document_search.testlauf_44_o2 import show_text
        self.window.mode.setCurrentIndex(self.window.mode.findData('all'))
        show_text(self.window, 'Strom Rechnung')
        state = self.window.search_bar.word_line.scope_state()
        self.assertFalse(state['sichtbar'])
        self.assertEqual(state['text'], '')
        self.assertIn('in name or content', self.window.search_bar.word_line.tooltip())
        self.assertIn('in name or content', self.tooltip())

    def test_other_mode_is_shown_short(self):
        from document_search.testlauf_44_o2 import show_text
        self.window.mode.setCurrentIndex(self.window.mode.findData('name'))
        show_text(self.window, 'Strom')
        state = self.window.search_bar.word_line.scope_state()
        self.assertTrue(state['sichtbar'])
        self.assertTrue(state['text'].endswith('in the filename'))
        self.assertIn('in the filename', self.tooltip())
        self.window.mode.setCurrentIndex(self.window.mode.findData('all'))


class SpellingScopeTests(unittest.TestCase):
    """Runde 2 (5): Schreibweisen nur im Tooltip; in der Zeile nur „ohne Schreibweisen“ bei Abweichung."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def show(self, mode, exact_terms=()):
        from dataclasses import replace
        bar = self.window.search_bar
        # „Wie getippt“ zitiert das Wort in der Anfrage; zitierte Wörter bekommen keine Schreibweisen.
        bar.spellings_note = lambda text, mode, exact_terms=(): '' if '"' in text else 'Schreibweisen in the filename'
        self.window.mode.setCurrentIndex(self.window.mode.findData(mode))
        self.window.search_input.setText('Strom')
        query = replace(self.window.prepared_query(), exact_terms=exact_terms)
        bar.show_interpretation(self.window.search_flow_part.interpretation(), query)
        self.addCleanup(self.window.mode.setCurrentIndex, self.window.mode.findData('all'))
        return bar.word_line.scope_state(), bar.word_scope_full

    def test_spellings_only_in_the_tooltip(self):
        from document_search.ui.search_bar import SearchBarTexts
        state, full = self.show('all')
        self.assertFalse(state['sichtbar'])
        self.assertIn('Schreibweisen in the filename', full)
        state, full = self.show('name')
        self.assertEqual(state['text'], SearchBarTexts.tr('only %1').replace('%1', 'in the filename'))
        self.assertIn('Schreibweisen in the filename', full)

    def test_spellings_switched_off_for_this_search(self):
        from document_search.ui.search_bar import SearchBarTexts
        state, full = self.show('all', exact_terms=('Strom',))
        self.assertEqual(state['text'], SearchBarTexts.tr('without spellings'))
        self.assertNotIn('Schreibweisen', full)


class FooterTests(unittest.TestCase):
    """Runde 2 (1): „Details“ direkt links der Ladeknöpfe; nichts hält Platz, wenn es verborgen ist."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def present(self, text, loading, buttons):
        window = self.window
        window.load_state.setText(text)
        window.load_state.setVisible(bool(text))
        window.progress.setVisible(loading)
        window.next_button.setVisible(buttons)
        window.more_button.setVisible(buttons)
        for _ in range(3):
            self.app.processEvents()
        window.result_status.layout().activate()
        self.app.processEvents()

    def test_details_next_to_the_load_buttons(self):
        from PySide6.QtCore import QPoint
        from document_search.testlauf_suchwoerter import details_gap_right
        from document_search.ui.kit import tokens

        window = self.window
        window.resize(1400, 800)
        window.show()
        details = window.result_status.details_button
        states = {
            'laden': ('', True, False),
            'angehalten': ('Laden angehalten', False, True),
            'fertig': ('', False, False),
            'schritt': ('Ladeschritt fertig', False, True),
            'unvollstaendig': ('unvollständig: 3.000 Treffer', False, True),
        }
        places = {}
        for name, (text, loading, buttons) in states.items():
            self.present(text, loading, buttons)
            self.assertFalse(window.status_footer.stacked, name)
            places[name] = details.mapTo(window, QPoint()).x()
            with self.subTest(zustand=name):
                self.assertEqual(details_gap_right(window), tokens.SPACE_S)
                if buttons:
                    self.assertEqual(places[name] + details.width() + tokens.SPACE_S,
                                     window.next_button.mapTo(window, QPoint()).x())
                if text:
                    self.assertLess(window.load_state.mapTo(window, QPoint()).x(), places[name])
        # „Details“ rückt nur mit den Ladeknöpfen, nicht mit Zustandstext oder Ladebalken.
        self.assertEqual(places['laden'], places['fertig'])
        self.assertEqual(len({places["angehalten"], places["schritt"], places["unvollstaendig"]}), 1, places)
        self.assertLess(places['angehalten'], places['fertig'])
        order = [window.result_status.summary, window.load_state, details, window.next_button,
                 window.more_button]
        xs = [widget.mapTo(window, QPoint()).x() for widget in order]
        self.assertEqual(xs, sorted(xs))
        # Verborgen hält nichts Platz: ohne Zustandstext reicht die Zählung bis an „Details“.
        self.present('', False, False)
        summary = window.result_status.summary_slot
        self.assertEqual(summary.mapTo(window, QPoint(summary.width(), 0)).x() + tokens.SPACE_S,
                         details.mapTo(window, QPoint()).x())


class TermsWindowTests(unittest.TestCase):
    """Nacharbeit 7: Rangfolge, gebündelter Filter, Index ohne lange C-Aufrufe, Knopf „„Wort“ zurücksetzen“."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, folder, lookup):
        from pathlib import Path
        from document_search.search.related_terms import TermsStore, Thesaurus
        from document_search.ui.terms_dialog import TermsDialog

        store = TermsStore(Path(folder) / 'terms.json')
        dictionary = Thesaurus(Path(folder) / 'dict.txt')
        dictionary.lookup = lookup
        dialog = TermsDialog(store, dictionary)
        self.addCleanup(dialog.close)
        return dialog, store

    def test_ranking_exact_prefix_inner_then_terms(self):
        from document_search.ui.terms_dialog import ranked

        words = ('atest', 'best', 'test', 'testen', 'xyz')
        rows = ('atest', 'test', 'testen', 'xyz')
        self.assertEqual(ranked(rows, 'test', words, words), ('test', 'testen', 'atest', 'xyz'))
        self.assertEqual(ranked(rows, '', words, words), rows)

    def test_exact_word_first_in_window_and_typing_is_bundled(self):
        import tempfile
        from document_search.ui.terms_dialog import FILTER_DELAY_MS

        lookup = {f'a{index:03}test': ['Begriff'] for index in range(30)}
        lookup.update({'test': ['Probe'], 'testlauf': ['Probe'], 'zahl': ['test']})
        with tempfile.TemporaryDirectory() as folder:
            dialog, _store = self.dialog(folder, lookup)
            dialog.search.setText('test')
            self.assertTrue(dialog.filter_timer.isActive())
            self.assertEqual(dialog.filter_timer.interval(), FILTER_DELAY_MS)
            self.assertEqual(dialog.filter_times, [])
            dialog.filter_timer.timeout.emit()
            rows = dialog.model.rows
            self.assertEqual(rows[:2], ('test', 'testlauf'))
            self.assertEqual(rows[-1], 'zahl')
            self.assertEqual(len(dialog.filter_times), 1)
            self.assertFalse(dialog.filter_timer.isActive())

    def test_reset_word_button_shown_and_disabled_without_changes(self):
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            dialog, store = self.dialog(folder, {'urlaub': ['Ferien', 'Reise']})
            dialog.select('urlaub')
            self.assertFalse(dialog.reset_word.isHidden())
            self.assertFalse(dialog.reset_word.isEnabled())
            self.assertEqual(dialog.reset_word.text(), f'Reset “{dialog.display_word()}”')
            store.add('Urlaub', 'Auszeit')
            dialog.select('urlaub')
            self.assertTrue(dialog.reset_word.isEnabled())

    def test_language_labels_cached_per_code(self):
        from unittest import mock
        from document_search.ui import terms_dialog

        terms_dialog._LANGUAGE_LABELS.clear()
        with mock.patch('document_search.search.term_groups._language_name', side_effect=str.upper) as name:
            foreign = {f'wort{index}': ('en', 'fr') for index in range(500)}
            index = terms_dialog.DictionaryModel.build_index({}, (), foreign)
        self.assertEqual(name.call_count, 2)
        self.assertEqual(index[3]['wort1'], ('en', 'fr'))
        terms_dialog._LANGUAGE_LABELS.clear()

    def test_rows_shown_in_batches(self):
        """Runde 2 (6): die Liste legt nach dem Filtern nur ``ROW_BATCH`` Zeilen aus; weitere beim Blättern."""
        import tempfile
        from document_search.ui.terms_dialog import ROW_BATCH

        lookup = {f'wort{index:05}': ['Begriff'] for index in range(2 * ROW_BATCH + 10)}
        with tempfile.TemporaryDirectory() as folder:
            dialog, _store = self.dialog(folder, lookup)
            model = dialog.model
            dialog.refilter()
            self.assertEqual((model.rowCount(), len(model.rows)), (ROW_BATCH, len(lookup)))
            self.assertTrue(model.canFetchMore())
            model.fetchMore()
            self.assertEqual(model.rowCount(), 2 * ROW_BATCH)
            last = model.rows[-1]
            self.assertEqual(model.row_index(last).row(), len(lookup) - 1)
            self.assertFalse(model.canFetchMore())
            dialog.show_word(last)
            self.assertEqual(dialog.list.currentIndex().data(Qt.ItemDataRole.UserRole), last)

    def test_narrowing_finds_the_same_rows_as_a_fresh_filter(self):
        """Runde 2 (6): wird der Suchtext länger, sucht der Filter in den vorigen Treffern; gleiches Ergebnis."""
        import random
        import tempfile
        from document_search.ui.terms_dialog import DictionaryModel

        rnd = random.Random(7)
        syllables = ('re', 'ch', 'nung', 'ba', 'd', 'stro', 'm', 'ga', 's', 'ver', 'trag')
        words = sorted({''.join(rnd.choice(syllables) for _ in range(rnd.randint(2, 4))) for _ in range(800)})
        lookup = {word: rnd.sample(words, 3) for word in words}
        with tempfile.TemporaryDirectory() as folder:
            dialog, store = self.dialog(folder, lookup)
            store.add(words[0], 'Sonderbegriff')
            dialog.refresh()
            fresh = DictionaryModel(dialog.dictionary, store)
            for typed in ('r', 're', 'rec', 'rech', 're', 'rech nu', 'ba', 'bad', 'so', 'sonder'):
                for mode in (0, 1):
                    dialog.model.refilter(typed, mode, '', narrow=True)
                    fresh.refilter(typed, mode, '')
                    with self.subTest(text=typed, mode=mode):
                        self.assertEqual(dialog.model.rows, fresh.rows)
            self.assertEqual(dialog.model.rows, (words[0],))

    def test_index_search_text_read_once(self):
        """Runde 2 (6): Wort und Begriffe aus dem SQLite-Verzeichnis einmal lesen, gefiltert wird im Speicher."""
        import json
        import sqlite3
        import tempfile
        from contextlib import closing
        from pathlib import Path
        from unittest import mock
        from document_search.search.vocabulary_index import OpenThesaurusWords

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / 'open.sqlite3'
            with closing(sqlite3.connect(target)) as db, db:
                db.executescript('CREATE TABLE words(word TEXT PRIMARY KEY, value TEXT, search_text TEXT) WITHOUT ROWID;'
                                 'CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;')
                rows = {'Rechnung': ['Quittung', 'Beleg'], 'Bad': ['Badezimmer'], 'Strom': ['Elektrizität']}
                db.executemany('INSERT INTO words VALUES (?, ?, ?)', [
                    (word, json.dumps([terms, []]), (word + ' ' + ' '.join(terms)).casefold())
                    for word, terms in rows.items()])
                db.execute("INSERT INTO metadata VALUES ('count', '3')")
            lookup = OpenThesaurusWords(target)
            dialog, _store = self.dialog(folder, lookup)
            model = dialog.model
            self.assertEqual(model.haystacks, ('bad badezimmer', 'rechnung quittung beleg', 'strom elektrizität'))
            with mock.patch.object(OpenThesaurusWords, 'db', side_effect=AssertionError('SQL je Taste')):
                for typed in ('b', 'be', 'bel'):
                    model.refilter(typed, 0, '', narrow=True)
            self.assertEqual(model.rows, ('Rechnung',))
            model.refilter('ba', 0, '')
            self.assertEqual(model.rows, ('Bad',))

    @staticmethod
    def thesaurus(words):
        """Englischer LibreOffice-Thesaurus, nur Kopfwörter."""
        from types import SimpleNamespace
        return SimpleNamespace(language='en-US', entries=(None, words), contains=lambda word: False)

    def sqlite_dictionary(self, folder):
        """Runde 3: OpenThesaurus als SQLite-Verzeichnis (wie beim Anwender) und fremde Wörter eines Thesaurus."""
        from pathlib import Path
        from document_search.search.related_terms import Thesaurus
        from document_search.search.vocabulary_index import OpenThesaurusWords, write_index

        source = Path(folder) / 'openthesaurus.txt'
        lines = ['Rechnung;Quittung;Beleg', 'Bad;Badezimmer;Nasszelle', 'Strom;Elektrizität',
                 'Spülmaschine;Geschirrspüler;Abwaschmaschine']
        lines += [f'Wort{chr(97 + index % 26)}{chr(97 + index // 26)}b;Begriff{chr(97 + index % 26)}' for index in range(300)]
        source.write_text('\n'.join(lines), encoding='utf-8')
        target = Path(folder) / 'open.sqlite3'
        write_index('open', (source,), target)

        class Dictionary(Thesaurus):
            def ensure_loaded(self):
                pass

        dictionary = Dictionary(Path(folder) / 'dict.txt')
        dictionary.lookup = OpenThesaurusWords(target)
        dictionary.disabled_thesauri = ()
        # Einzelne Buchstaben wie in den LibreOffice-Thesauri: die erste Zeile nach „B“ ist „b“, nach „Ba“ fehlt sie.
        dictionary.mythes = [self.thesaurus(('b', 'r', 'd', 'd and c', 'd flat'))]
        return dictionary

    def test_typing_while_foreign_words_arrive_keeps_the_filter(self):
        """Runde 3 (1), 0610/6: kommen fremde Wörter (eigener Hintergrundauftrag) während des Tippens dazu,
        leerte ``refresh`` den Suchtext; danach stand nur „d“ im Feld. Erst „Rechnung“, dann in einem neuen
        Fenster „Bad“, Taste für Taste."""
        from document_search.search.related_terms import TermsStore
        from document_search.ui.terms_dialog import TermsDialog
        from tests.vocabulary_fixture import VocabularyDirectory

        with VocabularyDirectory() as folder:
            from pathlib import Path
            dictionary = self.sqlite_dictionary(folder)
            for word in ('Rechnung', 'Bad'):
                dictionary.mythes = [self.thesaurus(('b', 'r', 'd', 'd and c', 'd flat'))]
                store = TermsStore(Path(folder) / f'terms-{word}.json')
                dialog = TermsDialog(store, dictionary)
                self.addCleanup(dialog.close)
                dialog.show()
                words = len(dialog.model.rows)
                dialog.search.setFocus()
                for count, char in enumerate(word, 1):
                    QTest.keyClicks(dialog.search, char)
                    if count == 2:
                        # Die fremden Wörter kommen an, bevor der gebündelte Filter läuft.
                        dictionary.mythes = [self.thesaurus(('b', 'r', 'd', 'd and c', 'd flat', 'd major'))]
                        dialog.refresh()
                    dialog.filter_timer.timeout.emit()
                with self.subTest(wort=word):
                    rows = dialog.model.rows
                    self.assertEqual(dialog.search.text(), word)
                    self.assertEqual(rows[0].casefold(), word.casefold())
                    self.assertLess(len(rows), len(dialog.model.words))
                    self.assertGreater(len(dialog.model.words), words)
                dialog.close()

    def test_move_works_while_the_index_is_rebuilt(self):
        """Runde 3 (2), 0610/3: ``show_word`` während eines Neuaufbaus im Hintergrund ließ das Wort angefordert;
        Verschieben zeichnete das Wort danach nicht neu (vorher wie nachher). Neuaufbau nimmt die Suchtexte des
        vorigen Aufbaus, statt das Verzeichnis erneut zu lesen."""
        from pathlib import Path
        from unittest import mock
        from document_search.search.related_terms import TermsStore
        from document_search.search.vocabulary_index import OpenThesaurusWords
        from document_search.testlauf_44_b import _action, _shown
        from document_search.ui import deferred
        from document_search.ui.terms_dialog import TermsDialog
        from tests.vocabulary_fixture import VocabularyDirectory

        jobs = []

        def run_jobs(kinds=None):
            for job in [job for job in jobs if kinds is None or job[0] in kinds]:
                jobs.remove(job)
                job[2](job[1](None))

        with VocabularyDirectory() as folder, mock.patch.object(
                deferred, 'submit', lambda widget, kind, operation, callback, failed=None, **_: jobs.append(
                    (kind, operation, callback))):
            dictionary = self.sqlite_dictionary(folder)
            dictionary.background = True
            dialog = TermsDialog(TermsStore(Path(folder) / 'terms.json'), dictionary)
            dictionary.background = False  # Wortdaten ohne Vorbereitung; das Fenster baut weiter im Hintergrund
            self.addCleanup(dialog.close)
            dialog.show()
            QTest.qWait(50)
            run_jobs()
            run_jobs()
            self.assertIn('spülmaschine', dialog.model.rows)
            # Fremde Wörter ändern sich: Neuaufbau läuft (Auftrag bleibt offen), dann „Spülmaschine“ zeigen.
            dictionary.mythes = [self.thesaurus(('b', 'r', 'd', 'd major'))]
            dialog.refresh()
            run_jobs({'dictionary_foreign_words'})
            dialog.show_word('Spülmaschine')
            self.assertTrue(dialog._pending_index)
            group = next((group for group in dialog.groups if len(group.terms) >= 2), None)
            self.assertIsNotNone(group, [(g.kind, g.terms) for g in dialog.groups])
            first = group.terms[0]
            self.assertTrue(_action(dialog, first, 'Move down'))
            after = dict(_shown(dialog))
            self.assertEqual(after[group.title][1], first)
            self.assertEqual(dialog.current_word, 'Spülmaschine')
            with mock.patch.object(OpenThesaurusWords, 'search_texts', side_effect=AssertionError('neu gelesen')):
                run_jobs()
            self.assertEqual(dialog.model.haystacks[dialog.model.words.index('bad')], 'bad badezimmer nasszelle')
            self.assertEqual(dict(_shown(dialog))[group.title][1], first)


class TestlaufActionTests(unittest.TestCase):
    """Nacharbeit 9: Testlauf-Aktionen über Tasten, Messwerte aus dem Widget-Baum."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = ui_tests.UiTests.setUp
    tearDown = ui_tests.UiTests.tearDown
    wait = ui_tests.UiTests.wait

    def run_step(self, **step):
        from types import SimpleNamespace
        from document_search.testlauf import validate_plan

        self.window.activateWindow()
        QTest.qWaitForWindowActive(self.window)
        runner = SimpleNamespace(window=self.window, extra={})
        dispatch = __import__('document_search.testlauf_44_v', fromlist=['action'])
        if step['aktion'].startswith('operatoren_') and step['aktion'] not in dispatch.KEYS:
            from document_search.testlauf_44_o2 import action
        else:
            action = dispatch.action
        action(runner, validate_plan([step])['schritte'][0])
        return runner.extra

    def test_plan_validation(self):
        from document_search.errors import ConfigurationError
        from document_search.testlauf import validate_plan

        for step in (dict(aktion='operatoren_namensliste', suchtext='N', liste=['NICHT'], waehlen='enter',
                          danach='NICHT('),
                     dict(aktion='operatoren_kontextmenue', suchtext='Strom Rechnung', cursor=8, eintrag='alternative',
                          text='Strom ODER(Rechnung; Begriff)', platzhalter=[[21, 28]], gesucht='Strom ODER(Rechnung)'),
                     dict(aktion='operatoren_umfang', suchtext='Strom', modus='name', sichtbar=True,
                          angezeigt='Dateinamen', tooltip='Dateinamen'),
                     dict(aktion='begriffe_filter', suchwort='test', rang=1, je_taste_hoechstens_ms=100),
                     dict(aktion='operatoren_fehler', suchtext='ODER(a; b', hinweis='Klammer ergänzt')):
            with self.subTest(aktion=step['aktion']):
                validate_plan([step])
        for step in (dict(aktion='operatoren_namensliste', suchtext='n', liste=[], waehlen='enter'),
                     dict(aktion='operatoren_kontextmenue', suchtext='a', cursor=0, eintrag='OR'),
                     dict(aktion='operatoren_umfang', suchtext='a', sichtbar='ja'),
                     dict(aktion='begriffe_filter', suchwort=''),
                     dict(aktion='operatoren_fehler', suchtext='a(', hinweis='x', meldung='y', bereich=[0, 1])):
            with self.subTest(falsch=step):
                with self.assertRaises(ConfigurationError):
                    validate_plan([step])

    def test_argument_step_reads_the_popup_and_geometry(self):
        values = self.run_step(aktion='operatoren_argument', suchtext='Strom ODER(Rechnung; ', cursor=21,
                               funktion='ODER', fett='[Word2]')
        self.assertEqual(values['hinweis'], 'ODER(Word1; [Word2]; …)')
        self.assertEqual(values['geometrie_mit_hinweis'], values['geometrie_vorher'])
        self.assertIsNotNone(values['lage'])
        self.assertEqual(self.window.search_input.text(), '')

    def test_names_step_types_and_chooses_with_enter(self):
        values = self.run_step(aktion='operatoren_namensliste', suchtext='Strom N', liste=['NOT'], waehlen='enter',
                               danach='Strom NOT(')
        self.assertEqual((values['hinweis'], values['liste_danach']), ('NOT(Word1)', []))
        self.assertFalse(values['suche_gestartet'])
        self.assertEqual(values['geometrie_mit_liste'], values['geometrie_vorher'])
        self.assertEqual(self.run_step(aktion='operatoren_namensliste', suchtext='Strom n', liste=[])['liste'], [])
        with self.assertRaisesRegex(AssertionError, 'Liste'):
            self.run_step(aktion='operatoren_namensliste', suchtext='"O', liste=['ODER'])
        self.assertFalse(self.transport.requests)

    def test_error_step_before_and_after_submit(self):
        from tests.test_client import hit, page
        self.transport.responses = [page([hit()], 1)]
        ui_tests.UiTests.search(self, 'Strom')
        text = 'NICHT(Entwurf; Kopie)'
        start = text.index(';')
        values = self.run_step(aktion='operatoren_fehler', suchtext=text, meldung='NICHT expects one argument',
                               bereich=[start, start + 1])
        typed = values['vor_dem_abschicken']
        self.assertEqual((typed['fehler'], typed['markierungen'], typed['zeile_unter_suchleiste']), ([], [], ''))
        self.assertEqual(values['arten'], ['error'])
        self.assertEqual((values['zeilen'], values['woerter'], values['ergebnisse']), (0, [], 'not searched'))
        self.assertEqual(values['geometrie_nachher'], values['geometrie_vorher'])
        notice = self.run_step(aktion='operatoren_fehler', suchtext='ODER(Rechnung; Angebot', hinweis='Closing parenthesis added')
        self.assertEqual(notice['hinweis'], ['Closing parenthesis added'])
        self.assertEqual(len(self.transport.requests), 1)

    def test_context_menu_step_inserts_the_placeholder(self):
        from document_search.ui.search_bar import SearchBarTexts
        term = SearchBarTexts.tr('term', 'placeholder for an alternative word')
        text = f'Strom OR(Rechnung; {term})'
        start = text.index(term)
        values = self.run_step(aktion='operatoren_kontextmenue', suchtext='Strom Rechnung', cursor=8,
                               eintrag='alternative', text=text, platzhalter=[[start, start + len(term)]],
                               gesucht='Strom OR(Rechnung)')
        self.assertEqual(values['auswahl'], term)
        self.assertNotIn(term, values['gesucht_woerter'])
        self.assertIn(SearchBarTexts.tr('Exclude'), values['eintraege'])
        excluded = self.run_step(aktion='operatoren_kontextmenue', suchtext='Strom Entwurf', cursor=8,
                                 eintrag='ausschliessen', text='Strom NOT(Entwurf)', platzhalter=[])
        self.assertEqual(excluded['gesucht'], 'Strom NOT(Entwurf)')
        self.assertEqual(self.window.search_input.text(), '')

    def test_plan_0600_en_matches_the_english_interface(self):
        """Every staged step of the English plan; the steps with ``echt_`` need the NAS."""
        from pathlib import Path
        from types import SimpleNamespace
        from document_search import testlauf_44_o1, testlauf_44_o3
        from document_search.testlauf import load_plan

        folder = Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene'
        german = load_plan(folder / '0600-operatoren-funktion.json')['schritte']
        plan = load_plan(folder / '0600-operatoren-funktion-en.json')
        self.assertEqual(plan['sprache'], 'en')
        self.assertEqual([step['aktion'] for step in plan['schritte'][:len(german)]],
                         [step['aktion'] for step in german])
        checked = 0
        for number, step in enumerate(plan['schritte'], 1):
            if step['aktion'].startswith('echt_') or step['aktion'] == testlauf_44_o3.MENU:
                continue
            with self.subTest(schritt=number, aktion=step['aktion']):
                module = {'operatoren_funktion': testlauf_44_o1,
                          testlauf_44_o3.SYNTHETIC: testlauf_44_o3}.get(step['aktion'])
                if module is None:
                    self.run_step(**step)
                else:
                    module.action(SimpleNamespace(window=self.window, extra={}, report=SimpleNamespace(
                        remember_private_inputs=lambda *_: None)), step)
                checked += 1
        self.assertGreater(checked, 60)

    def test_scope_step_only_on_deviation(self):
        default = self.run_step(aktion='operatoren_umfang', suchtext='Strom Rechnung', sichtbar=False,
                                tooltip='in name or content')
        self.assertFalse(default['umfang']['sichtbar'])
        self.assertEqual(default['modus'], 'all')
        name = self.run_step(aktion='operatoren_umfang', suchtext='Strom', modus='name', sichtbar=True,
                             angezeigt='in the filename', tooltip='in the filename')
        self.assertGreater(name['umfang_breite'], 0)
        self.assertEqual(self.window.search_bar.mode.currentData(), 'all')
        with self.assertRaisesRegex(AssertionError, 'sichtbar'):
            self.run_step(aktion='operatoren_umfang', suchtext='Strom', sichtbar=True)

    def test_scope_step_spellings_only_in_tooltip(self):
        """Runde 2 (5): Schreibweisen eingeschaltet → „nur in the filename“ zeigt nur das, Schreibweisen im Tooltip."""
        bar = self.window.search_bar
        bar.spellings_note = lambda text, mode, exact_terms=(): '' if '"' in text else 'Schreibweisen in the filename'
        self.addCleanup(vars(bar).pop, 'spellings_note', None)
        name = self.run_step(aktion='operatoren_umfang', suchtext='Strom', modus='name', sichtbar=True,
                             angezeigt='in the filename')
        self.assertNotIn('Schreibweisen', name['umfang']['text'])
        self.assertIn('Schreibweisen in the filename', name['tooltip_text'])


class TermsFilterStepTests(unittest.TestCase):
    """Nacharbeit 9: ``begriffe_filter`` öffnet das Fenster, tippt und misst Rang, Zeit je Taste und Hänger."""

    def test_rank_times_and_stall(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace

        from document_search.search.related_terms import Thesaurus
        from document_search.testlauf_44_v import action
        from tests.test_nachtrag_42_n import window_runner

        window = window_runner(self).window
        runtime = window.search_flow_part.runtime
        saved = runtime.dictionary
        self.addCleanup(setattr, runtime, 'dictionary', saved)
        with tempfile.TemporaryDirectory() as folder:
            dictionary = Thesaurus(Path(folder) / 'dict.txt')
            dictionary.lookup = {f'a{index:04}test': ['Begriff'] for index in range(2000)}
            dictionary.lookup.update({'test': ['Probe'], 'testlauf': ['Probe']})
            runtime.dictionary = dictionary
            runner = SimpleNamespace(window=window, directory=Path(folder), extra={})
            action(runner, dict(aktion='begriffe_filter', suchwort='test', oeffnen_hoechstens_ms=10000,
                                je_taste_hoechstens_ms=10000))
        values = runner.extra
        self.assertEqual(values['rang'], 1)
        self.assertEqual(values['erste'][:2], ['test', 'testlauf'])
        self.assertEqual(len(values['je_taste_ms']), 4)
        self.assertEqual(len(values['filter_ms']), 4)
        self.assertGreater(values['woerter'], 2000)
        self.assertGreater(values['haenger_oeffnen_ms'], 0)
        # Runde 3 (3): Laden des Wortes rechts nach der Tipp-Pause, getrennt gemessen.
        self.assertEqual((values['feld'], values['gewaehlt']), ('test', 'test'))
        self.assertGreater(values['auswahl_ms'], 0)
        self.assertIsInstance(values['speicherbereinigung_ms'], list)


class TypedFilterTests(unittest.TestCase):
    """Runde 3 (3): der Filterlauf beim Tippen lädt das Wort rechts nicht; das geschieht nach der Pause."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_selected_word_loads_after_the_pause(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from document_search.search.related_terms import TermsStore, Thesaurus
        from document_search.ui.terms_dialog import TermsDialog

        with tempfile.TemporaryDirectory() as folder:
            dictionary = Thesaurus(Path(folder) / 'dict.txt')
            dictionary.lookup = {'rechnung': ['Beleg'], 'rechnen': ['zählen'], 'bad': ['Badezimmer']}
            dialog = TermsDialog(TermsStore(Path(folder) / 'terms.json'), dictionary)
            self.addCleanup(dialog.close)
            with mock.patch.object(dialog, 'select', wraps=dialog.select) as select:
                for typed in ('r', 're', 'rechnu'):
                    dialog.search.setText(typed)
                    dialog.filter_timer.timeout.emit()
                    self.assertFalse(select.called)
                    self.assertTrue(dialog.select_timer.isActive())
                self.assertEqual(dialog.list.currentIndex().data(Qt.ItemDataRole.UserRole), 'rechnung')
                dialog.select_timer.timeout.emit()
                select.assert_called_once_with('rechnung')
            self.assertEqual(dialog.current_word, 'rechnung')
            self.assertEqual(len(dialog.select_times), 1)
            # Weitertippen hält das Laden an; Filterwechsel (Reiter) lädt sofort wie bisher.
            dialog.search.setText('rechnun')
            self.assertFalse(dialog.select_timer.isActive())
            dialog.search.setText('bad')
            dialog.filter_timer.timeout.emit()
            dialog.filter.setCurrentIndex(1)
            dialog.filter.setCurrentIndex(0)
            self.assertEqual(dialog.current_word, 'bad')


if __name__ == '__main__':
    unittest.main()
