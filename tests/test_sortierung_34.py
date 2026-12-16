"""Auftrag 34 regressions with generated result pages and a synthetic credential store."""
import gc
import time
from threading import Event
import unittest
from unittest.mock import patch

from PySide6.QtCore import QPersistentModelIndex, Qt
from PySide6.QtWidgets import QApplication

from document_search.auth.credential_metadata import CredentialMetadata, namespace
from document_search.search.models import SearchHit
from document_search.search.result_filters import ResultFilters
from document_search.testlauf import validate_plan
from document_search.testlauf_window_metrics import SettingsFirstFrame
from document_search.ui.credential_panel import CredentialPanel
from document_search.ui.kit import Table
from document_search.ui.results_model import ResultsModel, ResultsProxy, SECTION_ROLE, SORT_ROLE
from tests import test_testlauf as fixture
from tests.waiting import COMPLETION_TIMEOUT, wait_for


class AppendSortedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def tearDown(self):
        # The tables above are Python-owned and end up in reference cycles. Collect them
        # here, in the GUI thread: otherwise a garbage collection in a worker thread of a
        # later test may destroy them there (Windows access violation, task 43 D2a).
        gc.collect()

    def test_3000_interleaved_hits_without_model_resets(self):
        for grouped in (False, True):
            with self.subTest(grouped=grouped):
                model, proxy = ResultsModel(), ResultsProxy()
                table = Table(fill=0)
                proxy.setSourceModel(model)
                proxy.setSortRole(SORT_ROLE)
                proxy.set_filters(ResultFilters(exclude_recycle=False))
                proxy.set_sections(grouped)
                table.setModel(proxy)
                proxy.sort(0)
                resets = []
                proxy.modelReset.connect(lambda: resets.append(True))
                expected = {key: [] for key in ('universal', 'drive', 'papierkorb')}
                for page in range(30):
                    rows = []
                    for i in range(100):
                        name = f'Dokument {i * 30 + page:04}.pdf'
                        section = tuple(expected)[(i + page) % 3]
                        source = 'drive' if section == 'drive' else 'universal'
                        folder = '#recycle' if section == 'papierkorb' else 'Normal'
                        rows.append((SearchHit(name, f'/Synthetisch/{folder}/{name}', '', False, source=source), None))
                        expected[section].append(name)
                    model.append_rows(rows)
                    if page == 0:
                        persistent = QPersistentModelIndex(proxy.mapFromSource(model.index(67, 0)))
                        marked_hit = persistent.data(Qt.ItemDataRole.UserRole)
                self.assertEqual(resets, [])
                self.assertEqual(proxy.visible_hits, 3000)
                self.assertEqual(persistent.data(Qt.ItemDataRole.UserRole), marked_hit)
                self.assertEqual(proxy.mapToSource(persistent).row(), 67)
                if grouped:
                    position = 0
                    for section, names in expected.items():
                        self.assertEqual(proxy.index(position, 0).data(SECTION_ROLE), section)
                        self.assertEqual(table.columnSpan(position, 0), proxy.columnCount())
                        actual = [proxy.index(row, 0).data(Qt.ItemDataRole.UserRole).name
                                  for row in range(position + 1, position + len(names) + 1)]
                        self.assertEqual(actual, sorted(names))
                        position += 1 + len(names)
                else:
                    actual = [proxy.index(row, 0).data(Qt.ItemDataRole.UserRole).name
                              for row in range(proxy.rowCount())]
                    self.assertEqual(actual, sorted(name for names in expected.values() for name in names))
                table.close()

    def test_sorted_sections_follow_a_merged_photos_hit(self):
        from dataclasses import replace

        model, proxy = ResultsModel(), ResultsProxy()
        proxy.setSourceModel(model)
        proxy.setSortRole(SORT_ROLE)
        proxy.set_sections(True)
        proxy.sort(0, Qt.SortOrder.DescendingOrder)
        photo = SearchHit('A.jpg', '/photo/A.jpg', '', False, account_id='account')
        normal = SearchHit('Z.pdf', '/docs/Z.pdf', '', False)
        drive = SearchHit('B.pdf', '/docs/B.pdf', '', False, source='drive')
        model.append_rows([(photo, None), (normal, None), (drive, None)])
        self.assertEqual(proxy.entries, ['universal', 1, 0, 'drive', 2])
        model.append_rows([(replace(photo, from_photos=True), None)])
        self.assertEqual(proxy.entries, ['universal', 1, 'drive', 2, 'photos', 0])

    def test_400_section_changes_build_one_projection(self):
        from dataclasses import replace

        model, proxy = ResultsModel(), ResultsProxy()
        proxy.setSourceModel(model)
        proxy.set_sections(True)
        proxy.setSortRole(SORT_ROLE)
        proxy.sort(0, Qt.SortOrder.DescendingOrder)
        hits = [SearchHit(f'{i:04d}.jpg', f'/photo/{i:04d}.jpg', '', False, account_id='account')
                for i in range(1300)]
        model.append_rows((hit, None) for hit in hits)
        with patch.object(proxy, 'rebuild', wraps=proxy.rebuild) as rebuild:
            model.append_rows((replace(hit, from_photos=True), None) for hit in hits[::3][:400])
            rebuild.assert_called_once()
        self.assertEqual(proxy.filtered_counts['photos'], 400)
        self.assertEqual(proxy.filtered_counts['universal'], 900)
        self.assertEqual(len(model.rows), 1300)

    def test_sort_and_warmup_options_validate(self):
        from document_search.errors import ConfigurationError
        invalid_steps = (
            {'aktion': 'sortieren', 'spalte': [], 'absteigend': False},
            {'aktion': 'sortieren', 'spalte': 'name', 'absteigend': 1},
            {'aktion': 'oberflaeche', 'bereich': 'einstellungen', 'seite': 'connection', 'vorbau_abwarten': 'true'},
            {'aktion': 'oberflaeche', 'bereich': 'hauptfenster', 'vorbau_abwarten': True},
        )
        for step in invalid_steps:
            with self.subTest(step=step), self.assertRaises(ConfigurationError):
                validate_plan({'schritte': [step]})


class WorkspaceTests(unittest.TestCase):
    setUpClass = classmethod(fixture.UiScenarioTests.setUpClass.__func__)
    setUp = fixture.UiScenarioTests.setUp
    tearDown = fixture.UiScenarioTests.tearDown
    run_steps = fixture.UiScenarioTests.run_steps

    def test_testlauf_restores_sorting_and_preserves_the_saved_view(self):
        w = self.window
        w.layout_settings.setValue('result_sections', True)
        w.drive.update_sections()
        w.set_result_view('snippets')
        w.table.sortByColumn(-1, Qt.SortOrder.AscendingOrder)
        w.model.append_rows([(SearchHit(name, f'/Synthetisch/{name}', '', False), None)
                             for name in ('Z.pdf', 'A.pdf')])
        view = w.application_menus[2]
        sort_menu_action = next(a for a in view.actions() if a.data() == 'sort')
        self.assertIn(w.sort_menu.descending, sort_menu_action.menu().actions())
        w.sort_menu.descending.trigger()
        self.assertEqual(w.proxy.inner.sortColumn(), -1)
        self.assertEqual(w.proxy.entries, ['universal', 0, 1])
        w.tile_sort_actions[0].trigger()
        self.assertEqual(w.proxy.entries, ['universal', 0, 1])
        steps = [
            {'aktion': 'pruefe', 'sortierte_abschnitte': False},
            {'aktion': 'einstellung', 'schluessel': 'sections', 'wert': True},
            {'aktion': 'sortieren', 'spalte': 'name', 'absteigend': False},
            {'aktion': 'pruefe', 'sortierte_abschnitte': True},
            {'aktion': 'oberflaeche', 'bereich': 'einstellungen', 'seite': 'connection', 'vorbau_abwarten': True},
        ]
        code, report = self.run_steps(steps)
        self.assertEqual(code, 0, [entry.get('fehler') for entry in report['schritte']])
        self.assertEqual(report['ausgangszustand']['sortierung'], {'spalte': 'name', 'absteigend': True})
        self.assertEqual(report['ausgangszustand']['ansicht'], 'snippets')
        self.assertTrue(report['ausgangszustand']['abschnitte'])
        self.assertEqual(report['schritte'][0]['messwerte']['sortierung']['spalte'], 'keine')
        self.assertEqual(report['schritte'][2]['messwerte']['abschnittskoepfe'], ['universal'])
        self.assertLessEqual(report['schritte'][-1]['messwerte']['vorbau_ms'], 15000)
        self.assertLessEqual(report['schritte'][-1]['messwerte']['verschiebung'], 2)
        self.assertEqual(w.tiles.mode, 'compact')
        self.assertEqual(w.layout_settings.value('result_view'), 'snippets')
        self.assertIs(w.table.horizontalHeader().sortIndicatorOrder(), Qt.SortOrder.DescendingOrder)
        self.assertEqual(w.proxy.inner.sortColumn(), 0)
        self.assertTrue(w.proxy.sections)

    def test_pdf_is_built_hidden_reused_and_reloads_last_scan(self):
        w = self.window
        dialog = w.prepare_pdf_audit()
        wait_for(lambda: dialog._build_complete)
        self.assertFalse(dialog.isVisible())
        self.assertIsNone(w.pdf_audit_dialog)
        with patch.object(dialog, 'load_last_scan') as reload:
            for count in (1, 2):
                self.assertIs(w.open_pdf_audit(), dialog)
                wait_for(lambda: reload.call_count >= count and dialog.isVisible())
                self.assertEqual(reload.call_count, count)
                dialog.reject()
                self.assertFalse(dialog.isVisible())
                self.assertIsNone(w.pdf_audit_dialog)

    def test_initial_credential_read_finishes_before_settings_first_frame(self):
        requested, release = Event(), Event()

        class SlowMetadata:
            def enumerate(self, *, current):
                requested.set()
                release.wait(COMPLETION_TIMEOUT)
                return ()

        w = self.window
        reload = CredentialPanel.reload

        def start_metadata(panel):
            panel.factory = SlowMetadata
            reload(panel)

        with patch.object(CredentialPanel, 'reload', start_metadata):
            dialog = w.prepare_settings('connection')
        frames = SettingsFirstFrame(dialog)
        dialog.show()
        try:
            wait_for(requested.is_set)
            self.assertIsNone(frames.painted_at)
        finally:
            release.set()
        wait_for(lambda: dialog.credentials.loaded and frames.measure() is not None)
        measured = frames.measure()
        self.assertEqual(measured['verschiebung'], 0, measured)
        dialog.reject()
        w.finish_settings(dialog, dialog.result())

    def test_settings_paints_on_time_without_metadata_and_stays_stable_when_it_arrives(self):
        response = {}

        def pending(owner, operation, completed, failed, finished, **_options):
            response.update(completed=completed, finished=finished)
            return 1

        reload = CredentialPanel.reload

        def start_metadata(panel):
            panel.factory = object
            reload(panel)

        w = self.window
        with patch('document_search.ui.credential_panel.submit', pending), patch.object(CredentialPanel, 'reload', start_metadata):
            dialog = w.prepare_settings('connection')
            frames = SettingsFirstFrame(dialog)
            started = time.monotonic()
            dialog.show()
            # Auftrag 44 S: auf das erste Bild und den Start der Abfrage warten statt fest 400 ms;
            # die Zeitgrenze gilt für das Bild selbst (``painted_at``), nicht für die Wartezeit.
            wait_for(lambda: frames.painted_at is not None and response)
        self.assertTrue(response)
        self.assertFalse(dialog.credentials.loaded)
        self.assertTrue(dialog.isVisible())
        self.assertEqual(dialog.credentials.status.text(), 'Checking')
        self.assertIsNotNone(frames.painted_at)
        self.assertLessEqual(frames.painted_at - started, .4)

        page = dialog.tabs.stack.currentWidget()
        page_height = page.widget().height()
        scroll_range = page.verticalScrollBar().maximum()
        nas = 'https://other.example.invalid'
        entries = [CredentialMetadata(namespace(nas, f'account-{n}') + '/password', 1,
                                      'password', nas, f'account-{n}') for n in range(8)]
        entries.append(CredentialMetadata('synology-document-search-labor', 1,
                                          'legacy_password', legacy=True))
        current = namespace(w.config.dsm_url, w.config.username)
        response['completed']([*entries, CredentialMetadata(current + '/session', 1, 'session')])
        response['finished']()
        wait_for(lambda: dialog.credentials.loaded and frames.measure() is not None)
        measured = frames.measure()
        self.assertLessEqual(measured['verschiebung'], 2, measured)
        self.assertLessEqual(abs(page.widget().height() - page_height), 2)
        self.assertLessEqual(abs(page.verticalScrollBar().maximum() - scroll_range), 2)
        self.assertEqual(dialog.credentials.other_table.rowCount(), len(entries))
        self.assertTrue(dialog.credentials.legacy_notice.isVisible())
        dialog.reject()
        w.finish_settings(dialog, dialog.result())
