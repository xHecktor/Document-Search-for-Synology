import json
import threading
import unittest
from dataclasses import replace
from unittest.mock import patch

from PySide6.QtCore import Qt, QPoint
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialogButtonBox, QHeaderView, QToolButton
from PySide6.QtTest import QTest

from document_search.drive.api import FILES_API, LABELS_API, DriveResult, to_hit
from document_search.search.nas_query import NasQuery
from document_search.errors import ApiError
from document_search.ui.criteria_dialog import CriteriaDialog
from document_search.ui.dialog_kit import StandardButtons
from tests import test_drive_service as service_fixture
Backend = service_fixture.Backend
from tests.test_drive_api import item
from tests import test_ui as fixture


class LabelBackend(Backend):
    def post(self, values):
        if values['api'] == LABELS_API:
            self.calls.append(values.copy())
            return dict(success=True, data=dict(items=[dict(label_id=k, name=k, color='#ff0000') for k in ('a', 'b')]))
        if values['api'] == FILES_API:
            self.calls.append(values.copy())
            labels = json.loads(values['labels'])
            ids = (1, 2) if labels == ['a'] else (2, 3) if labels == ['b'] else (1, 2, 3)
            return dict(success=True, data=dict(items=[item(i) for i in ids]))
        return super().post(values)


class LabelSemanticsTests(unittest.TestCase):
    def setUp(self):
        service_fixture.DriveServiceTests.setUp(self)
        backend = LabelBackend()
        self.backend.post = backend.post
        self.backend = backend

    tearDown = service_fixture.DriveServiceTests.tearDown

    def test_empty_word_and_any_saved_scope_omit_keyword_and_location(self):
        for where in ('everywhere', 'shared', 'mydrive', 'folder'):
            _, result, _ = self.service.drive_search(NasQuery(labels=('a',), where=where), self.event)
            self.assertTrue(result.complete)
        for call in self.backend.calls:
            if call['api'] == FILES_API:
                self.assertNotIn('keyword', call)
                self.assertNotIn('location', call)

    def test_labels_do_not_silently_ignore_unsupported_metadata(self):
        for field in ('SYNOMDAuthors', 'SYNOMDDescription'):
            query = NasQuery(labels=('a',), extra_criteria=(dict(field=field, operator='contains', value='synthetisch', end=''),))
            _, result, _ = self.service.drive_search(query, self.event)
            self.assertFalse(result.complete)
            self.assertFalse(result.hits)
            self.assertIn('gibt es in Drive nicht', result.reason)
        self.assertFalse(any(call['api'] == FILES_API for call in self.backend.calls))

    def test_or_union_and_and_id_intersection_and_incomplete_operand(self):
        for mode, expected in (('any', {'drive:1','drive:2','drive:3'}), ('all', {'drive:2'})):
            self.backend.calls.clear()
            _, result, _ = self.service.drive_search(NasQuery(labels=('a','b'), label_match=mode), self.event)
            self.assertEqual({h.doc_id for h in result.hits}, expected)
            self.assertTrue(result.complete)
            searches = [c for c in self.backend.calls if c['api'] == FILES_API]
            self.assertEqual(len(searches), 1 if mode == 'any' else 2)
        results = [DriveResult((to_hit(item(1)), to_hit(item(2))), False, 'Zeitüberschreitung'), DriveResult((to_hit(item(2)),))]
        with patch('document_search.drive.api.DriveApi.search_pages', side_effect=results):
            _, result, _ = self.service.drive_search(NasQuery(labels=('a','b'), label_match='all'), self.event)
        self.assertEqual([h.doc_id for h in result.hits], ['drive:2'])
        self.assertFalse(result.complete)
        self.assertIn('Zeitüberschreitung', result.reason)

    def test_legacy_label_scope_also_filters_streamed_progress(self):
        original=self.backend.post
        def post(values):
            if values['api']!=FILES_API: return original(values)
            self.backend.calls.append(values.copy())
            return dict(success=True,data=dict(items=[item(1),dict(item(2),display_path='/mydrive/Beispiel.pdf')]))
        self.backend.post=post
        progress=[]
        _,result,_=self.service.drive_search(NasQuery(labels=('a',),where='shared'),self.event,progress=lambda hits:progress.extend(hits))
        self.assertEqual([hit.doc_id for hit in result.hits],['drive:1'])
        self.assertEqual([hit.doc_id for hit in progress],['drive:1'])


class NacharbeitUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    setUp = fixture.UiTests.setUp
    tearDown = fixture.UiTests.tearDown
    wait = fixture.UiTests.wait

    def test_sources_in_sentence_and_no_separate_where_or_label_button(self):
        w = self.window
        w.search_input.setText('Reise')
        self.assertIn('in deinen Dateien (Universal Search) und in ‚Für mich freigegeben‘ (Synology Drive)', w.search_bar.sentence)
        w.config = replace(w.config, include_drive_shared=False)
        w.prepare_query()
        self.assertNotIn("Synology Drive",w.search_bar.sentence)
        w.config = replace(w.config, include_drive_shared=True)
        w.drive.available = False
        w.prepare_query()
        self.assertNotIn('Synology Drive', w.search_bar.sentence)
        w.drive.available = None
        w.nas_filters.add(dict(field='SYNOMDAuthors', operator='contains', value='synthetisch', end=''))
        self.assertIn('‚Für mich freigegeben‘ ausgelassen: Autor gibt es in Drive nicht', w.search_bar.sentence)
        w.nas_filters.restore(NasQuery(labels=('a',)))
        self.assertIn('nur in Synology Drive, weil es Kennzeichnungen nur dort gibt', w.search_bar.sentence)
        self.assertIsNone(w.findChild(QToolButton, 'whereChip'))
        self.assertFalse(any(b.text() == 'Kennzeichnung ▾' for b in w.findChildren(QToolButton)))
        picker = w.chip_bar.field_menu
        picker.search.setText('label')
        self.assertTrue(any(button.field == 'labels' for button in picker.options))

    def test_label_picker_normal_color_and_chip_edit_remove_and_saved_roundtrip(self):
        w = self.window
        rows = tuple(dict(label_id=k, name='Label '+k, color='#ff0000') for k in ('a','b'))
        with patch.object(self.service, 'drive_labels', return_value=rows):
            w.drive.choose_labels()
            self.wait(lambda: w.drive.label_dialog.label_list.count() == 2)
        dialog = w.drive.label_dialog
        for i in range(2):
            item_ = dialog.label_list.item(i)
            self.assertEqual(item_.foreground().style(), Qt.BrushStyle.NoBrush)
            self.assertFalse(item_.icon().isNull())
            item_.setCheckState(Qt.CheckState.Checked)
        dialog.label_match.setCurrentIndex(dialog.label_match.findData('all'))
        dialog.findChild(StandardButtons).button(QDialogButtonBox.StandardButton.Ok).click()
        query = w.prepared_query()
        self.assertEqual((query.labels, query.label_match), (('a','b'), 'all'))
        self.assertEqual(NasQuery.from_dict(query.to_dict()), query)
        chip = next(c for c in w.chip_bar.chips if c.item.key == 'labels')
        self.assertIn('Kennzeichnung: Label a und Label b (nur Drive)', chip.label.text())
        chip.remove.click()
        self.assertFalse(w.prepared_query().labels)
        w.nas_filters.restore(NasQuery(labels=("a",),where="mydrive"))
        w.nas_filters.remove_key("labels")
        self.assertEqual(w.prepared_query().where,"ordinary")

    def test_highlight_120_retains_snippets_and_disables_navigation(self):
        w = self.window
        hit = __import__('document_search.search.models', fromlist=['SearchHit']).SearchHit('Beispiel.pdf', '/home/Drive/Beispiel.pdf', '/volume1/home/Drive/Beispiel.pdf', False, doc_id='synthetic', snippets=('Auszug eins', 'Auszug zwei'))
        w.model.append_rows([(hit, None)])
        w.table.setCurrentIndex(w.proxy.index(0, 0))
        w.preview_button.setChecked(True)
        w.preview_timer.stop()
        w.preview.show_details(hit, None, 'Auszug')
        with patch.object(self.service, 'highlight', side_effect=ApiError(120)):
            w.start_highlight()
            self.wait(lambda: w.highlight_id is None)
        self.assertIn('Auszug eins', w.preview.snippet.toPlainText())
        for b in (w.preview.snippet_previous, w.preview.snippet_next):
            self.assertFalse(b.isEnabled())
            self.assertEqual(b.toolTip(), 'Genaue Fundstellen liefert DSM für diese Sitzung nicht')
        self.assertNotIn('DSM-Suchanfrage fehlgeschlagen', w.preview.snippet_counter.text())

    def test_persistent_tools_menu_contains_hidden_actions_at_narrow_width(self):
        pane = self.window.preview
        self.window.preview_button.setChecked(True)
        self.window.right_splitter.setSizes([1000, 240])
        self.app.processEvents()
        from document_search.preview.reader import Preview
        from document_search.self_test import portable_pdf
        pane.show_preview(Preview('pdf',portable_pdf()),'Synthetic.pdf')
        pane.populate_tools()
        self.assertTrue(pane.tool_menu_button.isEnabled())
        self.assertTrue(pane.tool_menu_button.isVisible())
        from PySide6.QtWidgets import QLabel
        hidden = [(pane.toolbar.widgetForAction(a).text() if isinstance(pane.toolbar.widgetForAction(a), QLabel) else a.text()) for a in pane.toolbar.actions() if a.isVisible() and pane.toolbar.widgetForAction(a) and not pane.toolbar.widgetForAction(a).isVisible() and not a.isSeparator()]
        actions = [a.text() for a in pane.tool_menu_button.menu().actions()]
        self.assertEqual(actions[:2],['Dateiinformationen anzeigen','Vorschau im eigenen Fenster'])
        self.assertIn('Werkzeugleiste',actions)
        self.assertNotIn('Öffnen',actions)
        self.assertTrue(pane.tools.hand_button.isVisible())
        self.assertTrue(pane.tools.text_button.isVisible())
        self.assertTrue(pane.rect().contains(pane.tool_menu_button.geometry()))

    def test_table_interactive_path_and_restores_other_widths(self):
        w = self.window
        h = w.table.horizontalHeader()
        self.assertEqual(h.sectionResizeMode(2), QHeaderView.ResizeMode.Interactive)
        for col in (0,1,3,4):
            self.assertEqual(h.sectionResizeMode(col), QHeaderView.ResizeMode.Interactive)
        w.model.append_rows([(to_hit(item(1)),None)])
        w.proxy.set_sections(True,{"drive":"1 geladen"})
        self.assertEqual(w.table.columnSpan(0,0),w.proxy.columnCount())
        w.table.setColumnWidth(0, 301)
        w.close()
        self.wait(lambda: w.closing)
        self.assertTrue(w.layout_settings.value('columns'))
        from document_search.ui.main_window import MainWindow
        self.window = MainWindow(self.config, w.settings_store, service=self.service)
        self.window.show()
        self.assertEqual(self.window.table.columnWidth(0), 301)

    def test_explicit_saved_source_and_folder_filters_keep_their_meaning(self):
        from document_search.search.result_filters import ResultFilters
        w=self.window
        for where in ('everywhere','ordinary','shared','mydrive','folder'):
            query=NasQuery(text='Beispiel',where=where)
            w.load_saved_search(dict(schema=2,nas_query=query.to_dict(),result_filters=ResultFilters(share_prefix='/home/Drive').to_dict()))
            self.assertEqual(w.prepared_query().where,where)
            self.assertEqual(w.filters.values().share_prefix,'/home/Drive')

    def test_source_sentence_handles_unfinished_search_text_without_qt_errors(self):
        import sys
        errors=[]
        with patch.object(sys,'excepthook',side_effect=lambda *args:errors.append(args)):
            for text in ('(', 'Reise OR', '"offene Phrase'):
                self.window.search_input.setText(text)
                self.app.processEvents()
                self.assertIn('Universal Search',self.window.drive.source_note(NasQuery(text=text)))
        self.assertFalse(errors)
