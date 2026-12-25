"""Reproducible acceptance steps, with real Qt and intercepted external effects."""
from dataclasses import replace
from unittest.mock import Mock,patch
import unittest
from PySide6.QtGui import QPixmap
from PySide6.QtCore import Qt
from tests import test_test_run_extension as fixture
from document_search.test_run import validate_plan
from document_search.errors import ConfigurationError
from document_search.search.models import SearchHit
from document_search.drive.paths import ResolvedPath
from document_search.test_run_widgets import menu_data


def step(action,**values):return dict(action=action,**values)


class AcceptanceScenarios(unittest.TestCase):
    setUpClass=classmethod(fixture.ExtendedUiTests.setUpClass.__func__)
    setUp=fixture.ExtendedUiTests.setUp
    tearDown=fixture.ExtendedUiTests.tearDown
    run_steps=fixture.ExtendedUiTests.run_steps
    add_hits=fixture.ExtendedUiTests.add_hits
    local_resolver=fixture.ExtendedUiTests.local_resolver

    def test_negative_wait_requires_the_expected_incomplete_reason(self):
        w=self.window
        w.drive.enabled=True;w.drive.available=True;w.drive.incomplete=True;w.drive.status='incomplete: Field not supported'
        code,report=self.run_steps([step('wait_until',state='incomplete',reason_contains='not supported',timeout_s=2)])
        self.assertEqual(code,0,report)
        self.assertFalse(report['steps'][0]['values']['search_complete'])
        code,report=self.run_steps([step('wait_until',state='done',timeout_s=2)])
        self.assertEqual(code,1)
        w.drive.incomplete=False
        w.drive.status='complete'
        code,report=self.run_steps([step('wait_until',state='incomplete',reason_contains='not supported',timeout_s=2)])
        self.assertEqual(code,1)

    def test_same_names_have_explicit_source_refs_in_multi_and_action(self):
        paths=[];rows=[]
        for source,folder in (('universal','A'),('drive','B')):
            root=self.root/folder;root.mkdir()
            target=root/'Gleich.txt';target.write_text('Synthetic '+folder, encoding='utf-8')
            hit=SearchHit('Gleich.txt',f'/Beispiele/{folder}/Gleich.txt','',False,source=source,doc_id=source+':synthetic',size=11)
            rows.append((hit,ResolvedPath(str(target),True)));paths.append(str(target))
        self.window.model.append_rows(rows);self.local_resolver(rows)
        refs=[dict(name=h.name,source=h.source,folder_contains='/Beispiele/'+folder) for (h,p),folder in zip(rows,('A','B'))]
        code,report=self.run_steps([step('mark_several',results=refs),step('action',name='open',results=refs[1])])
        self.assertEqual(code,0,report)
        self.assertEqual(len(report['steps'][0]['values']['selection']),2)
        self.assertEqual(report['steps'][1]['values']['openings'][0]['target'],paths[1])

    def test_four_doubleclick_modes_and_modifiers_after_new_selection(self):
        rows=self.add_hits(1,local=True,source='drive');self.local_resolver(rows)
        h,p=rows[0]
        for mode in ('open','browser','download','preview'):
            code,report=self.run_steps([step('setting',key='doubleclick_action',value=mode),
                step('mark_results',name=h.name,source=h.source),step('action',name='double_click')])
            self.assertEqual(code,0,(mode,report))
            stats=report['steps'][-1]['values']
            self.assertEqual(stats['event_target'],mode)
            if mode=='preview':self.assertEqual(stats['preview_state'],'loaded')
            elif mode=='download':self.assertEqual(len(stats['downloaded']),1)
            else:self.assertEqual(stats['openings'][0]['kind'],'file' if mode=='open' else 'browser')
        for key,event in (('ctrl','file'),('shift_key','browser')):
            code,report=self.run_steps([step('mark_results',name=h.name,source=h.source),step('action',name='double_click',key=key)])
            self.assertEqual(code,0,report)
            self.assertEqual(report['steps'][-1]['values']['openings'][0]['kind'],event)

    def test_desktop_waits_for_browser_and_does_not_claim_file_marking(self):
        from document_search import windows_foreground
        calls=[]
        def foreground():
            calls.append(1);return 'explorer' if len(calls)<3 else 'browser'
        pix=QPixmap(20,20);pix.fill(Qt.GlobalColor.blue)
        with patch.object(windows_foreground,'foreground_kind',side_effect=foreground),patch.object(windows_foreground,'focus_kind',return_value=True) as focus,patch.object(type(self.app.primaryScreen()),'grabWindow',return_value=pix):
            code,report=self.run_steps([step('desktop_screenshot',name='browser-proof',foreground='browser',focus=True,timeout_s=2)])
        self.assertEqual(code,0,report)
        focus.assert_called_once_with('browser')
        self.assertEqual(report['steps'][0]['values']['foreground'],'browser')
        self.assertFalse(report['steps'][0]['values']['file_station_marking_confirmed'])

    def test_validation_limits_real_execution_and_ambiguous_ref_schemas(self):
        for value in (step('action',name='open',run=True),step('action',name='in_drive',run=True),
                step('mark_several',names=['a'],results=[dict(name='a')]),
                step('wait_until',state='incomplete'),step('wait_until',state='done',reason_contains='x')):
            with self.subTest(value=value),self.assertRaises(ConfigurationError):validate_plan([value])
        for action in ('in_file_station','show_in_folder'):
            validate_plan([step('action',name=action,run=True)])

    def test_foreground_class_needs_browser_process_not_electron(self):
        from document_search.windows_foreground import window_kind
        for process in ('Code.exe','electron.exe','unknown.exe',''):
            self.assertEqual(window_kind('Chrome_WidgetWin_1',process),'other')
        self.assertEqual(window_kind('Chrome_WidgetWin_1',r'C:\Applications\msedge.exe'),'browser')
        self.assertEqual(window_kind('MozillaWindowClass','firefox.exe'),'browser')
        self.assertEqual(window_kind('CabinetWClass','explorer.exe'),'explorer')
        self.assertEqual(window_kind('Qt683QWindowIcon','python.exe'),'other')
        self.assertEqual(window_kind('Qt683QWindowIcon',own_process=True),'app')

    def test_context_menu_exact_order_for_each_source_folder_and_multi(self):
        from document_search.test_run_widgets import menu_data
        w=self.window
        cases=[('universal','/Beispiele/Beispiel.pdf',False),('drive','/mydrive/Beispiel.pdf',False),
               ('drive','/shared-with-me/Beispiel.pdf',False),('universal','/Beispiele/Ordner',True)]
        for source,path,is_dir in cases:
            w.model.clear()
            hit=SearchHit('Ordner' if is_dir else 'Beispiel.pdf',path,'',is_dir,source=source,doc_id=source+':synthetic')
            w.model.append_rows([(hit,None)]);w.table.setCurrentIndex(w.proxy.index(0,0))
            menu=w.result_context_menu(hit,None)
            data=[a for a in menu_data(menu) if not a['divider']]
            expected=['Open','Show in folder','Download','Process with OCR …','Copy','File information']
            expected+=([] if is_dir else ['Load preview (Size unknown)'])
            expected+=['View in browser','Show in File Station','Open in Synology Drive','Check path mapping']
            self.assertEqual(next(a for a in data if a['text']=='Open in Synology Drive')['active'],source=='drive')
            self.assertEqual(next(a for a in data if a['text']=='Show in File Station')['active'],source!='drive')
            self.assertEqual([a['text'] for a in data],expected)
            self.assertFalse(next(a for a in data if a['text']=='Show in folder')['active'])
            self.assertTrue(next(a for a in data if a['text']=='Show in folder')['tooltip'])
            columns=w.result_column_menu()
            self.assertIs(columns.parent(),w)
            column=[action for action in columns.column_categories['general'].actions() if action.isCheckable()][1]
            before=column.isChecked();column.trigger()
            self.assertNotEqual(before,column.isChecked())
            columns.deleteLater()
            menu.deleteLater()
        self.add_hits(2,local=True)
        w.table.selectAll();hit,path=w.selected()
        menu=w.result_context_menu(hit,path)
        self.assertEqual([a.text() for a in menu.actions() if not a.isSeparator()],
            ['Open','Show in folder','Download','Process with OCR …','Copy','File information','Load previews for selection','Clear selection'])
        menu.deleteLater()

    def test_shipped_targeted_plans_validate_and_limit_external_effects(self):
        from pathlib import Path
        import json
        plans=list((Path(__file__).resolve().parents[1]/'tests/fixtures/examples/acceptance-0271').glob('*.json'))
        self.assertEqual(len(plans),5)
        real=[]
        for path in plans:
            value=json.loads(path.read_text(encoding='utf-8'))
            validate_plan(value)
            real.extend(s['name'] for s in value['steps'] if s.get('run'))
        self.assertEqual(real,['show_in_folder','in_file_station'])

    def test_report_separates_parallel_http_durations_from_ui_wall_time(self):
        from document_search.test_run_report import RunReport,RecordedTransport
        from tests.test_client import FakeTransport
        import json
        report=RunReport();transport=RecordedTransport(FakeTransport(*[dict(success=True,data={})]*3),report)
        for api,method in (('SYNO.API.Info','query'),('SYNO.Finder.FileIndexing.Search','search'),('SYNO.Finder.File.Thumbnail','get')):
            transport.post(dict(api=api,method=method))
        report.write(self.root/'timing')
        value=json.loads((self.root/'timing/report.json').read_text(encoding='utf-8'))
        self.assertTrue(value['network_sum_is_no_wall_time'])
        self.assertEqual(set(value['network_time_groups']),{'search','thumbnail','metadata'})
        for group in value['network_time_groups'].values():
            self.assertEqual(group['calls'],1)
            self.assertGreaterEqual(group['total_ms'],0)

    def test_drive_hit_limit_remains_incomplete_after_production_status_formatting(self):
        from document_search.drive.api import DriveResult
        w=self.window;w.drive.enabled=True
        with patch.object(w.drive,'current',return_value=True):
            w.drive.completed(1,'drive',(True,DriveResult((),False,'Treffergrenze erreicht'),(),[]))
        code,report=self.run_steps([step('wait_until',state='done',timeout_s=2)])
        self.assertEqual(code,1)
        code,report=self.run_steps([step('wait_until',state='incomplete',reason_contains='Treffergrenze',timeout_s=2)])
        self.assertEqual(code,0,report)
