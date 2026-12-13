"""Independent zoom/layout, complete toolbar preferences and metadata affordances."""
import tempfile, unittest
from pathlib import Path
from PySide6.QtCore import QSettings,Qt
from PySide6.QtWidgets import QApplication,QWidget,QTableWidgetItem,QVBoxLayout
from PySide6.QtTest import QTest
from document_search.ui.document_preview import DocumentPreview
from document_search.ui.preview.toolbar import PreviewToolbar
from document_search.preview.reader import Preview
from tests.test_pdf_viewer import pages_pdf


class PreviewLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def pane(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup)
        pane=DocumentPreview(settings=QSettings(str(Path(folder.name)/'layout.ini'),QSettings.Format.IniFormat))
        self.addCleanup(pane.close);pane.resize(1100,900);pane.show();pane.show_preview(Preview('pdf',pages_pdf([[f'Synthetic page {n}'] for n in range(5)])),'synthetic.pdf');pane.details_button.setChecked(False)
        self.app.processEvents();return pane
    def test_four_layouts_work_with_each_zoom_and_page_navigation(self):
        pane=self.pane();view=pane.pdf
        self.assertEqual([pane.zoom.itemData(i) for i in range(pane.zoom.count())],['page','width','actual','custom'])
        for continuous in (False,True):
            for double in (False,True):
                for zoom in ('page','width','actual','custom'):
                    with self.subTest(continuous=continuous,double=double,zoom=zoom):
                        view.set_layout(continuous=continuous,double=double,cover=True);pane.restore_zoom(zoom,125);view.go_to(2);self.app.processEvents()
                        self.assertEqual(view.continuous,continuous);self.assertEqual(view.two_page_mode,double)
                        if double:
                            self.assertAlmostEqual(view.pages[1].top(),view.pages[2].top(),delta=1);self.assertGreater(view.pages[2].left(),view.pages[1].right())
                        if continuous:self.assertGreater(view.pages[3].top(),view.pages[2].top());self.assertGreater(view.verticalScrollBar().maximum(),0)
                        else:self.assertEqual(view.displayed_pages(),{1,2} if double else {2})
                        if zoom=='page':
                            group=view.current_group();left=min(view.pages[i].left() for i in group);right=max(view.pages[i].right() for i in group)
                            self.assertGreaterEqual(left,0);self.assertLessEqual(right,view.viewport().width());self.assertAlmostEqual(left,view.viewport().width()-right,delta=1)
                        pane.pdf_part.jump(1);self.assertEqual(view.pageNavigator().currentPage(),3)
                        pane.pdf_part.jump(-1);self.assertEqual(view.pageNavigator().currentPage(),2)
    def test_legacy_spread_restores_page_zoom_and_layout_controls(self):
        pane=self.pane();pane.restore_zoom('spread',100)
        self.assertEqual(pane.zoom.currentData(),'page');self.assertTrue(pane.pdf.two_page_mode)
        self.assertTrue(pane.tools.layout_buttons['double'].isChecked());self.assertTrue(pane.tools.layout_buttons['cover'].isEnabled())
        pane.restore_zoom('width',100);self.assertTrue(pane.pdf.two_page_mode);self.assertTrue(pane.tools.layout_buttons['double'].isChecked())

    def test_cover_is_independent_and_disabled_without_double(self):
        pane=self.pane();buttons=pane.tools.layout_buttons
        self.assertFalse(buttons['cover'].isEnabled());self.assertFalse(buttons['cover'].isChecked());buttons['double'].click();self.assertTrue(buttons['cover'].isEnabled())
        self.assertEqual(pane.pdf.page_groups(),[(0,1),(2,3),(4,)])
        buttons['cover'].click();self.assertEqual(pane.pdf.page_groups(),[(0,),(1,2),(3,4)])
        buttons['continuous'].click();self.assertTrue(pane.pdf.continuous)
        buttons['double'].click();self.assertFalse(buttons['cover'].isEnabled());self.assertTrue(pane.pdf.continuous)
    def test_group_order_and_visibility_persist_independently_and_wrap_as_units(self):
        pane=self.pane();tools=pane.tools;tools.move_group('layout',-1);tools.move_group('search',-1)
        expected=list(tools.order);self.assertEqual(expected.index('layout'),tools.default_order.index('layout')-1)
        host=QWidget();self.addCleanup(host.close);layout=QVBoxLayout(host)
        copy=PreviewToolbar(host,settings=pane.display_settings,display_key='main-preview/pdf-display');layout.addLayout(copy.row);copy.configure('pdf',pdf=True);host.show()
        self.assertEqual(copy.order,expected)
        audit=PreviewToolbar(host,settings=pane.display_settings,display_key='audit-preview/pdf-display')
        self.assertEqual(audit.order,audit.default_order);self.assertEqual(set(audit.groups),set(tools.groups))
        for name in ('layout','page','search'):self.assertFalse(audit.visibility_actions[name].isChecked());audit.visibility_actions[name].setChecked(True)
        audit.configure('pdf',pdf=True);self.assertTrue(audit.available['search'])
        for width in (480,640,900):
            host.resize(width,350);self.app.processEvents()
            actual=[copy.toolbar.flow.itemAt(i).widget() for i in range(copy.toolbar.flow.count()) if copy.toolbar.flow.itemAt(i).widget() in copy.groups.values()]
            self.assertEqual(actual,[copy.groups[name] for name in expected])
            for name,group in copy.groups.items():
                if group.isVisibleTo(host):self.assertLessEqual(group.geometry().right(),copy.toolbar.width(),name)
        tools.reset_groups();self.assertEqual(tools.order,tools.default_order)
    def test_rotation_changes_only_the_in_memory_document(self):
        pane=self.pane();before=pane.document._sds_pdf_bytes;size=pane.document.pagePointSize(0)
        pane.tools.rotate.click();self.app.processEvents();after=pane.document.pagePointSize(0)
        self.assertNotEqual(pane.document._sds_pdf_bytes,before);self.assertAlmostEqual(after.width(),size.height());self.assertAlmostEqual(after.height(),size.width())
    def test_metadata_cursors_and_nas_replacement_hint_without_recoding(self):
        from document_search.search.models import SearchHit
        pane=self.pane();hit=SearchHit('synthetic.zip','/synthetic.zip','',False,extension='zip',snippets=('K\ufffdrnerkissen',))
        pane.show_details(hit,None,'synthetic')
        self.assertEqual(pane.info.current_snippets,hit.snippets);self.assertEqual(pane.snippet_counter.toolTip(),'Unreadable characters from the NAS index')
        for widget in pane.metadata.labels.values():self.assertEqual(widget.cursor().shape(),Qt.CursorShape.IBeamCursor)
        for form in pane.metadata.forms:
            for row in form.rows:self.assertEqual(row.label.cursor().shape(),Qt.CursorShape.ArrowCursor)
        from dataclasses import replace
        pane.show_details(replace(hit,source='drive'),None,'synthetic');self.assertEqual(pane.snippet_counter.toolTip(),'')
