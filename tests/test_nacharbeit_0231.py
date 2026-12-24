"""Regression of the concrete 0.23.1 interaction and request defects."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

from PySide6.QtCore import Qt, QPoint, QRect, QObject, QEvent
from PySide6.QtGui import QFont
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QWidget, QMenu
from document_search.config.settings import Config, SettingsStore
from document_search.drive.browser import file_station_url
from document_search.drive.explorer import reveal_files
from document_search.drive.query import Translation, execute
from document_search.drive.api import DriveResult
from document_search.search.models import SearchHit
from document_search.search.nas_query import NasQuery
from document_search.search.result_filters import ResultFilters
from document_search.ui.main_window import MainWindow
from document_search.ui.nas_query_dialog import NasQueryDialog
from document_search.ui.filter_picker import FilterPicker, GROUPS
from document_search.ui.label_selection import LabelSelection
from document_search.ui.icons import result_icon_spec
from tests import test_ui as fixture


SCREEN_PROBE = r"""
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QDeadlineTimer, QPoint, Qt
from PySide6.QtTest import QTest
from pathlib import Path
from shiboken6 import delete
from document_search.config.settings import Config, SettingsStore
from document_search.ui.main_window import MainWindow
app=QApplication([])
assert len(app.screens()) == 2
# The parent process owns the directory, including Qt's settings and database.
w=MainWindow(Config(), SettingsStore(Path.cwd()/'settings.json'), demo=True)
try:
    w.move(1400,100)
    w.show()
    app.processEvents()
    menu=w.result_column_menu()
    menu.popup(QPoint(1500,300))
    app.processEvents()
    submenu=next(a.menu() for a in menu.actions() if a.menu())
    assert submenu.isWindow() and not submenu.isVisible()
    menu.setActiveAction(submenu.menuAction())
    QTest.keyClick(menu,Qt.Key.Key_Right)
    QTest.qWait(50)
    assert submenu.isVisible()
    assert submenu.screen() is menu.screen() is app.screens()[1]
    assert app.screens()[1].availableGeometry().contains(submenu.geometry())
    submenu.close()
    menu.close()
finally:
    w.close()
    deadline = QDeadlineTimer(5000)
    while not getattr(w, '_close_ready', False) and not deadline.hasExpired():
        QTest.qWait(5)
    assert getattr(w, '_close_ready', False), 'The probe window did not close'
    delete(w)
print('two screens: ok')
"""

SCALE_PROBE = r"""
from PySide6.QtWidgets import QApplication, QToolButton, QWidget
from PySide6.QtGui import QFont
from document_search.ui.filter_picker import FilterPicker
app=QApplication([])
host=QWidget()
host.resize(1280,800)
anchor=QToolButton(host)
host.show()
picker=FilterPicker(anchor)
font=QFont(picker.font())
font.setPointSize(14)
picker.setFont(font)
anchor.setFont(font)
picker.open_at(anchor)
app.processEvents()
area=picker.screen().availableGeometry()
assert area.contains(picker.geometry()), (area,picker.geometry())
assert picker.height() <= area.height()-2*picker.fontMetrics().height()+1
assert picker.width() <= anchor.window().width()*.6+1
assert picker.search.hasFocus()
picker.close()
anchor.close()
print('scale: ok')
"""

class DefectTests(unittest.TestCase):
    def test_two_virtual_screens_submenu_stays_with_parent_menu(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root)/'screens.json'
            config.write_text(json.dumps(dict(screens=[dict(name='Links',x=0,y=0,width=1280,height=900), dict(name='Rechts',x=1280,y=0,width=1280,height=900)])), encoding='utf-8')
            repository = Path(__file__).resolve().parents[1]
            # Qt splits platform options on colons, including a Windows drive letter.
            result = subprocess.run([sys.executable, '-X', 'faulthandler', '-c', SCREEN_PROBE],
                                    cwd=root, env=dict(os.environ, PYTHONPATH=str(repository),
                                                       QT_QPA_PLATFORM='offscreen:configfile=' + config.name),
                                    capture_output=True, text=True, encoding='utf-8', timeout=30)
        self.assertEqual(result.returncode,0,result.stderr[-3000:])
        self.assertIn('two screens: ok',result.stdout)

    def test_filter_picker_actual_150_percent_scale_large_font(self):
        result = subprocess.run([sys.executable,'-c',SCALE_PROBE],env=dict(os.environ,QT_QPA_PLATFORM='offscreen',QT_SCALE_FACTOR='1.5'),capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stderr[-3000:])
        self.assertIn('scale: ok',result.stdout)

    def test_file_station_url_percent_encoding(self):
        url = file_station_url(Config(dsm_url='https://nas.example.invalid'), '/Beispiel/ä + &#.pdf')
        for encoded in ('%20', '%C3%A4', '%2B', '%26', '%23'):
            self.assertIn(encoded, url)
        self.assertNotIn('+', url)
        self.assertNotIn('_sid', url)
        self.assertNotIn('SynoToken', url)

    def test_explorer_single_file_native_selection_without_process(self):
        path = 'C:\\Beispiel Ordner\\ä & #.pdf'
        with patch('document_search.drive.explorer.os.name','nt'), patch('document_search.drive.explorer.select_in_folder') as native, patch('document_search.drive.explorer.subprocess.Popen') as popen:
            reveal_files([path])
        native.assert_called_once_with((path,))
        popen.assert_not_called()

    def test_conflicting_labels_keep_extension_in_both_reads(self):
        from contextlib import nullcontext
        class Api:
            calls = []
            def search_pages(self, values, **kwargs):
                self.calls.append(values)
                return DriveResult(())
            def request_budget(self, limit):
                return nullcontext()
        api = Api()
        conditions = (('leaf', dict(file_type='custom', custom_file_type='pdf')),
                      ('leaf', dict(labels=['synthetic-a'])), ('leaf', dict(labels=['synthetic-b'])))
        execute(api, Translation(('word', 'Beispiel'), conditions), {})
        self.assertEqual(len(api.calls), 2)
        self.assertEqual([c['labels'] for c in api.calls], [['synthetic-a'], ['synthetic-b']])
        self.assertTrue(all(c['custom_file_type'] == 'pdf' and c['file_type'] == 'custom' for c in api.calls))

    def test_bootstrap_resolves_both_argument_forms_from_invocation_cwd(self):
        from scripts.bootstrap import absolute_test_paths
        base = Path(tempfile.gettempdir()) / 'Aufruf mit Leerzeichen'
        args = absolute_test_paths(['--testlauf', 'Test ä.json', '--bericht=Ergebnisse', '--demo'], base)
        self.assertEqual(args, ['--testlauf', str((base/'Test ä.json').resolve()), '--bericht='+str((base/'Ergebnisse').resolve()), '--demo'])
        self.assertNotIn('cd /d', (Path(__file__).resolve().parents[1]/'start.cmd').read_text(encoding='utf-8'))


class RepairUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
    setUp = fixture.UiTests.setUp
    tearDown = fixture.UiTests.tearDown
    wait = fixture.UiTests.wait

    def test_context_menu_has_only_copy_submenu_and_open_actions_are_uncovered(self):
        hit = SearchHit('Beispiel.pdf', '/Beispiel/Beispiel.pdf', '', False)
        menu = self.window.result_context_menu(hit, None)
        menu.popup(self.window.mapToGlobal(QPoint(40, 40)))
        self.app.processEvents()
        self.assertEqual({a.menu().title() for a in menu.actions() if a.menu()}, {'Copy'})
        self.assertNotIn('Spalten auswählen',[a.text() for a in menu.actions()])
        for action in menu.actions()[:4]:
            self.assertFalse(menu.actionGeometry(action).isEmpty())
        menu.close()

    def test_constructor_never_shows_parentless_sidebar_on_large_screen(self):
        class Shows(QObject):
            def __init__(self):
                super().__init__()
                self.windows = []
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Show and isinstance(watched, QWidget) and watched.isWindow():
                    self.windows.append(watched)
                return False
        spy = Shows()
        self.app.installEventFilter(spy)
        try:
            from PySide6.QtGui import QScreen
            with patch.object(QScreen, 'availableGeometry', return_value=QRect(0,0,2560,1440)):
                other = MainWindow(self.config, SettingsStore(Path(self.directory.name)/'large.json'), service=self.service)
            self.assertGreaterEqual(other.width(), 1100)
            self.assertEqual(spy.windows, [])
            fixture.UiTests.close_window(self, other)
            other.deleteLater()
        finally:
            self.app.removeEventFilter(spy)

    def test_picker_unique_groups_synonyms_enter_and_recent(self):
        picker = self.window.chip_bar.field_menu
        fields = [f for _, group in picker.candidates() for f in group]
        from document_search.search.criteria import FIELDS
        self.assertEqual(set(fields), set(FIELDS) | {'kind', 'labels', 'photos'})
        self.assertEqual(len(fields), len(set(fields)))
        seen = []
        picker.field_chosen.disconnect()
        picker.field_chosen.connect(seen.append)
        cases = {'folder': 'kind', 'label': 'labels', 'tag': 'labels', 'format': 'SYNOMDExtension',
                 'size': 'SYNOMDFSSize', 'mb': 'SYNOMDFSSize', 'aenderungsdatum': 'SYNOMDContentModificationDate'}
        for word, key in cases.items():
            picker.open_at(self.window.chip_bar.add_button)
            self.assertTrue(picker.search.hasFocus())
            picker.search.setText(word)
            QTest.keyClick(picker.search, Qt.Key.Key_Return)
            self.assertEqual(seen[-1], key)
            self.assertFalse(picker.isVisible())
        self.assertEqual(len(picker.recent), 5)
        self.assertEqual(self.window.layout_settings.value('filter_picker/recent'), picker.recent)
        picker.search.setText('nichtvorhanden')
        self.assertTrue(picker.empty.isVisibleTo(picker.container))
        picker.search.setText('date')
        # The synonym "Date" finds every date field. German words are searched as well (task 43 D1, 6b),
        # and "Dateityp" or "Dateigröße" contain "date" too.
        self.assertLessEqual({'SYNOMDContentModificationDate', 'SYNOMDFSCreationDate', 'SYNOMDLastUsedDate'},
                             {b.field for b in picker.options if b.synonym})

    def test_picker_font_screen_bounds_and_no_storage_entry(self):
        picker = self.window.chip_bar.field_menu
        font = QFont(picker.font())
        font.setPointSize(14)
        picker.setFont(font)
        with patch('document_search.ui.filter_picker.available_geometry', return_value=QRect(0,0,960,720)):
            picker.open_at(self.window.chip_bar.add_button)
            self.app.processEvents()
            self.assertLessEqual(picker.height(),720-2*picker.fontMetrics().height()+1)
            self.assertLessEqual(picker.width(), 960)
            self.assertTrue(QRect(0,0,960,720).contains(picker.geometry()))
        before = self.window.prepared_query()
        picker.search.setText('pfad')
        self.assertFalse(picker.options)
        self.assertFalse(hasattr(picker,'storage'))
        self.assertEqual(self.window.prepared_query(),before)
        picker.close()
    def test_vertical_picker_keeps_headers_and_font_at_1280_800(self):
        w = self.window
        w.resize(1280,800)
        picker = w.chip_bar.field_menu
        font = QFont(picker.font())
        font.setPointSize(14)
        picker.setFont(font)
        picker.recent = ['SYNOMDContentModificationDate','SYNOMDExtension','SYNOMDTitle','SYNOMDFSSize','labels']
        with patch('document_search.ui.filter_picker.available_geometry',return_value=QRect(0,0,1280,800)):
            picker.open_at(w.chip_bar.add_button)
            self.app.processEvents()
        self.assertLessEqual(picker.width(),int(w.width()*.6))
        self.assertGreater(picker.scroll.verticalScrollBar().maximum(),0)
        self.assertEqual([h.text() for h in picker.headings],
                         ['Recently chosen', 'General', 'Document', 'Photo', 'Audio/Video', 'Synology Drive', 'Synology Photos'])
        for heading in picker.headings:
            self.assertTrue(heading.font().bold())
            self.assertEqual(heading.textInteractionFlags(),Qt.TextInteractionFlag.NoTextInteraction)
            self.assertEqual(heading.textInteractionFlags(),Qt.TextInteractionFlag.NoTextInteraction)
        buttons = [b for b in picker.options if b.field in ('kind','SYNOMDContentModificationDate')]
        from document_search.ui.kit import tokens
        self.assertEqual(buttons[0].font().pixelSize(),tokens.FONT_BODY)
        self.assertTrue(all(a.y() != b.y() for a in picker.options for b in picker.options if a is not b and a.parentWidget() is b.parentWidget()))
        picker.close()

    def test_visible_synonym_matches_and_unfiltered_tooltips(self):
        picker = self.window.chip_bar.field_menu
        for word, field, alias in [('label','labels','Label'),('format','SYNOMDExtension','Format'),('folder','kind','Folder')]:
            picker.search.setText(word)
            button = next(b for b in picker.options if b.field == field)
            self.assertEqual(button.synonym,alias)
            self.assertTrue(button.text().endswith(' · '+alias))
        picker.search.clear()
        for field, alias in [('labels','Label'),('SYNOMDExtension','Format'),('kind','Folder')]:
            button = next(b for b in picker.options if b.field == field)
            self.assertIn(alias,button.toolTip())
            self.assertEqual(button.synonym,'')

    def test_kind_normal_chip_edit_remove_and_no_separate_button(self):
        w = self.window
        w.nas_filters.restore(NasQuery(kind='files'))
        chip = next(c for c in w.chip_bar.chips if c.item.key == 'kind')
        self.assertEqual(chip.item.text, 'Result type: Files')
        self.assertIsNone(w.findChild(QWidget, 'kindChip'))
        def choose():
            dialog = self.app.activeModalWidget()
            row = dialog.findChild(__import__('document_search.ui.special_condition', fromlist=['SpecialConditionRow']).SpecialConditionRow)
            row.value.setCurrentIndex(row.value.findData('directories'))
            dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Ok).click()
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, choose)
        QTest.mouseClick(chip.label,Qt.MouseButton.LeftButton)
        self.assertEqual(w.prepared_query().kind, 'directories')
        next(c for c in w.chip_bar.chips if c.item.key == 'kind').remove.click()
        self.assertEqual(w.prepared_query().kind, 'all')

    def test_editor_special_rows_roundtrip_clear_undo_and_no_group(self):
        query = NasQuery(text='Beispiel', kind='directories', labels=('b','a'), label_match='all',
            extra_criteria=(dict(field='SYNOMDExtension',operator='exact',value='pdf',end=''),))
        dialog = NasQueryDialog(NasQuery.from_dict(query.to_dict()), self.window)
        self.assertEqual(dialog.query(), query)
        specials = [r for r in dialog.rows() if hasattr(r, 'special')]
        self.assertEqual(len(specials), 2)
        for row in specials:
            self.assertFalse(row.selection.isEnabled())
            self.assertFalse(dialog.interaction.move(row.structure_key, 999, 0))
            self.assertNotIn('In ODER-Gruppe umwandeln', [s for s, _ in dialog.interaction.actions(row)])
        for special in ('kind','labels'):
            self.assertIsNone(dialog.interaction.add(dict(special=special)))
        dialog.switch_view(1)
        actual = json.loads(dialog.native_preview.toPlainText())
        self.assertIn(dict(field='SYNOMDIsDir',value='Y'), actual['criteria_list'])
        self.assertEqual(actual['Synology Drive']['Requests (label parameters)'], [dict(labels=['b']),dict(labels=['a'])])
        self.assertIn('is not sent',actual['Note'])
        dialog.interaction.clear()
        self.assertEqual(dialog.query().kind, 'all')
        self.assertFalse(dialog.query().labels)
        dialog.interaction.undo()
        self.assertEqual(dialog.query(), query)
        dialog.interaction.redo()
        self.assertFalse(dialog.query().labels)
        dialog.reject()

    def test_single_metadata_editor_focus_and_enter_accept(self):
        from PySide6.QtCore import QTimer
        from PySide6.QtTest import QSignalSpy
        from document_search.ui.criteria_dialog import CriteriaDialog
        failures=[]
        observed={}
        poll=QTimer(self.window)
        poll.setInterval(5)
        def enter_when_ready():
            dialog=self.app.activeModalWidget()
            if not isinstance(dialog,CriteriaDialog) or not dialog.isVisible() or not dialog.rows(): return
            value=dialog.rows()[0].value.editor
            if not value.isVisible() or not value.hasFocus(): return
            poll.stop()
            observed['accepted']=QSignalSpy(dialog.accepted)
            observed['focused']=True
            value.setText('Synthetisch')
            QTest.keyClick(value,Qt.Key.Key_Return)
        def timeout():
            poll.stop()
            failures.append(AssertionError('Einzelfilter war nicht sichtbar/fokussiert oder Enter hat nicht übernommen'))
            dialog=self.app.activeModalWidget()
            if dialog: dialog.reject()
        guard=QTimer(self.window)
        guard.setSingleShot(True)
        guard.timeout.connect(timeout)
        guard.start(1500)
        poll.timeout.connect(enter_when_ready)
        poll.start()
        try:
            self.window.add_filter('SYNOMDTitle')
        finally:
            poll.stop();guard.stop()
        self.assertFalse(failures,failures)
        self.assertTrue(observed.get('focused'))
        self.assertEqual(observed['accepted'].count(),1)
        self.assertEqual(dict(self.window.prepared_query().extra_criteria[0])['value'],'Synthetisch')

    def test_complete_editor_commits_kind_and_labels_to_main_state(self):
        from PySide6.QtCore import QTimer
        w = self.window
        w.nas_filters.restore(NasQuery(kind='files',labels=('a',)))
        failures = []
        def edit():
            dialog = self.app.activeModalWidget()
            try:
                kind = next(row for row in dialog.rows() if getattr(row,'special',None) == 'kind')
                labels = next(row for row in dialog.rows() if getattr(row,'special',None) == 'labels')
                kind.value.setCurrentIndex(kind.value.findData('directories'))
                labels.value.set_catalog([dict(label_id=k,name='Synthetisch '+k,color='#123456') for k in ('a','b')])
                labels.value.exclusive('b')
            except Exception as error:
                failures.append(error)
                dialog.reject()
        with patch.object(self.service,'drive_labels',return_value=()):
            QTimer.singleShot(10, edit)
            w.edit_all_filters()
        self.wait(lambda: not w.jobs)
        self.assertFalse(failures, failures)
        self.assertEqual(w.prepared_query().kind,'directories')
        self.assertEqual(w.prepared_query().labels,('b',))
        self.assertEqual({c.item.key for c in w.chip_bar.chips},{'kind','labels'})

    def test_picker_keyboard_arrows_escape_and_window_shortcut(self):
        w = self.window
        w.activateWindow()
        w.search_input.setFocus()
        self.app.processEvents()
        QTest.keyClick(w.search_input,Qt.Key.Key_N,Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        picker = w.chip_bar.field_menu
        self.assertTrue(picker.isVisible())
        picker.search.setText('kamera')
        first = picker.current_index
        QTest.keyClick(picker.search,Qt.Key.Key_Down)
        self.assertGreater(picker.current_index,first)
        QTest.keyClick(picker.search,Qt.Key.Key_Up)
        self.assertEqual(picker.current_index,first)
        QTest.keyClick(picker.search,Qt.Key.Key_Escape)
        self.assertFalse(picker.isVisible())

    def test_complete_editor_add_picker_specials_only_once(self):
        dialog = NasQueryDialog(NasQuery(), self.window)
        dialog.add_field('kind')
        dialog.add_field('labels')
        self.assertEqual({r.special for r in dialog.rows()}, {'kind','labels'})
        dialog.add()
        offered = {f for _, fields in dialog.special_picker.candidates() for f in fields}
        self.assertFalse({'kind','labels'} & offered)
        dialog.special_picker.close()
        dialog.interaction.clear()
        offered = {f for _, fields in dialog.special_picker.candidates() for f in fields}
        self.assertTrue({'kind','labels'} <= offered)
        dialog.reject()

    def test_header_defaults_fit_caption_and_saved_narrow_width_is_clamped(self):
        from PySide6.QtWidgets import QStyle
        w = self.window
        header = w.table.horizontalHeader()
        for col in (0,1,3,4):
            if w.table.isColumnHidden(col):continue
            required = header.fontMetrics().horizontalAdvance(w.model.headers()[col]) + w.style().pixelMetric(QStyle.PixelMetric.PM_HeaderMarkSize) + 2*w.style().pixelMetric(QStyle.PixelMetric.PM_HeaderMargin)
            self.assertGreaterEqual(w.table.columnWidth(col), required)
        w.table.setColumnWidth(0, 70)
        QTest.qWait(20)
        minimum=max(w.table._kit_columns.heading_width(0),header.sectionSizeHint(0))
        self.assertGreaterEqual(w.table.columnWidth(0),minimum)
        fixture.UiTests.close_window(self, w)
        self.window = MainWindow(self.config,w.settings_store,service=self.service)
        self.window.show()
        self.app.processEvents()
        self.assertGreaterEqual(self.window.table.columnWidth(0),minimum)

    def test_wrapped_selectors_start_after_grip_without_stretch_gap(self):
        from document_search.ui.criteria_dialog import CriteriaDialog
        dialog = CriteriaDialog([dict(field='SYNOMDTitle',operator='contains',value='Beispiel',end='')])
        dialog.resize(600,450)
        dialog.show()
        self.app.processEvents()
        row = dialog.rows()[0]
        if row.wide:
            row.resize(row.minimum_layout_width(),row.heightForWidth(row.minimum_layout_width()))
            row.reflow()
            row.layout().activate()
        self.assertFalse(row.wide)
        self.assertLessEqual(row.field.x() - row.selection.geometry().right(),row.row.spacing()+2)
        self.assertLessEqual(row.operator.x() - row.field.geometry().right(),row.row.spacing()+2)
        dialog.reject()

    def test_removed_legacy_folder_restores_drive_scope(self):
        w = self.window
        query = NasQuery(text='Beispiel').to_dict()
        query.pop('where')
        w.load_saved_search(dict(schema=2,nas_query=query,result_filters=ResultFilters(share_prefix='/Beispiel').to_dict()))
        self.assertEqual(w.prepared_query().where, 'folder')
        w.filters.restore(ResultFilters())
        w.pending_filters = ResultFilters()
        w.commit_filters()
        self.assertEqual(w.prepared_query().where, 'everywhere')
        self.assertIn('Shared with me', w.drive.source_note(w.prepared_query()))

    def test_source_icons_grouped_merged_download_and_legend(self):
        from document_search.drive.paths import Availability
        from document_search.ui.results_model import LABEL_COLORS_ROLE
        hit = SearchHit('Beispiel.pdf','/Beispiel/Beispiel.pdf','',False,source='drive',labels=('a',))
        path = type('Local', (), dict(availability=Availability.LOCAL, label='Lokal vorhanden', path='C:\\Beispiel.pdf'))()
        self.assertEqual(result_icon_spec(hit,path), ('pdf','synology_pinned',False))
        self.assertEqual(result_icon_spec(hit,None,merged=True), ('pdf','online_cloud',False))
        self.assertEqual(result_icon_spec(replace(hit,source='universal'),path,merged=True), ('pdf','synology_pinned',False))
        w = self.window
        w.model.append_rows([(hit,path)])
        w.proxy.set_sections(True)
        grouped = w.proxy.mapFromSource(w.model.index(0,0)).data(Qt.ItemDataRole.DecorationRole)
        w.proxy.sort(0)
        merged = w.proxy.mapFromSource(w.model.index(0,0)).data(Qt.ItemDataRole.DecorationRole)
        self.assertEqual(grouped.cacheKey(),merged.cacheKey())
        self.assertEqual(w.model.index(0,0).data(LABEL_COLORS_ROLE), ('#808080',))
        self.assertIsNone(w.proxy.headerData(0,Qt.Orientation.Horizontal,Qt.ItemDataRole.ToolTipRole))
        with patch('document_search.ui.icons.glyph_icon', side_effect=AssertionError('Keine Textsymbole')):
            self.assertFalse(w.model.index(0,0).data(Qt.ItemDataRole.DecorationRole).isNull())


class LabelControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_indicator_click_toggles_once_and_space_also_toggles(self):
        picker = LabelSelection()
        picker.set_catalog([dict(label_id=str(i),name='Beispiel '+str(i),color='#336699') for i in range(20)])
        font = QFont(picker.font())
        font.setPointSize(14)
        picker.setFont(font)
        picker.show()
        self.app.processEvents()
        listing = picker.listing
        rect = listing.visualItemRect(listing.item(0))
        point = QPoint(rect.left()+8,rect.center().y())
        QTest.mouseClick(listing.viewport(),Qt.MouseButton.LeftButton,pos=point)
        self.assertEqual(picker.values(),('0',))
        QTest.mouseClick(listing.viewport(),Qt.MouseButton.LeftButton,pos=point)
        self.assertFalse(picker.values())
        QTest.keyClick(listing,Qt.Key.Key_Space)
        self.assertEqual(picker.values(),('0',))
        self.assertLessEqual(listing.visualItemRect(listing.item(7)).bottom(),listing.viewport().height())
        picker.close()

    def test_filter_preserves_checked_row_click_and_double_click_single_accept(self):
        picker = LabelSelection(('b',))
        picker.set_catalog([dict(label_id=k,name=name,color='#336699') for k,name in [('a','Alpha'),('b','Beta')]])
        picker.show()
        self.app.processEvents()
        listing = picker.listing
        picker.search.setText('Alpha')
        self.assertEqual(picker.values(), ('b',))
        first = listing.item(0)
        QTest.mouseClick(listing.viewport(),Qt.MouseButton.LeftButton,pos=listing.visualItemRect(first).center())
        self.assertEqual(set(picker.values()), {'a','b'})
        picker.search.clear()
        accepted = []
        picker.accepted.connect(lambda: accepted.append(picker.values()))
        QTest.mouseDClick(listing.viewport(),Qt.MouseButton.LeftButton,pos=listing.visualItemRect(first).center())
        self.assertEqual(accepted, [('a',)])
        picker.set_catalog(picker.catalog)
        self.assertEqual(picker.values(), ('a',))
        picker.none_button.click()
        self.assertFalse(picker.values())
        picker.all_button.click()
        self.assertEqual(set(picker.values()), {'a','b'})
        self.assertLessEqual(listing.height(),2*max(listing.sizeHintForRow(0),picker.fontMetrics().lineSpacing())+2*listing.frameWidth())
        picker.close()


if __name__ == '__main__':
    unittest.main()
