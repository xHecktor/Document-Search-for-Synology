"""Acceptance recorder exercises production widgets and fake NAS reads offscreen."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QImage, QDesktopServices
from PySide6.QtWidgets import QWidget
from document_search import external, observations
from document_search.drive.paths import Availability, ResolvedPath
from document_search.errors import ConfigurationError
from document_search.search.models import SearchHit
from document_search.test_run import validate_plan
from document_search.test_run_validation import EXTRA_KEYS
from document_search.preview.reader import Preview
from tests.waiting import COMPLETION_TIMEOUT, wait_for
from tests import test_test_run as fixture
from tests.fakes import FakeToolCatalog
from tests.test_pdf_viewer import pages_pdf


def step(action,**values):
    return dict(action=action,**values)


class ScenarioToolCatalog(FakeToolCatalog):
    def __init__(self, config):
        self.config = config

    def provider(self, identifier, config=None):
        # The model inventory uses the provider directly, even for an absent tool.
        return SimpleNamespace(
            config=self.config() if config is None else config,
            probe=lambda event, updates=False: self.quick_info(identifier),
            active_root=lambda: None,
        )


class ExtendedUiTests(unittest.TestCase):
    setUpClass=classmethod(fixture.UiScenarioTests.setUpClass.__func__)
    def setUp(self):
        self.enterContext(patch('document_search.ui.tool_updates.ToolCatalog', new=ScenarioToolCatalog))
        self.enterContext(patch('document_search.search.mythes.installation_roots', return_value=()))
        fixture.UiScenarioTests.setUp(self)
        original=self.backend.post
        def post(values):
            if values['api']=='SYNO.FileStation.List':
                self.backend.calls.append(dict(values))
                return dict(success=True,data=dict(files=[dict(isdir=False,additional=dict(size=1234,time=dict(mtime=100)))]))
            return original(values)
        self.backend.post=post
    tearDown=fixture.UiScenarioTests.tearDown
    run_steps=fixture.UiScenarioTests.run_steps

    def add_hits(self,count=2,*,source='universal',local=False):
        hits=[]
        for i in range(count):
            name=f'Beispiel {i}.txt'
            hit=SearchHit(name,f'/Freigabe/Ordner/{name}',f'/Freigabe/Ordner/{name}',False,
                          size=1234,modified='100',source=source,doc_id=f'drive:synthetic-{i}' if source=='drive' else f'synthetic-{i}')
            path=None
            if local:
                target=self.root/name
                target.write_text('Synthetische Daten',encoding='utf-8')
                path=ResolvedPath(str(target),True,Availability.LOCAL)
            hits.append((hit,path))
        self.window.model.append_rows(hits)
        self.window.start_panel.hide()
        self.app.processEvents()
        return hits

    def local_resolver(self,rows):
        routes={h.share_path:p for h,p in rows}
        self.service.resolver.validated=Mock(side_effect=lambda path:(routes[path],None))
        self.service.resolver.open=Mock(side_effect=lambda path,**kw: self.service.resolver.validated(path)[0])
        # Keep the real open path and just supply synthetic mapping boundaries.
        def local_open(hit,containing_folder=False):
            route=routes[hit.share_path]
            if containing_folder: external.reveal((route.path,),self.service.reveal_files)
            else: external.open_file(route.path,self.service.startfile)
            return route
        self.service.open=local_open

    def test_setup_surface_reaches_all_steps_without_writes_or_installation(self):
        with patch.object(self.window.settings_store,'save') as save,patch.object(self.window.tool_updates,'request') as request:
            code,report=self.run_steps([step('interface',area='setup_guide',step=i) for i in range(1,6)])
        self.assertEqual(code,0,report);save.assert_not_called();request.assert_not_called()
        for index,record in enumerate(report['steps'],1):
            values=record['values'];self.assertEqual(values['step'],index)
            self.assertEqual(len(values['steps']),5);self.assertIn('picture',values)
            self.assertIn('duration_ms',values);self.assertFalse(values['modal'])

    def test_multi_selection_and_recursive_menu_order_failure(self):
        rows=self.add_hits()
        names=[h.name for h,_ in rows]
        code,report=self.run_steps([step('mark_several',names=names),step('context_menu')])
        self.assertEqual(code,0,report)
        self.assertEqual(len(self.window.selected_rows()),2)
        entries=report['steps'][-1]['values']['entries']
        self.assertFalse(entries[0]['bold'])
        copy=next(e for e in entries if e['text']=='Copy')
        self.assertTrue(copy['submenu'])
        expected=[e['text'] for e in entries if not e['divider']]
        expected[0],expected[1]=expected[1],expected[0]
        code,report=self.run_steps([step('context_menu',expected=expected)])
        self.assertEqual(code,1)
        self.assertIn('order',report['steps'][0]['error']['message'])
        self.assertTrue(report['steps'][0]['values']['entries'])

    def test_unique_folder_selection_and_display_assertions(self):
        rows=self.add_hits(1)
        h=rows[0][0]
        self.window.model.append_rows([(replace(h,nas_path='/Freigabe/Zwei/'+h.name,share_path='/Freigabe/Zwei/'+h.name),None)])
        code,report=self.run_steps([step('mark_results',name=h.name,folder_contains='/Ordner'),
            step('check',size_text='1 KB',open_via_contains='Online only')])
        self.assertEqual(code,0,report)
        self.assertEqual(self.window.selected()[0].share_path,h.share_path)

    def test_filter_picker_synonyms_and_real_single_editor_cancel(self):
        self.window.nas_filters.add(dict(field='SYNOMDExtension',operator='exact',value='txt',end=''))
        code,report=self.run_steps([step('filter_selection',search_text='format',choose='SYNOMDExtension'),
            step('filter_selection',search_text='label'),step('filter_selection',search_text='folder'),step('all_filters')])
        self.assertEqual(code,0,report)
        measures=[s['values'] for s in report['steps']]
        self.assertEqual(measures[0]['entries'][0]['synonym_notice'],'Format')
        self.assertIn('filter_dialog',measures[0])
        self.assertEqual(measures[0]['filter_dialog']['rows'][0]['field_name'],'SYNOMDExtension')
        self.assertEqual(measures[1]['entries'][0]['synonym_notice'],'Label')
        self.assertTrue(measures[2]['entries'])
        self.assertIn('Searching with',measures[3]['plain_text'])
        self.assertIn('overlap',measures[3]['rows'][0])
        self.assertEqual(len(self.window.nas_filters.extra_criteria),1)

    def test_special_field_dialogs_labels_and_kind_are_measured_and_cancelled(self):
        code,report=self.run_steps([step('filter_selection',search_text='label',choose='labels'),
            step('filter_selection',search_text='folder',choose='kind')])
        self.assertEqual(code,0,report)
        self.assertEqual([r['values']['filter_dialog']['rows'][0]['field_name'] for r in report['steps']],['labels','kind'])
        self.assertFalse(self.window.nas_filters.base.labels)
        self.assertEqual(self.window.nas_filters.kind,'all')

    def test_all_views_columns_settings_and_environment(self):
        original_layout_view = self.window.layout_settings.value('result_view')
        original_configured_view = self.window.config.result_view
        steps=[step('view',value=v) for v in ('details','matches','tiles_medium','tiles_large')]
        steps += [step('columns'),step('window'),step('setting',key='result_view',value='tiles_medium'),
                  step('setting',key='doubleclick_action',value='download'),step('setting',key='hide_recycle',value=False)]
        code,report=self.run_steps(steps)
        self.assertEqual(code,0,report)
        self.assertEqual(self.window.tiles.mode, 'tiles_medium')
        self.assertEqual(self.window.layout_settings.value('result_view'), original_layout_view)
        self.assertEqual(self.window.config.result_view, original_configured_view)
        self.assertTrue(self.window.filters.values().exclude_recycle)
        self.assertTrue(report['screens'])
        self.assertIn('font_size',report)
        self.assertNotIn('dsm_url',report['settings'])
        self.assertTrue(report['steps'][4]['values']['columns'])
        self.assertIn('horizontal_scroll_bar',report['steps'][4]['values'])

    def test_native_calls_counted_since_previous_assertion_and_step_attribution(self):
        code,report=self.run_steps([step('search_word',value='Beispiel'),step('search'),step('wait_until',timeout_s=3),
            step('check',nas_call_count=dict(api='SYNO.Finder.FileIndexing.Search',method='search',comparison='min',value=1)),
            step('check',nas_call_count=dict(api='SYNO.Finder.FileIndexing.Search',method='search',comparison='equal',value=0))])
        self.assertEqual(code,0,report)
        self.assertTrue(all(isinstance(c['step'],int) and c['step']>0 for c in report['nas_calls']))
        self.assertEqual(report['steps'][-1]['values']['nas_call_count'],0)
        code,report=self.run_steps([step('check',nas_call_count=dict(api='x',method='y',comparison='equal',value=1))])
        self.assertEqual(code,1)

    def test_file_station_browser_recorded_complete_encoded_url(self):
        rows=self.add_hits(1)
        with patch.object(QDesktopServices,'openUrl',side_effect=AssertionError('no browser')):
            code,report=self.run_steps([step('mark_results',name=rows[0][0].name),step('action',name='in_file_station')])
        self.assertEqual(code,0,report)
        measure=report['steps'][-1]['values']
        self.assertEqual(measure['way'],'browser')
        self.assertIn('launchParam=',measure['target'])
        self.assertIn('%20',measure['target'])
        self.assertFalse(measure['openings'][0]['executed'])

    def test_drive_browser_and_shift_doubleclick_use_actual_slots(self):
        rows=self.add_hits(1,source='drive')
        with patch.object(QDesktopServices,'openUrl') as opened:
            code,report=self.run_steps([step('mark_results',name=rows[0][0].name),step('action',name='in_drive'),
                step('action',name='double_click',key='shift_key')])
            opened.assert_not_called()
        self.assertEqual(code,0,report)
        self.assertTrue(all('launchParam=file_id%3D' in r['values']['target'] for r in report['steps'][1:]))

    def test_local_file_folder_local_browser_and_opt_in_dispatch(self):
        rows=self.add_hits(1,local=True)
        h,p=rows[0]
        self.local_resolver(rows)
        self.service.startfile=Mock()
        self.service.reveal_files=Mock()
        with patch('document_search.drive.windows_files.console_process') as process:
            code,report=self.run_steps([step('mark_results',name=h.name),step('action',name='open'),step('action',name='show_in_folder')])
            process.popen.assert_not_called()
        self.assertEqual(code,0,report)
        self.service.startfile.assert_not_called()
        self.service.reveal_files.assert_not_called()
        self.assertEqual(report['steps'][-1]['values']['explorer_files'],[p.path])
        code,report=self.run_steps([step('action',name='show_in_folder',run=True)])
        self.assertEqual(code,0,report)
        self.service.reveal_files.assert_called_once_with((p.path,))
        self.assertTrue(report['steps'][0]['values']['openings'][0]['executed'])
        # The actual browser helper must be intercepted before executable lookup.
        self.runner=__import__('document_search.test_run',fromlist=['test run']).TestRun(self.window,[step('window')],self.root/'extra')
        self.runner.start()
        with patch('document_search.drive.windows_files.browser_executable',side_effect=AssertionError('lookup forbidden')):
            from document_search.drive.windows_files import open_in_browser
            open_in_browser(p.path)
        self.runner.cancel()
        while not self.runner.done: self.app.processEvents()

    def test_download_in_report_folder_with_confirmation_hash_and_real_storage(self):
        h=self.add_hits(1)[0][0]
        self.window.config=replace(self.window.config,open_online_external_mb=0)
        self.service.config=self.window.config
        self.service.remote_file=self.service.__class__.remote_file.__get__(self.service)
        original=self.backend.post
        content=b'Synthetic bytes'
        def post(values):
            if values['api']=='SYNO.FileStation.List':
                self.backend.calls.append(dict(values))
                return dict(success=True,data=dict(files=[dict(isdir=False,additional=dict(size=len(content),time=dict(mtime=100)))]))
            return original(values)
        self.backend.post=post
        def stream(values,**kwargs):
            self.backend.calls.append(dict(values)); yield content
        self.backend.stream=stream
        code,report=self.run_steps([step('mark_results',name=h.name),step('action',name='download'),step('downloads',operation='list')])
        self.assertEqual(code,0,report)
        measured=report['steps'][1]['values']
        self.assertFalse(measured['confirmation'])
        downloaded=measured['downloaded'][0]
        self.assertEqual((self.root/'report/downloads'/downloaded['name']).read_bytes(),content)
        self.assertEqual(downloaded['sha256'],hashlib.sha256(content).hexdigest())
        self.assertEqual(len(report['steps'][2]['values']['entries']),1)
        self.assertEqual(self.service.config.download_directory,self.config.download_directory)
        self.assertNotIn('PRIVATE-SID',json.dumps(report))
        code,report=self.run_steps([step('downloads',operation='clear',confirmed=True)])
        self.assertEqual(code,0,report)
        self.assertEqual(report['steps'][0]['values']['entries'],[])

    def test_pdf_search_reports_every_real_jump_visible_bounds_and_counter(self):
        pane=self.window.preview
        self.window.preview_button.setChecked(True)
        pane.show_preview(Preview('pdf',pages_pdf([['Synthetic match'],['Synthetic match again']])),'Beispiel.pdf')
        self.app.processEvents()
        code,report=self.run_steps([step('pdf_search',word='Synthetic',forward=2,back=1,timeout_s=3)])
        self.assertEqual(code,0,report)
        jumps=report['steps'][0]['values']['jumps']
        self.assertEqual(len(jumps),4)
        self.assertEqual([r['counter'] for r in jumps],['1 / 2','2 / 2','1 / 2','2 / 2'])
        self.assertTrue(all(r['visible'] and r['rectangle']['width']>0 for r in jumps),jumps)
        self.assertEqual([r['page'] for r in jumps],[1,2,1,2])

    def test_short_lived_unowned_window_detected_between_steps(self):
        transient=QWidget()
        transient.setWindowTitle('Synthetisches Kurzfenster')
        self.addCleanup(transient.close)
        QTimer.singleShot(60,lambda:(transient.show(),transient.hide()))
        code,report=self.run_steps([step('scroll',direction='down',pages=1,wait_ms=150),step('window')])
        self.assertEqual(code,0,report)
        events=report['steps'][1]['values']['appeared_windows']
        event=next(e for e in events if e['title']=='Synthetisches Kurzfenster')
        self.assertFalse(event['owner_present'])
        self.assertNotIn('Synthetisches Kurzfenster',[e['title'] for e in report['steps'][1]['values']['window']])

    def test_scroll_counters_duplicate_real_thumbnail_requests_disk_and_memory(self):
        from document_search.thumbnails.cache import ThumbnailCache
        self.add_hits(16)
        self.window.tiles.cache=ThumbnailCache(self.root/'miniatures')
        image=QImage(10,10,QImage.Format.Format_RGB32); image.fill(Qt.GlobalColor.blue)
        def thumbnail(*args):
            observations.count('nas_thumbnail')
            return image
        with patch('document_search.ui.tiles.load_thumbnail',side_effect=thumbnail):
            # Force another real task for the same visible tile during scrolling,
            # rather than just asserting a counter we set in the test.
            def evict():
                cache=self.window.tiles.cache
                cache.memory.clear();cache.bytes=0
                for path in cache.root.glob('*.png'): path.unlink()
                self.window.tiles.schedule()
            # Clear at the start of the scrolling step instead of after a fixed 350 ms, and only when the visible tiles
            # have an image. Under load the clearing otherwise fell into the step “view” or before the first
            # requests; then “scroll” counted no repeated request.
            from document_search.test_run_steps import ExtendedSteps
            original=ExtendedSteps.scroll_step
            def loaded():
                tiles=self.window.tiles
                visible=list(tiles.visible_indexes())
                hits=[i.data(Qt.ItemDataRole.UserRole) for i in visible]
                return bool(visible) and not tiles.jobs and all(
                    tiles.image(hit) is not None or tiles.key(hit) in tiles.failures for hit in hits)
            def scroll_step(runner,current):
                wait_for(loaded, state=lambda: f'tile jobs={len(self.window.tiles.jobs)}')
                QTimer.singleShot(0,evict)
                return original(runner,current)
            with patch.object(ExtendedSteps,'scroll_step',scroll_step):
                code,report=self.run_steps([step('view',value='tiles_medium'),step('scroll',direction='up',pages=3,wait_ms=200)])
        self.assertEqual(code,0,report)
        stats=report['steps'][1]['values']
        self.assertGreaterEqual(stats['repeated_tile_requests'],1,stats)
        self.assertGreater(stats['counter']['nas_thumbnail'],1)
        self.assertIn('image_cleared_before_replacement',stats['counter'])
        self.assertGreater(stats['counter']['cache_memory'],0)

    def test_whole_screen_capture_saves_all_screens_as_one_artifact(self):
        from PySide6.QtGui import QPixmap
        pix=QPixmap(20,20);pix.fill(Qt.GlobalColor.blue)
        # Offscreen has no desktop pixels. Only the OS capture is faked.
        screen=self.app.primaryScreen()
        with patch.object(type(screen),'grabWindow',return_value=pix):
            code,report=self.run_steps([step('desktop_screenshot',name='screen')])
        self.assertEqual(code,0,report)
        self.assertTrue((self.root/'report/screen.png').is_file())
        self.assertEqual(report['steps'][0]['values']['screens'],len(self.app.screens()))

    def test_preview_load_and_local_browser_actions_use_real_file_controller(self):
        rows=self.add_hits(1)
        hit=replace(rows[0][0],name='Synthetisch.png',extension='png')
        self.window.model.clear()
        self.window.model.append_rows([(hit,None)])
        # A bare path is not an app-cache proof. The independent metadata refresh
        # must be able to validate the same synthetic copy regardless of timing.
        from PySide6.QtCore import QBuffer,QByteArray,QIODevice
        picture=QImage(2,2,QImage.Format.Format_RGB32);picture.fill(Qt.GlobalColor.white)
        data=QByteArray();buffer=QBuffer(data);buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        self.assertTrue(picture.save(buffer,'PNG'));buffer.close()
        payload=bytes(data).ljust(hit.size,b'\0')
        def remote(candidate,event,**options):
            return self.service.storage().fetch(candidate.source,candidate.share_path,candidate.name,
                candidate.size,candidate.modified,lambda target:target.write_bytes(payload),event)
        self.service.remote_file=remote
        with patch('document_search.drive.windows_files.browser_executable',side_effect=AssertionError('no browser')):
            code,report=self.run_steps([step('mark_results',name=hit.name),
                step('action',name='preview_loading'),step('action',name='show_in_browser')])
        self.assertEqual(code,0,report)
        self.assertTrue(self.window.preview.content_ready())
        self.assertEqual(self.window.preview.image_pixmap.width(),2)
        self.assertEqual(report['steps'][1]['values']['way'],'downloads')
        self.assertEqual(report['steps'][2]['values']['way'],'browser')

    def test_ctrl_doubleclick_overrides_browser_preference(self):
        rows=self.add_hits(1,local=True)
        self.local_resolver(rows)
        self.service.startfile=Mock()
        code,report=self.run_steps([step('mark_results',name=rows[0][0].name),
            step('setting',key='doubleclick_action',value='browser'),
            step('action',name='double_click',key='ctrl')])
        self.assertEqual(code,0,report)
        self.assertEqual(report['steps'][-1]['values']['openings'][0]['kind'],'file')
        self.service.startfile.assert_not_called()

    def test_timed_out_action_cannot_open_during_next_opted_in_action(self):
        rows=self.add_hits(1,source='drive')
        extra=replace(rows[0][0],name='Zweite.txt',source='universal',share_path='/Beispiele/Zweite.txt',doc_id='synthetic-second')
        self.window.model.append_rows([(extra,None)])
        original=self.service.browser_lookup
        calls=[]
        def slow(hit,cancelled):
            calls.append(hit.doc_id)
            if len(calls) == 1 and not cancelled.wait(COMPLETION_TIMEOUT):
                raise AssertionError('The timed-out lookup was not cancelled')
            return original(hit,cancelled)
        with patch.object(self.service,'browser_lookup',side_effect=slow),patch.object(QDesktopServices,'openUrl',return_value=True) as opened:
            code,report=self.run_steps([step('mark_results',name=rows[0][0].name),
                step('action',name='in_drive',timeout_s=.02),
                step('mark_results',name=extra.name,source='universal'),
                step('action',name='in_file_station',run=True)],policy='continue')
        self.assertEqual(code,1,report)
        self.assertEqual(report['steps'][1]['error']['type'],'TimeoutError')
        self.assertTrue(report['steps'][3]['ok'],report)
        opened.assert_called_once()
        events=report['steps'][3]['values']['openings']
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['step'],4)

    def test_report_write_failure_restores_external_boundary(self):
        from document_search.test_run import TestRun
        runner=TestRun(self.window,[step('window')],self.root/'cannot-write',report=self.report)
        self.runner=runner
        with patch.object(self.report,'write',side_effect=OSError('synthetic write error')):
            codes=[]
            runner.finished.connect(codes.append)
            runner.start()
        self.assertEqual(codes,[1])
        self.assertFalse(external.recording())
        self.assertFalse(observations.active())
        self.assertEqual(self.service.config.download_directory,self.config.download_directory)

    def test_cache_hits_and_delegate_observe_image_loss(self):
        from document_search.thumbnails.cache import ThumbnailCache
        from PySide6.QtGui import QPainter, QPixmap
        from PySide6.QtWidgets import QStyleOptionViewItem
        self.add_hits(1)
        self.window.set_result_view('tiles_medium',save=False)
        tiles=self.window.tiles
        tiles.cache=ThumbnailCache(self.root/'counted-cache')
        index=tiles.visible_indexes()[0]
        key=tiles.key(index.data(Qt.ItemDataRole.UserRole))
        image=QImage(8,8,QImage.Format.Format_RGB32);image.fill(Qt.GlobalColor.blue)
        counters=CounterForTest()
        observations.set_sink(counters.count)
        self.addCleanup(lambda:observations.set_sink(None))
        tiles.cache.put(key,image)
        tiles.cache.memory.clear();tiles.cache.bytes=0
        self.assertIsNotNone(tiles.cache.get(key))
        self.assertEqual(counters.values.get('cache_disk'),1)
        target=QPixmap(300,300);target.fill(Qt.GlobalColor.white)
        painter=QPainter(target)
        option=QStyleOptionViewItem();option.rect=target.rect();option.fontMetrics=tiles.view.fontMetrics()
        delegate=tiles.view.itemDelegate()
        delegate.paint(painter,option,index)
        tiles.cache.memory.clear();tiles.cache.bytes=0
        delegate.paint(painter,option,index)
        painter.end()
        self.assertEqual(counters.values.get('image_cleared_before_replacement'),1)
        self.assertGreater(counters.values.get('cache_memory',0),0)


class ValidationTests(unittest.TestCase):
    def test_every_step_of_the_table_names_a_function_with_its_arguments(self):
        import inspect

        from document_search.test_run_actions import OWN_STEPS, STEPS, step_function
        from document_search.test_run import TestRun
        self.assertFalse(set(STEPS) & set(OWN_STEPS))
        for action, (_, _, arguments) in STEPS.items():
            with self.subTest(action):
                names = [name for name in arguments.split() if name != 'quiet']
                self.assertLessEqual(set(names), {'runner', 'step', 'action'})
                inspect.signature(step_function(action)).bind(*names)
        for action, method in OWN_STEPS.items():
            with self.subTest(action):
                inspect.signature(getattr(TestRun, method)).bind(None, {})

    def test_complete_example_contains_every_new_step_and_validates(self):
        from document_search.test_run import load_plan
        root = Path(__file__).resolve().parents[1]
        plans = (
            load_plan(root / 'tests/fixtures/examples/acceptance-example.json'),
            load_plan(root / 'tests/fixtures/test_plans/0430-task-41.json'),
            load_plan(root / 'tests/fixtures/test_plans/0440-task-42.json'),
            load_plan(root / 'tests/fixtures/test_plans/0460-real-way.json'),
            load_plan(root / 'tests/fixtures/test_plans/0470-spellcheck.json'),
            load_plan(root / 'tests/fixtures/test_plans/0480-search-words.json'),
            load_plan(root / 'tests/fixtures/test_plans/0481-as-typed.json'),
            load_plan(root / 'tests/fixtures/test_plans/0490-spellings.json'),
            load_plan(root / 'tests/fixtures/test_plans/0520-content-spellings.json'),
            load_plan(root / 'tests/fixtures/test_plans/0500a-stall-measurement.json'),
            load_plan(root / 'tests/fixtures/test_plans/0500b-stall-fixes.json'),
            load_plan(root / 'tests/fixtures/test_plans/0500c-splash.json'),
            load_plan(root / 'tests/fixtures/test_plans/0540-painting.json'),
            load_plan(root / 'tests/fixtures/test_plans/0530-loading-memory.json'),
            load_plan(root / 'tests/fixtures/test_plans/0550-match.json'),
            load_plan(root / 'tests/fixtures/test_plans/0620-small-items.json'),
            load_plan(root / 'tests/fixtures/test_plans/0610-terms.json'),
            load_plan(root / 'tests/fixtures/test_plans/0650-language.json'),
            validate_plan([  # test plan 0600 follows separately
                step('operators_function', search_text='ODER(Rechnung; Angebot)',
                     request='(Rechnung || Angebot)', words=['Rechnung', 'Angebot']),
                step('real_operators_function', search_text='ODER(Rechnung; Angebot)',
                     old_form='Rechnung OR Angebot'),
            ]),
            validate_plan([  # additions for test plan 0600
                step('operators_help', pattern=['ODER(Rechnung; Quittung)']),
                step('operators_argument', search_text='ODER(a; ', cursor=8, function='ODER', bold='[Wort2]'),
                step('operators_error', search_text='NICHT(a;b)', message='NICHT erwartet ein Argument', area=[7, 8]),
                step('operators_formula', search_text='Strom a OR b', formula='Strom · ODER(a; b)', words=['Strom', 'a', 'b']),
                step('operators_wrap', search_text='ODER(a; b)', shortened=False),
                step('operators_pair', search_text='ODER(a; b) OR c', cursor=5, pair=[[4, 5], [9, 10]],
                     old_operators=[[11, 13]]),
                step('operators_wildcard', search_text='ODER(a; [Wort2])', wildcard=[[8, 15]], formula='ODER(a)'),
            ]),
            validate_plan([  # additions for test plan 0600
                step('operators_terms', search_text='ODER(Vertrag; Angebot) NICHT(Entwurf)',
                     terms={'Vertrag': ['Kontrakt'], 'Entwurf': ['Skizze']},
                     expected={'Vertrag': ['Kontrakt'], 'Entwurf': []}, left_out=0),
                step('operators_terms_menu', search_text='ODER(Rechnung; Angebot)', word='Rechnung',
                     terms_min=1),
                step('real_operators_terms', search_text='ODER(Rechnung; Angebot)'),
            ]),
            validate_plan([  # additions for test plans 0600 and 0610
                step('operators_name_list', search_text='Strom N', list=['NICHT'], choose='enter',
                     afterwards='Strom NICHT('),
                step('operators_context_menu', search_text='Strom Rechnung', cursor=8, entry='alternative',
                     text='Strom ODER(Rechnung; Begriff)', wildcard=[[21, 28]], searched='Strom ODER(Rechnung)'),
                step('operators_scope', search_text='Strom', mode='name', visible=True, shown='im Dateinamen'),
                step('terms_filter', search_word='test', rank=1),
                step('operators_error', search_text='ODER(Rechnung; Angebot', notice='Klammer ergänzt'),
            ]),
        )
        actions = {step['action'] for plan in plans for step in plan['steps']}
        self.assertFalse(set(EXTRA_KEYS) - actions)

    def test_every_new_action_rejects_unknown_parameters(self):
        for action in EXTRA_KEYS:
            with self.subTest(action=action),self.assertRaises(ConfigurationError):
                validate_plan([step(action,unknown=True)])

    def test_invalid_bounds_and_types_rejected_before_any_run(self):
        invalid=[step('scroll',direction='down',pages=v) for v in (0,51,True,1.5)]
        invalid += [step('scroll',direction='links',pages=1),step('scroll',direction='up',pages=1,wait_ms=-1),
            step('pdf_search',word='x',forward=-1),step('pdf_search',word='',continue_KW=1),step('action',name='delete'),
            step('action',name='open',run=1),step('view',value='huge'),step('downloads',operation='clear'),
            step('mark_several',names=[]),step('mark_several',names=['x','x']),
            step('desktop_screenshot',name='../escape'),step('filter_selection',choose='Unbekannt'),
            step('check',nas_call_count=dict(api='x',method='x',comparison='equal',value=True)),
            step('setting',key='hide_recycle',value='no')]
        for value in invalid:
            with self.subTest(step=value),self.assertRaises(ConfigurationError):validate_plan([value])

    def test_external_boundaries_including_native_shell_are_blocked(self):
        events=[]
        recorder=lambda kind,target:events.append((kind,target)) or False
        external.install(recorder)
        self.addCleanup(lambda:external.uninstall(recorder))
        with patch.object(QDesktopServices,'openUrl') as url,patch('os.startfile',create=True) as start,patch('subprocess.Popen') as process:
            external.open_url('https://nas.example.invalid/?a=b%20c')
            external.open_file('synthetic.txt')
            external.reveal(['synthetic.txt'])
            from document_search.drive.explorer import reveal_files
            reveal_files(['synthetic.txt'])
            from document_search.drive.explorer import select_in_folder
            select_in_folder(['synthetic.txt'])
            url.assert_not_called();start.assert_not_called();process.assert_not_called()
        self.assertEqual([e[0] for e in events],['browser','file','explorer','explorer','explorer'])


class CounterForTest:
    def __init__(self): self.values={}
    def count(self,kind,identity): self.values[kind]=self.values.get(kind,0)+1
