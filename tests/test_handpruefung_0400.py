"""Regressions found by hand in 0.40.0, with real controls and synthetic NAS metadata."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest
from PySide6.QtWidgets import QApplication
from document_search.i18n import using_region
from document_search.config.settings import Config
from document_search.drive.paths import PathMapping, ResolvedPath, Availability
from document_search.errors import ConfigurationError
from document_search.search.models import SearchHit
from document_search.search.result_filters import ResultFilters
from document_search.ui.result_filter_panel import ResultFilterPanel
from tests.test_testlauf import UiScenarioTests as Scenario
from tests.waiting import wait_for


class FilterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])

    def panel(self):
        panel=ResultFilterPanel(None);self.addCleanup(panel.close);return panel

    def test_empty_other_group_drops_stale_check_and_chip(self):
        panel=self.panel();panel.categories.checkboxes['other'].setChecked(True)
        panel.set_facets(dict(categories={'documents':1},extensions={'pdf':1},shares={}))
        self.assertFalse(panel.categories.checkboxes['other'].isChecked())
        self.assertEqual(panel.values().categories,())
        self.assertEqual(panel.chips.count(),0)
        panel.restore(ResultFilters(categories=('other',)))
        self.assertFalse(panel.categories.checkboxes['other'].isChecked())
        self.assertEqual(panel.chips.count(),0)

    def test_selected_unknown_extension_and_directory_category_keep_their_meaning(self):
        panel=self.panel()
        panel.restore(ResultFilters(extensions='synthetic',categories=('directories',)))
        self.assertTrue(panel.categories.checkboxes['other'].isChecked())
        self.assertTrue(panel.categories.checkboxes['directories'].isChecked())
        self.assertEqual(panel.values().extensions,'synthetic')
        self.assertEqual(panel.values().categories,('directories',))

    def test_positive_recycle_control_preserves_stored_filters_and_history(self):
        from document_search.search.suggestions import history_filter_description
        panel=self.panel();self.assertFalse(panel.include_recycle.isChecked())
        self.assertTrue(panel.values().exclude_recycle)
        panel.restore(ResultFilters(exclude_recycle=False))
        self.assertTrue(panel.include_recycle.isChecked());self.assertFalse(panel.values().exclude_recycle)
        self.assertIn('Show recycle bin: Yes',history_filter_description(panel.values().to_dict()))
        self.assertEqual(panel.chips.itemAt(0).widget().label.text(),'Show recycle bin: Yes')
        panel.include_recycle.setChecked(False);self.assertTrue(panel.values().exclude_recycle)

    def test_open_threshold_defaults_and_settings_round_trip(self):
        from document_search.ui.dialogs import SettingsDialog
        self.assertEqual(Config.from_settings({}).open_download_confirm_mb,100)
        dialog=SettingsDialog(Config());self.addCleanup(dialog.close)
        dialog.open_download_confirm_mb.setValue(75)
        restored=Config.from_settings(dialog.collect_values())
        self.assertEqual(restored.open_download_confirm_mb,75)
        self.assertEqual(restored.to_settings()['open_download_confirm_mb'],75)


class OpeningTests(unittest.TestCase):
    setUpClass=classmethod(Scenario.setUpClass.__func__)
    setUp=Scenario.setUp
    tearDown=Scenario.tearDown
    run_steps=Scenario.run_steps

    def test_status_controls_fit_at_760_pixels(self):
        window = self.window
        window.resize(760, 560)
        window.connection_button.set_status('ready', 'Heimnetz verbunden')
        window.account_controls.button.set_account('Synthetisches Konto mit langem Namen', 'blau')
        self.app.processEvents()
        footer = window.status_footer
        controls = (window.transfers.button, window.account_controls.button)
        self.assertEqual(window.width(), 760)
        self.assertFalse(window.connection_button.isVisible())
        for widget in controls:
            self.assertTrue(widget.isVisible())
            self.assertTrue(footer.controls.rect().contains(widget.geometry()))
        for left, right in zip(controls, controls[1:]):
            self.assertFalse(left.geometry().intersects(right.geometry()))
        self.assertGreaterEqual(window.transfers.button.width(), window.transfers.button.minimumSizeHint().width())

    def add_hits(self,*hits):
        self.window.model.append_rows([(hit,None) for hit in hits])
        self.window.start_panel.hide();self.app.processEvents()

    def wait(self, predicate):
        wait_for(predicate)

    def hit(self,name='synthetic.txt',size=51_000_000):
        return SearchHit(name,'/Unmapped/'+name,'',False,size=size,modified='100',doc_id=name)

    def test_folder_without_mapping_records_file_station_and_visible_notice(self):
        hit=replace(self.hit('synthetic-folder'),is_dir=True)
        self.add_hits(hit)
        code,report=self.run_steps([dict(aktion='markiere_treffer',name=hit.name),
            dict(aktion='aktion',name='oeffnen',erwarteter_weg='file_station')])
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler')) for r in report['schritte']])
        values=report['schritte'][-1]['messwerte']
        self.assertEqual(values['weg'],'file_station')
        self.assertIn('Folder is not connected as a drive',values['statuszeile'])
        self.assertFalse(any(e['ausgefuehrt'] for e in report['externe_aktionen']))

    def test_large_remote_file_cancels_real_kit_question_before_acquisition(self):
        self.enterContext(using_region("de_DE"))
        hit=self.hit();self.add_hits(hit)
        metadata=SimpleNamespace(size=hit.size,modified=hit.modified)
        with patch.object(self.service,'file_station',return_value=Mock(info=Mock(return_value=metadata))), \
             patch.object(self.service,'obtain_file') as acquire:
            code,report=self.run_steps([dict(aktion='markiere_treffer',name=hit.name),
                dict(aktion='aktion',name='oeffnen',erwarteter_weg='abbrechen')])
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler')) for r in report['schritte']])
        values=report['schritte'][-1]['messwerte'];self.assertEqual(values['weg'],'abbrechen')
        self.assertIn('51,0 MB',values['dialoge'][0]['text'])
        self.assertIn(hit.name,values['dialoge'][0]['text']);acquire.assert_not_called()
        self.assertFalse(self.window.files.pending_actions);self.assertFalse(self.window.files.confirming)

    def test_file_station_is_available_even_above_the_hard_download_limit(self):
        hit=self.hit(size=500_000_000)
        metadata=SimpleNamespace(size=hit.size,modified=hit.modified)
        with patch.object(self.service,'file_station',return_value=Mock(info=Mock(return_value=metadata))), \
             patch('document_search.ui.open_confirmation.confirm_remote_open',return_value='file_station'), \
             patch.object(self.window.drive,'file_station') as browser, \
             patch.object(self.service,'obtain_file') as acquire:
            self.window.files.act(hit)
            self.wait(lambda:not self.window.jobs and not self.window.files.pending_actions)
        browser.assert_called_once_with(hit);acquire.assert_not_called()
        self.assertIn('File Station',self.window.status.text())

    def test_unmapped_folder_batch_uses_file_station_for_both_folders(self):
        a=replace(self.hit('folder-a'),is_dir=True);b=replace(self.hit('folder-b'),is_dir=True)
        self.add_hits(a,b)
        code,report=self.run_steps([dict(aktion='markiere_mehrere',namen=[a.name,b.name]),
            dict(aktion='aktion',name='oeffnen',erwarteter_weg='file_station')])
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler')) for r in report['schritte']])
        events=report['schritte'][-1]['messwerte']['oeffnungen']
        self.assertEqual(len(events),2);self.assertTrue(all(e['art']=='browser' and not e['ausgefuehrt'] for e in events))

    def test_batch_file_station_failure_is_visible(self):
        a=self.hit('a.txt');b=self.hit('b.txt');self.add_hits(a,b)
        code,report=self.run_steps([dict(aktion='markiere_mehrere',namen=[a.name,b.name])])
        self.assertEqual(code,0)
        with patch('document_search.ui.open_confirmation.confirm_remote_open',return_value='file_station'), \
             patch.object(self.window.drive,'file_station',side_effect=ConfigurationError('Synthetischer Browserfehler')):
            self.window.batch.start('open')
            self.wait(lambda:not self.window.batch.active and not self.window.jobs)
        self.assertTrue(self.window.status.isVisible())
        self.assertEqual(self.window.status.text(),'Synthetischer Browserfehler')

    def test_remote_batch_confirms_sum_and_cancel_opens_nothing(self):
        self.enterContext(using_region("de_DE"))
        a=self.hit('synthetic-a.txt',31_000_000);b=self.hit('synthetic-b.txt',31_000_000)
        self.add_hits(a,b)
        with patch.object(self.service,'drive_download') as acquire:
            code,report=self.run_steps([dict(aktion='markiere_mehrere',namen=[a.name,b.name]),
                dict(aktion='aktion',name='oeffnen',erwarteter_weg='abbrechen')])
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler')) for r in report['schritte']])
        text=report['schritte'][-1]['messwerte']['dialoge'][0]['text']
        self.assertIn('2 selected file(s)',text);self.assertIn('62,0 MB',text)
        self.assertEqual(report['schritte'][-1]['messwerte']['oeffnen_rueckfrage']['bekannte_bytes'],62_000_000)
        acquire.assert_not_called();self.assertFalse(report.get('externe_aktionen'))

    def test_threshold_and_file_station_choice_without_download(self):
        from document_search.ui.open_confirmation import confirm_remote_open
        from document_search.ui.message_dialog import StandardButton
        with patch('document_search.ui.open_confirmation.MessageDialog') as dialog:
            self.assertEqual(confirm_remote_open(self.window,(self.hit(),),10_000_000),'open')
            dialog.assert_not_called()
            dialog.return_value.chosen=StandardButton.No
            self.assertEqual(confirm_remote_open(self.window,(self.hit(),),10_000_001),'file_station')
            self.assertEqual(confirm_remote_open(self.window,(self.hit(),),0,1),'file_station')

    def test_small_remote_file_is_acquired_and_opened_without_question(self):
        hit=self.hit('small.txt',1000);self.add_hits(hit)
        target=self.root/'local-synthetic.txt';target.write_text('Synthetic content', encoding='utf-8')
        with patch.object(self.service,'obtain_file',return_value=ResolvedPath(str(target),True,Availability.CACHED)) as acquire, \
             patch('document_search.ui.open_confirmation.MessageDialog') as dialog:
            code,report=self.run_steps([dict(aktion='markiere_treffer',name=hit.name),dict(aktion='aktion',name='oeffnen')])
        self.assertEqual(code,0,[(r['aktion'],r.get('fehler')) for r in report['schritte']])
        acquire.assert_called_once();dialog.assert_not_called()
        self.assertTrue(report['schritte'][-1]['messwerte']['oeffnungen'])

    def test_late_open_error_is_visible_and_does_not_clear_current_action(self):
        self.window.action_id=987
        self.window.failed(986,'open','Synthetischer Öffnen-Fehler',False)
        self.assertEqual(self.window.action_id,987)
        self.assertTrue(self.window.status.isVisible())
        self.assertEqual(self.window.status.text(),'Synthetischer Öffnen-Fehler')
        self.window.action_id=None

    def test_existing_mapping_error_is_visible_and_does_not_fall_back(self):
        self.service.resolver.local=(PathMapping('/Unmapped',r'C:\Synthetic'),)
        with patch.object(self.service,'open',side_effect=ConfigurationError('Synthetisch nicht erreichbar')), \
             patch.object(self.window.drive,'file_station') as browser:
            self.window.files.act(replace(self.hit('folder'),is_dir=True))
            self.wait(lambda:not self.window.jobs)
        browser.assert_not_called();self.assertTrue(self.window.status.isVisible())
        self.assertEqual(self.window.status.text(),'Synthetisch nicht erreichbar')

    def test_transfer_failure_is_visible_even_with_download_window_closed(self):
        def fail(event):raise ConfigurationError('Synthetischer Download-Fehler')
        self.window.transfers.manager.add([(('synthetic',),'synthetic.txt','universal',fail,10)],group=1)
        self.wait(lambda:not self.window.transfers.manager.busy)
        self.window.transfers.refresh()
        self.assertEqual(self.window.status.text(),'Synthetischer Download-Fehler')
        self.assertTrue(self.window.status.isVisible())

    def test_information_measurement_waits_for_layout_and_still_rejects_real_overlap(self):
        stable=dict(zeilen=[dict(name='synthetic',rechteck={},vollstaendig=True)],
            zeilen_ueberlappung=[],seitenfeld=dict(abstand_links=4))
        changing=dict(stable,zeilen_ueberlappung=[('NAS-Ordner','Windows-Ordner')])
        with patch('document_search.testlauf_surface.metadata_geometry',side_effect=[changing,stable,stable]) as measure:
            code,report=self.run_steps([dict(aktion='oberflaeche',bereich='dateiinformationen')])
        self.assertEqual(code,0,report['schritte'][0].get('fehler'))
        self.assertEqual(measure.call_count,3)
        self.assertTrue(report['schritte'][0]['messwerte']['layout_stabil'])
        with patch('document_search.testlauf_surface.metadata_geometry',return_value=changing):
            code,report=self.run_steps([dict(aktion='oberflaeche',bereich='dateiinformationen')])
        self.assertEqual(code,1)
        self.assertIn('überlappen',report['schritte'][0]['fehler']['meldung'])

    def test_confirmation_is_inspectable_without_nas_and_filter_reset_asserts_empty_chips(self):
        before=list(self.backend.calls)
        code,report=self.run_steps([dict(aktion='oberflaeche',bereich='fenster_pruefen',name='oeffnen_rueckfrage')])
        self.assertEqual(code,0,report['schritte'][0].get('fehler'))
        values=report['schritte'][0]['messwerte']
        self.assertEqual(values['weg'],'abbrechen');self.assertEqual(values['fremde_bedienelemente'],0)
        self.assertEqual(values['rueckfrage_knoepfe'],['Download and open','Show in File Station','Cancel'])
        self.assertEqual(self.backend.calls,before)
        self.window.filters.restore(ResultFilters(name_none='synthetic'))
        code,report=self.run_steps([dict(aktion='trefferfilter',abschnitt='dateityp',werte=[],zuruecksetzen=True,chips_leer=True)])
        self.assertEqual(code,0,report['schritte'][0].get('fehler'))
        self.assertEqual(report['schritte'][0]['messwerte']['chips'],[])

    def test_confirmation_is_closed_even_when_recording_its_picture_fails(self):
        def fail_picture(*args,**kwargs):raise OSError('synthetic recording failure')
        with patch('document_search.testlauf_kit_surface.KitSurfaceSteps.surface_picture',new=fail_picture):
            code,report=self.run_steps([dict(aktion='oberflaeche',bereich='fenster_pruefen',name='oeffnen_rueckfrage')])
        self.assertEqual(code,1)
        self.assertIn('synthetic recording failure',report['schritte'][0]['fehler']['meldung'])
        self.assertIsNone(self.app.activeModalWidget())


del Scenario
