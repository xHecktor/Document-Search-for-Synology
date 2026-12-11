"""Related terms use the filter kit while retaining local and explicit actions."""
import unittest
from document_search.search.expansion import SearchVariant
from document_search.search.nas_query import NasQuery
from document_search.ui.kit import CheckRow, Link
from document_search.ui.related_terms_panel import RelatedTermsPanel
from tests.test_testlauf import UiScenarioTests as Scenario


class RelatedFilterTests(unittest.TestCase):
    setUpClass=classmethod(Scenario.setUpClass.__func__)
    setUp=Scenario.setUp
    tearDown=Scenario.tearDown
    run_steps=Scenario.run_steps

    def test_filter_inspection_checks_column_alignment_without_related_section(self):
        # Teil M2 (Entwurf suchwoerter-0452): „Ähnliche Begriffe“ steht nicht mehr
        # in der Seitenleiste, sondern im Menü je Wort der Zeile „Suchwörter“.
        from document_search.ui.kit import Section
        self.run_steps([dict(aktion='suchwort',wert='Rechnung'),dict(aktion='suchen'),dict(aktion='warten_bis',timeout_s=3)])
        self.window.expand_check.setChecked(True)
        self.app.processEvents()
        self.window.search_flow_part.related.preview_timer.stop()
        panel=self.window.filters
        code,report=self.run_steps([dict(aktion='oberflaeche',bereich='trefferfilter')])
        self.assertEqual(code,0,{k:v for k,v in report['schritte'][0]['messwerte'].items() if k in ('zeilen','ueberschriften','spalten_buendig','abschnitte_buendig','kaestchen_buendig')})
        values=report['schritte'][0]['messwerte']
        self.assertTrue(all(values[k] for k in ('kaestchen_buendig','spalten_buendig','abschnitte_buendig')))
        self.assertFalse([r for r in values['zeilen'] if r['abschnitt']=='Ähnliche Begriffe'])
        # A shifted section must produce a failing report, not silently pass.
        section=next(s for s in panel.findChildren(Section) if s.isVisibleTo(panel) and s.title_label.text()=='Dateitypen')
        section.layout().setContentsMargins(12,8,0,8)
        code,report=self.run_steps([dict(aktion='oberflaeche',bereich='trefferfilter')])
        self.assertEqual(code,1)

    def test_related_section_stays_hidden_before_first_results(self):
        from document_search.ui.result_filter_panel import ResultFilterPanel
        panel=ResultFilterPanel(None);self.addCleanup(panel.close);panel.show()
        panel.related_panel.present((SearchVariant(NasQuery(text='Rechnung'),('Rechnung',)),),{0:None},preview=True)
        self.assertFalse(panel.related_panel.isVisible())
        self.assertTrue(panel.empty_body.isVisible())

    def test_kit_rows_keep_signal_arguments_and_add_editor_replaces_link(self):
        panel=RelatedTermsPanel();self.addCleanup(panel.deleteLater);self.addCleanup(panel.close)
        variants=(SearchVariant(NasQuery(text='Rechnung'),('Rechnung',)),
            SearchVariant(NasQuery(text='Beleg'),('Beleg',),1,1000,'Rechnung','Beleg'))
        panel.present(variants,{0:1287,1:76},remembered=[('Rechnung',{'excluded':['Faktura']})])
        toggles=[];reloads=[];restores=[];added=[]
        panel.term_toggled.connect(lambda *args:toggles.append(args))
        panel.reload_requested.connect(lambda *args:reloads.append(args))
        panel.restore_requested.connect(lambda *args:restores.append(args))
        panel.add_requested.connect(added.append)
        check,count=panel.checks[1];self.assertIsInstance(check.parentWidget(),CheckRow)
        check.click();panel.reloads[1].click()
        self.assertEqual(toggles,[(1,False)]);self.assertEqual(reloads,[('Rechnung','Beleg')])
        excluded=panel.remembered_rows[0][3];self.assertIsInstance(excluded,CheckRow)
        self.assertFalse(excluded.isChecked());excluded.arrow.click()
        self.assertEqual(restores,[('Rechnung','Faktura')])
        self.assertIsInstance(panel.add_button,Link);panel.add_button.clicked.emit()
        self.assertTrue(panel.add_button.isHidden());self.assertFalse(panel.editor.isHidden())
        panel.editor.setText('Nachweis');panel.submit();self.assertEqual(added,['Nachweis'])
        self.assertFalse(panel.add_button.isHidden());self.assertTrue(panel.editor.isHidden())
        self.assertTrue(panel.error.isHidden())


del Scenario
