"""Auftrag 42, Teil R (echter Weg, Befunde 0440m)."""
import unittest

from tests.vocabulary_fixture import VocabularyDirectory
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace


def window_runner(case, *, dictionary=False):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from tests.main_parts_fixture import composition
    from tests.test_ui import page

    folder = VocabularyDirectory()
    case.addCleanup(folder.cleanup)
    window = composition(case)
    case.app = QApplication.instance()
    window.search_flow_part.related.load_sources = lambda **_: None
    deadline = 75
    while window.jobs and deadline:
        QTest.qWait(20)
        deadline -= 1
    if dictionary:
        from document_search.testlauf_vocabulary import fixture

        runtime = window._runtime
        runtime.dictionary = fixture(Path(folder.name) / 'woerterbuch')
        runtime.dictionary.sources_ready = True
        runtime.config = replace(runtime.config, spelling_enabled=True, suggest_few=False)
    backend = window.service.client_factory(window.service.vault().session()).transport
    backend.responses = [page([])] * 40
    return SimpleNamespace(window=window, directory=Path(folder.name), extra={},
                           report=SimpleNamespace(step_number=1))


class SpellingWayTests(unittest.TestCase):
    def test_every_way_keeps_the_correction_in_the_word_menu(self):
        from document_search.testlauf_echter_weg import search_words_step

        runner = window_runner(self, dictionary=True)
        for way in ('suchknopf', 'tippliste_enter', 'enter_vor_anmeldung'):
            for similar in (False, True):
                with self.subTest(way=way, similar=similar):
                    getattr(runner.window.search_flow_part.related, 'spelling_results', dict)().clear()
                    values = search_words_step(runner, dict(wort='Rechung', weg=way, aehnliche=similar))
                    # Die Tippliste kann ihren Vorschlag aus dem eigenen Zwischenspeicher zeigen;
                    # entscheidend ist die Korrektur im Menü des Wortes.
                    # Teil S-b (0452e): Korrekturen stehen unter „Gemeint“; „Rechung“ ist eindeutig und ersetzt.
                    self.assertTrue(any(menu['gemeint'] for menu in values['menues']), values)
                    fallback = way == 'enter_vor_anmeldung' and not values['enter_regel']['fertig']
                    self.assertEqual(values['gesucht'], 'Rechung' if fallback else 'Rechnung', values)
                    self.assertTrue(values['bild'])
                    # Runde S-b2: eine Spur für die Prüfungen; Bericht nennt die Zeit bis zum letzten Vorschlag.
                    self.assertLessEqual(values['pruefungen_gleichzeitig'], 1, values['woerter'])
                    self.assertIn('letzter_vorschlag_ms', values)

    def test_search_button_waits_for_the_finished_word_to_be_checked(self):
        from threading import Event
        from unittest.mock import patch
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from document_search.search import spelling_correction
        from tests.waiting import wait_for

        runner = window_runner(self, dictionary=True)
        window = runner.window
        related = window.search_flow_part.related
        entered, release = Event(), Event()
        check_word = spelling_correction.word_check

        def delayed(*args, **kwargs):
            entered.set()
            release.wait(5)
            return check_word(*args, **kwargs)

        with patch.object(spelling_correction, 'word_check', side_effect=delayed):
            window.search_input.setText('Rechung')
            window.search_input.finish_all()
            try:
                wait_for(entered.is_set)
                QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
                self.assertIsNone(related.meant_state()['enter'])
                self.assertIsNone(window.search_state.active)
            finally:
                release.set()
            wait_for(lambda: window.search_state.active is not None)
            self.assertEqual(window.search_state.active.query.text, 'Rechnung')

    def test_search_button_can_apply_a_filter_while_previous_search_spelling_runs(self):
        from threading import Event
        from unittest.mock import patch
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from document_search.search import spelling_correction
        from tests.waiting import wait_for

        runner = window_runner(self, dictionary=True)
        window = runner.window
        entered, release = Event(), Event()
        check_word = spelling_correction.word_check

        def delayed(*args, **kwargs):
            entered.set()
            release.wait(5)
            return check_word(*args, **kwargs)

        with patch.object(spelling_correction, 'word_check', side_effect=delayed):
            window.search_input.setText('Rechung')
            window.start_search()
            try:
                wait_for(entered.is_set)
                previous = window.search_state.active
                window.nas_filters.add(dict(field='SYNOMDExtension', operator='exact', value='pdf', end=''))
                QTest.mouseClick(window.search_button, Qt.MouseButton.LeftButton)
                self.assertIsNot(window.search_state.active, previous)
            finally:
                release.set()

    def test_enter_submits_the_latest_text_once_after_typing_during_the_wait(self):
        from threading import Event
        from unittest.mock import patch
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        from document_search.search import spelling_correction
        from tests.waiting import wait_for

        runner = window_runner(self, dictionary=True)
        window = runner.window
        flow = window.search_flow_part
        field = window.search_input
        release = Event()
        check_word = spelling_correction.word_check

        def delayed(*args, **kwargs):
            release.wait(5)
            return check_word(*args, **kwargs)

        with (patch.object(spelling_correction, 'word_check', side_effect=delayed),
              patch.object(flow, 'execute_query', wraps=flow.execute_query) as dispatch):
            try:
                field.setFocus()
                QTest.keyClicks(field, 'Rechnun')
                QTest.keyClick(field, Qt.Key.Key_Return)
                dispatch.assert_not_called()
                QTest.keyClicks(field, 'g')
                self.assertEqual(field.text(), 'Rechnung')
                wait_for(lambda: window.search_state.active is not None,
                         state=lambda: f'field={field.text()}, spelling={flow.related.enter_waiting_for()}')
            finally:
                release.set()
            wait_for(lambda: flow.related.word_checks().finished_event.is_set() and not window.jobs)
            dispatch.assert_called_once()
            self.assertEqual(dispatch.call_args.args[0].text, 'Rechnung')

    def test_word_checks_run_one_after_another(self):
        from PySide6.QtCore import QThreadPool
        from document_search.ui.deferred import lane

        runner = window_runner(self, dictionary=True)
        flow = runner.window.search_flow_part.related
        flow.word_results().clear()
        text = 'qy zor reifn rechung Rechnung Lager'
        runner.window.search_input.setText(text)
        flow.check_words(text, text.split(), trigger='wort_fertig')
        pool = lane(flow.controls.panel, 'rechtschreibung')
        self.assertEqual(pool.maxThreadCount(), 1)
        self.assertIn(pool, runner.window.findChildren(QThreadPool), 'Beenden wartet auf die Spur')
        from tests.test_ui import UiTests
        UiTests.wait(self, lambda: flow.word_checks().finished_event.is_set())
        from document_search.testlauf_echter_weg import _overlap
        self.assertEqual(_overlap(flow.word_log()), 1, flow.word_log())

    def test_result_from_typing_list_is_used_when_the_search_starts(self):
        from document_search import diagnostics
        from document_search.search.nas_query import NasQuery

        runner = window_runner(self, dictionary=True)
        flow = runner.window.search_flow_part.related
        runner.window.search_input.setText('Rechung')
        flow.start_spelling(NasQuery(text='Rechung'))  # Tippliste: noch keine Suche aktiv
        from tests.test_ui import UiTests
        UiTests.wait(self, lambda: flow.spelling_task.finished_event.is_set())
        self.app.processEvents()
        workers = []
        diagnostics.add_listener(lambda record: workers.append(record) if record['event'] == 'spelling_worker' else None)
        runner.window.start_search()
        self.app.processEvents()
        # Teil S-b (0452e A): die eindeutige Korrektur ersetzt beim Suchen das letzte Wort im Feld.
        self.assertEqual(runner.window.search_input.text(), 'Rechnung')
        self.assertEqual(runner.window.search_input.changed_marks(), [(0, 8, 'Rechung')])
        self.assertEqual(workers, [], 'Das gemerkte Ergebnis braucht keine zweite Prüfung.')

    def test_old_spelling_line_is_gone(self):
        from document_search.ui.main import spelling_flow

        for name in ('show_spelling', 'spelling_link', 'apply_spelling', 'replace_spelling'):
            self.assertNotIn(name, vars(spelling_flow.SpellingFlow))


if __name__ == '__main__':
    unittest.main()


class NetworkWayTests(unittest.TestCase):
    def run_network(self, which):
        from unittest.mock import Mock, patch
        from document_search.config.accounts import Account
        from document_search.drive.windows_shares import Connection, WindowsShares
        from document_search.testlauf_echter_weg import network_step

        runner = window_runner(self)
        window = runner.window
        primary = window.config.with_account_settings()
        peer = Account.from_config(replace(primary, username='synthetic-b'), name='Konto B')
        window.config = replace(primary, accounts=(*primary.accounts, peer))
        own_service = window.service
        own_service.locations = Mock(return_value=[{'path': '/home'}, {'path': '/fotos'}])
        own_service.folders = Mock(return_value={'folders': [], 'next_offset': None})
        own_service.folder_access = Mock(return_value={'readable': True, 'writable': True})
        peer_service = Mock()
        peer_service.config = window.config.for_account(peer.id)
        peer_service.locations.return_value = [{'path': '/projekte'}]
        peer_service.folders.return_value = {'folders': [], 'next_offset': None}
        peer_service.folder_access.return_value = {'readable': True, 'writable': None}
        peer_service.vault.return_value.password.return_value = None
        peer_service.vault.return_value.session.return_value = None
        rows = (Connection('\\\\nas.example.invalid\\home', 'Z:'),)
        owners = {'nas.example.invalid': primary.account_id}

        def foreign(settings, config):
            return {'nas.example.invalid': 'tester'} if config.account_id == peer.id else {}

        with patch.object(window._runtime, 'service_for_account', lambda identifier: own_service if identifier == primary.account_id else peer_service), \
                patch.object(WindowsShares, 'native_connections', return_value=rows), \
                patch.object(WindowsShares, 'connections', return_value=rows), \
                patch.object(WindowsShares, 'occupied_letters', return_value={'Z:': 'belegt'}), \
                patch.object(WindowsShares, 'free_letters', return_value=('Y:', 'X:')), \
                patch('document_search.drive.smb_owner.resolve_owners', return_value=owners), \
                patch('document_search.ui.account_line.foreign_users', side_effect=foreign):
            return network_step(runner, {'fenster': which})

    def test_network_shares_per_account_via_the_page_buttons(self):
        values = self.run_network('netzwerkfreigaben')
        self.assertEqual(len(values['konten']), 2)
        second = values['konten'][1]
        self.assertEqual(second['konto'], 'Konto B')
        self.assertFalse(any(text == 'Z:' for _, text in second['baum']), second)

    def test_mapping_dialog_uses_the_account_chosen_on_the_page(self):
        values = self.run_network('speicherort_hinzufuegen')
        second = values['konten'][1]
        # 0460d: gemessen erst nach dem Aufbau und der Abfrage der Windows-Verbindungen.
        for account in values['konten']:
            self.assertGreaterEqual(account['verbindungen_geladen'], 1, account)
            self.assertFalse(account['unvollstaendig'], account)
        # Teil R9: das Fenster gleicht die Besitzer selbst ab; Konto B sieht den Server als fremd.
        self.assertEqual(values['konten'][1]['fremde_server'], ['nas.example.invalid'])
        self.assertEqual(values['konten'][0]['fremde_server'], [])
        # Eigenes Konto: /home ist über Z: verbunden und steht so im Baum (auch ohne gewählten Pfad).
        self.assertIn(('/home', 'Z:'), [(path, text.split(' ')[0]) for path, text in values['konten'][0]['baum']])
        self.assertFalse(any(text == 'Z:' for _, text in second['baum']), second)
        self.assertIn('childAt', second['klick'])
        self.assertIn('clicked', second['klick'])
        self.assertNotIn('/home', [path for path, text in second['baum'] if text == 'Z:'])


class InterimRunETests(unittest.TestCase):
    """Befunde 0460e (Teil R9)."""

    def test_step_is_red_when_foreign_servers_are_missing(self):
        from unittest.mock import patch
        from document_search.ui.mapping_dialog import MappingDialog

        with patch.object(MappingDialog, 'foreign', lambda self: {}), \
                patch('document_search.ui.network_shares_dialog.NetworkSharesDialog.foreign_users', lambda self: {}):
            with self.assertRaisesRegex(AssertionError, 'fremde_server ist leer'):
                NetworkWayTests.run_network(self, 'speicherort_hinzufuegen')

    def test_only_one_choose_folder_button_for_synology_drive(self):
        from unittest.mock import patch

        from PySide6.QtWidgets import QApplication
        from document_search.drive.account_bindings import Bindings
        from document_search.drive.share_probe import ShareProbe
        from document_search.ui.kit import Button
        from document_search.ui.mapping_dialog import MappingDialog

        self.enterContext(patch('document_search.drive.windows_shares.known_servers',
                                return_value={'nas.example.invalid'}))
        self.enterContext(patch('document_search.drive.windows_shares.WindowsShares.native_connections',
                                return_value=()))
        self.enterContext(patch('document_search.drive.account_bindings.detect_bindings', return_value=Bindings()))
        self.enterContext(patch('document_search.ui.storage_controller.probe_share',
                                return_value=ShareProbe('ready')))

        runner = window_runner(self)
        settings = runner.window.prepare_settings('storage')
        self.addCleanup(lambda: (settings.reject(), runner.window.finish_settings(settings, settings.result())))
        dialog = MappingDialog(settings, kind='Lokal')
        self.addCleanup(dialog.deleteLater)
        dialog.show()
        dialog.finish_contents()
        QApplication.processEvents()
        dialog.kind.setCurrentIndex(dialog.kind.findData('Lokal'))
        QApplication.processEvents()
        visible = [button for button in dialog.findChildren(Button)
                   if button.text() == 'Choose folder …' and button.isVisible()]
        self.assertEqual(len(visible), 1)
        dialog.reject()


class InterimRunTests(unittest.TestCase):
    """Befunde Zwischenlauf 0460a."""

    def test_step_is_red_without_spelling_check(self):
        from document_search.testlauf_echter_weg import search_words_step

        runner = window_runner(self, dictionary=True)
        runtime = runner.window._runtime
        runtime.config = replace(runtime.config, spelling_enabled=False)
        with self.assertRaisesRegex(AssertionError, 'Rechtschreibprüfung ist im Testlauf aus'):
            search_words_step(runner, dict(wort='Rechung', weg='suchknopf', aehnliche=False))

    def test_plan_0460_runs_with_the_users_spelling_setting(self):
        import json
        from document_search.testlauf import SPELLING_ACTIONS

        plan = json.loads((Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0460-echter-weg.json').read_text(encoding='utf-8'))
        self.assertTrue(any(step['aktion'] in SPELLING_ACTIONS for step in plan['schritte']))
        source = (Path(__file__).resolve().parents[1] / 'document_search/testlauf.py').read_text(encoding='utf-8')
        self.assertIn('if needs_spelling else config', source)

    def test_only_visible_buttons_are_clicked(self):
        from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
        from document_search.testlauf_echter_weg import _button
        from document_search.ui.kit import Button

        app = QApplication.instance()
        page = QWidget()
        layout = QVBoxLayout(page)
        hidden, shown = Button('Hinzufügen …'), Button('Hinzufügen …')
        layout.addWidget(hidden)
        layout.addWidget(shown)
        hidden.hide()
        page.show()
        app.processEvents()
        self.assertIs(_button(page, 'Hinzufügen …'), shown)
        shown.hide()
        with self.assertRaisesRegex(AssertionError, r'Kein sichtbarer Knopf .*\(2 versteckt\)'):
            _button(page, 'Hinzufügen …')
        page.close()
        page.deleteLater()


class MapWayTests(unittest.TestCase):
    def run_map(self, hits, before=None):
        from unittest.mock import patch
        from document_search.testlauf_echter_weg import map_step
        from document_search.ui.photo_map import PhotoMap

        runner = window_runner(self)
        window = runner.window
        original = PhotoMap.start

        def loaded(view):  # geladene Karte (WebView2 nur unter Windows)
            original(view)
            view.ready = True

        def run(view, source, key=''):  # Karte meldet nach „Alle zeigen“ den Ausschnitt aller Punkte
            if source == 'photoMap.bounds()' and view.points:
                lats = [point['lat'] for point in view.points]
                lons = [point['lon'] for point in view.points]
                view.set_bounds([min(lats), min(lons), max(lats), max(lons)])
            elif source == 'photoMap.labels()':  # wie map.js: emptyLabel/loadingLabel, empty_shown
                state = view.web_state_values()
                empty = bool(state['empty']) and not state['loading']
                text = 'No photos with a place for the current hit filters' + (
                    f" ({state['withoutLocation']} without place)" if state['withoutLocation'] else '')
                view.reply('labels', {'empty': text if empty else '', 'loading': '', 'empty_shown': empty})
        with patch.object(window.service, 'photos_search', return_value=(tuple((hit, None) for hit in hits), True, ())), \
                patch.object(PhotoMap, 'start', loaded), patch.object(PhotoMap, 'run', run):
            if before is not None:
                before(window)
            return map_step(runner, {'suche': 'Urlaub'})

    @staticmethod
    def hits(*, located_tag=True):
        from document_search.search.models import SearchHit

        result = [replace(SearchHit(f'Urlaub_2009_{i}.jpg', f'/photo/Urlaub_2009_{i}.jpg', '', False, 'jpg', source='photos'),
                          from_photos=True, photo_tags=('2009',)) for i in range(4)]
        if located_tag:
            result += [replace(SearchHit(f'Urlaub_{i}.jpg', f'/photo/Urlaub_{i}.jpg', '', False, 'jpg', source='photos',
                                         photo_coordinates=(40 + i / 10, 5.0)), from_photos=True, photo_tags=('Strand',),
                               photo_places=('Beispielland',))
                       for i in range(3)]
        return result

    def test_tag_with_location_and_tag_without_location_are_both_checked(self):
        values = self.run_map(self.hits())
        self.assertTrue(values['karte_geladen'])
        located, unlocated = values['faelle']['mit_ort'], values['faelle']['ohne_ort']
        self.assertEqual(located['kartenpunkte'], 3)
        self.assertEqual(located['kartenpunkte'] + located['ohne_ort'], located['foto_treffer'])
        self.assertEqual(located['ausserhalb_nach_alle_zeigen'], 0)
        self.assertEqual((unlocated['kartenpunkte'], unlocated['ohne_ort']), (0, 4))
        self.assertTrue(unlocated['hinweis_keine_fotos_mit_ort'])
        self.assertEqual(unlocated['hinweise_karte']['empty'], 'No photos with a place for the current hit filters (4 without place)')
        self.assertIs(unlocated['hinweise_karte']['empty_shown'], True)
        self.assertEqual(located['hinweise_karte'], {'empty': '', 'loading': '', 'empty_shown': False})
        self.assertIn(located['bild_quelle'], ('bildschirm', 'widget'))
        self.assertTrue(located['bild_karte'].endswith('echt-karte-mit_ort.png'))
        self.assertNotIn('2009', repr(values))
        self.assertNotIn('Strand', repr(values))

    def test_tag_without_location_behind_more_and_place_with_location(self):
        from document_search.search.models import SearchHit

        hits = [replace(SearchHit(f'Reise_{tag}_{i}.jpg', f'/photo/Reise_{tag}_{i}.jpg', '', False, 'jpg', source='photos',
                                  photo_coordinates=(48 + tag / 10, 11.0)), from_photos=True,
                        photo_tags=(f'Album{tag}',), photo_places=('Musterland',)) for tag in range(7) for i in range(3)]
        hits += [replace(SearchHit('Scan_ohne.jpg', '/photo/Scan_ohne.jpg', '', False, 'jpg', source='photos'),
                         from_photos=True, photo_tags=('Zz-Scan',))]
        values = self.run_map(hits)
        self.assertTrue(values['weitere_aufgeklappt'], values)  # das Tag ohne Ort liegt hinter „weitere“
        self.assertEqual(values['faelle']['mit_ort']['kartenpunkte'], 21)
        self.assertEqual(values['faelle']['ohne_ort']['kartenpunkte'], 0)
        self.assertGreater(values['faelle']['ohne_ort']['tag_position'], 6)

    def test_places_behind_collapsed_group_and_parent_are_found(self):
        from document_search.photos.metadata import PLACE_SEPARATOR
        from document_search.search.models import SearchHit

        hits = self.hits(located_tag=False)
        hits += [replace(SearchHit(f'Beispielort_{i}.jpg', f'/photo/Beispielort_{i}.jpg', '', False, 'jpg', source='photos',
                                   photo_coordinates=(44.0, 11.0)), from_photos=True, photo_tags=('Strand',),
                         photo_places=(f'Beispielland{PLACE_SEPARATOR}Musterregion',)) for i in range(2)]

        def collapse(window):  # Runde R-Abschluss: Orte zugeklappt wie beim Anwender (0460f)
            from document_search.ui.photo_filters import ensure_photo_groups

            ensure_photo_groups(window.filters)  # Runde A (7a): sonst erst beim Aufklappen
            group, places = window.filters.photo_facets['photo_places']
            original = window.filters.sync_photo_facets

            def synced():
                original()
                group.set_expanded(False)
                places.expanded.clear()
                places.update_rows()
            window.filters.sync_photo_facets = synced

        values = self.run_map(hits, before=collapse)
        self.assertIn('orte', values['orte_stand']['klicks'], values['orte_stand'])
        self.assertEqual(values['faelle']['mit_ort']['kartenpunkte'], 2, values)

    def test_step_is_red_without_a_tag_with_location(self):
        from unittest.mock import patch
        from document_search import testlauf_echter_weg
        with patch.object(testlauf_echter_weg, 'PLACE_SECONDS', 0.3), \
                self.assertRaisesRegex(AssertionError, 'Kein Kästchen unter „Orte“'):
            self.run_map(self.hits(located_tag=False))


class SpellingLanguagesTests(unittest.TestCase):
    """Teil Q11/Q12 (mit R ausgeliefert, 0460b)."""

    def test_language_selection_keeps_german(self):
        from document_search.search.document_languages import DocumentLanguages

        self.assertTrue(DocumentLanguages(disabled=('de', 'fr')).selected('de-de'))
        self.assertFalse(DocumentLanguages(disabled=('fr',)).selected('fr-fr'))
        self.assertFalse(DocumentLanguages(disabled=('fr-fr',)).selected('fr_FR'))
        self.assertTrue(DocumentLanguages(disabled=('fr-fr',)).selected('fr-ca'))
        items = [SimpleNamespace(language=code) for code in ('de-de', 'en-us', 'fr-fr')]
        self.assertEqual([item.language for item in DocumentLanguages(disabled=('fr',)).select(items)], ['de-de', 'en-us'])

    def test_deselected_language_is_not_checked(self):
        from document_search.testlauf_echter_weg import spelling_languages_step

        runner = window_runner(self, dictionary=True)
        values = spelling_languages_step(runner, {'abgewaehlt': 'en'})
        self.assertNotIn('en', {language.split('-')[0] for language in values['geprueft']})
        self.assertIn('de', {language.split('-')[0] for language in values['geprueft']})
        self.assertEqual(runner.window._runtime.dictionary.disabled_thesauri, ())

    def test_deselected_language_is_not_prepared(self):
        from threading import Event
        from document_search.search.related_terms import Thesaurus
        from document_search.testlauf_vocabulary import fixture

        with VocabularyDirectory() as folder:
            root = Path(folder)
            fixture(root)
            dictionary = Thesaurus(root / 'OpenThesaurus.txt', background=True)
            dictionary.disabled_thesauri = ('en',)
            from unittest.mock import patch
            from document_search.search import mythes
            original = mythes.discover_spelling
            with patch.object(mythes, 'discover_spelling', lambda **_: original([root])), \
                    patch.object(mythes, 'discover', lambda **_: ()):
                _, spelling, _ = dictionary.load_sources('', Event())
            self.assertEqual({item.language.split('-')[0] for item in spelling}, {'de'})
            self.assertEqual({code.split('-')[0] for code in dictionary.found_spelling}, {'de', 'en'})

    def test_warm_up_is_silent_and_stops_when_cancelled(self):
        from threading import Event
        from document_search import diagnostics
        from document_search.search.spelling_correction import Spelling, warm_up
        from document_search.testlauf_vocabulary import fixture

        with VocabularyDirectory() as folder:
            dictionary = fixture(Path(folder))
            records = []
            listener = records.append
            diagnostics.add_listener(listener)
            try:
                spelling = Spelling(dictionary.spelling, main='de')
                warmed = warm_up(spelling, Event())
                stopped = Event()
                stopped.set()
                none = warm_up(spelling, stopped)
            finally:
                diagnostics.remove_listener(listener)
        self.assertEqual(set(warmed), {item.language for item in dictionary.spelling})
        self.assertEqual(none, {})
        self.assertFalse([record for record in records if record['event'] == 'spelling_result'])

    def test_window_warms_up_once_reports_ready_and_pauses_while_typing(self):
        from PySide6.QtTest import QTest
        from document_search import diagnostics
        from tests.test_ui import UiTests

        runner = window_runner(self, dictionary=True)
        related = runner.window.search_flow_part.related
        records = []
        listener = lambda record: records.append(record) if record['event'] == 'dictionaries_ready' else None
        diagnostics.add_listener(listener)
        self.addCleanup(diagnostics.remove_listener, listener)
        related.reset_warm_up()
        self.assertTrue(related.warm_up_running())
        QTest.keyClicks(runner.window.search_input, 'Re')  # Tippen pausiert
        self.assertIsNone(related._warm_task)
        self.assertTrue(related.warm_timer.isActive())
        UiTests.wait(self, lambda: not related.warm_up_running())
        dictionary = runner.window._runtime.dictionary
        self.assertEqual(set(dictionary.warmed_spelling), {item.language for item in dictionary.spelling})
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]['count'], len(dictionary.spelling))
        self.assertIn('elapsed_ms', records[0])
        for item in dictionary.spelling:
            self.assertIn(item.language + '=', records[0]['route_details'])
        report = related.warm_report()
        self.assertEqual(report['offen'], [])
        self.assertEqual(report['pausen'], 1)
        self.assertEqual(report['neu_geladen'], 1)
        related.start_warm_up()
        self.assertEqual(len(records), 1)

    def test_search_page_offers_spelling_only_languages(self):
        from PySide6.QtWidgets import QLabel
        from tests.test_ui import UiTests

        runner = window_runner(self, dictionary=True)
        window = runner.window
        dictionary = window._runtime.dictionary
        dictionary.found_spelling = ('de-de', 'en-us', 'es-es')
        window.config = replace(window.config, disabled_thesauri=('es',))
        settings = window.prepare_settings('search')
        self.addCleanup(lambda: (settings.reject(), window.finish_settings(settings, settings.result())))
        settings.show()
        settings.tabs.set_page('search')
        UiTests.wait(self, lambda: 'es' in settings.__dict__.get('thesaurus_languages', {}))
        option = settings.thesaurus_languages['es']
        self.assertFalse(option.isChecked())
        self.assertTrue(option.isVisible())
        self.assertIn('Languages for synonyms and spelling',
                      [label.text() for label in settings.findChildren(QLabel)])

    def test_step_is_red_while_the_map_is_not_loaded(self):
        from unittest.mock import patch
        from document_search.search.models import SearchHit
        from document_search import testlauf_echter_weg

        runner = window_runner(self)
        window = runner.window
        hits = [replace(SearchHit(f'Urlaub_{i}.jpg', f'/photo/Urlaub_{i}.jpg', '', False, 'jpg', source='photos',
                                  photo_coordinates=(50.0, 10.0)), from_photos=True, photo_tags=('2009',)) for i in range(2)]
        with patch.object(window.service, 'photos_search', return_value=(tuple((hit, None) for hit in hits), True, ())), \
                patch.object(testlauf_echter_weg, 'MAP_READY_SECONDS', 0.3):
            with self.assertRaisesRegex(AssertionError, 'Karte nicht geladen nach 0.3 s'):
                testlauf_echter_weg.map_step(runner, {'suche': 'Urlaub'})

    def test_merging_two_photos_rows_keeps_the_location(self):
        from document_search.search.models import SearchHit
        from document_search.ui.result_merging import merge_rows

        base = SearchHit('Urlaub.jpg', '/photo/Urlaub.jpg', '', False, 'jpg', source='photos')
        without = replace(base, from_photos=True, photo_tags=('2009',))
        located = replace(base, from_photos=True, photo_coordinates=(50.0, 10.0))
        merged, _ = merge_rows((without, None), (located, None))
        self.assertEqual(merged.photo_coordinates, (50.0, 10.0))
        self.assertEqual(merged.photo_tags, ('2009',))
        merged, _ = merge_rows((located, None), (without, None))
        self.assertEqual(merged.photo_coordinates, (50.0, 10.0))


class InterimRunCTests(unittest.TestCase):
    """Befunde Zwischenlauf 0460c: Vorwärmen nur der kalte erste Zugriff."""

    def test_warm_up_runs_no_correction_search(self):
        from threading import Event
        from time import perf_counter
        from unittest.mock import patch
        from document_search.search import spelling_correction
        from document_search.testlauf_vocabulary import fixture

        with VocabularyDirectory() as folder:
            dictionary = fixture(Path(folder))
            started = perf_counter()
            with patch.object(spelling_correction.Spelling, 'check', side_effect=AssertionError('Prüfung')):
                times = spelling_correction.warm_up(spelling_correction.Spelling(dictionary.spelling, main='de'),
                                                    Event())
        self.assertEqual(set(times), {item.language for item in dictionary.spelling})
        self.assertLess(perf_counter() - started, 1.0 * len(times))

    def test_finished_languages_are_not_warmed_again_after_a_pause(self):
        from unittest.mock import patch
        from document_search.search import spelling_correction
        from tests.test_ui import UiTests

        runner = window_runner(self, dictionary=True)
        related = runner.window.search_flow_part.related
        dictionary = runner.window._runtime.dictionary
        first = dictionary.spelling[0].language
        dictionary.warmed_spelling = (first,)
        calls = []
        original = spelling_correction.warm_up
        with patch.object(spelling_correction, 'warm_up',
                          side_effect=lambda items, event: calls.append([item.language for item in items.dictionaries]) or original(items, event)):
            related.start_warm_up()
            UiTests.wait(self, lambda: not related.warm_up_running())
        self.assertTrue(calls)
        self.assertNotIn(first, calls[0])

    def test_step_does_not_wait_for_the_warm_up(self):
        from unittest.mock import patch
        from document_search import testlauf_echter_weg

        runner = window_runner(self, dictionary=True)
        related = runner.window.search_flow_part.related
        with patch.object(type(related), 'warm_up_running', lambda self: True):
            values = testlauf_echter_weg.search_words_step(runner, dict(wort='Rechung', weg='suchknopf', aehnliche=False))
        self.assertTrue(values['vorwaermen'])
        entry = next(entry for entry in values['woerter'] if entry['wort'] == 'Rechung')
        self.assertEqual(entry['ausloeser'], 'wort_fertig')
        self.assertLess(entry['ende_ms'], 0, 'Vorschlag vor dem Suchen')

class InterimRunC2Tests(unittest.TestCase):
    """0460c: handle_dialog schließt nur nicht angemeldete Fenster sofort."""

    def modal(self):
        from PySide6.QtWidgets import QApplication, QDialog

        self.app = QApplication.instance() or QApplication([])
        dialog = QDialog()
        dialog.setWindowTitle('Probe')
        dialog.setModal(True)
        dialog.show()
        self.app.processEvents()
        self.addCleanup(dialog.deleteLater)
        self.assertIs(QApplication.activeModalWidget(), dialog)
        return dialog

    def runner(self, inspector=None):
        return SimpleNamespace(surface_dialogs=set(), dialog_inspector=inspector, extra={}, dialog_error=None, active=None)

    def test_registered_window_stays_open_until_measured(self):
        from PySide6.QtWidgets import QDialog
        from document_search.testlauf_echter_weg import _ModalInspection
        from document_search.testlauf_steps import ExtendedSteps

        dialog = self.modal()
        calls = []
        runner = self.runner()
        runner.dialog_timer = object()  # wie im echten Testlauf: Anmeldung über dialog_inspector
        inspection = _ModalInspection(runner, QDialog, lambda window, late: calls.append(window) or (None if len(calls) < 3 else {'ok': 1}), 30)
        self.assertIs(runner.dialog_inspector, inspection)
        for _ in range(2):
            ExtendedSteps.handle_dialog(runner)
            self.assertTrue(dialog.isVisible(), 'Fenster muss offen bleiben, bis gemessen ist.')
            self.assertIs(runner.dialog_inspector, inspection)
        ExtendedSteps.handle_dialog(runner)
        self.assertFalse(dialog.isVisible())
        self.assertEqual(inspection.state['result'], {'ok': 1})
        self.assertFalse(runner.dialog_inspector)
        self.assertIsNone(runner.dialog_error)

    def test_unregistered_window_is_still_closed(self):
        from document_search.testlauf_steps import ExtendedSteps

        dialog = self.modal()
        runner = self.runner(False)
        ExtendedSteps.handle_dialog(runner)
        self.assertFalse(dialog.isVisible())
        self.assertIn('Unerwartetes Dialogfenster', str(runner.dialog_error))

    def test_wrong_window_ends_the_registered_measurement(self):
        from document_search.testlauf_echter_weg import _ModalInspection
        from document_search.testlauf_steps import ExtendedSteps
        from document_search.ui.mapping_dialog import MappingDialog

        dialog = self.modal()
        runner = self.runner()
        runner.dialog_timer = object()
        inspection = _ModalInspection(runner, MappingDialog, lambda window, late: {'ok': 1}, 30)
        ExtendedSteps.handle_dialog(runner)
        self.assertFalse(dialog.isVisible())
        self.assertIn('Statt MappingDialog erscheint', str(inspection.state['error']))


class HandCheckE8358ecStepTests(unittest.TestCase):
    """Handprüfung e8358ec (6): ``echt_suchwoerter`` mit richtig geschriebenem „rechnung“."""

    def test_correct_word_has_the_same_similar_terms_as_the_correction(self):
        from unittest.mock import patch
        from document_search.testlauf_echter_weg import search_words_step

        runner = window_runner(self, dictionary=True)
        region = patch('document_search.search.document_languages.user_region', return_value='en-us')
        region.start()
        self.addCleanup(region.stop)
        corrected = search_words_step(runner, dict(wort='Rechung', weg='suchknopf', aehnliche=True))
        typed = search_words_step(runner, dict(wort='rechnung', weg='suchknopf', aehnliche=True))
        self.assertTrue(typed['richtig_geschrieben'], typed)
        self.assertEqual(typed['aehnliche_vergleich'], 'gleich', typed)
        menu = typed['menues'][0]
        self.assertEqual(menu['aehnliche_grundlage'], 'Rechnung', menu)
        self.assertIn('invoice', menu['aehnliche_alle'])
        self.assertEqual(menu['aehnliche_alle'], corrected['menues'][0]['aehnliche_alle'])
        self.assertNotIn('rechnungen', [term.casefold() for term in menu['aehnliche_alle']])
        self.assertEqual(typed['ui_stall_zeile_ms'], [])
        self.assertIsInstance(typed['zeile_aufbau_ms'], float)

    def test_different_terms_per_way_turn_the_step_red(self):
        from document_search.testlauf_echter_weg import search_words_step

        runner = window_runner(self, dictionary=True)
        runner.similar_terms_seen = {'rechnung': ('rechung', 'Rechnung', ['Beleg'])}
        with self.assertRaisesRegex(AssertionError, 'Ähnliche Begriffe je Weg verschieden'):
            search_words_step(runner, dict(wort='rechnung', weg='suchknopf', aehnliche=True))


class ScrollingMenuTests(unittest.TestCase):
    """Nach e6ab974 (CheckMenu ohne eigenes Stylesheet): lange Menüs rollen über das Stylesheet der App."""

    def test_app_stylesheet_makes_menus_scrollable(self):
        from PySide6.QtWidgets import QApplication, QWidget

        from document_search.ui.theme import apply_theme

        QApplication.instance() or QApplication([])
        window = QWidget()
        self.addCleanup(window.deleteLater)
        apply_theme(window)
        rule = next(line for line in window.styleSheet().splitlines() if line.strip().startswith('QMenu {'))
        self.assertIn('menu-scrollable: 1', rule)


class RoundClosingTests(unittest.TestCase):
    """Runde R-Abschluss: ``zeitregel``, nichts Falsches angehakt, Menüaufbau nach 0452c, erste Ergebnisseite."""

    def test_time_rule_parameter_is_validated(self):
        from document_search.errors import ConfigurationError
        from document_search.testlauf import validate_plan

        base = dict(aktion='echt_suchwoerter', wort='rechung', aehnliche=True, weg='suchknopf')
        validate_plan([dict(base, zeitregel=False)])
        validate_plan([base])
        with self.assertRaises(ConfigurationError):
            validate_plan([dict(base, zeitregel='nein')])

    def test_ambiguous_result_is_never_checked(self):
        from document_search.testlauf_echter_weg import _auto_checked_wrongly

        results = {'rechung': dict(reason='vorschlag', unique=False, candidates=('Rechnung', 'Brechung')),
                   'reifn': dict(reason='vorschlag', unique=True, candidates=('Reifen',))}
        related = SimpleNamespace(word_result=lambda word: results.get(word.casefold()))
        # Teil S-b (0452e): von selbst ersetzt heißt „gemeint“ ≠ „getippt“ ohne Wahl im Menü.
        menus = [dict(getippt='rechung', gemeint_gewaehlt='Rechnung'),
                 dict(getippt='reifn', gemeint_gewaehlt='Reifen'),
                 dict(getippt='Team', gemeint_gewaehlt='')]
        wrong = _auto_checked_wrongly(related, menus)
        self.assertEqual(len(wrong), 1)
        self.assertIn('rechung', wrong[0])

    def test_menu_layout_after_0452e(self):
        from document_search.testlauf_echter_weg import _menu_layout_problems

        good = [dict(getippt='rechung', abschnitt_ids=['word_search', 'word_related'])]
        self.assertEqual(_menu_layout_problems(good, True), [])
        self.assertEqual(_menu_layout_problems([dict(getippt='Team', abschnitt_ids=['word_search'])], False), [])
        self.assertTrue(_menu_layout_problems([dict(getippt='Team', abschnitt_ids=['word_search'])], True))
        self.assertTrue(_menu_layout_problems(
            [dict(getippt='x', abschnitt_ids=['unexpected', 'word_search', 'word_related'])], True))

    def test_without_time_rule_a_word_without_suggestion_is_not_red(self):
        from document_search.testlauf_echter_weg import search_words_step

        runner = window_runner(self, dictionary=True)
        values = search_words_step(runner, dict(wort='Xqzvw', weg='suchknopf', aehnliche=False, zeitregel=False))
        self.assertTrue(values.get('ohne_vorschlag') or values.get('richtig_geschrieben'), values)
        self.assertFalse(values['zeitregel'])
        self.assertIn('erste_seite_ms', values)
        with self.assertRaisesRegex(AssertionError, 'keinen Vorschlag'):
            search_words_step(runner, dict(wort='Xqzvw', weg='suchknopf', aehnliche=False))


class ForeignConnectionTreeTests(unittest.TestCase):
    """Runde R-Abschluss (5): Ordner aus Verbindungen eines anderen Kontos nicht im Baum (0460f, sds-test)."""

    def test_folders_only_from_foreign_connections_are_not_added_or_are_removed(self):
        from PySide6.QtWidgets import QApplication

        from document_search.drive.windows_shares import Connection
        from document_search.ui.nas_folder_tree import NasFolderTree

        QApplication.instance() or QApplication([])
        tree = NasFolderTree(SimpleNamespace(), None, '/home')
        self.addCleanup(tree.deleteLater)
        rows = (Connection('\\\\sds-test.example\\photo', 'P:'), Connection('\\\\sds-test.example\\Backup1', ''),
                Connection('\\\\nas.example.invalid\\music', 'M:'))
        # Während „wird geprüft …“ (Besitzer noch unbekannt) nimmt der Baum keine Verbindungsordner auf.
        tree.present_connections(rows, loading=True)
        self.assertIsNone(tree.find_path('/photo'))
        # Früher (vor dem Abgleich) aufgenommene Ordner fallen weg, sobald die Verbindung als fremd erkannt ist.
        tree.present_connections(rows, foreign={})
        self.assertIsNotNone(tree.find_path('/photo'))
        tree.present_connections(rows, foreign={'sds-test.example': 'example'})
        self.assertIsNone(tree.find_path('/photo'))
        self.assertIsNone(tree.find_path('/Backup1'))
        self.assertEqual(tree.find_path('/music').text(1), 'M:')
        self.assertIsNotNone(tree.find_path('/home'), 'Ordner aus der Einstellungsseite bleiben')
        # Ein Ordner, den das NAS selbst liefert, bleibt auch bei fremder Verbindung (ohne Laufwerk).
        tree.add_path('/photo')
        tree.present_connections(rows, foreign={'sds-test.example': 'example'})
        self.assertEqual(tree.find_path('/photo').text(1), '–')
