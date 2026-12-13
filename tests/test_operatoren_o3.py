"""Auftrag 44 O3: ähnliche Begriffe in Ausdrücken, Menü am Wort nach term_groups."""

from types import SimpleNamespace
import unittest

from document_search.errors import ConfigurationError
from document_search.search.expansion import (SearchExpansionPlanner, dictionary_spellings, expansion_slots,
                                              expansion_words)
from document_search.search.nas_query import NasQuery
from document_search.search.query import compile_query
from document_search.testlauf_44_o3 import MENU, SYNTHETIC, action, expanded_text, plan_terms
from document_search.testlauf import validate_plan


GROUPS = {'Vertrag': ['Kontrakt'], 'Angebot': ['Offerte'], 'Entwurf': ['Skizze']}


def planned(text, groups=GROUPS, **options):
    from document_search.testlauf_44_o3 import StagedDictionary

    options.setdefault('dictionary', StagedDictionary())
    planner = SearchExpansionPlanner([[word, *terms] for word, terms in groups.items()], **options)
    return planner.build_plan(NasQuery(text=text, expand=True))


class FakeDictionary:
    """Gestelltes Wörterbuch: eine Bedeutung, eine Übersetzung, eine ohne Bedeutungsangabe."""

    def word_data(self, word):
        return SimpleNamespace(language='de')

    def inflections(self, word, *, filename=False, data=None):
        return ()

    def synonym_senses(self, word, *, data=None):
        return [['Beleg', 'Quittung']] if word == 'Rechnung' else []

    def translation_senses(self, word, *, data=None):
        return []

    def unverified_translations(self, word, *, data=None):
        return [('en', ['bill', 'check'])] if word == 'Rechnung' else []

    def frequency(self, term, language):
        return 0

    def initially_checked(self, word, term, store, *, translation=False, data=None):
        return True


class FakeStore:
    def __init__(self, choices=None):
        self.choices = dict(choices or {})

    def entry(self, word):
        return {'added': [], 'excluded': [], 'order': []}

    def choice(self, word, term):
        return self.choices.get((word.casefold(), term.casefold()))

    def score(self, word, term):
        return 0


class ExpressionExpansionTests(unittest.TestCase):
    def test_words_inside_functions_get_terms_but_not_under_not(self):
        variants = planned('ODER(Vertrag; Angebot) NICHT(Entwurf)')
        terms = {variant.source_word: variant.related_word for variant in variants[1:]}
        self.assertEqual(terms, {'Vertrag': 'Kontrakt', 'Angebot': 'Offerte'})
        texts = [variant.query.text for variant in variants[1:]]
        self.assertIn('ODER(Kontrakt; Angebot) NICHT(Entwurf)', texts)  # wie getippt, nur das Wort ersetzt
        self.assertEqual(compile_query(texts[0], preserve_groups=True)[0], '(')
        self.assertEqual(expansion_words(NasQuery(text='ODER(Vertrag; Angebot) -Entwurf')), ('Vertrag', 'Angebot'))

    def test_phrases_wildcards_and_placeholders_stay_unchanged(self):
        self.assertEqual(len(planned('ODER("Rechnung"; Angebot*) [Wort2]')), 1)
        slots, _ = expansion_slots('ODER("Rechnung"; Rechnung*; Angebot)')
        self.assertEqual([word for _, word in slots], ['Angebot'])

    def test_legacy_operators_keep_the_typed_form(self):
        variants = planned('Vertrag OR Angebot')
        self.assertEqual([variant.query.text for variant in variants[1:]],
                         ['Kontrakt OR Angebot', 'Vertrag OR Offerte'])
        self.assertEqual(compile_query(variants[1].query.text, preserve_groups=True), '(Kontrakt || Angebot)')
        self.assertEqual(variants[1].query.syntax, 'boolean')

    def test_blocking_errors_get_no_terms(self):
        self.assertEqual(len(planned('ODER(Vertrag, Angebot)')), 1)
        self.assertEqual(expansion_words(NasQuery(text='ODER(Vertrag, Angebot)')), ())

    def test_length_limit_drops_terms_never_user_words(self):
        filler = ' '.join(f'Wort{chr(97 + index % 26)}{index}x' for index in range(110))
        text = f'ODER(Vertrag; Angebot) {filler}'[:1020]
        variants = planned(text, {'Vertrag': ['Vertragsnummernverzeichnisseiten']})
        self.assertEqual(variants[0].query.text, text)
        self.assertEqual(variants[0].omitted, (('Vertrag', 'Vertragsnummernverzeichnisseiten'),))
        self.assertEqual(len(variants), 1)

    def test_length_is_measured_in_the_users_writing(self):
        # Plan 0600, Schritt 48: 111 Wörter ohne Operatoren, 997 Zeichen; ein kurzer Begriff passt noch.
        text = ' '.join(['Vertrag', *(f'Wort{index:03d}x' for index in range(110))])[:997]
        self.assertEqual(len(text), 997)
        variants = planned(text, {'Vertrag': ['Kontrakt', 'Vertragsangelegenheitenverwaltungsunterlagenzusammenstellung']})
        self.assertEqual([variant.related_word for variant in variants[1:]], ['Kontrakt'])
        self.assertEqual(variants[1].query.text, 'Kontrakt' + text[len('Vertrag'):])
        self.assertLessEqual(len(variants[1].query.text), 1024)
        self.assertEqual(len(variants[0].omitted), 1)
        self.assertEqual(compile_query(variants[1].query.text, preserve_groups=True)[:12], '(Kontrakt &&')

    def test_checked_unverified_translations_follow_translations(self):
        dictionary = FakeDictionary()
        store = FakeStore({('rechnung', 'bill'): True})
        planner = SearchExpansionPlanner(store=store, dictionary=dictionary)
        stages, groups = planner.stages_and_groups('Rechnung', 'all')
        self.assertEqual(stages[4], ('bill',))
        self.assertIn('unverified', [group.kind for group in groups])
        variants = planner.build_plan(NasQuery(text='ODER(Rechnung; Angebot)', expand=True))
        bill = [variant for variant in variants if variant.related_word == 'bill']
        self.assertEqual(len(bill), 1)
        self.assertFalse(bill[0].excluded)
        self.assertNotIn('check', [variant.related_word for variant in variants])

    def test_dictionary_spelling_changes_only_words(self):
        dictionary = SimpleNamespace(dictionary_spelling=lambda word: word.capitalize() if word.islower() else word)
        query = NasQuery(text='ODER(rechnung; angebot) NICHT(entwurf)', expand=True)
        self.assertEqual(dictionary_spellings(query, dictionary).text, 'ODER(Rechnung; Angebot) NICHT(Entwurf)')


    def test_expression_plans_the_same_terms_as_plain_words(self):
        # Windows-Lauf 566f2218, Schritt 54: Begriffe je Wort hängen nicht am Ausdruck. Gesucht werden
        # bestätigte Wortformen und gewählte Begriffe; Bedeutungen ohne Wahl bleiben aus.
        class Forms(FakeDictionary):
            def inflections(self, word, *, filename=False, data=None):
                return ('Rechnungen',) if word == 'Rechnung' else ()

            def synonym_senses(self, word, *, data=None):
                return {'Rechnung': [['Beleg']], 'Angebot': [['Offerte']]}.get(word, [])

            def unverified_translations(self, word, *, data=None):
                return []

        def searched(text, store):
            planner = SearchExpansionPlanner(store=store, dictionary=Forms(), all_suggestions=True,
                                             remember_choices=True)
            found = {}
            for variant in planner.build_plan(NasQuery(text=text, expand=True))[1:]:
                if not variant.excluded:
                    found.setdefault(variant.source_word, []).append(variant.related_word)
            return found

        from document_search.search.related_terms import TermsStore

        for store in (FakeStore(), FakeStore({TermsStore.term_key('Angebot', 'Offerte'): True})):
            with self.subTest(choices=store.choices):
                self.assertEqual(searched('ODER(Rechnung; Angebot)', store), searched('Rechnung Angebot', store))
        self.assertEqual(searched('ODER(Rechnung; Angebot)', FakeStore()), {'Rechnung': ['Rechnungen']})


class MenuGroupTests(unittest.TestCase):
    def flow(self, dictionary, store):
        from document_search.ui.main.search_words import SearchWords

        flow = SearchWords()
        flow.runtime = SimpleNamespace(dictionary=dictionary, related=store)
        flow.word_variants = ('Rechnung', (SimpleNamespace(source_word='Rechnung'),))
        return flow

    def test_menu_uses_term_groups_without_unverified_translations(self):
        flow = self.flow(FakeDictionary(), FakeStore())
        groups = flow.related_groups('Rechnung')
        self.assertEqual([(terms, category) for _, terms, category in groups], [(['Beleg', 'Quittung'], 'synonym')])
        self.assertNotIn('bill', [term for _, terms, _ in groups for term in terms])

    def test_menu_waits_for_planning(self):
        flow = self.flow(FakeDictionary(), FakeStore())
        flow.word_variants = ('', ())
        self.assertIsNone(flow.related_groups('Rechnung'))


class WindowMenuTests(unittest.TestCase):
    """Punkt 2: Wort in einer Funktion mit Menü der ähnlichen Begriffe und Zahl am Wort."""

    def test_word_inside_function_offers_terms_and_count(self):
        from dataclasses import replace
        from tests.test_nachtrag_42_r import window_runner

        runner = window_runner(self, dictionary=True)
        window = runner.window
        runtime = window._runtime
        runtime.config = replace(runtime.config, spelling_enabled=True)
        window.expand_check.setChecked(True)
        flow = window.search_flow_part.related
        text = 'ODER(Rechnung; Angebot)'
        window.search_input.setText(text)
        flow.preview_words = None
        flow.word_variants = ('', ())
        flow.preview_related(vocabulary_prepared=True)
        self.assertTrue(flow.word_variants[1][1:], 'Keine Begriffe für Wörter in der Funktion')
        groups = flow.related_groups('Rechnung')
        terms = [term for _, values, _ in groups for term in values]
        self.assertTrue(terms)
        link = next(link for link in window.search_bar.word_line.links() if link.text_value() == 'Rechnung')
        self.assertTrue(link.property('wordMenu'))
        flow.word_menu_requested(link.key)
        offered = [action.data()[5:] for action in link.menu.actions()
                   if isinstance(action.data(), str) and action.data().startswith('term:')]
        self.assertTrue(offered)
        window.search_bar.word_terms = (text, (('Rechnung', ('Rechnung', offered[0])),))
        flow.show_spelling()
        link = next(link for link in window.search_bar.word_line.links() if link.text_value() == 'Rechnung')
        self.assertEqual(link._extra, '+1')


    def test_menu_action_counts_like_outside_functions(self):
        # Windows-Lauf 566f2218, Schritt 50: „+n“ zählt nur gewählte Begriffe, im Ausdruck wie ohne.
        from tests.test_nachtrag_42_r import window_runner

        runner = window_runner(self, dictionary=True)
        runner.window.expand_check.setChecked(True)
        step = validate_plan([dict(aktion=MENU, suchtext='ODER(Rechnung; Angebot)', wort='Rechnung',
                                   begriffe_mindestens=0, zahl='')])['schritte'][0]
        action(runner, step)
        self.assertEqual((runner.extra['zahl_am_wort'], runner.extra['zahl_ohne_operatoren']), ('', ''))
        with self.assertRaises(AssertionError):
            action(runner, dict(step, zahl='+1'))
        with self.assertRaises(ConfigurationError):
            validate_plan([dict(step, zahl='zwei')])


class TestlaufTests(unittest.TestCase):
    def test_synthetic_action_measures_terms_per_word(self):
        step = validate_plan([dict(aktion=SYNTHETIC, suchtext='ODER(Vertrag; Angebot) NICHT(Entwurf)',
                                   begriffe=GROUPS, erwartet={'Vertrag': ['Kontrakt'], 'Angebot': ['Offerte'],
                                                              'Entwurf': []}, weggelassen=0)])['schritte'][0]
        runner = SimpleNamespace(extra={})
        action(runner, step)
        self.assertEqual(runner.extra['gesucht'], {'Vertrag': ['Kontrakt'], 'Angebot': ['Offerte']})
        with self.assertRaises(AssertionError):
            action(runner, dict(step, erwartet={'Entwurf': ['Skizze']}))

    def test_staged_dictionary_has_only_the_plan_terms(self):
        # O3 Nacharbeit 2: „Rechnung“ ergibt nicht zusätzlich den mitgelieferten Begriff „Rechnungsbeleg“.
        found, omitted, _ = plan_terms('ODER(Rechnung; Impfung)', {'Rechnung': ['Beleg'], 'Impfung': ['Spritze']})
        self.assertEqual((found, omitted), ({'Rechnung': ['Beleg'], 'Impfung': ['Spritze']}, 0))

    def test_plan_0600_steps_44_to_49(self):
        import json
        from pathlib import Path

        plan = json.loads((Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0600-operatoren-funktion.json')
                          .read_text(encoding='utf-8'))
        steps = validate_plan(plan['schritte'][43:49])['schritte']
        self.assertTrue(all(step['aktion'] == SYNTHETIC for step in steps))
        for number, step in enumerate(steps, 44):
            with self.subTest(schritt=number):
                runner = SimpleNamespace(extra={}, report=SimpleNamespace(remember_private_inputs=lambda *_: None))
                action(runner, step)

    def test_live_action_compares_with_plain_words(self):
        from document_search.testlauf_44_o3 import LIVE, StagedDictionary, StagedStore

        def planner():
            return SearchExpansionPlanner(store=StagedStore({'Rechnung': ['Beleg']}), dictionary=StagedDictionary())

        service = SimpleNamespace(indicate=lambda query, cancel: SimpleNamespace(file=5 if query.syntax else 3))
        window = SimpleNamespace(_runtime=SimpleNamespace(expansion_planner=planner, service=service))
        runner = SimpleNamespace(window=window, extra={},
                                 report=SimpleNamespace(remember_private_inputs=lambda *_: None))
        action(runner, validate_plan([dict(aktion=LIVE, suchtext='ODER(Rechnung; Angebot)')])['schritte'][0])
        self.assertEqual(runner.extra['begriffe'], {'Rechnung': 1, 'Angebot': 0})
        self.assertEqual(runner.extra['begriffe_ohne_operatoren'], runner.extra['begriffe'])

    def test_validation_rejects_missing_dictionary(self):
        with self.assertRaises(ConfigurationError):
            validate_plan([dict(aktion=SYNTHETIC, suchtext='ODER(a; b)', erwartet={})])

    def test_expanded_text_uses_or_per_word(self):
        _, _, variants = plan_terms('ODER(Vertrag; Angebot)', GROUPS)
        self.assertEqual(expanded_text('ODER(Vertrag; Angebot)', variants),
                         'ODER(ODER(Vertrag; Kontrakt); ODER(Angebot; Offerte))')
        self.assertEqual(compile_query(expanded_text('ODER(Vertrag; Angebot)', variants)),
                         '((Vertrag || Kontrakt) || (Angebot || Offerte))')


if __name__ == '__main__':
    unittest.main()
