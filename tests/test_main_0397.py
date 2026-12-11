"""21g main-window regressions, using synthetic metadata only."""
import time
import unittest
from dataclasses import replace
from PySide6.QtCore import Qt,QPoint,QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QAbstractButton
from document_search.search.models import SearchHit
from document_search.search.result_filters import ResultFilters
from document_search.search.facets import counts,CATEGORIES
from document_search.ui.result_filter_panel import ResultFilterPanel
from document_search.ui.kit.file_icons import file_kind
from document_search.ui.kit import ScrollPane,MenuButton
from document_search.ui.preview.details import PreviewDetails
from document_search.ui.keyboard_help import dialog as keyboard_dialog
from tests.main_parts_fixture import composition

class Main0397Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def rows(self):
        return [(SearchHit(name,'/team/'+name,'',False,extension=ext),None) for name,ext in [('a.docx','docx'),('b.jpg','jpg'),('c.png','png'),('d.pdf','pdf')]]
    def test_types_are_or_tristate_keep_zero_and_drop_old_zero_rows(self):
        panel=ResultFilterPanel(None);self.addCleanup(panel.close)
        rows=self.rows();panel.set_facets(counts(rows,ResultFilters()))
        panel.extension_groups['documents'].checkboxes['docx'].click()
        self.assertEqual(panel.categories.checkboxes['documents'].checkState(),Qt.CheckState.PartiallyChecked)
        panel.categories.checkboxes['images'].click()
        filters=panel.values();self.assertEqual(sum(filters.matches(*row) for row in rows),3)
        panel.set_facets(counts(rows,filters));self.assertEqual(panel.extension_counts['pdf'],1)
        self.assertEqual(panel.extensions.text(),'')
        self.assertEqual(panel.chips.count(),1)
        self.assertIn('Word (DOCX)',panel.chips.itemAt(0).widget().text())
        self.assertIn('Bilder',panel.chips.itemAt(0).widget().text())
        panel.reset_facets();self.assertIn('docx',panel.values().extensions)
        self.assertEqual(panel.categories.checkboxes['images'].checkState(),Qt.CheckState.Checked)
        self.assertNotIn('pdf',panel.extension_groups['documents'].available)
        for ext in CATEGORIES['images'][1]:self.assertIn(ext,panel.values().extensions)
    def test_legacy_category_and_ending_are_one_or_section(self):
        f=ResultFilters(categories=('images',),extensions='docx')
        self.assertEqual(sum(f.matches(*row) for row in self.rows()),3)
        self.assertFalse(f.without('extensions').extensions)
        self.assertFalse(f.without('extensions').categories)
    def test_file_icons_cover_every_filter_ending(self):
        for _,extensions in CATEGORIES.values():
            for ext in extensions:self.assertNotEqual(file_kind(ext),'file',ext)
    def test_metadata_folders_captured_pixels_and_empty_fragment(self):
        from PySide6.QtWidgets import QLabel
        info=PreviewDetails(QLabel());hit=SearchHit('photo.jpg','/team/photo.jpg','',False,extension='jpg',metadata=(('Aufgenommen','1700000000'),('Breite','4000'),('Höhe','2252')))
        info.show_details(hit,None,'photo');info.show_fragment(dict(total=1,text=''),0)
        values={info.metadata.item(i,0).text():info.metadata.item(i,1).text() for i in range(info.metadata.rowCount())}
        self.assertEqual(values['NAS-Ordner'],'/team/');self.assertEqual(values['Breite'],'4000 px');self.assertIn('2023',values['Aufgenommen'])
        self.assertTrue(info.fundstelle.isHidden());self.assertIsInstance(info.widget,ScrollPane)
    def test_related_before_search_and_old_page_does_not_replace_draft(self):
        w=composition(self);w.expand_check.setChecked(True);w.search_input.setText('schreibtisch')
        flow=w.search_flow_part.related
        # Teil W4: auf den Zustand warten statt fest 350 ms (Windows-Runner zu langsam).
        deadline=time.monotonic()+5
        while not (flow.previewing and w.filters.related_panel._query=='schreibtisch') and time.monotonic()<deadline:
            QTest.qWait(20)
        self.app.processEvents()
        self.assertFalse(w.filters.related_panel.isVisibleTo(w.filters))  # Teil M2: nicht in der Seitenleiste
        self.assertTrue(flow.previewing);self.assertEqual(w.filters.related_panel._query,'schreibtisch')
        flow.refresh_related_panel();self.assertEqual(w.filters.related_panel._query,'schreibtisch')
        self.assertIsInstance(w.saved_button,MenuButton)
    def test_real_search_keeps_type_and_chip(self):
        from tests.test_ui import UiTests
        w=composition(self);panel=w.filters
        panel.set_facets(counts(self.rows(),ResultFilters()))
        panel.categories.checkboxes['images'].click()
        selected=set(panel.values().extensions.split(', '))
        w.filter_button.setChecked(False);panel.chips.itemAt(0).widget().clicked.emit();self.app.processEvents()
        self.assertTrue(w.filter_button.isChecked());self.assertTrue(w.filter_scroll.isVisible())
        w.search_input.setText('synthetic');w.start_search()
        QTest.qWait(250);self.app.processEvents()
        self.assertEqual(set(panel.values().extensions.split(', ')),selected)
        self.assertGreater(panel.chips.count(),0)
    def test_shortcuts_table_and_registered_actions_agree(self):
        from document_search.ui.shortcut_catalog import CATALOG
        from PySide6.QtGui import QAction,QShortcut,QKeySequence
        w=composition(self);box=keyboard_dialog(w);self.addCleanup(box.close)
        visible=[box.table.item(i,1).text() for i in range(box.table.rowCount()) if box.table.item(i,1)]
        self.assertCountEqual(visible,[row.effect for row in CATALOG.values()])
        all_keys={QKeySequence(key).toString() for row in CATALOG.values() for key in row.keys}
        for action in w.findChildren(QAction):
            for key in action.shortcuts():self.assertIn(key.toString(),all_keys,action.text())
        for shortcut in w.findChildren(QShortcut):self.assertIn(shortcut.key().toString(),all_keys)
    def test_splitter_small_then_final_and_maximum(self):
        w=composition(self);w.resize(900,700);w.show();self.app.processEvents();w.resize(1600,1000);self.app.processEvents()
        self.assertEqual(w.splitter.sizes()[0],240)
        pane=w.splitter.widget(0);w.splitter.moveSplitter(900,1);self.app.processEvents()
        self.assertLessEqual(pane.width(),470)
        self.assertGreaterEqual(w.filter_scroll.width(),pane.width()-2)

    def test_storage_group_partial_and_unchecked_child_roundtrips(self):
        panel=ResultFilterPanel(None);self.addCleanup(panel.close)
        rows=[(SearchHit('a.pdf','/team/A/a.pdf','',False,extension='pdf'),None),(SearchHit('b.pdf','/team/B/b.pdf','',False,extension='pdf'),None)]
        panel.set_facets(counts(rows,ResultFilters()))
        panel.shares.toggles['team'].click();panel.shares.checkboxes['team'].click()
        group=panel.shares.groups['/team'];self.assertTrue(group.checkboxes['/team/A'].isChecked())
        group.checkboxes['/team/A'].click()
        self.assertEqual(panel.shares.checkboxes['team'].checkState(),Qt.CheckState.PartiallyChecked)
        selected=panel.values();self.assertFalse(selected.matches(*rows[0]));self.assertTrue(selected.matches(*rows[1]))
        copy=ResultFilters.from_dict(selected.to_dict());panel.restore(copy);self.assertEqual(panel.values(),copy)
        panel.shares.checkboxes['team'].click();self.assertTrue(all(panel.values().matches(*row) for row in rows))

    def test_live_suggestions_have_one_word_and_saved_search_wins(self):
        from document_search.search.nas_query import NasQuery
        w=composition(self)
        for number,(word,mode) in enumerate((('urlaub','all'),('Urlaub','name'),('urlaub','content'),('URLAUB','all'))):
            w.search_history.add_query(NasQuery(text=word,mode=mode),ResultFilters(min_kb=number))
        w.saved_store.save_query('Ferienplanung',NasQuery(text='Urlaub'),ResultFilters())
        w.search_input.setText('urlaub');w.query_bar_part.refresh_suggestions()
        entries=[w.completer.items.item(i) for i in range(w.completer.items.rowCount())]
        matching=[item for item in entries if (item.data(Qt.ItemDataRole.UserRole) or '').casefold()=='urlaub']
        self.assertEqual(len(matching),1)
        self.assertEqual(matching[0].data(Qt.ItemDataRole.UserRole), 'Urlaub')
        payload = matching[0].data(int(Qt.ItemDataRole.UserRole) + 1)
        self.assertEqual(payload['saved'][0], 'Ferienplanung')
        self.assertEqual(matching[0].text(), 'Ferienplanung')

    def test_equal_names_merge_same_path_and_keep_distinct_folder_visible(self):
        from document_search.ui.results_model import ResultsModel
        from document_search.search.coordinator import SearchResultCache
        model=ResultsModel();model.cache=SearchResultCache(100);a=SearchHit('a.pdf','/team/A/shared/a.pdf','',False,extension='pdf')
        b=replace(a,share_path='/team/B/shared/a.pdf')
        from document_search.search.service import SearchResults
        from document_search.search.models import SearchPage
        model.append(SearchResults(SearchPage((a,b,replace(a,doc_id='different-id')),3,0,3),(None,None,None),'a','all'))
        self.assertEqual(model.rowCount(),2)
        paths=[model.index(row,2).data() for row in range(2)]
        self.assertIn('/…/A/shared/',paths);self.assertIn('/…/B/shared/',paths)

    def test_sidebar_children_fit_minimum_pane_including_long_word(self):
        from PySide6.QtWidgets import QWidget
        w=composition(self);w.expand_check.setChecked(True)
        w.search_input.setText('Donaudampfschifffahrtsgesellschaft');w.search_flow_part.related.preview_related();w.filters.present_empty(True)
        w.splitter.moveSplitter(220,1);self.app.processEvents()
        w.filters.set_facets(dict(categories={key:10000 for key in CATEGORIES},extensions={'docx':10000,'odt':10000,'png':10000},shares={'Langer synthetischer Freigabename':10000}))
        for _ in range(6):self.app.processEvents()
        self.assertLessEqual(w.filters.width(),w.filter_scroll.viewport().width())
        for child in w.filters.findChildren(QAbstractButton):
            if child.isVisibleTo(w.filters):self.assertLessEqual(child.mapTo(w.filters,QPoint()).x()+child.width(),w.filters.width(),child.text())

    def test_other_file_group_controls_its_actual_endings_and_keeps_zero_selection(self):
        panel=ResultFilterPanel(None);self.addCleanup(panel.close)
        rows=[(SearchHit('a.zip','/team/a.zip','',False,extension='zip'),None),(SearchHit('b.py','/team/b.py','',False,extension='py'),None)]
        panel.set_facets(counts(rows,ResultFilters()))
        panel.extension_groups['other'].checkboxes['zip'].click()
        self.assertEqual(panel.categories.checkboxes['other'].checkState(),Qt.CheckState.PartiallyChecked)
        panel.categories.checkboxes['other'].click()
        self.assertEqual(set(panel.values().extensions.split(', ')),{'zip','py'})
        panel.reset_facets();self.assertIn('other',panel.categories.available)
        self.assertEqual(panel.categories.checkboxes['other'].checkState(),Qt.CheckState.Checked)
