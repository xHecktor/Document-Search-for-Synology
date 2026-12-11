"""Ghostscript detection/proof and the actual isolated OCR environment."""
from dataclasses import replace
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch

from document_search.config.settings import Config
from document_search.errors import ConfigurationError
from document_search.ghostscript_tool import GhostscriptProvider
from document_search.tool_proofs import ProofStore
from tests.test_pdf_viewer import pages_pdf


class GhostscriptTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.program=self.root/'synthetic-gs.exe';self.program.write_bytes(b'synthetic program')
        self.config=Config(ghostscript_executable=str(self.program))
        self.event=threading.Event();self.commands=[]

    def runner(self,command,event,**options):
        self.commands.append(tuple(command))
        if '--version' in command:return 0,'10.05.1\n'
        output=next(part.split('=',1)[1] for part in command if part.startswith('-sOutputFile='))
        Path(output).write_bytes(pages_pdf([['SDS 4826']]))
        return 0,''

    def test_detection_and_real_fixture_output_are_separate_proofs(self):
        finder=Mock(return_value=str(self.program))
        provider=GhostscriptProvider(self.config,runner=self.runner,finder=finder,latest=lambda event:{'version':'10.05.1'})
        info=provider.probe(self.event)
        self.assertEqual(info.version,'10.05.1');self.assertTrue(info.validated)
        self.assertFalse(info.functional)
        finder.assert_called_once_with('gswin64c',str(self.program))
        provider.self_test(info.path,self.event)
        self.assertEqual(len(self.commands),3)
        with self.assertRaises(ConfigurationError):provider.prepare(self.event)
        self.assertFalse(any('winget' in command for command in self.commands))

    def test_missing_or_broken_program_has_no_successful_proof(self):
        info=GhostscriptProvider(self.config,finder=Mock(return_value=None)).probe(self.event)
        self.assertFalse(info.installed);self.assertFalse(info.functional)
        provider=GhostscriptProvider(self.config,finder=Mock(return_value=str(self.program)),runner=lambda *args,**kwargs:(1,''))
        self.assertEqual(provider.probe(self.event).status,'Fehler')
        with self.assertRaises(ConfigurationError):provider.self_test(str(self.program),self.event)

    def test_ocr_language_changes_do_not_invalidate_ghostscript_binary_proof(self):
        provider=GhostscriptProvider(self.config,runner=self.runner,finder=Mock(return_value=str(self.program)),latest=lambda event:{'version':'10.05.1'})
        info=replace(provider.probe(self.event),functional=True)
        proofs=ProofStore(self.root/'proofs.json');proofs.remember(info,self.config)
        self.assertTrue(proofs.proven(info,replace(self.config,ocr_languages='fra')).functional)
        self.program.write_bytes(b'changed program contents')
        self.assertIsNone(proofs.proven(info,self.config))
        self.assertEqual(Config.from_settings(self.config.to_settings()),self.config)

    def test_isolated_worker_receives_explicit_ghostscript_directory(self):
        from document_search.ocr.worker import run_job
        job=self.root/'job.json';result=self.root/'result.json'
        job.write_text(json.dumps(dict(command=['synthetic-ocr'],directory=str(self.root),
            tesseract='',tessdata='',ghostscript=str(self.program),engine_environment={})), encoding='utf-8')
        with patch('document_search.ocr.worker.limit_memory',return_value=True), \
                patch('document_search.ocr.worker.subprocess.run',return_value=Mock(returncode=0)) as run:
            self.assertEqual(run_job(job,result),0)
        self.assertEqual(json.loads(result.read_text(encoding='utf-8')),{'code':0})
        self.assertEqual(run.call_args.kwargs['env']['PATH'].split(os.pathsep)[0],str(self.program.parent))

    def test_registered_ghostscript_bin_is_a_detection_candidate(self):
        from document_search.tool_registry import tool_candidates
        with patch('document_search.tool_registry.installed_programs',return_value=({'DisplayName':'GPL Ghostscript',
                'InstallLocation':str(self.root)},)):
            self.assertIn(self.root/'bin'/'gswin64c.exe',list(tool_candidates('gswin64c')))


from tests import test_ui as fixture


class ProgramSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=fixture.QApplication.instance() or fixture.QApplication([])
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait

    def settings(self):
        from document_search.ui.dialogs import SettingsDialog
        dialog=SettingsDialog(self.window.config,self.window)
        self.window.settings_dialog=dialog
        dialog.tabs.set_page('programs');dialog.show();self.app.processEvents()
        self.addCleanup(dialog.close)
        return dialog

    def test_program_list_has_only_four_columns_and_no_row_check_buttons(self):
        from PySide6.QtWidgets import QPushButton
        dialog=self.settings();table=dialog.extra_components.table
        self.assertEqual(table.columnCount(),4)
        self.assertEqual([table.horizontalHeaderItem(i).text() for i in range(4)],
                         ['Programm','Installiert','Verfügbar','Status'])
        self.assertEqual(table.findChildren(QPushButton),[])
        self.assertEqual(dialog.extra_components.keys,['group:Programme','synology','libreoffice','tesseract','ocrmypdf','paddleocr','ghostscript','abbyy','group:Wörterbücher','dictionary','office-dictionaries','hunspell','wordlists'])
        from document_search.ui.kit import STATE_ROLE
        self.assertTrue(table.item(1,3).data(STATE_ROLE))
        self.assertFalse(table.item(1,3).text().startswith('● '))

    def test_distinct_abbyy_paths_and_reserve_have_one_visible_settings_home(self):
        from document_search.external_tools import ToolInfo
        self.window.tool_updates.states['abbyy']=ToolInfo('abbyy',True,'14.7.272',
            'C:/Synthetisch/FineReader.exe',status='Bereit',validated=True,
            checks=(('FineReader-Programmpfad','C:/Synthetisch/FineReader.exe'),
                    ('Hot-Folder-Programmpfad','C:/Synthetisch/HotFolder.exe')))
        with patch.object(self.window.tool_updates,'check'):dialog=self.settings()
        view=dialog.extra_components
        view.table.setCurrentCell(view.keys.index('abbyy'),0);self.app.processEvents()
        fields=dialog.program_settings.views
        self.assertEqual(fields['abbyy_executable'].text(),'C:/Synthetisch/FineReader.exe')
        self.assertEqual(fields['abbyy_hotfolder_executable'].text(),'C:/Synthetisch/HotFolder.exe')
        self.assertTrue(fields['abbyy_hotfolder_executable'].isVisible())
        self.assertFalse(dialog.abbyy_page_reserve.isVisible())
        self.assertFalse(dialog.abbyy_executable.isVisible())
        self.assertEqual(dialog.collect(),self.window.config)
        dialog.tabs.set_page('processing')
        self.app.processEvents()
        self.assertTrue(dialog.abbyy_page_reserve.isVisible())
        self.assertFalse(dialog.program_paths.isVisible())

    def test_automatic_model_path_is_visible_and_a_changed_path_remains_a_draft(self):
        from document_search.external_tools import ToolInfo
        from PySide6.QtWidgets import QFileDialog
        self.window.tool_updates.states['tesseract']=ToolInfo('tesseract',True,'5.5.3',
            'C:/Synthetisch/tesseract.exe',functional=True,checks=(('Modellordner','C:/Synthetisch/Modelle'),))
        dialog=self.settings();view=dialog.extra_components
        view.table.setCurrentCell(view.keys.index('tesseract'),0);self.app.processEvents()
        form=dialog.program_settings
        self.assertEqual(form.views['ocr_tessdata'].text(),'C:/Synthetisch/Modelle')
        self.assertEqual(form.mode_labels['ocr_tessdata'].text(),'Automatisch')
        with patch.object(QFileDialog,'getExistingDirectory',return_value='C:/Synthetisch/Eigene Modelle'), \
                patch.object(self.window.tool_updates,'check_function') as check:
            form.controls['ocr_tessdata'][0].click()
            self.assertEqual(check.call_args.args[0],'tesseract')
            self.assertEqual(check.call_args.args[1].ocr_tessdata,'C:/Synthetisch/Eigene Modelle')
        self.assertEqual(dialog.collect().ocr_tessdata,'C:/Synthetisch/Eigene Modelle')
        self.assertEqual(self.window.config.ocr_tessdata,'')
        self.assertEqual(dialog.changed_notice.text(),'Ungespeicherte Änderungen')

    def test_install_action_keeps_the_same_window_and_calls_the_shared_controller(self):
        from document_search.external_tools import ToolInfo
        self.window.tool_updates.states['tesseract']=ToolInfo('tesseract',False,status='Fehlt',action='Installieren')
        dialog=self.settings();view=dialog.extra_components
        view.table.setCurrentCell(view.keys.index('tesseract'),0);self.app.processEvents()
        with patch.object(self.window.tool_updates,'request') as request:
            view.primary_action.click();request.assert_called_once_with('tesseract')
        self.assertTrue(dialog.isVisible());self.assertIs(self.window.settings_dialog,dialog)
        self.assertEqual(self.transport.requests,[])
