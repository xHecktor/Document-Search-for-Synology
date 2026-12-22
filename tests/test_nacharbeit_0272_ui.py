"""Real Qt hover and geometry regressions, with synthetic search results."""
import unittest
from PySide6.QtCore import Qt,QEvent,QPoint
from PySide6.QtGui import QHelpEvent
from PySide6.QtWidgets import QApplication,QToolTip
from PySide6.QtTest import QTest
from tests import test_ui as fixture
from tests.test_client import hit,page
from document_search.i18n import using_region


class FollowupUiTests(unittest.TestCase):
    setUpClass=classmethod(fixture.UiTests.setUpClass.__func__)
    setUp=fixture.UiTests.setUp
    tearDown=fixture.UiTests.tearDown
    wait=fixture.UiTests.wait

    def hover(self,widget,position=None):
        position=position or widget.rect().center()
        QToolTip.hideText();self.app.processEvents()
        self.app.sendEvent(widget,QHelpEvent(QEvent.Type.ToolTip,position,widget.mapToGlobal(position)))
        self.app.processEvents()

    def test_similar_option_lives_only_in_mode_menu(self):
        bar=self.window.search_bar
        self.assertFalse(hasattr(bar,'expand_toggle'))
        # Teil R7: Knopf ausgeblendet und dauerhaft an (versteckte Einstellung holt ihn zurück).
        self.assertNotIn(bar.expand_check,bar.mode.menu_.actions());self.assertFalse(bar.expand_check.isVisibleTo(bar))
        bar.expand_check.setChecked(True);self.assertTrue(bar.expand_check.isChecked())

    def test_hover_over_long_result_summary_and_group_never_shows_text_dump(self):
        w=self.window;w.preview_button.setChecked(False)
        self.transport.responses=[page([hit(name='Synthetisches Dokument.pdf')],1)]
        w.search_input.setText(' AND '.join(['Synthetisch']*30));w.start_search()
        self.wait(lambda:not w.jobs and not w.prefetch_pending)
        for widget in (w.results_heading,w.total,w.result_status.summary):
            with self.subTest(widget=type(widget).__name__):
                self.hover(widget)
                self.assertFalse(QToolTip.isVisible())
        w.proxy.set_sections(True,{'universal':'Technischer Status '*100})
        group=w.proxy.index(0,0)
        self.assertIsNone(group.data(Qt.ItemDataRole.ToolTipRole))
        self.hover(w.table.viewport(),w.table.visualRect(group).center())
        self.assertFalse(QToolTip.isVisible())
        self.hover(w.search_bar.interpretation)
        self.assertTrue(QToolTip.isVisible())
        # Auftrag 44 O2 (2): die gekürzte Zeile zeigt die ganze Formel im Tooltip.
        self.assertTrue(w.search_bar.interpretation.elided())
        # Auftrag 44 Nacharbeit (8): nach der Formel steht immer der volle Umfang.
        formula, _, scope = QToolTip.text().partition('\n')
        self.assertEqual(formula, ' · '.join(['Synthetisch']*30))
        self.assertIn('in name or content', scope)
        QToolTip.hideText()

    def test_preview_metadata_and_title_do_not_expose_long_hover(self):
        self.enterContext(using_region("de_DE"))
        from document_search.search.models import SearchHit
        pane=self.window.preview;self.window.preview_button.setChecked(True)
        hit=SearchHit('Synthetisch '+('Beispiel '*80)+'.pdf','/Synthetisch/Beispiel.pdf','',False,size=1024)
        pane.show_details(hit,None,'Synthetisch')
        for row in range(pane.metadata.rowCount()):
            item=pane.metadata.item(row,1)
            if pane.metadata.item(row,0).text()=='Size':self.assertIn('1.024',item.toolTip())
            elif item.widget is not None:
                self.assertFalse(item.toolTip())
                pane.metadata_scroll.ensureWidgetVisible(item.widget);self.app.processEvents()
                self.hover(item.widget,item.widget.rect().center())
                self.assertFalse(QToolTip.isVisible())

    def test_late_dynamic_tooltips_are_blocked_but_exact_bytes_remain_visible(self):
        self.enterContext(using_region("de_DE"))
        from document_search.search.models import SearchHit
        w=self.window;w.preview_button.setChecked(False)
        w.model.append_rows([(SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False,size=1024),None)])
        w.start_panel.hide();self.app.processEvents()
        for target in (w.table.viewport(),w.table.horizontalHeader(),w.tiles.view.viewport(),w.preview.message,w.preview.title):
            target.setToolTip('Synthetische technische Information\n'*80)
            self.hover(target)
            self.assertFalse(QToolTip.isVisible())
        index=w.proxy.index(0,3);w.table.scrollTo(index);self.app.processEvents()
        self.hover(w.table.viewport(),w.table.visualRect(index).center())
        self.assertTrue(QToolTip.isVisible())
        self.assertIn('1.024',QToolTip.text());self.assertNotIn('\n',QToolTip.text())
        QToolTip.hideText()

    def test_f5_escape_and_saved_query_survive_the_button_column(self):
        from document_search.search.nas_query import NasQuery
        import threading
        w=self.window;w.activateWindow();w.search_input.setFocus();QTest.qWait(20)
        w.load_saved_search(dict(schema=2,nas_query=NasQuery(text='Synthetisch',expand=True).to_dict(),result_filters={}),execute=False)
        self.assertTrue(w.expand_check.isChecked())
        self.transport.responses=[page([hit(name='Synthetisch.pdf')])]
        QTest.keyClick(w.search_input,Qt.Key.Key_F5)
        self.wait(lambda:w.model.rowCount()==1 and not w.jobs and not w.prefetch_pending)
        entered=threading.Event();release=threading.Event();self.addCleanup(release.set)
        original=self.transport.post
        def slow(parameters):
            entered.set();release.wait(2);return original(parameters)
        self.transport.post=slow;self.transport.responses=[page([hit(name='Synthetisch Zweite.pdf')])]
        w.search_input.setText('Synthetisch Zweite');QTest.keyClick(w.search_input,Qt.Key.Key_F5)
        self.wait(entered.is_set)
        QTest.keyClick(w.search_input,Qt.Key.Key_Escape)
        self.assertIn('Search canceled',w.status.text());self.assertTrue(w.search_button.isEnabled())
        release.set();self.wait(lambda:not w.jobs and not w.prefetch_pending)

    def test_native_status_refresh_runs_off_ui_and_retains_exact_selection(self):
        from dataclasses import replace
        import threading
        from unittest.mock import Mock
        from document_search.drive.native_storage import NativeStorage,NativeMetadataCache
        from document_search.drive.paths import PathResolver,PathMapping
        from document_search.search.models import SearchHit
        from document_search.storage_status import storage_status
        evidence=NativeStorage(attributes=0x420,path_attributes=0x420,reparse_tag=0x9000601a,
            logical_size=1024,cloud_state=9,syncroot_ok=True,standard_hresult=0,on_disk_bytes=1024,pin_state=0)
        current=[evidence];threads=[]
        def capture(path):threads.append(threading.get_ident());return current[0]
        reader=NativeMetadataCache(capture)
        self.service.resolver=PathResolver((PathMapping('/Synthetisch',r'X:\Synthetisch'),),canonicalize=lambda p:p,native_reader=reader,root_probe=lambda _:True)
        hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False,source='drive',doc_id='drive:synthetic')
        path=self.service.resolver.resolve(hit.share_path)
        w=self.window;w.start_panel.hide();w.model.append_rows([(hit,path)])
        w.table.setCurrentIndex(w.proxy.index(0,0));w.preview_button.setChecked(False);self.app.processEvents()
        current[0]=replace(evidence,attributes=0x80420,path_attributes=0x80420,pin_state=1)
        w.storage_refresh.refresh()
        self.wait(lambda:not w.jobs and w.storage_refresh.task is None)
        self.assertEqual(w.selected()[0],hit)
        self.assertEqual(storage_status(w.selected()[1]).text,'Always available locally')
        self.assertTrue(all(n!=threading.get_ident() for n in threads))
        before=w.activity.sequence
        w.storage_refresh.refresh();self.wait(lambda:not w.jobs and w.storage_refresh.task is None)
        self.assertFalse(any(r['kind']=='selection_restore' for r in w.activity.records if r['nummer']>before))


    def test_refresh_keeps_cache_priority_and_cannot_undo_cache_cleanup(self):
        from dataclasses import replace
        from unittest.mock import Mock,patch
        import threading
        from document_search.drive.native_storage import NativeStorage
        from document_search.drive.paths import PathResolver,PathMapping,Availability
        from document_search.search.models import SearchHit
        from document_search.storage_status import storage_status
        local=NativeStorage(attributes=0x420,path_attributes=0x420,reparse_tag=0x9000601a,
            logical_size=1024,cloud_state=9,syncroot_ok=True,standard_hresult=0,on_disk_bytes=1024,pin_state=0)
        online=replace(local,attributes=0x401620,path_attributes=0x401620,reparse_tag=0x9000401a,cloud_state=0x39,on_disk_bytes=0)
        current=[local];blocked=[False];entered=threading.Event();release=threading.Event()
        self.addCleanup(release.set)
        reader=Mock()
        def get(path,refresh=False):
            if blocked[0] and refresh:entered.set();release.wait(2)
            return current[0]
        reader.get.side_effect=get
        self.service.resolver=PathResolver((PathMapping('/Synthetisch',r'X:\Synthetisch'),),canonicalize=lambda p:p,native_reader=reader,root_probe=lambda _:True)
        hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False,source='drive',doc_id='drive:synthetic-cache',size=1024,modified='1')
        store=self.service.storage()
        store.fetch(hit.source,hit.doc_id,hit.name,1024,'1',lambda target:target.write_bytes(b'x'*1024),threading.Event())
        w=self.window;w.preview_button.setChecked(False);w.start_panel.hide()
        w.model.append_rows([(hit,self.service.route(hit))]);w.table.setCurrentIndex(w.proxy.index(0,0));self.app.processEvents()
        with patch.object(self.service,'remote_file',side_effect=AssertionError('No NAS download')):
            current[0]=online;w.storage_refresh.refresh();self.wait(lambda:not w.jobs and w.storage_refresh.task is None)
            self.assertEqual(w.selected()[1].availability,Availability.CACHED)
            current[0]=local;w.storage_refresh.refresh();self.wait(lambda:not w.jobs and w.storage_refresh.task is None)
            self.assertEqual(storage_status(w.selected()[1]).icon,'local_available')
            current[0]=online;w.storage_refresh.refresh();self.wait(lambda:not w.jobs and w.storage_refresh.task is None)
            self.assertEqual(w.selected()[1].availability,Availability.CACHED)
            blocked[0]=True;w.storage_refresh.refresh();self.wait(entered.is_set)
            self.assertTrue(store.remove(store.key(hit.source,hit.doc_id)))
            w.files.update_path(hit,self.service.route(hit))
            release.set();self.wait(lambda:not w.jobs and w.storage_refresh.task is None)
        self.assertEqual(w.selected()[1].availability,Availability.ONLINE)
        self.assertEqual(storage_status(w.selected()[1]).text,'Online only')
        self.assertEqual(w.selected()[0],hit)


    def test_native_refresh_retains_verified_smb_without_network_probe(self):
        from unittest.mock import Mock
        from document_search.drive.native_storage import NativeStorage
        from document_search.drive.paths import PathResolver,PathMapping,ResolvedPath
        from document_search.search.models import SearchHit
        reader=Mock();reader.get.return_value=NativeStorage(error='path_unavailable')
        resolver=PathResolver((PathMapping('/Synthetisch',r'X:\Synthetisch'),),
            (PathMapping('/Synthetisch','\\\\files.example.invalid\\Synthetisch'),),smb_fallback=True,
            canonicalize=lambda p:p,native_reader=reader,root_probe=lambda _:True)
        resolver.exists=Mock(side_effect=AssertionError('No SMB probe during native polling'))
        self.service.resolver=resolver
        hit=SearchHit('Beispiel.pdf','/Synthetisch/Beispiel.pdf','',False)
        path=ResolvedPath('\\\\files.example.invalid\\Synthetisch\\Beispiel.pdf',False,smb_verified=True)
        w=self.window;w.preview_button.setChecked(False);w.start_panel.hide()
        w.model.append_rows([(hit,path)]);w.table.setCurrentIndex(w.proxy.index(0,0));self.app.processEvents()
        w.storage_refresh.refresh();self.wait(lambda:not w.jobs and w.storage_refresh.task is None)
        self.assertEqual(w.selected()[1],path)
        resolver.exists.assert_not_called()


class NativeStatusViews(unittest.TestCase):
    from tests.test_storage_icons import StorageViewsTests as _views
    setUpClass=classmethod(_views.setUpClass.__func__)
    setUp=_views.setUp
    tearDown=_views.tearDown
    wait=_views.wait
    badge_rect=_views.badge_rect
    fractional_reference=_views.fractional_reference
    assert_rendered_badge=_views.assert_rendered_badge

    def test_full_sync_cloud_states_nas_only_and_unknown_in_actual_pixels(self):
        from dataclasses import replace
        from unittest.mock import patch
        from PySide6.QtCore import QRect
        from document_search.drive.native_storage import NativeStorage
        from document_search.drive.paths import Availability,ResolvedPath
        from document_search.search.models import SearchHit
        from document_search.storage_status import storage_diagnosis
        local=NativeStorage(attributes=0x20,path_attributes=0x20,reparse_tag=0,logical_size=1024,cloud_state=0,syncroot_ok=False)
        hydrated=NativeStorage(attributes=0x420,path_attributes=0x420,reparse_tag=0x9000601a,logical_size=1024,
            cloud_state=9,syncroot_ok=True,standard_hresult=0,on_disk_bytes=1024,pin_state=0)
        examples=[(local,Availability.LOCAL,'synology_pinned','Always available locally','universal'),
            (replace(local,syncroot_ok=True,syncroot_hresult=0),Availability.LOCAL,'synology_pinned','Always available locally','universal'),
            (replace(local,attributes=0x30,path_attributes=0x30,logical_size=None),Availability.LOCAL,'synology_pinned','Always available locally','universal'),
            (replace(hydrated,attributes=0x430,path_attributes=0x430,logical_size=None,on_disk_bytes=0),Availability.LOCAL,'local_available','Local','universal'),
            (replace(hydrated,attributes=0x80430,path_attributes=0x80430,logical_size=None,on_disk_bytes=0,pin_state=1),Availability.PINNED,'synology_pinned','Always available locally','universal'),
            (replace(hydrated,attributes=0x401630,path_attributes=0x401630,logical_size=None,cloud_state=0x39,reparse_tag=0x9000401a,on_disk_bytes=0),Availability.ONLINE,'online_cloud','Online only','universal'),
            (hydrated,Availability.LOCAL,'local_available','Local','drive'),
            (replace(hydrated,attributes=0x80420,path_attributes=0x80420,pin_state=1),Availability.PINNED,'synology_pinned','Always available locally','drive'),
            (replace(hydrated,attributes=0x401620,path_attributes=0x401620,cloud_state=0x39,reparse_tag=0x9000401a,on_disk_bytes=0),Availability.ONLINE,'online_cloud','Online only','drive'),
            (None,None,'online_cloud','Online only','universal'),
            (None,None,'online_cloud','Online only','drive')]
        rows=[]
        for n,(native,state,asset,text,source) in enumerate(examples):
            hit=SearchHit(f'Synthetisch {n}.pdf',f'/Synthetisch/Beispiel {n}.pdf','',bool(native and native.attributes & 0x10),source=source)
            path=ResolvedPath(rf'X:\Synthetisch\Beispiel {n}.pdf',True,state,native_storage=native,drive_mapping=True) if native else None
            rows.append((hit,path))
            diagnosis=storage_diagnosis(hit,path)
            self.assertEqual((diagnosis['asset_id'],diagnosis['status_text']),(asset,text))
            self.assertEqual(diagnosis['pin_proven'],bool(native and native.classification()[0]=='pinned'))
        w=self.window;w.model.clear();w.model.append_rows(rows)
        for mode in ('compact','snippets','tiles_medium','tiles_large'):
            w.set_result_view(mode)
            w.proxy.sort(0,Qt.SortOrder.DescendingOrder if mode.startswith('tiles_') else Qt.SortOrder.AscendingOrder)
            self.app.processEvents();QTest.qWait(20)
            view=w.tiles.view if mode.startswith('tiles_') else w.table
            with patch.object(w.service.resolver,'resolve',side_effect=AssertionError('No metadata in paint')),patch.object(w.service,'remote_file',side_effect=AssertionError('No download')):
                for n,example in enumerate(examples):
                    index=w.proxy.mapFromSource(w.model.index(n,0))
                    view.scrollTo(index);self.app.processEvents()
                    backdrop=None
                    if mode.startswith('tiles_'):
                        # Compare at the actual scrolled position, including
                        # the coloured folder behind a translucent cloud.
                        with patch('document_search.ui.tiles.thumbnail_badge',return_value=''):
                            backdrop=view.viewport().grab().toImage()
                    image=view.viewport().grab().toImage()
                    asset=example[2];rect=self.badge_rect(index,mode)
                    with self.subTest(mode=mode,index=n):self.assert_rendered_badge(image,rect,asset,backdrop if example[0] and example[0].attributes & 0x10 else None)
                    if asset=='synology_pinned':
                        from tests.test_storage_icons import raster
                        dpr=image.devicePixelRatio()
                        area=QRect(round(rect.x()*dpr),round(rect.y()*dpr),round(rect.width()*dpr),round(rect.height()*dpr))
                        reference=self.fractional_reference(image,rect,asset).copy(area) if dpr!=round(dpr) else raster(asset,area.width())
                        check=[(x,y) for x in range(reference.width()) for y in range(reference.height())
                               if reference.pixelColor(x,y).alpha()>240 and min(reference.pixelColor(x,y).getRgb()[:3])>190
                               and max(reference.pixelColor(x,y).getRgb()[:3])-min(reference.pixelColor(x,y).getRgb()[:3])<50]
                        self.assertTrue(check,'Reference must contain a visible white check')
                        self.assertTrue(any(min(image.pixelColor(area.x()+x,area.y()+y).getRgb()[:3])>180
                            and max(image.pixelColor(area.x()+x,area.y()+y).getRgb()[:3])-min(image.pixelColor(area.x()+x,area.y()+y).getRgb()[:3])<70 for x,y in check))

    def test_badges_have_transparent_corners_and_packaging_keeps_original_assets(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage,QColor,QPainter
        from document_search.ui.storage_icons import ASSET_FILES,draw_status_badge
        from pathlib import Path
        base=QColor('#607080')
        for asset in ASSET_FILES:
            image=QImage(24,24,QImage.Format.Format_RGB32);image.fill(base)
            painter=QPainter(image);draw_status_badge(painter,QRectF(4,4,16,16),asset);painter.end()
            self.assertEqual(image.pixelColor(4,4),base)
            self.assertEqual(image.pixelColor(3,3),base)
        builder=(Path(__file__).resolve().parents[1]/'scripts/build_windows.py').read_text(encoding='utf-8')
        self.assertIn("document_search/ui/resources",builder)
        self.assertIn("PySide6.QtSvg",builder)


class MetadataPlanTests(unittest.TestCase):
    from tests.test_testlauf_erweiterung import ExtendedUiTests as _fixture
    setUpClass=classmethod(_fixture.setUpClass.__func__)
    setUp=_fixture.setUp
    tearDown=_fixture.tearDown
    run_steps=_fixture.run_steps
    add_hits=_fixture.add_hits

    def test_status_plan_can_disable_content_previews_before_selecting(self):
        from unittest.mock import patch
        self.window.preview_button.setChecked(True)
        rows=self.add_hits(1,local=True)
        with patch.object(self.service,'preview',side_effect=AssertionError('No document contents')) as preview:
            code,report=self.run_steps([
                dict(aktion='einstellung',schluessel='preview_visible',wert=False),
                dict(aktion='markiere_treffer',name=rows[0][0].name)])
        self.assertEqual(code,0,report)
        self.assertFalse(self.window.preview_button.isChecked())
        preview.assert_not_called()
        self.assertEqual(report['laufzeit']['version'],__import__('document_search').__version__)

    def test_targeted_windows_plans_and_visibility_types_are_validated(self):
        from pathlib import Path
        import json
        from document_search.testlauf import validate_plan
        from document_search.errors import ConfigurationError
        root=Path(__file__).resolve().parents[1]/'tests/fixtures/beispiele/nacharbeit-0272'
        for path in root.glob('*.json'):validate_plan(json.loads(path.read_text(encoding='utf-8')))
        for value in (0,1,'false',None):
            with self.assertRaises(ConfigurationError):validate_plan([dict(aktion='einstellung',schluessel='preview_visible',wert=value)])
