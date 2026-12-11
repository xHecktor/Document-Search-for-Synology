"""Behavioral acceptance for the revised windows, using synthetic data only."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from PySide6.QtCore import QSettings,Qt
from PySide6.QtWidgets import QApplication,QPushButton,QMessageBox
from document_search.ui.message_dialog import MessageBox as QMessageBox
from document_search.config.settings import Config
from document_search.ui.dialogs import SettingsDialog
from document_search.search.expansion import DEFAULT_GROUPS
from document_search.ui.pdf_audit_dialog import PdfAuditDialog
from document_search.ui.pdf_audit_marks import FILE_COLUMN,MARK_COLUMN,FOLDER_COLUMN,STATUS_COLUMN,OCR_PAGES_COLUMN,PROTECTION_COLUMN
from document_search.ui.ocr_models_dialog import OcrModelsDialog
from document_search.ocr.model_inventory import ModelLanguage
from tests.main_parts_fixture import composition


class WindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def settings(self):
        window=composition(self);dialog=SettingsDialog(window.config,window)
        self.addCleanup(dialog.close);dialog.show();self.app.processEvents();return window,dialog
    def test_settings_pages_do_not_create_changes_and_reverting_clears_notice(self):
        window,dialog=self.settings()
        for index in range(dialog.tabs.count()):
            dialog.tabs.setCurrentIndex(index);self.app.processEvents()
            self.assertEqual(dialog.changed_notice.text(),'Keine ungespeicherten Änderungen.')
            self.assertFalse(dialog.save_button.isEnabled())
        original=dialog.history_limit.value();dialog.history_limit.setValue(original+1)
        self.assertTrue(dialog.save_button.isEnabled());self.assertEqual(dialog.changed_notice.text(),'Ungespeicherte Änderungen')
        dialog.history_limit.setValue(original);self.assertFalse(dialog.save_button.isEnabled());self.assertEqual(dialog.changed_notice.text(),'Keine ungespeicherten Änderungen.')
    def test_diagnosis_has_three_sections_and_connection_session_labels(self):
        from document_search.ui.kit import Section
        window,dialog=self.settings();dialog.tabs.set_page('diagnosis');self.app.processEvents()
        page=dialog.tabs.widget(dialog.tabs.currentIndex()).widget()
        titles=[section.title_label.text() for section in page.findChildren(Section) if section.parentWidget() is page]
        self.assertEqual(titles,['Zustand','Protokolle','Entwicklung'])
        self.assertEqual(dialog.keep_connection.text(),'Sitzungen während der Nutzung offen halten')
        self.assertEqual(dialog.logout_on_exit.text(),'Beim Beenden von allen NAS abmelden')
    def test_audit_default_chips_actual_columns_modes_and_ghostscript(self):
        with tempfile.TemporaryDirectory() as folder:
            dialog=PdfAuditDialog(Path(folder)/'audit.sqlite',QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat),config=Config(ocr_pdfa=True))
            self.addCleanup(dialog.close)
            self.assertEqual([MARK_COLUMN,FILE_COLUMN,FOLDER_COLUMN,STATUS_COLUMN,OCR_PAGES_COLUMN,PROTECTION_COLUMN],list(range(6)))
            self.assertEqual(dialog.model.headers[:6],['Markierung','Datei','Ordner','Ergebnis','Seiten für OCR','Schutz'])
            self.assertEqual(len(dialog.filters.chips),2);self.assertEqual(dialog.proxy.status,'needs_text')
            self.assertFalse(hasattr(dialog,'status_filter'));self.assertFalse(hasattr(dialog,'ocr_selection'));self.assertFalse(hasattr(dialog,'details'))
            self.assertEqual([dialog.ocr_mode.itemData(i) for i in range(dialog.ocr_mode.count())],['auto','redo'])
            self.assertFalse(dialog.ocr_pdfa.isEnabled());self.assertFalse(dialog.ocr_pdfa.isChecked());self.assertTrue(dialog.config.ocr_pdfa)
            self.assertEqual(dialog.ocr_route.count(),2)
    def test_text_layer_mode_migration_roundtrip_preserves_other_values(self):
        for old,new in [('auto','auto'),('missing','auto'),('mixed','auto'),('redo','redo')]:
            raw=Config().to_settings();raw.update(ocr_default_mode=old,ocr_deskew=False)
            config=Config.from_settings(raw)
            self.assertEqual(config.ocr_default_mode,new);self.assertFalse(config.ocr_deskew)
            self.assertEqual(Config.from_settings(config.to_settings()),config)
    def test_models_auto_proof_only_chosen_languages_and_paddle_columns(self):
        window=composition(self)
        rows=tuple(ModelLanguage(code,name,True,True,False,False) for code,name in [('deu','Deutsch'),('eng','Englisch'),('fra','Französisch')])
        with patch.object(window.tool_updates,'inventory_models',side_effect=lambda key,callback:(callback(rows),None)[1]),patch.object(window.tool_updates,'check_languages') as proof:
            dialog=OcrModelsDialog(window,'tesseract');self.addCleanup(dialog.close);dialog.finish_contents();dialog.show();self.app.processEvents()
            proof.assert_called_once_with('tesseract',['deu','eng'])
            dialog.refresh();self.app.processEvents();self.assertEqual(proof.call_count,1)
            self.assertFalse(hasattr(dialog,'reload'));self.assertFalse(hasattr(dialog,'check'))
            self.assertEqual(dialog.model.columnCount(),3)
            dialog.set_engine('paddleocr')
            labels=[dialog.model.headerData(i,Qt.Orientation.Horizontal,Qt.ItemDataRole.DisplayRole) for i in range(4)]
            self.assertEqual(labels,['Name','Enthaltene Sprachen','Zustand','Aktion'])
    def test_known_offline_blocks_search_and_running_request_is_cancelled(self):
        window=composition(self)
        with patch.object(window.service,'search') as search:
            window.set_connection_status('DSM nicht erreichbar: synthetischer Netzfehler')
            window.start_search();search.assert_not_called()
            self.assertTrue(window.reconnect_button.isVisible());self.assertIn('Netzfehler',window.empty_notice.text())
        window.search_flow_part.search_progress.loading=True
        with patch.object(window.search_flow_part,'cancel_search') as cancel:
            window.set_connection_status('DSM nicht erreichbar: synthetische Unterbrechung')
            cancel.assert_called_once()
        self.assertNotEqual(window.search_button.text(),'Abbrechen')

    def test_history_caption_time_and_saved_menu_have_five_recent_queries(self):
        from document_search.ui.history_presentation import unique_entries
        from document_search.search.nas_query import NasQuery
        from document_search.search.result_filters import ResultFilters
        window=composition(self)
        for i in range(7):window.search_history.add_query(NasQuery(text='Anfrage '+str(i)),ResultFilters())
        entries=window.search_history.entries();duplicate=dict(entries[0],last_used_at='2099-01-01T12:00:00+00:00')
        self.assertEqual(len(unique_entries([*entries,duplicate])),7)
        self.assertIs(unique_entries([*entries,duplicate])[0],duplicate)
        window.saved_store.save_query('Gespeichert',NasQuery(text='Archiv'),ResultFilters())
        window.fill_saved_menu();labels=[action.text() for action in window.saved_menu.actions()]
        self.assertEqual(labels[0],'Gespeichert');self.assertNotIn('Zuletzt gesucht',labels);self.assertIn('Verlauf …',labels)
        self.assertEqual(len([value for value in labels if value.startswith('Anfrage ')]),0)
        self.assertEqual(labels[-1],'Verlauf …')
        window.completer.update([('Anfrage 6','Verlauf',{'history':entries[0]})])
        item=window.completer.items.item(0)
        self.assertEqual(item.text(),'Anfrage 6');self.assertTrue(item.data(int(Qt.ItemDataRole.UserRole)+2))

    def test_capture_guard_rejects_wide_buttons_orphan_labels_and_clipped_headers(self):
        import sys
        from PySide6.QtWidgets import QWidget,QVBoxLayout,QLabel,QLineEdit
        from document_search.ui.kit import Form
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
        from layout_capture_guard import verify_layout
        window=QWidget();layout=QVBoxLayout(window);button=QPushButton('Zu breit');layout.addWidget(button)
        self.addCleanup(window.close);window.resize(600,300);window.show();self.app.processEvents()
        with self.assertRaisesRegex(AssertionError,'Knopf'):verify_layout(window)
        layout.removeWidget(button);button.hide()
        form=Form();layout.addWidget(form);field=QLineEdit();form.add_row('Testfeld',field);self.app.processEvents()
        field.hide();form.row_of(field).label.show()
        with self.assertRaisesRegex(AssertionError,'Beschriftung'):verify_layout(window)
        # Restore the actual field before Qt delivers deferred form events.
        field.show();self.app.processEvents()
        from types import SimpleNamespace
        from PySide6.QtWidgets import QTableWidget,QHeaderView
        form.row_of(field).label.hide();field.hide()
        table=QTableWidget(0,1);table.setHorizontalHeaderLabels(['Synthetischer Spaltenkopf']);layout.addWidget(table)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed);table.setColumnWidth(0,30)
        other=QTableWidget();other.hide();self.addCleanup(other.close)
        audit=SimpleNamespace(table=table,exchange=SimpleNamespace(table=other),audit_columns=SimpleNamespace(minimum=lambda _:150))
        self.app.processEvents()
        with self.assertRaisesRegex(AssertionError,'Spaltenkopf'):verify_layout(window,audit=audit)

    def test_language_inventory_rebuilds_keep_selection_and_native_brush_values(self):
        from PySide6.QtGui import QBrush
        from document_search.ui.ocr_languages import OcrLanguages
        from document_search.external_tools import ToolInfo
        from document_search.ui.theme import color
        picker=OcrLanguages('deu+eng+custom',engine='tesseract');self.addCleanup(picker.close)
        picker.show()
        for number in range(100):
            ready=bool(number%2)
            info=ToolInfo('tesseract',True,functional=ready,languages=('deu','eng'),ready_languages=('deu','eng') if ready else ())
            picker.set_engine('tesseract',{'tesseract':info})
            item=next(picker.list.item(i) for i in range(picker.list.count()) if picker.list.item(i).data(Qt.ItemDataRole.UserRole)=='deu')
            self.assertIsInstance(item.foreground(),QBrush)
            if not ready:self.assertEqual(item.foreground().color(),color(picker,'neutral'))
            self.assertEqual(picker.text(),'deu+eng+custom')
            if number%10==0:self.app.processEvents()
    def test_closing_main_does_not_rebuild_language_widgets_from_tool_updates(self):
        window,dialog=self.settings()
        with patch.object(dialog.ocr_languages,'set_engine') as refresh:
            window.closing=True
            try:window.tool_updates.changed.emit();refresh.assert_not_called()
            finally:window.closing=False
