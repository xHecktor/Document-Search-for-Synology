"""Auftrag 44, Teil K: kleine Punkte (synthetische Daten)."""
from dataclasses import replace
import threading
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from document_search.search.models import SearchHit
from document_search.search.result_filters import ResultFilters
from document_search.ui.main.view import result_table
from document_search.ui.results_model import ResultsModel, ResultsProxy, SECTION_ROLE, SORT_ROLE, SPELLING_SECTION
from document_search.ui.sort_menu import SortMenu
from PySide6.QtCore import QPoint, QSettings
from PySide6.QtWidgets import QMenu, QWidget
from document_search.ui.main.workspace_view import ABORTED_TITLE, ABORTED_TEXT
from tests import test_ui as fixture
from tests.test_auftrag14_suchabbruch import result

HIT = SearchHit('Synthetisch.txt', '/Synthetisch/Synthetisch.txt', '', False, 'txt', 4, '1', doc_id='synthetic')


class AbortedEmptyAreaTests(unittest.TestCase):
    """K1: Abbruch vor der ersten Seite zeigt „Suche abgebrochen“, nie „Keine Treffer“."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    wait = fixture.UiTests.wait

    def setUp(self):
        fixture.UiTests.setUp(self)
        self.release = threading.Event()
        self.started = threading.Event()
        w = self.window
        w.config = replace(w.config, include_drive_shared=False)
        w.service.config = w.config
        w.preview_button.setChecked(False)

    def tearDown(self):
        self.release.set()
        self.window.cancel()
        self.wait(lambda: not self.window.jobs)
        fixture.UiTests.tearDown(self)

    def begin_blocked(self, rows=(HIT,)):
        w = self.window

        def search(keyword, mode, offset, event, **options):
            self.started.set()
            self.release.wait(3)
            return result(keyword, mode, offset, rows)
        patcher = patch.object(w.service, 'search', side_effect=search)
        patcher.start()
        self.addCleanup(patcher.stop)
        w.search_input.setText('synthetisch')
        QTest.mouseClick(w.search_button, Qt.MouseButton.LeftButton)
        self.wait(self.started.is_set)

    def empty_texts(self):
        empty = self.window.connection_notice.empty
        return empty.title.text(), empty.text.text()

    def test_cancel_before_first_page_shows_aborted_and_retry_hint(self):
        w = self.window
        self.begin_blocked()
        QTest.mouseClick(w.search_button, Qt.MouseButton.LeftButton)
        self.release.set()
        self.wait(lambda: not w.jobs)
        self.app.processEvents()
        notice = w.connection_notice
        self.assertIs(notice.body_stack.currentWidget(), notice.empty_scroll)
        self.assertEqual(self.empty_texts(), (ABORTED_TITLE, ABORTED_TEXT))
        self.assertNotIn('Keine Treffer', ' '.join(self.empty_texts()))
        self.assertNotIn('Keine Dokumente', ' '.join(self.empty_texts()))

    def test_new_search_after_abort_shows_normal_zero_hit_text(self):
        w = self.window
        self.begin_blocked()
        QTest.mouseClick(w.search_button, Qt.MouseButton.LeftButton)
        self.release.set()
        self.wait(lambda: not w.jobs)
        with patch.object(w.service, 'search', side_effect=lambda key, mode, offset, event, **o: result(key, mode, offset)):
            w.search_input.setText('neu')
            w.start_search()
            self.wait(lambda: not w.search_running() and w.end_state == 'observed')
        self.app.processEvents()
        self.assertEqual(self.empty_texts()[0], 'Keine Treffer')



class ThirdHeaderClickTests(unittest.TestCase):
    """K2: dritter Klick auf denselben Spaltenkopf sortiert wieder nach Relevanz."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.host = QWidget()
        self.model, self.proxy = ResultsModel(), ResultsProxy()
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(SORT_ROLE)
        self.proxy.set_filters(ResultFilters(exclude_recycle=False))
        settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, 'synthetisch-44k', 'k2')
        settings.clear()
        self.table, _ = result_table(self.host, self.model, self.proxy, settings, lambda *_: None)
        self.table.setParent(self.host)
        self.host.resize(900, 400)
        self.table.resize(900, 400)
        self.host.show()
        rows = [(SearchHit(name, f'/Synthetisch/{name}', '', False, 'pdf', 1, '1', doc_id=name,
                           spelling=spelling, spelling_source='name' if spelling else ''), None)
                for name, spelling in (('b.pdf', ''), ('a.pdf', ''), ('c-variante.pdf', 'c variante'))]
        self.model.append_rows(rows)
        self.proxy.set_spellings(True)

    def tearDown(self):
        self.host.close()
        self.host.deleteLater()

    def click_header(self, column):
        header = self.table.horizontalHeader()
        x = header.sectionViewportPosition(column) + header.sectionSize(column) // 2
        QTest.mouseClick(header.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(x, header.height() // 2))
        self.app.processEvents()

    def sections(self):
        return [self.proxy.index(row, 0).data(SECTION_ROLE) for row in range(self.proxy.rowCount())
                if self.proxy.index(row, 0).data(SECTION_ROLE)]

    def test_three_clicks_ascending_descending_relevance(self):
        header = self.table.horizontalHeader()
        self.assertIn(SPELLING_SECTION, self.sections())
        self.click_header(0)
        self.assertEqual((header.sortIndicatorSection(), header.sortIndicatorOrder()), (0, Qt.SortOrder.AscendingOrder))
        self.assertNotIn(SPELLING_SECTION, self.sections())
        self.click_header(0)
        self.assertEqual((header.sortIndicatorSection(), header.sortIndicatorOrder()), (0, Qt.SortOrder.DescendingOrder))
        self.click_header(0)
        self.assertEqual(header.sortIndicatorSection(), -1)
        self.assertEqual(self.proxy.inner.sortColumn(), -1)
        self.assertIn(SPELLING_SECTION, self.sections())

    def test_old_saved_header_state_keeps_third_click(self):
        """Befund K2 (Windows, 0620/2): Kopfzustand aus einer älteren Version (ohne aufhebbare Sortierung)."""
        from PySide6.QtWidgets import QTableView
        old = QTableView()
        old.setModel(self.proxy)
        old.setSortingEnabled(True)
        old.horizontalHeader().setSortIndicatorClearable(False)
        settings = QSettings(QSettings.Format.IniFormat, QSettings.Scope.UserScope, 'synthetisch-44k', 'k2-alt')
        settings.clear()
        settings.setValue('columns', old.horizontalHeader().saveState())
        old.deleteLater()
        self.table.setParent(None)
        self.table.deleteLater()
        self.table, _ = result_table(self.host, self.model, self.proxy, settings, lambda *_: None)
        self.table.setParent(self.host)
        self.table.resize(900, 400)
        self.table.setColumnHidden(0, False)
        self.table.show()
        header = self.table.horizontalHeader()
        self.assertTrue(header.isSortIndicatorClearable())
        self.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)  # wie Plan 0620 Schritt 2
        orders = []
        for _ in range(3):
            self.click_header(0)
            orders.append((header.sortIndicatorSection(), header.sortIndicatorOrder()))
        self.assertEqual(orders, [(0, Qt.SortOrder.AscendingOrder), (0, Qt.SortOrder.DescendingOrder),
                                  (-1, Qt.SortOrder.AscendingOrder)])
        self.assertIn(SPELLING_SECTION, self.sections())
        settings.clear()

    def test_view_menu_shows_relevance_after_third_click(self):
        menu = QMenu(self.host)
        holder = QWidget()
        holder.table, holder.proxy = self.table, self.proxy
        sort_menu = SortMenu(holder, menu)
        self.assertTrue(sort_menu.columns[5].isChecked())
        for _ in range(2):
            self.click_header(0)
        self.assertTrue(sort_menu.columns[0].isChecked())
        self.assertTrue(sort_menu.descending.isChecked())
        self.click_header(0)
        self.assertTrue(sort_menu.columns[5].isChecked())
        self.assertFalse(sort_menu.columns[0].isChecked())
        self.assertFalse(sort_menu.descending.isChecked())



class ResetLayoutSortTests(unittest.TestCase):
    """Befund K2: nach „Fensterlayout zurücksetzen“ bleibt die Sortierung aufhebbar."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    setUp = fixture.UiTests.setUp
    tearDown = fixture.UiTests.tearDown
    wait = fixture.UiTests.wait

    def test_reset_layout_keeps_clearable_sort(self):
        w = self.window
        header = w.table.horizontalHeader()
        self.assertTrue(header.isSortIndicatorClearable())
        header.setSortIndicatorClearable(False)
        w.reset_layout()
        self.assertTrue(header.isSortIndicatorClearable())


class MissingMappingHintTests(unittest.TestCase):
    """K3: der Hinweis nennt die Freigabe und nicht mehr Synology Drive."""

    def test_photo_share_hint_is_general_and_keeps_settings_path(self):
        from document_search.drive.paths import PathResolver
        from document_search.errors import ConfigurationError
        for share in ('photo', 'home'):
            with self.subTest(share=share), self.assertRaises(ConfigurationError) as caught:
                PathResolver([], exists=lambda p: False).validated(f'/{share}/Synthetisch/bild.jpg')
            text = str(caught.exception)
            self.assertIn(f'Freigabe „{share}“', text)
            self.assertIn('lokale Zuordnung', text)
            self.assertIn('Einstellungen → Speicherorte', text)
            self.assertNotIn('Synology-Drive', text)
            self.assertNotIn('bild.jpg', text)



class EmptySectionTests(unittest.TestCase):
    """K4 (Befund zu #272): ohne Zeilen entfällt ein Abschnitt nur bei abgeschlossenem Zustand."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def proxy_with(self, sources):
        model, proxy = ResultsModel(), ResultsProxy()
        proxy.setSourceModel(model)
        proxy.setSortRole(SORT_ROLE)
        proxy.set_filters(ResultFilters(exclude_recycle=False))
        model.append_rows([(SearchHit(f'{n}.pdf', f'/Synthetisch/{n}.pdf', '', False, 'pdf', 1, '1', doc_id=str(n),
                                      source=source), None) for n, source in enumerate(sources)])
        return model, proxy

    @staticmethod
    def heads(proxy):
        return [proxy.index(row, 0).data(SECTION_ROLE) for row in range(proxy.rowCount())
                if proxy.index(row, 0).data(SECTION_ROLE)]

    def paths(self, sources, statuses):
        """Köpfe auf allen drei Wegen: Einschalten (insert_section_headers), Zustandswechsel bei
        eingeschalteten Abschnitten (set_sections) und Neuaufbau (projection)."""
        _, proxy = self.proxy_with(sources)
        proxy.set_sections(True, statuses)
        inserted = self.heads(proxy)
        _, proxy = self.proxy_with(sources)
        proxy.set_sections(True, {})
        proxy.set_sections(True, statuses)
        changed = self.heads(proxy)
        proxy.sort(0)
        proxy.rebuild()
        return inserted, changed, self.heads(proxy)

    def test_empty_drive_section_with_complete_state_is_hidden(self):
        for state in ('vollständig', 'noch nicht angefragt', ''):
            with self.subTest(state=state):
                for heads in self.paths(['universal'], {'universal': 'vollständig', 'drive': state}):
                    self.assertEqual(heads, ['universal'])

    def test_empty_drive_section_with_failure_keeps_header(self):
        for heads in self.paths(['universal'], {'universal': 'vollständig', 'drive': 'fehlgeschlagen'}):
            self.assertEqual(heads, ['universal', 'drive'])

    def test_empty_universal_section_with_error_1600_keeps_header(self):
        statuses = {'universal': 'Universal Search meldet Fehler 1600', 'drive': 'vollständig'}
        for heads in self.paths(['drive'], statuses):
            self.assertEqual(heads, ['universal', 'drive'])

    def test_rule_lists_finished_and_open_states(self):
        from document_search.photos.search import NO_MATCHING_PHOTOS
        from document_search.ui.result_sections import section_visible
        for state in ('vollständig', 'noch nicht angefragt', '', None, NO_MATCHING_PHOTOS):
            self.assertFalse(section_visible(0, state), state)
        for state in ('fehlgeschlagen', 'Universal Search meldet Fehler 1600', 'nicht verfügbar', 'abgebrochen',
                      'begrenzt', 'laufend', 'läuft', 'noch nicht bestätigt', 'unvollständig: Zeitüberschreitung',
                      'unvollständig · Treffergrenze erreicht.', 'Abruf fehlgeschlagen'):
            self.assertTrue(section_visible(0, state), state)
        self.assertTrue(section_visible(1, 'vollständig'))

    def test_header_leaves_with_last_row_when_complete(self):
        model, proxy = self.proxy_with(['universal'])
        model.append_rows([(SearchHit('d.pdf', '/Synthetisch/d.pdf', '', False, 'pdf', 1, '1', doc_id='d',
                                      source='drive'), None)])
        proxy.set_sections(True, {'universal': 'vollständig', 'drive': 'vollständig'})
        self.assertEqual(self.heads(proxy), ['universal', 'drive'])
        proxy.set_filters(ResultFilters(exclude_recycle=False, text='0.pdf'))
        proxy.set_sections(True, {'universal': 'vollständig', 'drive': 'vollständig'})
        self.assertEqual(self.heads(proxy), ['universal'])


class PhotosOnlyHitTests(unittest.TestCase):
    """K5: Treffer nur aus Synology Photos zeigen Speicherzustand und, im persönlichen Bereich, den Besitzer."""

    def hit(self, space):
        from document_search.photos.search import to_hit
        row = {'id': 7, 'filename': 'IMG_0001.jpg', 'folder_id': 3, 'filesize': 10, 'time': 1700000000}
        return to_hit(None, space, row, {3: '/Urlaub'}, 'synthetisch', False)

    def test_owner_only_for_personal_space_without_request(self):
        from document_search.photos.api import PERSONAL, SHARED
        personal, shared = self.hit(PERSONAL), self.hit(SHARED)
        self.assertEqual(dict(personal.metadata).get('Besitzer'), 'synthetisch')
        self.assertNotIn('Besitzer', dict(shared.metadata))
        model = ResultsModel()
        owner = ResultsModel.HEADERS.index('Besitzer')
        self.assertEqual(model.format_cell(personal, None, owner, False), 'synthetisch')
        self.assertEqual(model.format_cell(shared, None, owner, False), '—')
        self.assertEqual(model.format_cell(shared, None, 6, False), 'Nur online')

    def test_storage_state_without_mapping_is_nas_only(self):
        from document_search.photos.api import PERSONAL, SHARED
        from document_search.storage_status import NAS_ONLY, details_status_text, storage_status
        for space in (PERSONAL, SHARED):
            with self.subTest(space=space):
                hit = self.hit(space)
                self.assertIs(storage_status(None, hit), NAS_ONLY)
                self.assertIn('kein lokaler Ordner zugeordnet', details_status_text(None, hit))



class InvisibleConsentTests(unittest.TestCase):
    """K6: unter ``QT_QPA_PLATFORM=offscreen`` bricht ``--testlauf`` vor dem Bestätigungsfenster ab."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_offscreen_aborts_before_dialog_with_message_on_stderr_and_in_report(self):
        import contextlib
        import io
        import json
        import tempfile
        import time
        from pathlib import Path
        from document_search.config.settings import Config, SettingsStore
        from document_search.testlauf import run_cli
        from document_search.ui import testlauf_consent
        with tempfile.TemporaryDirectory() as folder, \
                patch.dict('os.environ', {'QT_QPA_PLATFORM': 'offscreen'}), \
                patch.object(testlauf_consent, 'consent_dialog', side_effect=AssertionError('Fenster gezeigt')), \
                patch('document_search.testlauf.make_service') as factory:
            root = Path(folder)
            plan = root / 'plan.json'
            plan.write_text('[{"aktion":"suchwort","wert":"synthetisch"}]', encoding='utf-8')
            err = io.StringIO()
            started = time.perf_counter()
            with contextlib.redirect_stderr(err):
                code = run_cli(self.app, replace(Config(), testlauf_enabled=True), SettingsStore(root / 's.json'),
                               plan, root / 'bericht')
            self.assertLess(time.perf_counter() - started, 5)
            self.assertEqual(code, 1)
            factory.assert_not_called()
            self.assertIn('QT_QPA_PLATFORM', err.getvalue())
            self.assertIn('offscreen', err.getvalue())
            report = json.loads((root / 'bericht' / 'bericht.json').read_text(encoding='utf-8'))
            self.assertIn('QT_QPA_PLATFORM', report['fehler']['meldung'])

    def test_platform_detection(self):
        from document_search.ui.testlauf_consent import invisible_platform
        from PySide6.QtGui import QGuiApplication
        for value, expected in (('offscreen', 'offscreen'), ('minimal:x', 'minimal'), ('', None), ('windows', None)):
            with self.subTest(value=value), patch.dict('os.environ', {'QT_QPA_PLATFORM': value}), \
                    patch.object(QGuiApplication, 'platformName', return_value='windows'):
                self.assertEqual(invisible_platform(), expected or '')



class TestlaufStepTests(unittest.TestCase):
    """Plan 0620: die Aktionen für K1 bis K4 laufen im echten Fenster mit erzeugten Antworten."""

    def run_action(self, action):
        from document_search.testlauf_44_k import run_step
        from tests.test_nachtrag_42_n import window_runner
        return run_step(window_runner(self), action)

    def test_aborted_empty_area(self):
        values = self.run_action('k_abbruch_leer')['abbruch_leer']
        self.assertEqual(values['titel'], ABORTED_TITLE)
        self.assertTrue(values['leerer_bereich'])

    def test_third_click(self):
        states = self.run_action('k_dritter_klick')['dritter_klick']
        self.assertEqual([s['spalte'] for s in states], [0, 0, -1])
        self.assertEqual(states[-1]['menue'], 'Relevanz')

    def test_mapping_hint(self):
        self.assertIn('Freigabe „photo“', self.run_action('k_hinweis_zuordnung')['hinweis_zuordnung'])

    def test_empty_section(self):
        values = self.run_action('k_leerer_abschnitt')['leerer_abschnitt']
        self.assertEqual(values['abschnitte'], ['universal'])
        self.assertEqual(values['drive_treffer'], 0)

    def test_actions_validate(self):
        from document_search.testlauf import validate_plan
        validate_plan({'schritte': [{'aktion': a} for a in
                                    ('k_abbruch_leer', 'k_dritter_klick', 'k_hinweis_zuordnung', 'k_leerer_abschnitt')]})


if __name__ == '__main__':
    unittest.main()
