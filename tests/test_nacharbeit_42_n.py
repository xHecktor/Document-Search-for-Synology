"""Auftrag 42, Nacharbeit N „Bausteine umstellen“ (Nachtrag, Punkte 1 bis 6)."""
import time
import unittest

from PySide6.QtCore import QLocale, SIGNAL
from PySide6.QtWidgets import QApplication

from tests.test_nachtrag_42_r import window_runner


class GermanLocale:
    """Region im Test fest deutsch (Tausendertrennzeichen „.“)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls._locale = QLocale()
        QLocale.setDefault(QLocale(QLocale.Language.German, QLocale.Country.Germany))

    @classmethod
    def tearDownClass(cls):
        QLocale.setDefault(cls._locale)


class FundstelleTests(GermanLocale, unittest.TestCase):
    def details(self):
        from document_search.ui.preview.details import PreviewDetails

        details = PreviewDetails('Vorschau')
        self.addCleanup(details.widget.deleteLater)
        return details

    def test_badge_is_shortened_by_section_with_full_tooltip(self):
        # Punkt 1: keine eigene Kürzung mehr; Section.set_badge kürzt und setzt den Tooltip.
        details = self.details()
        query = 'Kosten der Nebenkostenabrechnung für das Jahr 2024'
        details._user_query = query
        details.update_badge()
        badge = details.fundstelle.badge
        self.assertEqual(badge.toolTip(), f'Search: {query}')
        self.assertTrue(badge.text().endswith('…'))
        self.assertLess(len(badge.text()), len(f'Search: {query}'))
        details._user_query = ''
        details.snippet_source = 'nas'
        details.update_badge()
        self.assertEqual((badge.text(), badge.toolTip()), ('from the NAS index', 'from the NAS index'))

    def test_nas_only_warning_sits_in_the_button_row(self):
        # Punkt 1: Hinweis über set_footer(…, warning=…), nicht als eigener Hint vor der Knopfzeile.
        from document_search.ui.kit import Hint

        details = self.details()
        footer = details.snippet_footer
        self.assertIs(details.snippet_warning, footer.warning)
        self.assertIs(details.fundstelle.footer, footer)
        loose = [widget for widget in details.fundstelle.body.findChildren(Hint)
                 if widget.tone == 'warning' and not footer.isAncestorOf(widget)]
        self.assertEqual(loose, [])


class FooterTests(GermanLocale, unittest.TestCase):
    def test_load_state_is_a_muted_elided_label(self):
        # Punkt 2.
        from document_search.ui.kit import ElidedLabel
        from document_search.ui.main.view import status_footer

        parts = status_footer(None, False)
        load_state = parts[3]
        self.addCleanup(parts[-1].deleteLater)
        self.assertIsInstance(load_state, ElidedLabel)
        self.assertEqual(load_state.tone, 'muted')


class SettingsTests(GermanLocale, unittest.TestCase):
    def dialog(self, **values):
        from dataclasses import replace

        from document_search.config.settings import Config
        from document_search.ui.dialogs import SettingsDialog

        dialog = SettingsDialog(replace(Config(), **values))
        self.addCleanup(dialog.close)
        dialog.tabs.set_page('search')
        return dialog

    def test_load_step_and_memory_show_group_separators(self):
        # Punkt 3: NumberField(grouped=True); LimitField zeigt Tausendertrennzeichen selbst.
        dialog = self.dialog(load_step=1000, result_memory_mb=16384)
        self.assertEqual(dialog.load_step.lineEdit().text(), '1.000')
        self.assertEqual(dialog.load_step.value(), 1000)
        self.assertEqual(dialog.result_memory_mb.lineEdit().text(), '16.384 MB')
        self.assertEqual(dialog.result_memory_mb.limit(), 16384)
        dialog.load_step.lineEdit().selectAll()
        dialog.load_step.lineEdit().insert('2.500')
        dialog.load_step.interpretText()
        self.assertEqual(dialog.load_step.value(), 2500)

    def test_spellings_are_one_row_with_a_vertical_check_group(self):
        # Punkt 4: eine Zeile „Schreibweisen“, Kästchen untereinander, Hilfetext bleibt.
        from document_search.ui.kit import CheckGroup, Form

        dialog = self.dialog()
        group = dialog.spellings_group
        self.assertIsInstance(group, CheckGroup)
        self.assertTrue(group.vertical)
        self.assertEqual(group.boxes, [dialog.name_spellings, dialog.content_spellings])
        form = group.parentWidget()
        while not isinstance(form, Form):
            form = form.parentWidget()
        row = form.row_of(group)
        self.assertEqual(row.label.text(), 'Schreibweisen')
        self.assertIn('kuendigung', row.help.text())
        self.assertIn('Rech-nung', row.help.text())
        self.assertIs(form.row_of(dialog.content_spellings), row)
        self.assertFalse([entry for entry in form.rows if entry.label.text() == ''])


class TestlaufSettingsTests(unittest.TestCase):
    def test_preload_results_is_no_longer_a_testlauf_setting(self):
        # Punkt 5: Pläne 0400/0430 nutzen load_step; die Übernahme alter Nutzereinstellungen bleibt.
        from document_search.config.settings import Config
        from document_search.testlauf import SETTINGS

        self.assertNotIn('preload_results', SETTINGS)
        self.assertIn('load_step', SETTINGS)
        self.assertEqual(Config.from_settings({'preload_results': False}).load_step, 1000)

    def test_plans_0400_and_0430_use_load_step(self):
        import json
        from pathlib import Path

        root = Path(__file__).resolve().parents[1] / 'tests' / 'fixtures' / 'pruefplaene'
        for name in ('0400-handpruefung.json', '0430-auftrag-41.json'):
            text = (root / name).read_text(encoding='utf-8')
            with self.subTest(plan=name):
                self.assertNotIn('preload_results', text)
                self.assertIn('load_step', text)
                json.loads(text)


class WordMenuTests(unittest.TestCase):
    def test_word_links_get_no_own_connection_and_menu_is_built_on_open(self):
        # Punkt 6 (Hänger S-b): je Wort keine Verbindung; das Menü entsteht erst beim Öffnen.
        runner = window_runner(self, dictionary=True)
        window = runner.window
        flow = window.search_flow_part.related
        words = ' '.join(f'Rechnungx{chr(97 + index)}' for index in range(10))
        window.search_input.setText(words)
        started = time.perf_counter()
        flow.show_spelling()
        elapsed = (time.perf_counter() - started) * 1000
        links = [link for link in window.search_bar.word_line.links() if link.property('wordMenu')]
        self.assertEqual(len(links), 10)
        signal = SIGNAL('menu_requested()')
        for link in links:
            self.assertIsNone(link.menu)
            self.assertEqual(link.receivers(signal), 1)  # nur die Weiterleitung der WordLine
            self.assertTrue(link.accessibleName().endswith(': search term menu'))
        flow.show_spelling()  # zweiter Aufbau verbindet die Zeile nicht erneut
        line = window.search_bar.word_line
        self.assertEqual(line.receivers(SIGNAL('menu_requested(QString)')), 2)  # SearchBar und Menüs
        link = next(link for link in line.links() if link.property('wordMenu'))
        link.menu_requested.emit()
        self.assertIsNotNone(link.menu)
        self.assertFalse(link.menu.isEmpty())
        self.assertLess(elapsed, 1000)


class FooterGapTests(unittest.TestCase):
    """Runde N2 (06.12.): ausgeblendete Elemente der Fußzeile halten keinen Platz vor „Downloads“."""

    def window(self):
        from PySide6.QtTest import QTest

        runner = window_runner(self)
        window = runner.window
        window.resize(1400, 800)
        window.show()
        QTest.qWait(50)
        return window

    def gap_before_downloads(self, window):
        from PySide6.QtTest import QTest

        from document_search.testlauf_laden import gap_before_downloads

        QTest.qWait(50)
        gap = gap_before_downloads(window)
        self.assertIsNotNone(gap)
        return gap

    def test_no_gap_without_load_state_and_buttons(self):
        from document_search.ui.kit import tokens

        window = self.window()
        for widget in (window.load_state, window.next_button, window.more_button, window.files.show_folder):
            widget.hide()
        from PySide6.QtCore import QPoint

        details = window.result_status.details_button
        positions = []
        for loading in (False, True):
            window.progress.setVisible(loading)
            with self.subTest(fortschritt=loading):
                self.assertLessEqual(self.gap_before_downloads(window), tokens.SPACE_M)
                positions.append(details.mapTo(window, QPoint()).x())
                self.assertEqual(window.progress.parentWidget().isVisible(), loading)
                if loading:
                    self.assertLess(window.progress.mapTo(window, QPoint()).x(), positions[-1])
        self.assertEqual(*positions)
        window.progress.hide()
        window.more_button.show()  # am Ende eines Ladeschritts, danach wieder aus
        self.assertLessEqual(self.gap_before_downloads(window), tokens.SPACE_M)
        window.more_button.hide()
        self.assertLessEqual(self.gap_before_downloads(window), tokens.SPACE_M)
        self.assertFalse(window.more_button.sizePolicy().retainSizeWhenHidden())
