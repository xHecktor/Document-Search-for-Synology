import unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch,Mock
from PySide6.QtCore import Qt,QItemSelectionModel,QPoint
from PySide6.QtWidgets import QApplication,QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox
from PySide6.QtTest import QTest
from document_search.ui.file_actions import browser_supported
from document_search.search.models import SearchHit
from document_search.drive.paths import ResolvedPath,Availability
from document_search.preview.reader import Preview
from tests import test_ui as fixture


class DownloadUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait

    def hit(self,source='universal',path='/Freigabe/Beispiel.pdf'):
        return SearchHit('Beispiel.pdf',path,'',False,'pdf',100,'1',doc_id='drive:synthetic' if source=='drive' else 'synthetic',source=source)

    def test_context_targets_order_and_no_column_menu(self):
        w=self.window
        local=ResolvedPath('C:\\Beispiel.pdf',True)
        for source,path,expected in [('universal','/Freigabe/Beispiel.pdf',['In File Station zeigen']),('universal','/home/Drive/Beispiel.pdf',['In File Station zeigen','In Synology Drive öffnen']),('drive','/shared-with-me/Beispiel.pdf',['In Synology Drive öffnen'])]:
            hit=self.hit(source,path)
            with patch.object(w.service,'browser_url',return_value='https://nas.example.invalid/?launchApp=SYNO.SDS.Drive.Application&launchParam=file_id%3Dsynthetic'):
                menu=w.result_context_menu(hit,local)
                self.wait(lambda:not w.jobs)
            texts=[a.text() for a in menu.actions() if not a.isSeparator()]
            self.assertEqual(texts[:6],['Öffnen','Im Ordner zeigen','Herunterladen','Mit OCR verarbeiten …','Kopieren','Dateiinformationen'])
            self.assertEqual([t for t in texts if t.startswith('In ')],['In File Station zeigen','In Synology Drive öffnen'])
            self.assertEqual(next(a for a in menu.actions() if a.text()=='In Synology Drive öffnen').isEnabled(),source=='drive' or path.startswith('/home/'))
            self.assertEqual(next(a for a in menu.actions() if a.text()=='In File Station zeigen').isEnabled(),source!='drive')
            self.assertNotIn('Spalten auswählen',texts)
            self.assertFalse(menu.actions()[0].font().bold())
        hit=replace(hit,name='Beispiel.docx',extension='docx')
        menu=w.result_context_menu(hit,None)
        action=next(a for a in menu.actions() if a.text()=='Im Browser anzeigen')
        self.assertFalse(action.isEnabled())
        self.assertIn('Dateityp',action.toolTip())
        self.assertFalse(browser_supported(hit))

    def test_context_menu_download_dispatches_single_and_multiple_selections(self):
        w=self.window
        first=self.hit('drive','/shared-with-me/Beispiel.pdf')
        second=replace(self.hit(),name='Zweite.pdf',share_path='/Freigabe/Zweite.pdf',doc_id='synthetic-second')
        w.model.append_rows([(first,None),(second,None)])
        w.table.setCurrentIndex(w.proxy.index(0,0))
        chosen=tuple(hit for hit,_ in w.selected_rows())
        self.assertEqual(len(chosen),1)
        with patch.object(w.transfers,'request') as request:
            menu=w.result_context_menu(chosen[0],None)
            next(action for action in menu.actions() if action.text()=='Herunterladen').trigger()
            request.assert_called_once_with(chosen)

        w.table.selectionModel().select(
            w.proxy.index(1,0),
            QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows,
        )
        chosen=tuple(hit for hit,_ in w.selected_rows())
        self.assertEqual(len(chosen),2)
        with patch.object(w.transfers,'request') as request:
            menu=w.result_context_menu(chosen[0],None)
            next(action for action in menu.actions() if action.text()=='Herunterladen').trigger()
            request.assert_called_once_with(chosen)

    def test_context_menu_mouse_click_dispatches_download(self):
        """A real Qt mouse event must dispatch the selected download action."""
        w=self.window
        hit=self.hit('drive','/shared-with-me/Beispiel.pdf')
        w.model.append_rows([(hit,None)])
        w.table.setCurrentIndex(w.proxy.index(0,0))
        selected=tuple(item for item,_ in w.selected_rows())
        self.assertEqual(len(selected),1)
        with patch.object(w.transfers,'request') as request:
            menu=w.result_context_menu(hit,None)
            action=next(a for a in menu.actions() if a.text()=='Herunterladen')
            self.assertTrue(action.isEnabled())
            try:
                menu.popup(w.table.mapToGlobal(QPoint(10,10)))
                QApplication.processEvents()
                rect=menu.actionGeometry(action)
                self.assertFalse(rect.isEmpty())
                QTest.mouseClick(menu,Qt.MouseButton.LeftButton,pos=rect.center())
                QApplication.processEvents()
                request.assert_called_once_with(selected)
            finally:
                menu.close()
                menu.deleteLater()

    def test_download_without_prompt_below_threshold_and_cached_preview(self):
        w=self.window
        path=Path(self.directory.name)/'Beispiel.pdf'
        path.write_bytes(b'fake')
        hit=self.hit()
        w.model.append_rows([(hit,None)])
        w.table.setCurrentIndex(w.proxy.index(0,0))
        route=ResolvedPath(str(path),True,Availability.CACHED)
        w.config=replace(w.config,download_destination='folder',download_directory=str(Path(self.directory.name)/'Downloads'))
        w.service.config=w.config
        with patch.object(w.files,'prepare',return_value=(route,4,False)),patch.object(w.service,'obtain_file',return_value=route),patch.object(w.files,'confirm') as confirm:
            w.download_selected()
            self.wait(lambda:not w.transfers.busy and w.files.last_download is not None)
        confirm.assert_not_called()
        saved=Path(w.config.download_directory)/hit.name
        self.assertEqual(saved.read_bytes(),b'fake')
        self.assertIn('Gespeichert in Downloads',w.status.text())
        self.assertTrue(w.files.show_folder.isVisible())

    def test_explicit_copy_request_needs_no_confirmation_and_fetches_no_original(self):
        w=self.window
        hit=self.hit()
        with patch.object(w.service,'obtain_file') as fetch,patch.object(w.files,'prepare',return_value=(None,2*1024*1024,True)),patch.object(w.files,'confirm',return_value=False) as confirm:
            w.files.act(hit)
            self.wait(lambda:not w.jobs)
        fetch.assert_not_called()
        confirm.assert_called_once()
        with patch('document_search.ui.message_dialog.MessageDialog.exec',return_value=0) as dialog:
            self.assertTrue(w.files.confirm(hit,100))
            dialog.assert_not_called()
            self.assertTrue(w.files.confirm(hit,20*1024*1024))
            dialog.assert_not_called()

    def test_doubleclick_modes_and_modifiers(self):
        w=self.window
        hit=self.hit()
        w.model.append_rows([(hit,None)])
        w.table.setCurrentIndex(w.proxy.index(0,0))
        w.preview_timer.stop()
        for mode,expected in [('open','open'),('preview','preview'),('local_browser','local_browser')]:
            w.config=replace(w.config,doubleclick_action=mode)
            with patch.object(w.files,'act') as act:
                w.activate_selected()
                act.assert_called_once_with(hit,expected)
        for modifiers,expected in [(Qt.KeyboardModifier.ShiftModifier,'browser'),(Qt.KeyboardModifier.ControlModifier,'open')]:
            with patch.object(QApplication,'keyboardModifiers',return_value=modifiers),patch.object(w.drive,'browser') as browser,patch.object(w.files,'act') as act:
                w.activate_selected()
                if expected=='browser':browser.assert_called_once_with(hit)
                else:act.assert_called_once_with(hit,'open')
        w.config=replace(w.config,doubleclick_action='download')
        with patch.object(w.results_part,'download_selected') as download:
            w.activate_selected()
            download.assert_called_once()

    def test_history_list_remove_and_explorer(self):
        service=self.service
        store=service.storage()
        target=store.fetch('drive','drive:synthetic','Beispiel.txt',4,'1',lambda p:p.write_bytes(b'test'),__import__('threading').Event())
        w=self.window
        w.show_download_history()
        dialog=w.download_history
        self.wait(lambda:not w.jobs)
        self.assertEqual(dialog.table.rowCount(),1)
        dialog.table.selectRow(0)
        with patch.object(service,'reveal_files') as reveal:
            dialog.reveal()
            self.wait(lambda:not w.jobs)
            reveal.assert_called_once_with((str(target),))
        dialog.remove()
        self.wait(lambda:not w.jobs)
        self.assertFalse(target.exists())
        self.assertEqual(dialog.table.rowCount(),0)
        dialog.close()

    def test_local_browser_uses_http_executable_and_local_uri(self):
        from document_search.drive.windows_files import open_in_browser
        target=Path(self.directory.name)/'Beispiel ä # &.pdf'
        target.write_bytes(b'fake')
        with patch('document_search.drive.windows_files.browser_executable',return_value='synthetic-browser.exe'),patch('document_search.drive.windows_files.subprocess.Popen') as popen:
            open_in_browser(target)
        command=popen.call_args.args[0]
        self.assertEqual(command[0],'synthetic-browser.exe')
        self.assertTrue(command[1].startswith('file:///'))
        self.assertIn('%20',command[1])
        self.assertIn('%23',command[1])
        self.assertNotIn('_sid',command[1])
