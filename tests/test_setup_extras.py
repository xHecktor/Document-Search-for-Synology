"""Optional setup selection and real Qt/controller flow with synthetic installers."""
import argparse
from dataclasses import replace
from itertools import combinations
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from PySide6.QtWidgets import QApplication,QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.external_tools import ToolCatalog,ToolInfo,ToolPlan,NAMES
from document_search.errors import ConfigurationError
from document_search.setup_extras import parse_selection,ORDER
from document_search.ui.setup_programs import SetupPrograms
from tests import test_ui as fixture


class SelectionTests(unittest.TestCase):
    def test_all_subsets_ordered_and_invalid_or_injected_selections_rejected(self):
        for count in range(1,len(ORDER)+1):
            for selected in combinations(ORDER,count):self.assertEqual(parse_selection(','.join(reversed(selected))),selected)
        for text in ('','libreoffice,libreoffice','unknown','libreoffice,',' libreoffice','libreoffice;synthetic-command','ocrmypdf --install'):
            with self.subTest(text=text),self.assertRaises(argparse.ArgumentTypeError):parse_selection(text)


class SetupFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    wait=fixture.UiTests.wait

    def setUp(self):
        fixture.UiTests.setUp(self)
        self.executions=[];self.fail=set();self.blocked='';self.release=threading.Event();self.started=threading.Event();self.dialog=None
        self.paths={}
        for key in ORDER:
            path=Path(self.directory.name)/(key+'.exe');path.write_bytes(b'synthetic program');self.paths[key]=str(path)
        self.reset_states()
        owner=self
        def factory(key):
            class Provider:
                def __init__(self,config):self.config=config
                def probe(self,event,**options):return owner.states[key]
                def prepare(self,event):return ToolPlan(owner.states[key],('synthetic',),self.config,'Synthetische Einrichtungsprüfung.')
                def execute(self,plan,event,progress):
                    owner.executions.append((key,plan.info.action));progress('Installiere oder aktualisiere')
                    if owner.blocked==key:
                        owner.started.set();owner.release.wait(3)
                    if key in owner.fail:raise ConfigurationError('Synthetische Rechte- oder Netzverweigerung.')
                    if key=='ocrmypdf' and plan.info.action=='uv installieren':
                        result=replace(plan.info,status='Voraussetzung uv vorhanden',action='Installieren',functional=False)
                    else:
                        field={'libreoffice':'office_executable','tesseract':'tesseract_executable','ocrmypdf':'ocr_executable','paddleocr':'paddle_runtime'}[key]
                        result=replace(plan.info,installed=True,version='5.5.3' if key=='tesseract' else '17.13.0' if key=='ocrmypdf' else '25.2.0',
                            path=owner.paths[key],status='Weitere Schritte gestoppt' if event.is_set() else 'Vorhanden',action='',
                            validated=True,functional=not event.is_set(),languages=('deu','eng') if key!='libreoffice' else (),
                            settings=((field,owner.paths[key]),))
                    owner.states[key]=result
                    return result
            return Provider
        self.window.tool_updates.catalog=ToolCatalog(lambda:self.window.config,factories={key:factory(key) for key in ORDER})
        language_choice=patch.object(self.window.tool_updates,'select_install_languages',return_value='deu+eng')
        language_choice.start();self.addCleanup(language_choice.stop)
        # These providers simulate setup only. Native OCR is exercised in the
        # integration modules, never against the synthetic executable bytes.
        proof=patch.object(self.window.tool_updates,'function_result',side_effect=lambda provider,info,event,progress:
            replace(info,functional=True,ready_languages=('deu','eng')))
        proof.start();self.addCleanup(proof.stop)

    def reset_states(self):
        self.states={key:ToolInfo(key,False,source='Isoliertes uv-Tool' if key=='ocrmypdf' else 'WinGet',status='Optional, nicht installiert',
            action='uv installieren' if key=='ocrmypdf' else 'Installieren') for key in ORDER}

    def open(self,selected):
        if self.dialog:self.dialog.stop()
        self.dialog=SetupPrograms(self.window);self.dialog.selected=set(selected)
        self.window.tool_updates.check_all()
        self.wait(lambda:not self.window.tool_updates.busy)
        return self.dialog

    def tearDown(self):
        self.release.set()
        if self.dialog and self.dialog.running:self.dialog.stop()
        self.window.tool_updates.cancel();self.wait(lambda:not self.window.tool_updates.busy)
        if self.dialog:self.dialog.stop()
        fixture.UiTests.tearDown(self)

    def test_none_each_and_all_with_explicit_dependency_and_uv_steps(self):
        for count in range(len(ORDER)+1):
            for selected in combinations(ORDER,count):
                with self.subTest(selected=selected):
                    self.executions=[];self.reset_states();dialog=self.open(selected)
                    self.assertEqual(self.executions,[])
                    with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes) as consent:
                        dialog.start();self.wait(lambda:not dialog.running and not self.window.tool_updates.busy)
                    expected=set(selected)|({'tesseract'} if 'ocrmypdf' in selected else set())
                    self.assertEqual({key for key,action in self.executions},expected)
                    if 'ocrmypdf' in selected:
                        self.assertEqual([action for key,action in self.executions if key=='ocrmypdf'],['uv installieren','Installieren'])
                        if 'tesseract' not in selected:self.assertTrue(any(call.args[1]=='Tesseract erforderlich' for call in consent.call_args_list))
                    self.assertIn('Endübersicht',dialog.summary_text)
                    self.assertTrue(self.window.search_input.isEnabled())

    def test_declined_missing_dependency_never_installs_tesseract_or_ocr(self):
        dialog=self.open(('ocrmypdf',))
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):
            dialog.start();self.wait(lambda:not dialog.running)
        self.assertEqual(self.executions,[]);self.assertIn('nicht freigegeben',dialog.summary_text)

    def test_existing_and_custom_programs_are_not_reinstalled_or_downgraded(self):
        for source in ('WinGet-Zuordnung','Manuell oder benutzerdefiniert'):
            for key in ORDER:
                self.states[key]=ToolInfo(key,True,'5.5.3' if key=='tesseract' else '17.13.0',self.paths[key],source=source,
                    status='Aktuell' if source.startswith('WinGet') else 'Update nicht prüfbar',validated=True,languages=('deu','eng'))
            dialog=self.open(ORDER)
            with patch.object(QMessageBox,'question',side_effect=AssertionError('Unwanted installation')):
                dialog.start();self.wait(lambda:not dialog.running)
            self.assertEqual(self.executions,[]);self.assertIn('Bereits vorhanden',dialog.summary_text)

    def test_missing_winget_offline_or_unreadable_source_leave_core_and_data_usable(self):
        sentinel=Path(self.directory.name)/'synthetische-benutzerdaten.txt';sentinel.write_bytes(b'keep')
        for key in ORDER:self.states[key]=replace(self.states[key],action='',status='Update nicht prüfbar',message='WinGet, Quelle oder Internet nicht verfügbar.')
        dialog=self.open(ORDER)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            dialog.start();self.wait(lambda:not dialog.running)
        self.assertEqual(self.executions,[]);self.assertIn('Offen:',dialog.summary_text)
        self.assertEqual(sentinel.read_bytes(),b'keep');self.assertTrue(self.window.search_input.isEnabled())

    def test_failed_optional_install_does_not_stop_other_selected_tools(self):
        self.fail={'libreoffice'};dialog=self.open(ORDER)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            dialog.start();self.wait(lambda:not dialog.running and not self.window.tool_updates.busy)
        self.assertTrue(dialog.outcomes['libreoffice'].startswith('Offen:'))
        self.assertTrue(dialog.outcomes['tesseract'].startswith('Eingerichtet:'))
        self.assertTrue(dialog.outcomes['ocrmypdf'].startswith('Eingerichtet:'))
        self.assertTrue(self.window.search_input.isEnabled())

    def test_declined_single_install_never_reports_it_as_installed(self):
        dialog=self.open(('libreoffice',))
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.No):
            dialog.start();self.wait(lambda:not dialog.running and not self.window.tool_updates.busy)
        self.assertEqual(self.executions,[]);self.assertIn('Nicht gestartet',dialog.outcomes['libreoffice'])
        self.assertNotIn('Eingerichtet',dialog.outcomes['libreoffice'])

    def test_stop_keeps_started_foreign_job_owned_and_starts_no_more_tools(self):
        self.blocked='libreoffice';dialog=self.open(ORDER)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            dialog.start();self.wait(self.started.is_set);dialog.stop()
        self.assertTrue(self.window.tool_updates.busy);self.assertFalse(dialog.running)
        self.assertEqual([key for key,action in self.executions],['libreoffice'])
        self.assertTrue(self.window.search_input.isEnabled())
        self.release.set();self.wait(lambda:not self.window.tool_updates.busy)
        self.assertEqual([key for key,action in self.executions],['libreoffice'])
        self.assertIn('Offen:',dialog.summary_text)

    def test_timer_does_not_advance_during_nested_confirmation_event_loop(self):
        dialog=self.open(('libreoffice','tesseract'))
        observed=[]
        def confirm(*args,**options):
            before=dialog.current;dialog.tick();observed.append((before,dialog.current))
            self.app.processEvents();return QMessageBox.StandardButton.Yes
        with patch.object(QMessageBox,'question',side_effect=confirm):
            dialog.start();self.wait(lambda:not dialog.running and not self.window.tool_updates.busy)
        self.assertTrue(observed);self.assertTrue(all(before==after for before,after in observed))
        self.assertEqual([key for key,action in self.executions],['libreoffice','tesseract'])

    def test_completed_setup_refreshes_untouched_settings_without_losing_other_draft_edits(self):
        from document_search.ui.dialogs import SettingsDialog
        w=self.window;settings=SettingsDialog(w.config,w);w.settings_dialog=settings
        settings.ocr_executable.setText('synthetic-manual-draft')
        dialog=self.open(('libreoffice',))
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            dialog.start();self.wait(lambda:not dialog.running and not w.tool_updates.busy)
        self.assertEqual(settings.office.text(),self.paths['libreoffice'])
        self.assertEqual(settings.config.office_executable,self.paths['libreoffice'])
        self.assertEqual(settings.ocr_executable.text(),'synthetic-manual-draft')
        self.assertEqual(settings.changed_notice.text(),'Ungespeicherte Änderungen')
        self.assertEqual(settings.collect().ocr_executable,'synthetic-manual-draft')
        w.settings_dialog=None;settings.close()

    def test_completed_setup_does_not_replace_a_user_edited_program_path(self):
        from document_search.ui.dialogs import SettingsDialog
        w=self.window;settings=SettingsDialog(w.config,w);w.settings_dialog=settings
        self.blocked='libreoffice';dialog=self.open(('libreoffice',))
        with patch.object(QMessageBox,'question',return_value=QMessageBox.StandardButton.Yes):
            dialog.start();self.wait(self.started.is_set)
            settings.office.setText('synthetic-new-draft');self.release.set()
            self.wait(lambda:not dialog.running and not w.tool_updates.busy)
        self.assertEqual(settings.office.text(),'synthetic-new-draft')
        self.assertEqual(w.config.office_executable,self.paths['libreoffice'])
        w.settings_dialog=None;settings.close()
