"""Plan 0550 exercised on the production widgets and an offline fixture service."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication, QScrollArea

from document_search.search.models import SearchHit
from document_search.testlauf import load_plan, validate_plan
from document_search.ui.preview_pane import PreviewPane
from tests import test_baukasten_testlauf as setup


PLAN = Path(__file__).resolve().parents[1] / 'tests/fixtures/pruefplaene/0550-fundstelle.json'


class FundstelleLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        settings = QSettings(str(Path(folder.name) / 'layout.ini'), QSettings.Format.IniFormat)
        self.pane = PreviewPane(settings=settings)
        self.addCleanup(self.pane.close)
        self.pane.resize(980, 600)
        self.pane.show()
        self.pane.details_button.setChecked(True)
        self.hit = SearchHit('Synthetische Rechnung.pdf', '/Probe/Rechnung.pdf', '', False,
                             extension='pdf', snippets=('Hier steht die Rechnung.',))

    def assert_above_metadata(self):
        self.app.processEvents()
        section = self.pane.info.fundstelle
        heading = self.pane.info.metadata_heading
        self.assertTrue(section.isVisible())
        self.assertTrue(heading.isVisible())
        self.assertTrue(self.pane.details.isAncestorOf(section))
        self.assertLess(section.geometry().bottom(), heading.geometry().top())
        self.assertLess(self.pane.snippet.geometry().bottom(), self.pane.info.snippet_footer.geometry().top())

    def assert_counter_fits(self):
        counter = self.pane.snippet_counter
        viewport = self.pane.details.viewport()
        self.assertEqual(counter.text(), '1 / 1')
        self.assertGreaterEqual(counter.width(), counter.fontMetrics().horizontalAdvance(counter.text()))
        self.assertLess(counter.mapTo(viewport, counter.rect().topRight()).x(), viewport.rect().right())

    def test_details_show_name_before_other_metadata_arrives(self):
        self.pane.set_information_mode('beside', save=False)
        self.pane.info.select_hit(self.hit, 'rechnung', loading=True)
        self.pane.show_message('Vorschau wird geladen …', state='laden')
        self.assertEqual(self.pane.metadata.rowCount(), 1)
        self.assertEqual(self.pane.metadata.item(0, 0).text(), 'Name')
        self.assertEqual(self.pane.metadata.item(0, 1).text(), self.hit.name)
        self.assertEqual(self.pane.info.snippet_source, 'nas')
        self.assertTrue(self.pane.info.metadata_pending.isVisible())
        self.assert_above_metadata()
        self.assertLess(self.pane.metadata.geometry().bottom(), self.pane.info.metadata_pending.geometry().top())
        self.assertEqual(self.pane.match_counter.text(), '0 / 0')
        self.assert_counter_fits()
        self.pane.resize(980, 240)
        self.app.processEvents()
        self.assertTrue(self.pane.details.verticalScrollBar().isVisible())
        self.assert_counter_fits()
        self.pane.populate_metadata(self.hit, None)
        self.assertFalse(self.pane.info.metadata_pending.isVisible())
        self.assert_above_metadata()
        counter = self.pane.match_counter.text()
        self.pane.details_button.setChecked(False)
        self.assertFalse(self.pane.info.fundstelle.isVisible())
        self.assertEqual(self.pane.match_counter.text(), counter)
        self.pane.details_button.setChecked(True)
        self.assert_above_metadata()

    def test_information_scrolls_as_one_column_with_the_counter_inside(self):
        self.pane.show_details(self.hit, None, 'rechnung')
        for width, mode in ((980, 'beside'), (430, 'tabs')):
            with self.subTest(mode=mode):
                self.pane.resize(width, 420)
                self.pane.set_information_mode(mode, save=False)
                if mode == 'tabs':
                    self.pane.tabs.setCurrentIndex(1)
                column = self.pane.details
                scroll = column.verticalScrollBar()
                scroll.setValue(0)
                self.assert_above_metadata()
                self.assertTrue(scroll.isVisible())
                self.assertFalse(column.horizontalScrollBar().isVisible())
                self.assertEqual(column.findChildren(QScrollArea), [])
                self.assert_counter_fits()
                last = self.pane.metadata.technical
                column.ensureWidgetVisible(last, 0, 0)
                self.assertGreater(scroll.value(), 0)
                self.assertTrue(column.viewport().rect().contains(last.mapTo(column.viewport(), last.rect().bottomLeft())))

    def test_fundstelle_follows_the_information_tab_and_the_vertical_column(self):
        self.pane.resize(480, 600)
        self.pane.show_details(self.hit, None, 'rechnung')
        self.pane.set_information_mode('tabs', save=False)
        self.pane.tabs.setCurrentIndex(0)
        self.assertFalse(self.pane.info.fundstelle.isVisible())
        self.pane.tabs.setCurrentIndex(1)
        self.assertIs(self.pane.tabs.widget(1), self.pane.details)
        self.assert_above_metadata()
        self.pane.set_information_mode('beside', save=False)
        self.assertEqual(self.pane.splitter.orientation(), Qt.Orientation.Vertical)
        self.assert_above_metadata()


class FundstellePlanTests(unittest.TestCase):
    setUpClass = classmethod(setup.InspectionTests.setUpClass.__func__)
    setUp = setup.InspectionTests.setUp
    _fixture_teardown = setup.InspectionTests._fixture_teardown
    tearDown = setup.InspectionTests.tearDown
    run_steps = setup.InspectionTests.run_steps

    def test_action_reports_the_column_and_hidden_setting(self):
        plan = validate_plan({'schritte': [
            {'aktion': 'fundstelle', 'fall': 'trennung', 'bereich_ort': 'rechte_spalte',
             'ueber_dateiinformationen': True, 'kein_haenger_ueber_ms': 1000},
            {'aktion': 'fundstelle', 'fall': 'trennung', 'bereich_ort': 'unter_dokument',
             'dateiinformationen_aus': True, 'bereich_sichtbar': False,
             'ueber_dateiinformationen': False, 'kein_haenger_ueber_ms': 1000},
        ]})
        code, report = self.run_steps(plan['schritte'], policy='weiter', timeout_s=30)
        self.assertEqual(code, 0, [row.get('fehler') for row in report['schritte']])
        one, two = [row['messwerte'] for row in report['schritte']]
        self.assertEqual((one['bereich_ort'], two['bereich_ort']), ('rechte_spalte', 'unter_dokument'))
        self.assertTrue(one['ueber_dateiinformationen'])
        self.assertFalse(one['dateiinformationen_eigener_bildlauf'])
        self.assertFalse(one['bereich_zaehler_abgeschnitten'])
        self.assertFalse(two['bereich_sichtbar'])

    def test_synthetic_steps_from_unmodified_plan(self):
        plan = load_plan(PLAN)
        # Teil W4: Die 100 ms des Plans gelten für den Testlauf auf dem Rechner des Anwenders. Auf dem Runner
        # meldet der synthetische Lauf nur Aussetzer ab 1 s, damit Last keinen Schritt rot macht.
        english = {
            'Gefunden als „Rech-nung“': 'Found as “Rech-nung”',
            'Stelle nur im NAS-Index gefunden': 'Match found only in the NAS index',
            'Suche: Kosten': 'Search: Kosten',
        }
        steps = []
        for step in plan['schritte']:
            if step['aktion'].startswith('echt_'):
                continue
            overrides = {key: english[step[key]] for key in ('gefunden_als_text', 'hinweis', 'kopf_text')
                         if step.get(key) in english}
            steps.append(dict(step, kein_haenger_ueber_ms=1000, **overrides))
        before = len(self.backend.calls)
        code, report = self.run_steps(steps, policy='weiter', timeout_s=120)
        failures = [(step['nummer'], step['fehler']['meldung']) for step in report['schritte'] if not step['ok']]
        self.assertEqual(code, 0, failures)
        self.assertEqual(len(report['schritte']), len(steps))
        loading = next(row['messwerte'] for step, row in zip(steps, report['schritte'], strict=True)
                       if step['fall'] == 'nas_blaettern_beim_laden')
        self.assertEqual(loading['dateiname_beim_laden'], 'Fundstelle 1.pdf')
        measured = next(row['messwerte'] for step, row in zip(steps, report['schritte'], strict=True)
                        if step.get('aktuelle_stelle_hervorgehoben'))
        observations = [measured['ausschnitt_anfang'], *measured['klicks']]
        for observation, active in zip(observations, (0, 1, 2, 1), strict=True):
            marks = observation['markierungen']
            self.assertEqual(len(marks), 3)
            self.assertEqual([index for index, mark in enumerate(marks) if mark['aktiv']], [active])
        self.assertEqual(len(self.backend.calls), before)
