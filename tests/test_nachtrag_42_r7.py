"""Auftrag 42, Teil R7: Rechtschreibprüfung je fertig getipptem Wort (Entwurf suchwoerter-0452c)."""
import unittest

from tests.vocabulary_fixture import VocabularyDirectory
from pathlib import Path
from threading import Event

from tests.test_nachtrag_42_r import window_runner


def spelling_for(root, packages, main):
    """Kleine Wörterbücher (Hunspell) mit Vorschlagssuche (Teil S); ohne libhunspell übersprungen."""
    from document_search.search import hunspell
    from document_search.search.mythes import SpellingDictionary
    from document_search.search.spelling_correction import Spelling
    from document_search.search.wordlists import engine_for
    from document_search.testlauf_vocabulary import fixture_engines

    if hunspell.library() is None:
        raise unittest.SkipTest('libhunspell fehlt')
    items = []
    for language, words in packages.items():
        dic, aff = root / f'{language}.dic', root / f'{language}.aff'
        dic.write_text('\n'.join([str(len(words)), *words, '']), encoding='utf-8')
        aff.write_text('SET UTF-8\n', encoding='utf-8')
        items.append(SpellingDictionary(language.replace('_', '-').lower(), dic, aff))
    engines = fixture_engines(root, items)
    return Spelling(items, {code: engine_for(path, code) for code, path in engines.items()}, main=main)


class EngineTests(unittest.TestCase):
    def setUp(self):
        folder = VocabularyDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_unique_correction_and_main_language_first(self):
        from document_search.search.spelling_correction import word_check

        (self.root / 'a').mkdir()
        spelling = spelling_for(self.root / 'a', {'de_DE': ['Rechnung', 'Reifen', 'rein']}, 'de')
        result = word_check('Rechung', spelling, Event(), main='de')
        self.assertEqual(result['candidates'], ('Rechnung',))
        self.assertTrue(result['unique'])
        self.assertEqual((result['reason'], result['way']), ('vorschlag', 'symspell'))
        several = word_check('reifn', spelling, Event(), main='de')
        self.assertFalse(several['unique'])
        # Gleicher Abstand in zwei Sprachen: zuerst die Hauptsprache (keine feste Bevorzugung von de).
        (self.root / 'b').mkdir()
        both = spelling_for(self.root / 'b', {'de_DE': ['Tast'], 'en_US': ['test']}, 'en')
        self.assertEqual(word_check('tesst', both, Event(), main='en')['candidates'][0], 'test')

    def test_cancelled_check_reports_no_suggestions(self):
        from document_search.search.spelling_correction import word_check

        (self.root / 'a').mkdir()
        spelling = spelling_for(self.root / 'a', {'de_DE': ['Rechnung']}, 'de')
        cancelled = Event()
        cancelled.set()
        result = word_check('Rechung', spelling, cancelled, main='de')
        self.assertEqual((result['reason'], result['candidates'], result['unique']), ('abgebrochen', (), False))

    def test_own_words_are_not_checked(self):
        from document_search.search.spelling_correction import word_check

        result = word_check('Rechung', None, Event(), own_words=('rechung',))
        self.assertEqual((result['reason'], result['candidates']), ('eigenes_wort', ()))


class TriggerTests(unittest.TestCase):
    def runner(self):
        from dataclasses import replace

        runner = window_runner(self, dictionary=True)
        runtime = runner.window._runtime
        runtime.config = replace(runtime.config, spelling_enabled=True)
        return runner

    def wait(self, predicate):
        from tests.test_ui import UiTests
        UiTests.wait(self, predicate)

    def test_only_finished_words_are_checked_and_reused_at_search_start(self):
        from PySide6.QtTest import QTest

        runner = self.runner()
        window = runner.window
        flow = window.search_flow_part.related
        flow.word_results().clear()
        window.search_input.setFocus()
        QTest.keyClicks(window.search_input, 'Rechung Team')
        # „Rechung“ ist fertig (Leerzeichen), „Team“ noch nicht (keine 600 ms Pause).
        self.wait(lambda: flow.word_checks().finished_event.is_set() and flow.word_result('Rechung'))
        self.assertIsNone(flow.word_result('Team'))
        self.assertEqual([entry['ausloeser'] for entry in flow.word_log() if entry['wort'] == 'Rechung'], ['wort_fertig'])
        # Teil S-b (0452e A): fertig und eindeutig, der Cursor steht nicht darin: im Feld ersetzt.
        self.wait(lambda: window.search_input.text().startswith('Rechnung'))
        # Pause am Ende: jetzt auch das letzte Wort.
        self.wait(lambda: flow.word_result('Team') is not None)
        before = [entry['wort'] for entry in flow.word_log()]
        window.start_search()
        self.wait(lambda: flow.word_checks().finished_event.is_set())
        again = [entry['wort'] for entry in flow.word_log()][len(before):]
        self.assertNotIn('Rechung', again, f'Geprüfte Wörter werden beim Suchstart nicht neu geprüft: {flow.word_log()}')
        self.assertNotIn('Team', again)
        self.assertEqual(window.search_input.text(), 'Rechnung Team')

    def test_enter_right_after_the_last_letter_checks_after_the_start(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest

        runner = self.runner()
        window = runner.window
        flow = window.search_flow_part.related
        flow.word_results().clear()
        window.search_input.setFocus()
        QTest.keyClicks(window.search_input, 'Rechung')
        QTest.keyClick(window.search_input, Qt.Key.Key_Return)
        # Teil S-b (Enter-Regel): Enter meldet das letzte Wort als fertig und wartet höchstens 400 ms.
        self.assertEqual([entry['ausloeser'] for entry in flow.word_log() if entry['wort'] == 'Rechung'], ['wort_fertig'])
        self.wait(lambda: flow.meant_state()['enter'] is not None)
        self.assertLessEqual(flow.meant_state()['enter']['gewartet_ms'], 450)
        self.assertTrue(flow.meant_state()['enter']['fertig'])
        # Runde S-b1: jede Prüfung liegt vor dem echten Start der Suche (Bezugszeit im Testlauf).
        started = flow.meant_state()['enter']['gestartet']
        before = [entry for entry in flow.word_log() if entry['beginn'] <= started]
        self.assertTrue(before and all(entry.get('ende') and entry['ende'] <= started for entry in before), flow.word_log())
        self.assertEqual(window.search_input.text(), 'Rechnung')
        self.assertEqual(window.search_flow_part.controls.search_state.active.query.text, 'Rechnung')

    def test_changed_word_cancels_only_its_own_check(self):
        runner = self.runner()
        flow = runner.window.search_flow_part.related
        checks = flow.word_checks()
        stale, kept = Event(), Event()
        checks.add(('alt', 0), type('Task', (), {'cancelled': stale})())
        runner.window.search_input.setText('Rechung')
        checks.add(flow.word_key('Rechung'), type('Task', (), {'cancelled': kept})())
        flow.cancel_stale_words()
        self.assertTrue(stale.is_set())
        self.assertFalse(kept.is_set())


if __name__ == '__main__':
    unittest.main()


class HiddenControlsTests(unittest.TestCase):
    """Teil R7 (c): Knopf „Ähnliche Begriffe“ und Auswahl der Suchart ausgeblendet."""

    def test_related_button_hidden_and_always_on_mode_via_menu(self):
        runner = window_runner(self)
        window = runner.window
        self.assertTrue(window.expand_check.isHidden())
        self.assertTrue(window.expand_check.isChecked())
        self.assertTrue(window.mode.isHidden())
        window.search_in_actions['name'].trigger()
        self.assertEqual(window.mode.currentData(), 'name')
        self.assertTrue(window.search_in_actions['name'].isChecked())
        window.search_input.setText('Urlaub')
        self.assertIn('im Dateinamen', window.search_bar.word_scope)
        window.search_in_actions['all'].trigger()

    def test_history_entry_searches_with_related_terms(self):
        from document_search.search.nas_query import NasQuery
        from document_search.search.result_filters import ResultFilters

        runner = window_runner(self)
        window = runner.window
        window.expand_check.setChecked(False)
        entry = {'schema': 2, 'nas_query': NasQuery(text='Urlaub', expand=False).to_dict(),
                 'result_filters': ResultFilters().to_dict(), 'options': {'include_drive_shared': False},
                 'created_at': '2026-11-30T10:00:00+00:00'}
        window.restore_history_query(entry)
        self.assertTrue(window.expand_check.isChecked())

    def test_hidden_settings_bring_the_controls_back(self):
        from document_search.config.settings import Config

        config = Config.from_settings({'related_button_visible': True, 'mode_selector_visible': True})
        self.assertTrue(config.related_button_visible and config.mode_selector_visible)
        self.assertFalse(Config().related_button_visible or Config().mode_selector_visible)


class OwnWordTests(unittest.TestCase):
    """Teil R7 (d): „… als richtig merken“ als Kästchen; abhaken nimmt das Wort heraus."""

    def test_unchecking_removes_the_own_word(self):
        runner = window_runner(self, dictionary=True)
        window = runner.window
        flow = window.search_flow_part.related
        store = window._runtime.related
        store.add_word('Rechung')
        window.search_input.setText('Rechung')
        flow.show_spelling()
        link = next(link for link in window.search_bar.word_line.links() if link.property('wordMenu'))
        link.menu_requested.emit()
        own = next(action for action in link.menu.actions() if str(action.data()).startswith('own:'))
        self.assertTrue(own.isCheckable() and own.isChecked())
        link.menu.aboutToShow.emit()
        link.menu.set_state({'own:Rechung': False})
        link.menu.aboutToHide.emit()
        self.assertNotIn('rechung', {word.casefold() for word in store.own_words})


class HandCheckE8358ecTests(unittest.TestCase):
    """Handprüfung e8358ec: gleiche ähnliche Begriffe auf jedem Weg (2), eindeutige Überschriften (3),
    keine Wortformen unter „Ähnliche Begriffe“ (4)."""

    def runner(self):
        from dataclasses import replace

        runner = window_runner(self, dictionary=True)
        runtime = runner.window._runtime
        runtime.config = replace(runtime.config, spelling_enabled=True)
        runner.window.expand_check.setChecked(True)
        return runner

    def test_dictionary_spelling(self):
        from document_search.search import hunspell
        from document_search.search.expansion import dictionary_spellings
        from document_search.search.mythes import SpellingDictionary
        from document_search.search.nas_query import NasQuery
        from document_search.search.related_terms import Thesaurus

        with VocabularyDirectory() as folder:
            dictionary = Thesaurus(Path(folder) / 'OpenThesaurus.txt')
            dictionary.lookup = dictionary.parse('Ansatz;Berechnung;Kalkulation;Rechnung\nFaktura;Rechnung\n')
            self.assertEqual(dictionary.dictionary_spelling('rechnung'), 'Rechnung')
            self.assertEqual(dictionary.dictionary_spelling('Rechnung'), 'Rechnung')
            self.assertEqual(dictionary.dictionary_spelling('urlaub'), 'urlaub', 'unbekannt: wie getippt')
            self.assertEqual(dictionary.dictionary_spelling('rechnung,'), 'rechnung,')
            if hunspell.library() is None:
                self.skipTest('libhunspell fehlt')
            root = Path(folder)
            (root / 'de_DE.dic').write_text('2\nHaus\nund\n', encoding='utf-8')
            (root / 'de_DE.aff').write_text('SET UTF-8\n', encoding='utf-8')
            dictionary.spelling = (SpellingDictionary('de-de', root / 'de_DE.dic', root / 'de_DE.aff'),)
            self.assertEqual(dictionary.dictionary_spelling('und'), 'und', 'klein angenommen: bleibt')
            self.assertEqual(dictionary.dictionary_spelling('haus'), 'Haus', 'Stamm des Rechtschreib-Wörterbuchs')
            query = dictionary_spellings(NasQuery(text='haus "rechnung" rechnung', expand=True), dictionary)
            self.assertEqual(query.text, 'Haus "rechnung" Rechnung', 'Phrasen bleiben, wie getippt')

    def groups_for(self, runner, text, corrections=()):
        flow = runner.window.search_flow_part.related
        runner.window.search_input.setText(text)
        flow.spelling_result = (text, corrections) if corrections else None
        flow.preview_words = None
        flow.word_variants = ('', ())
        flow.preview_related(vocabulary_prepared=True)
        self.assertTrue(flow.word_variants[1], f'Kein Plan für „{text}“')
        return flow.planned_spelling('rechnung'), flow.related_groups('rechnung')

    def test_same_related_terms_typed_or_corrected(self):
        runner = self.runner()
        typed_lower = self.groups_for(runner, 'rechnung')
        typed_upper = self.groups_for(runner, 'Rechnung')
        corrected = self.groups_for(runner, 'rechung', ((0, 7, ('Rechnung', 'Reihung')),))
        self.assertEqual(typed_lower, typed_upper)
        self.assertEqual(typed_lower, corrected)
        spelling, groups = typed_lower
        self.assertEqual(spelling, 'Rechnung')
        terms = [term for _, values, _ in groups for term in values]
        self.assertIn('invoice', terms)
        self.assertNotIn('rechnungen', [term.casefold() for term in terms], 'Wortformen nicht unter „Ähnliche Begriffe“')

    def test_group_titles_are_unique_also_behind_more(self):
        from document_search.search.expansion import SearchVariant, SuggestionMeaning
        from document_search.search.nas_query import NasQuery
        from document_search.ui.main.search_words import menu_captions, word_links

        runner = self.runner()
        window = runner.window
        flow = window.search_flow_part.related
        window.search_input.setText('Rechnung')
        first = SuggestionMeaning('Rechnung', 'synonym', 0)
        second = SuggestionMeaning('Rechnung', 'synonym', 1)
        planned = NasQuery(text='Rechnung', expand=True)
        terms = [('Rechnungen', None, True), ('Rechnungsbeleg', None, False),
                 *((term, first, False) for term in ('Ansatz', 'Berechnung', 'Festsetzung', 'Kalkulation', 'Taxierung', 'Veranschlagung')),
                 ('Faktura', second, False)]
        flow.word_variants = ('Rechnung', (SearchVariant(planned, ('Rechnung',)), *(
            SearchVariant(planned, (term,), index, source_word='Rechnung', related_word=term, meaning=meaning,
                          category='' if form or meaning is None else 'synonym', is_word_form=form)
            for index, (term, meaning, form) in enumerate(terms, start=1))))
        flow.preview_words = 'Rechnung'
        # Auftrag 44 O3 (4): Gruppen aus ``term_groups``; die Bedeutungen kommen aus dem Wörterbuch.
        from unittest import mock
        senses = mock.patch.object(runner.window._runtime.dictionary, 'synonym_senses', lambda word, data=None: [
            ['Ansatz', 'Berechnung', 'Festsetzung', 'Kalkulation', 'Taxierung', 'Veranschlagung'], ['Faktura']]
            if word == 'Rechnung' else [])
        senses.start()
        self.addCleanup(senses.stop)
        flow.show_spelling()
        link = next(link for link in word_links(window.search_bar) if link.property('wordMenu'))
        link.menu_requested.emit()
        menu = link.menu
        # Teil S-b (0452e C): nur die erste Bedeutung (höchstens vier Begriffe); weitere im Fenster.
        captions = menu_captions(menu)
        self.assertEqual(len(captions), len(set(captions)), f'Doppelte Überschriften: {captions}')
        self.assertIn('Ansatz, Berechnung, Festsetzung', captions)
        texts = [action.text() for action in menu.actions()]
        self.assertIn('Weitere Begriffe und Bedeutungen …', texts)
        self.assertNotIn('Faktura', texts, 'zweite Bedeutung nur im Fenster')
        self.assertNotIn('Taxierung', texts, 'höchstens vier Begriffe der ersten Bedeutung')
        self.assertNotIn('Rechnungen', texts, 'Wortform unter „Ähnliche Begriffe“')
        self.assertIn('Rechnungsbeleg', texts)
