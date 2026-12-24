"""Auftrag 44, Teil B: Fenster „Ähnliche Begriffe verwalten“ nach Entwurf 0510b.

Gruppen wie im Menü am Wort in fester Folge (Wortformen, Bedeutungen, Übersetzungen, eigene Begriffe),
Rang nur innerhalb einer Gruppe, Planer in derselben Folge, Wörter aller Sprachen mit Filter „Sprache“.
Alle Wörter sind erfunden oder aus dem Entwurf (keine Nutzerdaten)."""
import contextlib
import os
import tempfile
import unittest
from pathlib import Path

from PySide6.QtWidgets import QApplication

from document_search.i18n import using_region
from document_search.search.expansion import SearchExpansionPlanner
from document_search.search.nas_query import NasQuery
from document_search.search.related_terms import TermsStore
from document_search.search.term_groups import flat_order, moved, positions, source_summary, term_groups


from document_search.testlauf_44_b import SyntheticDictionary as _Dictionary
from tests.waiting import wait_for


def _setup(folder):
    store = TermsStore(Path(folder) / 'terms.json')
    return store, _Dictionary(folder)


class TermGroupTests(unittest.TestCase):
    def test_fixed_group_order_like_the_menu(self):
        with tempfile.TemporaryDirectory() as folder:
            store, dictionary = _setup(folder)
            store.add('Spülmaschine', 'Abwasch')
            groups = term_groups('Spülmaschine', dictionary, store)
            # Entscheidung 09.12.: eigene Begriffe zuerst (wie bis 0.44.0 immer zuerst gesucht).
            self.assertEqual([(group.kind, group.title) for group in groups], [
                ('own', 'Own terms'),
                ('form', 'Word forms'),
                ('meaning', 'Geschirrspüler, Geschirrspülmaschine, Abwaschmaschine'),
                ('meaning', 'Spüle, Spülbecken'),
                ('translation', 'Translation (English) · Haushalt'),
                ('unverified', 'Translation (English), without meaning information'),
            ])
            self.assertEqual(groups[2].number, 1)
            # „dishwasher“ steht schon zugeordnet; ohne Bedeutungsangabe bleibt nur „washer“.
            self.assertEqual(flat_order(groups), ['Abwasch', 'Spülmaschinen', 'Geschirrspüler', 'Geschirrspülmaschine',
                                                  'Abwaschmaschine', 'Spüle', 'Spülbecken', 'dishwasher',
                                                  'dishwashing machine', 'washer'])

    def test_default_additions_are_suggestions_unless_added_by_hand(self):
        """Mitgelieferte Vorgaben („Rechnungsbeleg“) sind wie bis 0.44.0 Vorschläge hinter den Bedeutungen;
        erst selbst hinzugefügt zählen sie zu „Eigene Begriffe“ (09.12.)."""
        from document_search.config.settings import Config

        with tempfile.TemporaryDirectory() as folder:
            store = TermsStore(Path(folder) / 'terms.json', Config())
            store.add('Rechnung', 'Beleg')
            groups = term_groups('Rechnung', None, store)
            self.assertEqual([(group.kind, group.terms) for group in groups],
                             [('own', ['Beleg']), ('form', ['Rechnungen']), ('meaning', ['Rechnungsbeleg'])])
            self.assertEqual(groups[2].number, 0)
            store.add('Rechnung', 'Rechnungsbeleg')
            groups = term_groups('Rechnung', None, store)
            self.assertEqual((groups[0].kind, sorted(groups[0].terms)), ('own', ['Beleg', 'Rechnungsbeleg']))
            self.assertNotIn('meaning', [group.kind for group in groups])

    def test_old_rank_is_converted_per_group_and_moving_stays_in_the_group(self):
        with tempfile.TemporaryDirectory() as folder:
            store, dictionary = _setup(folder)
            # Alter Rang über alle Begriffe: „Abwaschmaschine“ und „dishwashing machine“ vorn.
            store.reorder('Spülmaschine', ['dishwashing machine', 'Abwaschmaschine', 'Spüle'])
            groups = term_groups('Spülmaschine', dictionary, store)
            self.assertEqual(groups[1].terms, ['Abwaschmaschine', 'Geschirrspüler', 'Geschirrspülmaschine'])
            self.assertEqual(groups[3].terms, ['dishwashing machine', 'dishwasher'])
            self.assertEqual(groups[0].terms, ['Spülmaschinen'])  # Gruppenfolge bleibt fest
            self.assertIsNone(moved(groups, 'Abwaschmaschine', -1))  # erste der Gruppe: nicht in die Wortformen
            self.assertIsNone(moved(groups, 'Geschirrspülmaschine', 1))  # letzte: nicht in die nächste Gruppe
            order = moved(groups, 'Geschirrspülmaschine', top=True)
            store.reorder('Spülmaschine', order)
            self.assertEqual(term_groups('Spülmaschine', dictionary, store)[1].terms,
                             ['Geschirrspülmaschine', 'Abwaschmaschine', 'Geschirrspüler'])

    def test_planner_follows_the_group_order(self):
        with tempfile.TemporaryDirectory() as folder:
            store, dictionary = _setup(folder)
            store.add('Spülmaschine', 'Abwasch')
            store.reorder('Spülmaschine', ['Abwaschmaschine'])
            planner = SearchExpansionPlanner(store=store, dictionary=dictionary, management=True)
            planned = planner.plan(NasQuery(text='Spülmaschine', expand=True))
            words = [variant.related_word for variant in planned[1:]]
            groups = term_groups('Spülmaschine', dictionary, store)
            rank = positions(groups)
            self.assertEqual(words, sorted(words, key=lambda term: rank[term.casefold()]))
            self.assertEqual(words[:3], ['Abwasch', 'Spülmaschinen', 'Abwaschmaschine'])
            # Vier Bedeutungsbegriffe in Gruppenfolge: aus der zweiten Bedeutung nur „Spüle“.
            self.assertIn('Spüle', words)
            self.assertNotIn('Spülbecken', words)


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, folder):
        from document_search.ui.terms_dialog import TermsDialog

        store, dictionary = _setup(folder)
        dialog = TermsDialog(store, dictionary)
        self.addCleanup(dialog.close)
        return store, dialog

    def test_groups_rows_and_states(self):
        with tempfile.TemporaryDirectory() as folder:
            store, dialog = self.dialog(folder)
            store.add('Spülmaschine', 'Abwasch')
            dialog.select('spülmaschine')
            table = dialog.table
            self.assertEqual([table.horizontalHeaderItem(column).text() for column in range(3)],
                             ['Term', 'Last results', 'State'])
            from document_search.ui.kit import GROUP_DETAIL_ROLE
            heads = [(table.item(row, 0).text(), table.item(row, 0).data(GROUP_DETAIL_ROLE))
                     for row in range(table.rowCount()) if not dialog.term_at(row)[0]]
            # Titel halbfett, Anzahl und „· Bedeutung n“ als gedämpfter Zusatz (Baukasten, Entwurf 0510b).
            self.assertEqual(heads, [('Own terms', '1'), ('Word forms', '1'),
                                     ('Geschirrspüler, Geschirrspülmaschine, Abwaschmaschine', '3 · Meaning 1'),
                                     ('Spüle, Spülbecken', '2 · Meaning 2'), ('Translation (English) · Haushalt', '2'),
                                     ('Translation (English), without meaning information', '1')])
            from document_search.ui.terms_dialog import STATE_ID_ROLE
            states = {dialog.term_at(row)[0]: table.item(row, 2).data(STATE_ID_ROLE)
                      for row in range(table.rowCount()) if dialog.term_at(row)[0]}
            self.assertEqual(states['Spülmaschinen'], 'searched')
            self.assertEqual(states['dishwashing machine'], 'reserve')
            self.assertEqual(states['washer'], 'reserve')
            self.assertIn(' searched', dialog.state.word.text())
            self.assertEqual(table.item(1, 1).text(), '–')
            self.assertEqual(dialog.reset_word.text(), 'Reset “Spülmaschine”')

    def test_right_click_moves_only_inside_the_group(self):
        with tempfile.TemporaryDirectory() as folder:
            store, dialog = self.dialog(folder)
            dialog.select('spülmaschine')
            dialog.move_term('Abwaschmaschine', -1)
            self.assertEqual(dialog.groups[1].terms, ['Geschirrspüler', 'Abwaschmaschine', 'Geschirrspülmaschine'])
            dialog.move_term('Geschirrspüler', -1)  # erste der Gruppe: bleibt
            self.assertEqual(dialog.groups[1].terms[0], 'Geschirrspüler')
            dialog.move_term('dishwashing machine', top=True)
            self.assertEqual(dialog.groups[3].terms, ['dishwashing machine', 'dishwasher'])
            restored = TermsStore(store.path)
            self.assertEqual(term_groups('Spülmaschine', dialog.dictionary, restored)[1].terms,
                             ['Geschirrspüler', 'Abwaschmaschine', 'Geschirrspülmaschine'])

    def test_words_of_all_languages_and_language_filter(self):
        with tempfile.TemporaryDirectory() as folder:
            _, dialog = self.dialog(folder)
            model = dialog.model
            self.assertEqual(model.words, ('dishwasher', 'lavavajillas', 'spülicht', 'spülmaschine'))
            self.assertEqual(model.badges('dishwasher'), ('English',))
            self.assertEqual(model.badges('spülmaschine'), ('German',))
            self.assertEqual(model.summary('dishwasher', dialog.store.entry('dishwasher')), 'Spülmaschine, Geschirrspüler')
            labels = [dialog.language.itemText(index) for index in range(dialog.language.count())]
            self.assertEqual(labels, ['Language: All', 'Language: German', 'Language: English'])
            dialog.filter.setCurrentIndex(0)
            dialog.language.setCurrentIndex(2)
            self.assertEqual(model.rows, ('dishwasher', 'lavavajillas'))
            dialog.language.setCurrentIndex(1)
            self.assertEqual(model.rows, ('spülicht', 'spülmaschine'))

    def test_sources_line_and_manage_link(self):
        self.enterContext(using_region("de_DE"))
        with tempfile.TemporaryDirectory() as folder:
            _, dialog = self.dialog(folder)
            self.assertEqual(dialog.dictionary_note.text(), 'Sources: OpenThesaurus, As of 25.11.2026 · WikDict: German–English')
            self.assertEqual(source_summary(dialog.dictionary), dialog.dictionary_note.text())
            calls = []
            dialog.manage_dictionaries.connect(lambda: calls.append(True))
            dialog.manage_link.clicked.emit()
            self.assertEqual(calls, [True])

    def test_manage_link_opens_search_settings(self):
        from dataclasses import fields
        from types import SimpleNamespace
        from unittest.mock import Mock

        from PySide6.QtWidgets import QDialog

        from document_search.ui.main.auxiliary_windows import AuxiliaryWindows, AuxiliaryWindowsControls

        with tempfile.TemporaryDirectory() as folder:
            store, dictionary = _setup(folder)
            host = QDialog()
            self.addCleanup(host.close)
            values = {field.name: Mock() for field in fields(AuxiliaryWindowsControls)}
            values['dialog_parent'] = host
            owner = AuxiliaryWindows(AuxiliaryWindowsControls(**values), dialogs=None,
                                     runtime=SimpleNamespace(related=store, dictionary=dictionary), tasks=None)
            dialog = owner.manage_related_terms(parent=host)
            self.addCleanup(dialog.close)
            dialog.manage_link.clicked.emit()
            values['entry_edit_settings'].assert_called_once_with(page='search')



def open_files_under(folder):
    """Offene Dateien dieses Prozesses unter ``folder`` (nur wo ``/proc/self/fd`` lesbar ist, sonst leer)."""
    fds = Path('/proc/self/fd')
    if not fds.is_dir():
        return []
    root = os.path.realpath(folder)
    found = []
    for fd in os.listdir(fds):
        try:
            target = os.readlink(fds / fd)
        except OSError:
            continue
        if target.startswith(root + os.sep):
            found.append(target)
    return found


class FindingsTests(unittest.TestCase):
    """Befunde aus dem Lauf 09.12.: Rang, Aufbau oben links, Quellenzeile, ohne Wort, Spalten."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    @contextlib.contextmanager
    def vocabulary_folder(self):
        """Nacharbeit 44 (10): erst Fenster und Wörterbuch schließen (``doCleanups``), dann die Engines
        freigeben, dann löschen. Vorher lief das Löschen am Ende von ``with`` vor den Cleanups, unter
        Windows war ``symspell-de.sqlite3`` noch geöffnet (WinError 32)."""
        from tests.vocabulary_fixture import VocabularyDirectory

        directory = VocabularyDirectory()
        try:
            yield directory.name
            self.doCleanups()
            from document_search.search.wordlists import release_engines

            release_engines(directory.name)
            self.assertEqual(open_files_under(directory.name), [])
        finally:
            directory.cleanup()

    def real_dialog(self, folder, lookup=None):
        """Fenster im Hintergrundbetrieb wie in der App, mit den erzeugten LibreOffice- und Hunspell-Daten."""
        import threading

        from document_search.testlauf_vocabulary import MEANT_WORDS, fixture
        from document_search.ui.terms_dialog import TermsDialog

        dictionary = fixture(Path(folder), extra=MEANT_WORDS)
        self.addCleanup(setattr, dictionary, 'spelling_engines', {})
        dictionary.background = True
        dictionary.lookup = dict(lookup or {})
        dictionary.sources_ready = True

        def request(words, done):
            dictionary.publish_words(dictionary.read_words(words, threading.Event()))
            done()

        store = TermsStore(Path(folder) / 'terms.json')
        dialog = TermsDialog(store, dictionary, request_words=request)
        self.addCleanup(dialog.close)
        dialog.resize(1100, 720)
        dialog.show()
        return store, dialog

    def wait(self, predicate, message):
        wait_for(predicate, state=lambda: message)

    def test_window_and_planner_share_the_order_right_after_moving(self):
        from document_search.testlauf_44_b import _planner_follows, _shown

        with self.vocabulary_folder() as folder:
            store, dialog = self.real_dialog(folder)
            self.wait(lambda: dialog.model.rowCount() > 0, 'Wortliste bleibt leer')
            dialog.show_word('Rechnung')
            self.wait(lambda: sum(group.kind == 'meaning' for group in dialog.groups) == 2, 'Bedeutungen fehlen')
            self.assertEqual(_shown(dialog)[1], ('Beleg, Quittung, Abrechnung',
                                                 ['Beleg', 'Quittung', 'Abrechnung', 'Faktura', 'Zahlungsbeleg']))
            for term in ('Beleg', 'Berechnung'):
                menu = dialog.term_actions(next(row for row in range(dialog.table.rowCount())
                                                if dialog.term_at(row)[0] == term))
                next(action for action in menu.actions() if action.text() == 'Move down').trigger()
                # Sofort, ohne auf den Neuaufbau der Wortliste zu warten: Tabelle, Modell und Planer gleich.
                problems = []
                planned = _planner_follows(dialog, problems)
                self.assertEqual(problems, [])
                shown = [term for _, terms in _shown(dialog) for term in terms]
                self.assertEqual(shown, flat_order(dialog.groups))
                self.assertEqual(planned[:3], shown[:3])
            self.assertEqual([terms[:2] for _, terms in _shown(dialog)[1:]], [['Quittung', 'Beleg'], ['Kalkulation', 'Berechnung']])

    def test_layout_without_word_and_with_word(self):
        from document_search.testlauf_44_b import _layout
        from document_search.testlauf_geometry import geometry_data

        with self.vocabulary_folder() as folder:
            store, dialog = self.real_dialog(folder)
            self.wait(lambda: dialog.model.rowCount() > 0, 'Wortliste bleibt leer')
            dialog.current_word = ''
            dialog.select('')
            self.assertFalse(dialog.reset_word.isVisibleTo(dialog))
            self.assertFalse(dialog.state.isVisibleTo(dialog))
            # Auftrag 44 S, Punkt 3: Hinweis statt leerer Tabelle, Reiter mit Zahl.
            self.assertTrue(dialog.no_word.isVisibleTo(dialog))
            self.assertFalse(dialog.table.isVisibleTo(dialog))
            self.assertEqual([dialog.filter.itemText(index) for index in range(3)], ['All', 'Edited (0)', 'Own (0)'])
            problems = []
            dialog.show_word('Rechnung')
            self.wait(lambda: dialog.groups, 'Rechnung fehlt')
            self.assertFalse(dialog.no_word.isVisibleTo(dialog))
            self.assertTrue(dialog.table.isVisibleTo(dialog))
            from document_search.testlauf_44_b import _without_word
            _without_word(dialog, problems)
            self.assertEqual(problems, [])
            dialog.show_word('Rechnung')
            self.wait(lambda: dialog.groups, 'Rechnung fehlt')
            self.assertTrue(dialog.state.isVisibleTo(dialog))
            self.assertIs(dialog.language.parentWidget(), dialog.filter.parentWidget())
            self.assertGreater(dialog.language.y(), dialog.filter.y())
            problems = []
            values = _layout(dialog, problems)
            self.assertEqual(problems, [], values)
            self.assertLessEqual(dialog.minimumSizeHint().width(), dialog.minimumWidth())
            for width, height in ((1100, 720), (1000, 640)):
                dialog.resize(width, height)
                from document_search.testlauf_wait import wait_ms
                wait_ms(60)
                data = geometry_data(dialog)
                self.assertEqual((data['abgeschnitten'], data['text_gekuerzt']), ([], []), (width, height))

    def test_tabs_show_counts_before_the_list_is_loaded(self):
        from document_search.ui.terms_dialog import TermsDialog

        with tempfile.TemporaryDirectory() as folder:
            store, dictionary = _setup(folder)
            store.add('Spülmaschine', 'Abwasch')
            dictionary.background = True
            dialog = TermsDialog(store, dictionary)
            self.addCleanup(dialog.close)
            # Vor dem ersten Bild ist die Wortliste noch nicht geladen; die Reiter tragen trotzdem ihre Zahl.
            self.assertEqual(dialog.model.rowCount(), 0)
            self.assertEqual([dialog.filter.itemText(index) for index in range(3)], ['All', 'Edited (1)', 'Own (0)'])
            self.assertTrue(dialog.no_word.isVisibleTo(dialog))

    def test_left_list_does_not_wait_for_foreign_words(self):
        import threading

        from document_search.ui import terms_dialog

        gate = threading.Event()
        original = terms_dialog.word_languages
        self.addCleanup(setattr, terms_dialog, 'word_languages', original)
        self.addCleanup(gate.set)

        def slow(dictionary):
            gate.wait(10)
            return original(dictionary)

        terms_dialog.word_languages = slow
        with self.vocabulary_folder() as folder:
            store, dialog = self.real_dialog(folder, {'spülmaschine': ['Geschirrspüler']})
            # Befund 4 (09.12.): die deutsche Liste steht wie bisher, ohne auf die fremden Wörter zu warten.
            self.wait(lambda: 'spülmaschine' in dialog.model.rows, 'Deutsche Wörter warten auf die fremden')
            self.assertNotIn('invoice', dialog.model.words)
            gate.set()
            self.wait(lambda: 'invoice' in dialog.model.words, 'Fremde Wörter kommen nicht dazu')
            self.assertEqual(dialog.model.word_languages('invoice'), ('en',))


class UnverifiedTranslationTests(unittest.TestCase):
    """Entscheidung 09.12.: WikDict-Zeilen ohne Bedeutungszuordnung (``is_good = 0``) als eigene Gruppe."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def pair(self, root):
        import sqlite3
        from contextlib import closing
        from io import BytesIO
        from threading import Event

        from document_search.search.wikdict import WikDict

        rows = {
            'de-en': [('Spülmaschine', 'dishwasher', 12, None, '', None, 0),
                      ('Spülmaschine', 'dish washer', 3, None, '', None, 0),
                      ('Geschirrspüler', 'dishwasher', 113, 1, 'Haushalt: Gerät', 1.0, 1)],
            'en-de': [('dishwasher', 'Geschirrspüler | Spülmaschine', 100, 1, '', 1.0, 1)],
        }
        for name, values in rows.items():
            with closing(sqlite3.connect(root / name)) as db, db:
                db.execute('CREATE TABLE translation(written_rep, trans_list, score, sense_num, sense, importance, is_good)')
                db.executemany('INSERT INTO translation VALUES (?, ?, ?, ?, ?, ?, ?)', values)

        def opener(url, **_kwargs):
            response = BytesIO((root / Path(url).stem).read_bytes())
            response.url = url
            return response

        store = WikDict(root / 'paare')
        store.path('en').parent.mkdir()
        # Paar einer älteren Fassung: alle Spalten, aber ohne Zeilen ``is_good = 0`` (keine ``user_version``).
        with closing(sqlite3.connect(store.path('en'))) as db, db:
            db.execute('CREATE TABLE senses(language, word, translations, score, position, sense_num, sense, importance, is_good)')
        self.assertTrue(store.needs_reimport('en'))
        store.reimport_if_needed('en', Event(), opener)
        self.assertFalse(store.needs_reimport('en'))
        return store

    def test_spuelmaschine_dishwasher_without_meaning(self):
        from document_search.search.related_terms import Thesaurus, VocabularyWord
        from document_search.search.term_groups import checked_unverified
        from document_search.ui.terms_dialog import TermsDialog
        from PySide6.QtCore import Qt

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            pairs = self.pair(root)
            self.assertEqual(pairs.meanings('Spülmaschine', 'de', 'en'), ())
            self.assertEqual(pairs.unverified('Spülmaschine', 'de', 'en'), ('dishwasher', 'dish washer'))
            self.assertEqual(pairs.senses('Geschirrspüler', 'de', 'en'), (('dishwasher',),))
            dictionary = Thesaurus(root / 'dict.txt')
            dictionary.lookup = {'spülmaschine': ['Geschirrspüler']}
            dictionary.wikdict = pairs
            dictionary.wikdict_status = {'en': '2026-12-09'}
            data = VocabularyWord('de', (('Geschirrspüler',),), dictionary.read_translation_senses('Spülmaschine', 'de'),
                                  False, dictionary.read_unverified_translations('Spülmaschine', 'de'))
            self.assertEqual(data.unverified, (('en', ('dishwasher', 'dish washer')),))
            dictionary.word_data = lambda word: data if word.casefold() == 'spülmaschine' else VocabularyWord()
            store = TermsStore(root / 'terms.json')
            groups = term_groups('Spülmaschine', dictionary, store)
            self.assertEqual([(group.kind, group.title, group.terms) for group in groups][-1],
                             ('unverified', 'Translation (English), without meaning information', ['dishwasher', 'dish washer']))
            # Nicht im Menü am Wort und vom Planer nicht von selbst gesucht.
            menu = SearchExpansionPlanner(store=store, dictionary=dictionary, all_suggestions=True).plan(
                NasQuery(text='Spülmaschine', expand=True))
            self.assertNotIn('dishwasher', [variant.related_word for variant in menu[1:]])
            dialog = TermsDialog(store, dictionary)
            self.addCleanup(dialog.close)
            dialog.select('spülmaschine')
            row = next(row for row in range(dialog.table.rowCount()) if dialog.term_at(row)[0] == 'dishwasher')
            self.assertEqual(dialog.term_at(row), ('dishwasher', 'unverified'))
            self.assertEqual(dialog.table.item(row, 0).checkState(), Qt.CheckState.Unchecked)  # nie vorab angehakt
            from document_search.ui.terms_dialog import STATE_ID_ROLE
            self.assertEqual(dialog.table.item(row, 2).data(STATE_ID_ROLE), 'reserve')
            self.assertEqual(checked_unverified(dialog.groups, 'Spülmaschine', store), [])
            dialog.table.item(row, 0).setCheckState(Qt.CheckState.Checked)
            self.assertIs(store.choice('spülmaschine', 'dishwasher'), True)
            self.assertEqual(checked_unverified(term_groups('Spülmaschine', dictionary, store), 'Spülmaschine', store),
                             ['dishwasher'])


class TestlaufStepTests(unittest.TestCase):
    """Plan 0610: ``b_begriffe_gruppen`` im echten Fenster mit dem erzeugten Wörterbuch."""

    def test_groups_step(self):
        from types import SimpleNamespace

        from document_search.testlauf_44_b import run_step
        from document_search.testlauf_validation import EXTRA_KEYS
        from tests.test_nachtrag_42_n import window_runner

        self.assertEqual(EXTRA_KEYS['b_begriffe_echt'], {'wort', 'haenger_hoechstens_ms'})
        with tempfile.TemporaryDirectory() as folder:
            runner = SimpleNamespace(window=window_runner(self).window, directory=Path(folder))
            values = run_step(runner, 'b_begriffe_gruppen')['begriffe_gruppen']
            self.assertEqual(values['nach_verschieben'], ['Geschirrspüler', 'Abwaschmaschine', 'Geschirrspülmaschine'])
            self.assertEqual(values['sprachen'], {'de': 2, 'en': 2})
            self.assertTrue((Path(folder) / '00-begriffe-gruppen-b.png').exists())


if __name__ == '__main__':
    unittest.main()
