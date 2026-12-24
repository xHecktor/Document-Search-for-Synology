"""Task 43 C: languages of the documents as a separate setting (``document_languages``)."""
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from document_search.search import hunspell
from tests import document_languages_fixture as fixture
from tests.vocabulary_fixture import VocabularyDirectory


def needs_hunspell(case):
    if hunspell.library() is None:
        case.skipTest('libhunspell is missing')


class DictionaryCase(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        needs_hunspell(self)
        folder = VocabularyDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)


class NotSetTests(DictionaryCase):
    def test_every_word_as_before_the_setting(self):
        """The reference was recorded with the code before the setting existed."""
        expected = fixture.REFERENCE.read_text(encoding='utf-8').splitlines()
        actual = fixture.reference_text(fixture.snapshot(self.root)).splitlines()
        different = [(json.loads(old), json.loads(new)) for old, new in zip(expected, actual) if old != new]
        self.assertEqual(different[:5], [])
        self.assertEqual(len(expected), len(actual))


def languages(*chosen, disabled=(), region='de-de'):
    from document_search.search.document_languages import DocumentLanguages

    return DocumentLanguages(chosen, disabled, region)


class SettingTests(unittest.TestCase):
    def test_codes_are_checked_and_kept_in_order_without_doubles(self):
        from document_search.config.settings import Config
        from document_search.errors import ConfigurationError

        self.assertEqual(Config.from_settings({}).document_languages, ())
        config = Config.from_settings({'document_languages': ['en', 'de', 'en', 'nds']})
        self.assertEqual(config.document_languages, ('en', 'de', 'nds'))
        self.assertEqual(Config.from_settings(config.to_settings()), config)
        for value in ('de', ['de-ch'], ['DE'], ['d'], ['deut'], [1], None, {'de': True}):
            with self.subTest(value=value), self.assertRaisesRegex(ConfigurationError, 'languages of your documents'):
                Config.from_settings({'document_languages': value})

    def test_first_start_follows_the_windows_interface(self):
        from PySide6.QtCore import QLocale

        from document_search.search.document_languages import first_start_languages

        def windows(*tags):
            return SimpleNamespace(uiLanguages=lambda: list(tags))

        self.assertEqual(first_start_languages(windows('de-Latn-DE', 'de-DE', 'de')), ('de', 'en'))
        self.assertEqual(first_start_languages(windows('de_AT', 'en-US')), ('de', 'en'))
        self.assertEqual(first_start_languages(windows('en-US', 'de-DE')), ('en',))
        self.assertEqual(first_start_languages(windows('fr-FR', 'fr')), ('fr',))
        for unknown in ((), ('C',), ('und',), ('', '12')):
            self.assertEqual(first_start_languages(windows(*unknown)), ('en',), unknown)
        with patch.object(QLocale, 'system', return_value=windows('it-IT')):
            self.assertEqual(first_start_languages(), ('it',))

    def test_only_a_missing_settings_file_gets_the_default(self):
        from document_search.config.settings import Config, SettingsStore
        from document_search.search import document_languages

        with VocabularyDirectory() as folder, \
                patch.object(document_languages, 'first_start_languages', return_value=('de', 'en')):
            path = Path(folder) / 'settings.json'
            store = SettingsStore(path)
            self.assertEqual(store.load(), Config(document_languages=('de', 'en')))
            self.assertFalse(path.exists())
            store.save(store.load())
            self.assertEqual(json.loads(path.read_text(encoding='utf-8'))['document_languages'], ['de', 'en'])
            # A file from before the setting: nothing is added, neither when reading nor when saving.
            path.write_text(json.dumps({'schema_version': 2, 'disabled_thesauri': ['fr']}), encoding='utf-8')
            before = path.read_bytes()
            config = store.load()
            self.assertEqual((config.document_languages, config.disabled_thesauri), ((), ('fr',)))
            self.assertEqual(path.read_bytes(), before)
            store.save(config)
            self.assertNotIn('document_languages', json.loads(path.read_text(encoding='utf-8')))


class DecisionTests(unittest.TestCase):
    def test_not_set_is_german_and_everything_not_switched_off(self):
        choice = languages(disabled=('de', 'fr', 'en-gb'), region='it-it')
        self.assertEqual([code for code in ('de', 'de-ch', 'fr', 'fr-ca', 'en-gb', 'en-us', 'es') if choice.selected(code)],
                         ['de', 'de-ch', 'en-us', 'es'])
        self.assertEqual((choice.main, choice.first, choice.unmarked, choice.german), ('it', 'de', 'de', True))
        self.assertEqual(languages(region='').main, 'de')

    def test_main_language(self):
        for chosen, region, main in (
                (('de', 'en'), 'en-us', 'en'), (('de', 'en'), 'fr-fr', 'de'), (('en', 'fr'), 'de-de', 'en'),
                (('it', 'fr'), 'de-de', 'fr'), (('fr',), 'en-us', 'fr'), (('de', 'fr'), '', 'de')):
            with self.subTest(chosen=chosen, region=region):
                choice = languages(*chosen, region=region)
                self.assertEqual((choice.main, choice.unmarked), (main, main))
                self.assertEqual(choice.first, 'de' if 'de' in chosen else main)

    def test_regional_entries_still_apply_and_whole_languages_follow_the_choice(self):
        choice = languages('de', 'fr', disabled=('de-ch', 'fr'))
        self.assertEqual([code for code in ('de', 'de-de', 'de-ch', 'de-CH', 'fr-fr', 'en-us') if choice.selected(code)],
                         ['de', 'de-de', 'fr-fr'])

    def test_override_of_the_test_run(self):
        from document_search.search import document_languages

        with patch.object(document_languages, 'MAIN_OVERRIDE', 'en'):
            self.assertEqual(languages(region='de-de').main, 'en')
            self.assertEqual(languages(region='de-de').unmarked, 'de')
            self.assertEqual(languages('de', 'en').main, 'en')


class ChosenTests(DictionaryCase):
    def dictionary(self, *chosen, region='de-de', **options):
        dictionary = fixture.build(self.root, region=region, **options)
        dictionary.document_languages = chosen
        self.addCleanup(setattr, dictionary, 'spelling_engines', {})
        return dictionary

    def checks(self, dictionary):
        return fixture.checks(fixture.flow_for(dictionary))

    def test_all_languages_chosen_equal_not_set(self):
        """Who has German as main language notices no difference."""
        dictionary = self.dictionary()
        before = fixture.lookups(dictionary), self.checks(dictionary), fixture.left_list(dictionary)
        dictionary.document_languages = ('de', 'en', 'fr')
        after = fixture.lookups(dictionary), self.checks(dictionary), fixture.left_list(dictionary)
        self.assertEqual(after, before)

    def test_german(self):
        dictionary = self.dictionary('de')
        words = fixture.lookups(dictionary)
        checks = self.checks(dictionary)
        dictionary.document_languages = ()
        reference = fixture.lookups(dictionary)
        for word in ('Rechnung', 'Haus', 'Urlaub', 'Impfung', 'Team', 'Gift', 'Baum'):
            self.assertEqual(words[word], reference[word], word)
        self.assertEqual((checks['dictionaries'], checks['engines']), (['de-de'], ['de']))
        self.assertEqual(checks['kontoauszgu'][1:3], ('teile', ('kontoauszug',)))
        self.assertEqual(checks['invoce'][2], ())
        self.assertEqual(words['maison']['language'], '')

    def test_german_and_english(self):
        dictionary = self.dictionary('de', 'en')
        words, checks = fixture.lookups(dictionary), self.checks(dictionary)
        self.assertEqual((words['Team']['language'], words['Gift']['language']), ('de', 'de'))
        self.assertEqual((words['page']['language'], words['page']['forms']), ('en', ('pages',)))
        self.assertEqual(checks['engines'], ['de', 'en'])
        self.assertTrue(checks['rechung'][3])
        self.assertEqual((checks['invoce'][2], checks['invoce'][3]), (('invoice',), False))
        self.assertEqual(words['Rechnung']['labels'], [('bill', 'English'), ('facture', 'French'), ('invoice', 'English')])

    def test_english_region_makes_english_the_main_language(self):
        dictionary = self.dictionary('de', 'en', region='en-us')
        words, checks = fixture.lookups(dictionary), self.checks(dictionary)
        self.assertEqual(checks['main'], 'en')
        self.assertEqual((checks['rechung'][3], checks['invoce'][3]), (False, True))
        self.assertEqual(words['Team']['language'], 'de')  # known in both: German first
        self.assertEqual(words['invoice']['labels'], [('Rechnung', 'German')])
        self.assertIn(('Beleg', 'German'), words['Rechnung']['labels'])
        self.assertNotIn('invoice', dict(words['Rechnung']['labels']))

    def assert_without_german(self, dictionary, words, checks):
        from document_search.search.term_groups import source_summary
        from document_search.ui.main.search_content_spellings import german_known

        for word, values in words.items():
            self.assertNotEqual(values['language'], 'de', word)
            self.assertFalse(values['open_thesaurus'], word)
            self.assertEqual((values['translations'], values['unverified']), ([], ()), word)
            self.assertNotIn('German', dict(values['labels']).values(), word)
        for word in ('Rechnung', 'Haus', 'Urlaub', 'Impfung'):
            self.assertEqual((words[word]['synonyms'], words[word]['searched'][1:], words[word]['spelled']),
                             ((), [], word), word)
        self.assertNotIn('de', checks['engines'])
        self.assertEqual(checks['kontoauszgu'][2], ())
        self.assertEqual(checks['rechung'][2], ())
        self.assertIsNone(german_known(dictionary.spelling, dictionary.languages))
        self.assertNotIn('de', {code for codes in fixture.left_list(dictionary).values() for code in codes})
        self.assertNotIn('OpenThesaurus', source_summary(dictionary))
        self.assertNotIn('de', [code for code, _ in fixture.flow_for(dictionary).wordlist_jobs()])
        self.assertTrue(dictionary.path.exists())
        self.assertTrue(dictionary.wikdict.path('en').exists())

    def test_english(self):
        dictionary = self.dictionary('en')
        words, checks = fixture.lookups(dictionary), self.checks(dictionary)
        self.assert_without_german(dictionary, words, checks)
        self.assertEqual((checks['main'], checks['engines']), ('en', ['en']))
        self.assertTrue(checks['invoce'][3])
        self.assertEqual((words['Team']['language'], words['Team']['synonyms']), ('en', (('crew',),)))
        self.assertEqual(words['house']['searched'], ['houses', 'home', 'building'])
        self.assertEqual(words['house']['labels'], [])
        # Without a recognised language the rules of the main language apply.
        self.assertEqual((words['Unbekanntwort']['language'], words['Unbekanntwort']['forms']), ('', ('Unbekanntworts',)))

    def test_french_has_no_word_forms(self):
        dictionary = self.dictionary('fr')
        words, checks = fixture.lookups(dictionary), self.checks(dictionary)
        self.assert_without_german(dictionary, words, checks)
        self.assertEqual({word for word, values in words.items() if values['forms']}, set())
        self.assertEqual((words['page']['language'], words['page']['synonyms'], words['page']['labels']),
                         ('fr', (('feuille',),), []))
        self.assertEqual(checks['maisn'][2:], (('maison',), True))
        self.assertEqual(checks['hous'][2], ())

    def test_english_and_french_with_a_region_outside_the_choice(self):
        dictionary = self.dictionary('en', 'fr')
        words, checks = fixture.lookups(dictionary), self.checks(dictionary)
        self.assert_without_german(dictionary, words, checks)
        self.assertEqual((checks['main'], checks['engines']), ('en', ['en', 'fr']))
        self.assertEqual(words['page']['language'], 'en')  # known in both: the main language
        self.assertEqual((words['maison']['language'], words['maison']['forms']), ('fr', ()))
        self.assertEqual(words['maison']['labels'], [('demeure', 'French')])
        self.assertEqual((checks['invoce'][3], checks['maisn'][3]), (True, False))  # only in the main language
        dictionary.spelling_region = 'fr-ca'
        self.assertEqual(fixture.lookups(dictionary, ('page',))['page']['language'], 'fr')

    def test_languages_without_german_need_no_libreoffice(self):
        dictionary = self.dictionary('en', packages=())
        words = fixture.lookups(dictionary)
        self.assertEqual({values['language'] for values in words.values()}, {'', 'en'})
        self.assertEqual({word for word, values in words.items() if values['synonyms'] or values['translations']}, set())

    def test_supplied_german_terms_need_german_and_own_terms_stay(self):
        from document_search.config.settings import Config
        from document_search.search.expansion import SearchExpansionPlanner
        from document_search.search.nas_query import NasQuery
        from document_search.search.related_terms import TermsStore
        from document_search.search.term_groups import term_groups

        dictionary = self.dictionary('en')
        store = TermsStore(self.root / 'terms.json', Config())
        store.add('Impfung', 'Attest')
        store.add('Rechnung', 'Rechnungsbeleg')  # supplied, but also added by the user
        store.exclude('house', 'home', True)
        saved = store.path.read_bytes()

        def planned(word):
            plan = SearchExpansionPlanner(dictionary=dictionary, store=store).plan(NasQuery(text=word, expand=True))
            return [item.related_word for item in plan[1:] if not item.excluded]

        for word, own in (('Impfung', ['Attest']), ('Rechnung', ['Rechnungsbeleg']), ('Versicherung', [])):
            self.assertEqual([term for group in term_groups(word, dictionary, store) if group.kind != 'form'
                              for term in group.terms], own, word)
            self.assertEqual([term for term in planned(word) if not term.endswith('s')], own, word)
        self.assertEqual(set(store.edited(dictionary.languages)), {'impfung', 'rechnung', 'house'})
        self.assertNotIn('home', planned('house'))
        dictionary.document_languages = ('de', 'en')
        self.assertIs(store.edited(dictionary.languages), store.entries)
        self.assertIn('Impfpass', planned('Impfung'))
        self.assertEqual(store.path.read_bytes(), saved)

    def test_sources_of_other_languages_are_not_prepared(self):
        from threading import Event

        from document_search.search import mythes
        from document_search.search.related_terms import Thesaurus

        fixture.build(self.root).spelling_engines = {}
        dictionary = Thesaurus(self.root / 'OpenThesaurus.txt', background=True)
        dictionary.document_languages = ('en',)
        found, thesauri = mythes.discover_spelling([self.root]), mythes.discover([self.root])
        with patch.object(mythes, 'discover_spelling', lambda **_: found), \
                patch.object(mythes, 'discover', lambda **_: thesauri), \
                patch('document_search.search.vocabulary_index.prepare_indexes', return_value={}) as prepare:
            dictionary.load_sources('', Event())
        prepared = [key for key in prepare.call_args.args[1] if key[0] == 'hunspell']
        self.assertEqual([paths[0].stem for _, paths in prepared], ['en_US'])
        self.assertEqual(set(dictionary.found_spelling), {'de-de', 'en-us', 'fr-fr'})

    def test_interface_language_has_no_influence(self):
        from PySide6.QtWidgets import QApplication

        from document_search import i18n

        app = QApplication.instance() or QApplication([])
        dictionary = self.dictionary('en', 'fr')

        def values():
            words = fixture.lookups(dictionary)
            return {word: {key: value for key, value in row.items() if key not in ('labels', 'groups')}
                    for word, row in words.items()}, self.checks(dictionary)

        with i18n.using_language(app, 'de'):
            german = values()
        with i18n.using_language(app, None):
            self.assertEqual(values(), german)

    def test_content_spellings_without_german_check_no_words(self):
        from document_search.search.content_spellings import base_forms
        from document_search.ui.main.search_content_spellings import german_known

        dictionary = self.dictionary('de')
        self.assertEqual(base_forms('pruefung', german_known(dictionary.spelling, dictionary.languages)),
                         ['pruefung', 'prüfung'])
        dictionary.document_languages = ('en',)
        self.assertEqual(base_forms('pruefung', german_known(dictionary.spelling, dictionary.languages)), ['pruefung'])


class WindowTests(DictionaryCase):
    """Settings page, saving and switching while the app runs."""

    def window(self, *chosen, disabled=()):
        from tests.test_nachtrag_42_r import window_runner

        window = window_runner(self).window
        runtime = window._runtime
        runtime.dictionary = fixture.build(self.root)
        self.addCleanup(setattr, runtime.dictionary, 'spelling_engines', {})
        runtime.dictionary.sources_ready = True
        runtime.dictionary.document_languages = chosen
        runtime.dictionary.disabled_thesauri = disabled
        window.config = runtime.config = replace(runtime.config, spelling_enabled=True, document_languages=chosen,
                                                 disabled_thesauri=disabled)
        self.loads = []
        window.search_flow_part.related.load_sources = lambda **options: self.loads.append(options)
        return window

    def settings(self, window, code='de'):
        from tests.test_ui import UiTests

        dialog = window.prepare_settings('search')
        self.addCleanup(dialog.hide)
        dialog.show()
        dialog.tabs.set_page('search')
        UiTests.wait(self, lambda: code in dialog.__dict__.get('thesaurus_languages', {})
                     and 'fr' in dialog.__dict__.get('translation_languages', {}))
        return dialog

    def save(self, window, dialog):
        from PySide6.QtWidgets import QDialog

        from document_search.config.settings import Config
        from document_search.ui.settings_pages import collect_values

        dialog.config = Config.from_settings(collect_values(dialog))
        window.finish_settings(dialog, QDialog.DialogCode.Accepted)
        dialog.hide()
        return window._runtime.config

    def names(self, dialog):
        grid = next(iter(dialog.thesaurus_languages.values())).parentWidget().layout()
        rows = {grid.getItemPosition(grid.indexOf(option))[:2]: option.text()
                for option in dialog.thesaurus_languages.values() if not option.isHidden()}
        return [rows[key] for key in sorted(rows)]

    def test_row_starts_with_the_main_language_and_writes_only_changes(self):
        window = self.window(disabled=('fr',))
        dialog = self.settings(window)
        self.assertEqual(self.names(dialog), ['German', 'English', 'French'])
        self.assertEqual({code: option.isChecked() for code, option in dialog.thesaurus_languages.items()},
                         {'de': True, 'en': True, 'fr': False})
        config = self.save(window, dialog)
        self.assertEqual((config.document_languages, config.disabled_thesauri), ((), ('fr',)))
        self.assertEqual(self.loads, [])
        dialog = self.settings(window)
        dialog.thesaurus_languages['fr'].setChecked(True)
        config = self.save(window, dialog)
        self.assertEqual((config.document_languages, config.disabled_thesauri), (('de', 'en', 'fr'), ()))
        self.assertEqual(window._runtime.settings_store.load().document_languages, ('de', 'en', 'fr'))

    def test_last_language_is_locked_with_a_reason(self):
        dialog = self.settings(self.window('de', 'en'))
        german, english = (dialog.thesaurus_languages[code] for code in ('de', 'en'))
        self.assertTrue(german.isEnabled() and english.isEnabled())
        german.setChecked(False)
        self.assertEqual((english.isEnabled(), english.toolTip()), (False, 'At least one language must stay selected.'))
        dialog._refresh_dictionary()  # sources read again while the dialog is open
        self.assertEqual((german.isChecked(), english.isEnabled(), english.toolTip()),
                         (False, False, 'At least one language must stay selected.'))
        dialog.thesaurus_languages['fr'].setChecked(True)
        self.assertEqual((english.isEnabled(), english.toolTip()), (True, ''))

    def test_translations_are_locked_without_german_and_stay_saved(self):
        window = self.window('de', 'en')
        window.config = window._runtime.config = replace(window._runtime.config, disabled_translations=('fr',))
        dialog = self.settings(window)
        self.assertTrue(dialog.translations_note.isHidden())
        dialog.thesaurus_languages['de'].setChecked(False)
        for option in dialog.translation_languages.values():
            self.assertFalse(option.isEnabled())
            self.assertIn('always have German', option.toolTip())
        self.assertTrue(dialog.translations_note.isVisible())
        self.assertIn('always have German', dialog.translations_note.text())
        self.assertEqual([dialog.translation_languages[code].isChecked() for code in ('en', 'fr')], [True, False])
        config = self.save(window, dialog)
        self.assertEqual((config.document_languages, config.disabled_translations), (('en',), ('fr',)))
        dialog = self.settings(window)
        self.assertFalse(dialog.translation_languages['en'].isEnabled())
        dialog.thesaurus_languages['de'].setChecked(True)
        self.assertTrue(dialog.translation_languages['en'].isEnabled())
        self.assertTrue(dialog.translations_note.isHidden())

    def test_chosen_language_without_dictionary_stays_visible(self):
        dialog = self.settings(self.window('en', 'it'))
        self.assertEqual(self.names(dialog), ['English', 'French', 'German', 'Italian (no dictionary)'])
        self.assertIn('LibreOffice', dialog.thesaurus_languages['it'].toolTip())
        self.assertTrue(dialog.thesaurus_languages['it'].isChecked())

    def test_opening_again_shows_the_saved_choice(self):
        window = self.window('de', 'en')
        dialog = self.settings(window)
        dialog.thesaurus_languages['en'].setChecked(False)
        dialog.hide()  # closed without saving
        dialog = self.settings(window)
        self.assertTrue(dialog.thesaurus_languages['en'].isChecked())
        dialog.thesaurus_languages['en'].setChecked(False)
        self.assertEqual(self.save(window, dialog).document_languages, ('de',))
        dialog = self.settings(window)
        dialog.thesaurus_languages['en'].setChecked(True)
        self.assertEqual(self.save(window, dialog).document_languages, ('de', 'en'))

    def test_switch_without_restart_discards_work_of_the_old_choice(self):
        from threading import Event

        window = self.window('de', 'en')
        runtime, related = window._runtime, window.search_flow_part.related
        dictionary = runtime.dictionary
        if runtime.related is not None:
            runtime.related.add('Rechnung', 'Nachweis')
        old_rows = dictionary.read_words(('Rechnung',), Event())
        old_generation = dictionary.vocabulary_generation
        old_key = related.word_key('rechung')
        self.assertIn('de', related.spelling_inputs()[2].engines)
        content = related.content_spelling_state()
        cancelled = Event()
        content.update(status='läuft', task=(SimpleNamespace(cancelled=cancelled),
                                             dict(ergebnis=None, beginn=0.0, ende=None)))
        dialog = self.settings(window)
        dialog.thesaurus_languages['de'].setChecked(False)
        self.save(window, dialog)
        self.assertEqual(dictionary.document_languages, ('en',))
        self.assertEqual(self.loads, [{'include_open': False}])
        self.assertNotEqual(dictionary.vocabulary_generation, old_generation)
        self.assertTrue(old_rows)
        self.assertTrue(cancelled.is_set())
        self.assertNotEqual(related.word_key('rechung'), old_key)
        spelling = related.spelling_inputs()[2]
        self.assertEqual((spelling.main, list(spelling.engines)), ('en', ['en']))
        self.assertEqual(dictionary.word_data('Rechnung').synonyms, ())
        if runtime.related is not None:
            self.assertIn('Nachweis', runtime.related.entry('Rechnung')['added'])

    def test_running_word_check_of_the_old_choice_is_not_shown(self):
        import threading

        from document_search.search import spelling_correction
        from tests.test_ui import UiTests

        window = self.window('de', 'en')
        related = window.search_flow_part.related
        started, release = threading.Event(), threading.Event()
        original = spelling_correction.word_check

        def slow(*args, **options):
            started.set()
            release.wait(10)
            return original(*args, **options)

        window.search_input.setText('rechung')
        with patch.object(spelling_correction, 'word_check', side_effect=slow):
            related.check_words('rechung', ['rechung'], trigger='suchstart')
            self.assertTrue(started.wait(10))
            window._runtime.dictionary.document_languages = ('en',)
            release.set()
            UiTests.wait(self, lambda: not related.word_checks().tasks)
        self.assertIsNone(related.word_result('rechung'))

    def test_window_of_similar_terms_without_german(self):
        from document_search.ui.terms_dialog import TermsDialog

        window = self.window('de', 'en')
        dictionary, store = window._runtime.dictionary, window._runtime.related
        dictionary.ensure_loaded()
        dialog = TermsDialog(store, dictionary)
        self.addCleanup(dialog.deleteLater)
        self.assertIn('urlaub', dialog.model.words)
        self.assertEqual(dialog.model.language_codes()[0], 'de')
        dictionary.document_languages = ('en',)
        dialog.refresh()
        self.assertNotIn('urlaub', dialog.model.words)
        self.assertNotIn('impfung', dialog.model.words)
        self.assertIn('house', dialog.model.words)
        self.assertEqual(dialog.model.language_codes(), ('en',))

    def test_step_of_the_test_run_can_switch_german_off(self):
        from document_search.testlauf import validate_plan
        from document_search.testlauf_echter_weg import spelling_languages_step

        plan = {'schritte': [{'aktion': 'rechtschreibung_sprachen', 'abgewaehlt': 'de'}]}
        self.assertEqual(validate_plan(plan)['schritte'][0]['abgewaehlt'], 'de')
        window = self.window()
        runner = SimpleNamespace(window=window)
        values = spelling_languages_step(runner, {'abgewaehlt': 'de'})
        self.assertEqual((values['sprachen'], values['erwartet']), (['en', 'fr'], 'en'))
        self.assertNotIn('de', {code.split('-')[0] for code in values['geprueft']})
        self.assertEqual(window._runtime.dictionary.document_languages, ())


if __name__ == '__main__':
    unittest.main()
