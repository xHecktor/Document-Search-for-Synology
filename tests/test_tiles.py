import threading
import time
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock,patch
from dataclasses import replace
from PySide6.QtWidgets import QApplication,QMenu
from PySide6.QtCore import Qt,QPoint,QPointF,QItemSelectionModel
from PySide6.QtGui import QWheelEvent,QFont,QImage
from PySide6.QtTest import QTest
from document_search.ui.results_model import SECTION_ROLE,LABEL_COLORS_ROLE
from document_search.search.result_filters import ResultFilters
from document_search.thumbnails.cache import ThumbnailCache
from tests.test_thumbnails import file_hit,image_bytes
from document_search.thumbnails.cache import decode_image
from tests import test_ui as fixture


class TileTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        fixture.UiTests.setUp(self)
        self.wait(lambda:not self.window.jobs)
        self.window.preview_button.setChecked(False)
        self.window.tiles.cache=ThumbnailCache(Path(self.directory.name)/'thumbnails')
        self.loader=patch('document_search.ui.tiles.load_thumbnail',return_value=None)
        self.load=self.loader.start()
        self.addCleanup(self.loader.stop)
    def tearDown(self):
        self.window.tiles.stop()
        self.wait(lambda:not self.window.tiles.jobs, state=self.tile_state)
        fixture.UiTests.tearDown(self)
    wait=fixture.UiTests.wait

    def tile_state(self):
        tiles = self.window.tiles
        return f'tile jobs={len(tiles.jobs)}, timer active={tiles.timer.isActive()}'

    def rows(self,count=30):
        self.window.model.append_rows([
            (replace(file_hit(), name=f'Bild {n:04}.jpg', share_path=f'/Beispiele/Bild {n:04}.jpg',
                     nas_path=f'/volume1/Beispiele/Bild {n:04}.jpg', doc_id=f'synthetic-{n}'), None)
            for n in range(count)
        ])
        self.window.start_panel.hide()

    def settle(self):
        QTest.qWait(60)
        self.app.processEvents()

    def test_four_views_share_actual_model_selection_filters_and_sort(self):
        w=self.window
        self.rows()
        w.proxy.set_filters(ResultFilters(extensions='jpg'))
        w.table.sortByColumn(0,Qt.SortOrder.DescendingOrder)
        index=w.proxy.index(3,0)
        w.table.setCurrentIndex(index)
        w.table.selectionModel().select(w.proxy.index(4,0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
        selected={hit.doc_id for hit,_ in w.selected_rows()}
        for mode in ('tiles_medium','tiles_large','snippets','compact'):
            w.set_result_view(mode)
            self.settle()
            self.assertIs(w.tiles.view.model(),w.table.model())
            self.assertIs(w.tiles.view.selectionModel(),w.table.selectionModel())
            self.assertEqual({hit.doc_id for hit,_ in w.selected_rows()},selected)
            self.assertEqual(w.proxy.inner.sortColumn(),0)
            self.assertEqual(w.proxy.filters.extensions,'jpg')
            self.assertTrue(w.result_view_actions[mode].isChecked())
            self.assertEqual(w.layout_settings.value('result_view'),mode)
        w.tile_sort_actions[3].trigger()
        self.assertEqual(w.proxy.inner.sortColumn(),3)

    def test_unconfigured_window_and_empty_views_do_not_raise_from_timer(self):
        from document_search.errors import ConfigurationError
        w=self.window
        with patch.object(w.service,"vault",side_effect=ConfigurationError("Nicht konfiguriert")) as vault:
            w.tiles.refresh()
            vault.assert_not_called()
            w.set_result_view("tiles_medium")
            w.tiles.refresh()
            vault.assert_not_called()
            self.rows(1)
            self.settle()
            w.tiles.refresh()
            self.wait(lambda:not w.tiles.jobs)
            self.assertTrue(vault.called)

    def test_empty_tile_view_keeps_first_steps_without_starting_search(self):
        w=self.window
        w.set_result_view("tiles_medium")
        self.settle()
        self.assertIs(w.start_panel.parentWidget(),w.connection_notice.start_scroll.viewport())
        self.assertFalse(w.tiles.view.isVisible())
        self.assertTrue(w.start_panel.isVisible())
        with patch.object(w,"start_search") as search:
            w.fill_example("word")
        search.assert_not_called()
        self.assertTrue(w.search_input.text())

    def test_control_wheel_cycles_stages_and_preserves_selection(self):
        w=self.window
        self.rows()
        w.set_result_view('compact') # exercise the full wheel cycle independently of the default
        w.table.setCurrentIndex(w.proxy.index(2,0))
        hit=w.selected()[0]
        def wheel(view,delta):
            viewport=view.viewport()
            point=QPointF(15,15)
            event=QWheelEvent(point,QPointF(viewport.mapToGlobal(QPoint(15,15))),QPoint(),QPoint(0,delta),Qt.MouseButton.NoButton,Qt.KeyboardModifier.ControlModifier,Qt.ScrollPhase.NoScrollPhase,False)
            QApplication.sendEvent(viewport,event)
        wheel(w.table,120)
        self.assertEqual(w.tiles.mode,'snippets')
        wheel(w.table,120)
        self.assertEqual(w.tiles.mode,'tiles_medium')
        wheel(w.tiles.view,120)
        self.assertEqual(w.tiles.mode,'tiles_large')
        wheel(w.tiles.view,-120)
        self.assertEqual(w.tiles.mode,'tiles_medium')
        self.assertEqual(w.selected()[0],hit)

    def test_sections_span_full_row_and_collapse_in_tiles_with_label_dots(self):
        w=self.window
        self.rows(5)
        shared=replace(file_hit('drive'),labels=('synthetic-label',))
        w.model.labels={'synthetic-label':dict(color='#124678',name='Beispiel')}
        w.model.append_rows([(shared,None)])
        w.drive.enabled=True
        w.drive.available=True
        w.proxy.set_sections(True,dict(universal='5 geladen',drive='1 geladen'))
        w.set_result_view('tiles_medium')
        self.settle()
        view=w.tiles.view
        headers=[w.proxy.index(row,0) for row in range(w.proxy.rowCount()) if w.proxy.index(row,0).data(SECTION_ROLE)]
        self.assertEqual(len(headers),2)
        for header in headers:
            self.assertEqual(view.visualRect(header).width(),view.viewport().width())
            self.assertFalse(w.proxy.flags(header)&Qt.ItemFlag.ItemIsSelectable)
        drive_header=headers[1]
        index=w.proxy.index(drive_header.row()+1,0)
        self.assertEqual(index.data(LABEL_COLORS_ROLE),('#124678',))
        self.assertGreater(view.visualRect(index).top(),view.visualRect(drive_header).top())
        w.tiles.click(drive_header)
        self.assertIn('drive',w.proxy.collapsed)
        count=w.proxy.rowCount()
        w.set_result_view('compact')
        w.set_result_view('tiles_large')
        self.assertEqual(w.proxy.rowCount(),count)
        self.assertIn('drive',w.proxy.collapsed)
        w.tiles.view.grab()  # Delegate paints both state icon and section header.

    def test_actual_enter_doubleclick_context_and_multiple_selection(self):
        w=self.window
        self.rows(12)
        w.set_result_view('tiles_medium')
        self.settle()
        view=w.tiles.view
        index=w.proxy.index(0,0)
        view.setCurrentIndex(index)
        view.setFocus()
        with patch.object(w.files,'act') as act:
            QTest.keyClick(view,Qt.Key.Key_Return)
            act.assert_called_once_with(w.selected()[0],'open')
            act.reset_mock()
            QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=view.visualRect(index).center())
            QTest.mouseDClick(view.viewport(),Qt.MouseButton.LeftButton,pos=view.visualRect(index).center())
            self.assertTrue(act.called)
        popup=Mock()
        with patch.object(w.results_part,'result_context_menu',return_value=popup):
            w.context_menu(view.visualRect(w.proxy.index(1,0)).center(),view)
            self.assertEqual(w.selected()[0].doc_id,'synthetic-1')
            popup.exec.assert_called_once()
        w.table.selectionModel().clearSelection()
        QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,pos=view.visualRect(index).center())
        QTest.mouseClick(view.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.ControlModifier,pos=view.visualRect(w.proxy.index(1,0)).center())
        self.assertEqual(len(w.selected_rows()),2)
        self.assertTrue(view.isSelectionRectVisible())
        self.assertFalse(any(a.text()=='Spalten auswählen' for a in w.result_context_menu(*w.selected()).actions()))

    def test_visible_plus_one_row_four_workers_finish_inflight_on_scroll(self):
        w=self.window
        self.rows(300)
        entered=[]
        released=threading.Event()
        cancelled=[]
        def slow(service,hit,path,stage,event):
            entered.append(hit.doc_id)
            while not released.wait(.005):
                if event.is_set():
                    cancelled.append(hit.doc_id)
                    return None
            return None
        self.load.side_effect=slow
        w.set_result_view('tiles_medium')
        self.wait(lambda:len(entered)==4)
        self.assertIsNot(w.tiles.pool,w.pool)
        self.assertEqual(w.tiles.pool.maxThreadCount(),4)
        self.assertEqual(len(w.tiles.jobs),4)
        wanted={index.data(Qt.ItemDataRole.UserRole).doc_id for index in w.tiles.visible_indexes()}
        self.assertLess(len(wanted),300)
        self.assertTrue(set(entered)<=wanted)
        w.tiles.view.verticalScrollBar().setValue(w.tiles.view.verticalScrollBar().maximum())
        w.tiles.refresh()
        self.assertEqual(cancelled,[])
        released.set()
        self.wait(lambda:len(entered)>4)
        self.wait(lambda:not w.tiles.jobs)
        self.assertLess(len(entered),80)
        self.assertGreater(int(entered[-1].split('-')[1]),200)

    def test_failure_is_remembered_and_success_reuses_memory_and_disk(self):
        w=self.window
        self.rows(1)
        w.set_result_view('tiles_medium')
        self.wait(lambda:self.load.call_count==1 and not w.tiles.jobs)
        for _ in range(3):
            w.tiles.refresh()
            self.settle()
        self.assertEqual(self.load.call_count,1)
        w.tiles.failures.clear()
        self.load.return_value=decode_image(image_bytes())
        w.tiles.refresh()
        self.wait(lambda:not w.tiles.jobs)
        self.assertEqual(self.load.call_count,2)
        w.tiles.cache.memory.clear()
        w.tiles.cache.bytes=0
        w.tiles.refresh()
        self.wait(lambda:not w.tiles.jobs)
        self.assertEqual(self.load.call_count,2)
        self.assertTrue(list(w.tiles.cache.root.glob('*.png')))

    def test_large_font_tiles_remain_stable_while_images_arrive(self):
        w=self.window
        font=QFont(w.font())
        font.setPointSize(14)
        w.setFont(font)
        from document_search.ui.kit import tokens
        self.assertEqual(w.tiles.view.font().pixelSize(),tokens.FONT_BODY)
        self.rows(10)
        w.resize(1280,800)
        w.set_result_view('tiles_large')
        self.settle()
        before=w.tiles.view.visualRect(w.proxy.index(0,0))
        self.assertGreater(before.height(),w.tiles.view.fontMetrics().lineSpacing()*12)
        self.assertLess(before.width(),w.tiles.view.viewport().width())
        self.assertEqual(w.tiles.view.horizontalScrollBar().maximum(),0)
        w.tiles.cache.remember(w.tiles.key(w.model.rows[0][0]),decode_image(image_bytes()))
        w.tiles.view.viewport().update()
        self.settle()
        self.assertEqual(before,w.tiles.view.visualRect(w.proxy.index(0,0)))
        self.assertFalse(w.grab().isNull())
