"""Persisted user-chosen column order and every result cell remain paintable."""
import unittest,tempfile
from pathlib import Path
from PySide6.QtCore import Qt,QSettings
from PySide6.QtGui import QImage,QPainter
from PySide6.QtWidgets import QApplication,QStyleOptionViewItem
from document_search.ui.kit import Table
from document_search.ui.results_model import ResultsModel,ResultsProxy
from document_search.ui.result_delegate import SafeResultDelegate,SnippetDelegate
from document_search.search.models import SearchHit
from document_search.drive.paths import ResolvedPath,Availability
class CellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_all_hit_kinds_all_visible_cells_with_persisted_order(self):
        table = Table(fill=2)
        self.addCleanup(table.close)
        proxy = ResultsProxy(table)
        model = ResultsModel(table)
        proxy.setSourceModel(model)
        rows=[(SearchHit('local.txt','/synthetic/local.txt','',False,extension='txt'),ResolvedPath(r'D:\Synthetic\local.txt',True)),(SearchHit('online.jpg','/synthetic/online.jpg','',False,extension='jpg'),None),(SearchHit('shared.pdf','/shared-with-me/shared.pdf','',False,extension='pdf',source='drive'),None),(SearchHit('network.pdf','/team/network.pdf','',False,extension='pdf'),ResolvedPath(r'\\nas.invalid\team\network.pdf',False,Availability.REMOTE,smb_verified=True)),(SearchHit('folder','/team/folder','',True),None)]
        model.append_rows(rows)
        with tempfile.TemporaryDirectory() as folder:
            settings=QSettings(str(Path(folder)/'layout.ini'),QSettings.Format.IniFormat);settings.setValue('columns/order',[0,1,4,3,2]);settings.sync()
            table.setModel(proxy);table.setItemDelegate(SafeResultDelegate(table));table.setItemDelegateForColumn(0,SnippetDelegate(False,table));table.resize(1100,400)
            for column in range(5,model.columnCount()):table.setColumnHidden(column,True)
            header=table.horizontalHeader()
            for target,logical in enumerate(settings.value('columns/order',type=list)):header.moveSection(header.visualIndex(int(logical)),target)
            proxy.sort(1,Qt.SortOrder.AscendingOrder);table.show();self.app.processEvents()
            for row in range(proxy.rowCount()):
                for column in range(5):
                    index=proxy.index(row,column);self.assertTrue(index.data(Qt.ItemDataRole.DisplayRole))
                    image=QImage(240,32,QImage.Format.Format_ARGB32);image.fill(Qt.GlobalColor.transparent);painter=QPainter(image);option=QStyleOptionViewItem();option.initFrom(table);option.rect=image.rect()
                    table.itemDelegateForColumn(column).paint(painter,option,index) if table.itemDelegateForColumn(column) else table.itemDelegate().paint(painter,option,index)
                    painter.end();self.assertGreater(len({image.pixel(x,y) for x in range(image.width()) for y in range(image.height())}),1)
            proxy.begin_splitter_cache();before=proxy.index(0,0).data();self.assertTrue(proxy._splitter_data_cache)
            proxy.end_splitter_cache();self.assertIsNone(proxy._splitter_data_cache);self.assertEqual(proxy.index(0,0).data(),before)
    def test_result_role_cache_tracks_row_changes_and_folder_insertion(self):
        from dataclasses import replace
        from unittest.mock import patch
        from PySide6.QtCore import QModelIndex
        from document_search.formatting import exact_size

        model = ResultsModel()
        first = SearchHit('file.pdf', '/synthetic/one/file.pdf', '', False, size=1)
        second = replace(first, share_path='/synthetic/two/file.pdf', size=2)
        model.append_rows([(first, None)])
        size = model.index(0, 3)
        tooltip = Qt.ItemDataRole.ToolTipRole
        with patch.object(model, 'format_role', wraps=model.format_role) as format_role:
            self.assertEqual(size.data(tooltip), exact_size(1))
            self.assertEqual(size.data(tooltip), exact_size(1))
            format_role.assert_called_once()
        model.rows[0] = replace(first, size=3), None
        model.dataChanged.emit(size, size, [tooltip])
        self.assertEqual(size.data(tooltip), exact_size(3))

        self.assertEqual(model.index(0, 2).data(), '/synthetic/one/')
        model.append_rows([(second, None)])
        self.assertEqual(model.index(0, 2).data(), '/…/one/')
        model.beginRemoveRows(QModelIndex(), 0, 0)
        del model.rows[0]
        model.endRemoveRows()
        self.assertEqual(model.index(0, 3).data(tooltip), exact_size(2))
        model.clear()
        model.append_rows([(first, None)])
        self.assertEqual(model.index(0, 3).data(tooltip), exact_size(1))

    def test_flags_skip_cell_mapping_for_flat_hits(self):
        from unittest.mock import patch
        from PySide6.QtCore import QModelIndex

        proxy = ResultsProxy()
        model = ResultsModel(proxy)
        proxy.setSourceModel(model)
        proxy.set_sections(True)
        model.append_rows([(SearchHit('file.pdf', '/synthetic/file.pdf', '', False), None)])
        with patch.object(proxy, 'mapToSource', side_effect=AssertionError('Flat hit flags should not map cells')) as mapped:
            self.assertEqual(proxy.flags(QModelIndex()), Qt.ItemFlag.NoItemFlags)
            self.assertEqual(proxy.flags(proxy.index(0, 0)), Qt.ItemFlag.ItemIsEnabled)
            for column in range(model.columnCount()):
                self.assertEqual(proxy.flags(proxy.index(1, column)), model.flags(model.index(0, column)))
            mapped.assert_not_called()

    def test_preview_split_buttons_share_context_actions_and_use_default_routes(self):
        from unittest.mock import patch
        from tests.main_parts_fixture import composition
        window=composition(self);hit=SearchHit('example.pdf','/music/example.pdf','',False,extension='pdf')
        window.model.append_rows([(hit,None)]);window.table.setCurrentIndex(window.proxy.index(0,0));window.preview.show_details(hit,None,'')
        tools=window.preview.tools;tools.populate_open_menu(tools.open_menu,False)
        drive=next(action for action in tools.open_menu.actions() if action.text()=='In Synology Drive öffnen')
        self.assertFalse(drive.isEnabled());self.assertTrue(drive.toolTip())
        self.assertIn(drive,tools.open_menu.canonical.actions())
        with patch.object(window,'activate_selected') as standard:
            tools.open_button.main.click();standard.assert_called_once()
        with patch.object(window.drive,'file_station') as station:
            tools.folder_button.main.click();station.assert_called_once_with(hit)
        path=ResolvedPath(r'D:\Synthetic\example.pdf',True)
        window.model.rows[0]=(hit,path);window.model.dataChanged.emit(window.model.index(0,0),window.model.index(0,window.model.columnCount()-1))
        with patch.object(window,'open_selected') as folder:
            tools.folder_button.main.click();folder.assert_called_once_with(True)
        from dataclasses import replace
        shared=replace(hit,source='drive',share_path='/shared-with-me/example.pdf')
        window.model.rows[0]=(shared,None);window.model.dataChanged.emit(window.model.index(0,0),window.model.index(0,window.model.columnCount()-1))
        window.preview.show_details(shared,None,'')
        self.assertFalse(tools.folder_button.main.isEnabled());self.assertTrue(tools.folder_button.arrow.isEnabled())
        tools.populate_open_menu(tools.folder_menu,True)
        self.assertTrue(next(action for action in tools.folder_menu.actions() if action.text()=='In Synology Drive öffnen').isEnabled())
