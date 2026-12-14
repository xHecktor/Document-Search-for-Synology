"""Regression tests for the preview lifetime and result filter visibility."""
import json
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest

from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.ui.pdf_audit_dialog import PdfAuditDialog
from document_search.ui.result_filter_panel import ResultFilterPanel
from tests import test_testlauf as fixture


class SichtungTests(unittest.TestCase):
    setUpClass = classmethod(fixture.UiScenarioTests.setUpClass.__func__)
    setUp = fixture.UiScenarioTests.setUp
    tearDown = fixture.UiScenarioTests.tearDown
    run_steps = fixture.UiScenarioTests.run_steps

    def test_startup_ignores_persisted_result_filters(self):
        from document_search.ui.main_window import MainWindow
        from document_search.testlauf import make_service
        from document_search.testlauf_report import RunReport
        from tests.fakes import MemoryStore

        original = self.window
        old = ResultFilters(extensions='xyz', text='synthetic')
        original.saved_store.save_query('Frühere Suche', NasQuery(text='synthetic'), old)
        service = make_service(self.config, RunReport(), transport_factory=lambda: self.backend, store=MemoryStore())
        restarted = MainWindow(self.config, original.settings_store, service=service, demo=True)
        try:
            self.assertEqual(ResultFilters.from_dict(restarted.saved_store.load()['Frühere Suche']['result_filters']), old)
            self.assertEqual(restarted.filters.values(), ResultFilters())
            self.assertEqual(restarted.proxy.filters, ResultFilters())
        finally:
            restarted.close()
            QTest.qWait(150)

    def test_disappearing_extension_is_visible_and_testlauf_clears_it(self):
        w = self.window
        post = self.backend.post

        def changing_results(values):
            if values['api'] != 'SYNO.Finder.FileIndexing.Search' or 'keyword' not in values:
                return post(values)
            if json.loads(values.get('from', '0')):
                return fixture.page([], 1)
            extension = 'pdf' if 'zweite' in values['keyword'] else 'xyz'
            name = f'Datei.{extension}'
            return fixture.page([fixture.hit(name=name, share=f'/home/Drive/{name}')], 1)

        self.backend.post = changing_results
        steps = [
            dict(aktion='suchwort', wert='erste'),
            dict(aktion='suchen'),
            dict(aktion='warten_bis', zustand='fertig'),
            dict(aktion='trefferfilter', abschnitt='dateityp', werte=['xyz']),
            dict(aktion='suchwort', wert='zweite'),
            dict(aktion='suchen'),
            dict(aktion='warten_bis', zustand='fertig'),
            dict(aktion='pruefe', fehlende_endung='xyz'),
        ]
        code, report = self.run_steps(steps)
        self.assertEqual(code, 0, report.get('oberflaechenfehler') or [record.get('fehler') for record in report['schritte']])
        self.assertTrue(report['schritte'][-1]['messwerte']['filter_sichtbar'])
        self.assertEqual(w.filters.values(), ResultFilters())
        self.assertEqual(w.proxy.filters, ResultFilters())

    def test_facet_keeps_an_absent_preselected_extension_in_the_list(self):
        panel = ResultFilterPanel(None)
        self.addCleanup(panel.close)
        panel.restore(ResultFilters(extensions='xyz'))
        panel.set_facets(dict(categories={'documents': 64}, extensions={'pdf': 64}, shares={}))
        panel.present_empty(64, searched=True)
        checkbox = panel.extension_choices.checkboxes['xyz']
        self.assertTrue(checkbox.isChecked())
        self.assertTrue(panel.categories.bodies['other'].isVisibleTo(panel))
        self.assertEqual(panel.chips.itemAt(0).widget().label.text(), 'File type: XYZ')

    def test_deleted_pdf_audit_disconnects_tool_updates(self):
        w = self.window
        dialog = PdfAuditDialog(self.root / 'pdf.sqlite', w.layout_settings, w)
        with patch('sys.excepthook') as exception:
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)
            w.tool_updates.changed.emit()
        exception.assert_not_called()
