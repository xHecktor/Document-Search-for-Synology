"""Reproducible acceptance steps, with real Qt and intercepted external effects."""
from dataclasses import replace
from unittest.mock import Mock,patch
import unittest
from PySide6.QtGui import QPixmap
from PySide6.QtCore import Qt
from tests import test_testlauf_erweiterung as fixture
from document_search.testlauf import validate_plan
from document_search.errors import ConfigurationError
from document_search.search.models import SearchHit
from document_search.drive.paths import ResolvedPath
from document_search.testlauf_widgets import menu_data


def step(action,**values):return dict(aktion=action,**values)


class AcceptanceScenarios(unittest.TestCase):
    setUpClass=classmethod(fixture.ExtendedUiTests.setUpClass.__func__)
    setUp=fixture.ExtendedUiTests.setUp
    tearDown=fixture.ExtendedUiTests.tearDown
    run_steps=fixture.ExtendedUiTests.run_steps
    add_hits=fixture.ExtendedUiTests.add_hits
    local_resolver=fixture.ExtendedUiTests.local_resolver

    def test_negative_wait_requires_the_expected_incomplete_reason(self):
        w=self.window
        w.drive.enabled=True;w.drive.available=True;w.drive.status='unvollständig: Feld nicht unterstützt'
        code,report=self.run_steps([step('warten_bis',zustand='unvollstaendig',grund_enthaelt='nicht unterstützt',timeout_s=2)])
        self.assertEqual(code,0,report)
        self.assertFalse(report['schritte'][0]['messwerte']['suche_vollstaendig'])
        code,report=self.run_steps([step('warten_bis',zustand='fertig',timeout_s=2)])
        self.assertEqual(code,1)
        w.drive.status='vollständig'
        code,report=self.run_steps([step('warten_bis',zustand='unvollstaendig',grund_enthaelt='nicht unterstützt',timeout_s=2)])
        self.assertEqual(code,1)

    def test_same_names_have_explicit_source_refs_in_multi_and_action(self):
        paths=[];rows=[]
        for source,folder in (('universal','A'),('drive','B')):
            root=self.root/folder;root.mkdir()
            target=root/'Gleich.txt';target.write_text('Synthetic '+folder, encoding='utf-8')
            hit=SearchHit('Gleich.txt',f'/Beispiele/{folder}/Gleich.txt','',False,source=source,doc_id=source+':synthetic',size=11)
            rows.append((hit,ResolvedPath(str(target),True)));paths.append(str(target))
        self.window.model.append_rows(rows);self.local_resolver(rows)
        refs=[dict(name=h.name,quelle=h.source,ordner_enthaelt='/Beispiele/'+folder) for (h,p),folder in zip(rows,('A','B'))]
        code,report=self.run_steps([step('markiere_mehrere',treffer=refs),step('aktion',name='oeffnen',treffer=refs[1])])
        self.assertEqual(code,0,report)
        self.assertEqual(len(report['schritte'][0]['messwerte']['auswahl']),2)
        self.assertEqual(report['schritte'][1]['messwerte']['oeffnungen'][0]['ziel'],paths[1])

    def test_four_doubleclick_modes_and_modifiers_after_new_selection(self):
        rows=self.add_hits(1,local=True,source='drive');self.local_resolver(rows)
        h,p=rows[0]
        for mode in ('open','browser','download','preview'):
            code,report=self.run_steps([step('einstellung',schluessel='doubleclick_action',wert=mode),
                step('markiere_treffer',name=h.name,quelle=h.source),step('aktion',name='doppelklick')])
            self.assertEqual(code,0,(mode,report))
            stats=report['schritte'][-1]['messwerte']
            self.assertEqual(stats['ereignisziel'],mode)
            if mode=='preview':self.assertEqual(stats['vorschauzustand'],'geladen')
            elif mode=='download':self.assertEqual(len(stats['heruntergeladen']),1)
            else:self.assertEqual(stats['oeffnungen'][0]['art'],'datei' if mode=='open' else 'browser')
        for taste,event in (('strg','datei'),('umschalt','browser')):
            code,report=self.run_steps([step('markiere_treffer',name=h.name,quelle=h.source),step('aktion',name='doppelklick',taste=taste)])
            self.assertEqual(code,0,report)
            self.assertEqual(report['schritte'][-1]['messwerte']['oeffnungen'][0]['art'],event)

    def test_desktop_waits_for_browser_and_does_not_claim_file_marking(self):
        from document_search import windows_foreground
        calls=[]
        def foreground():
            calls.append(1);return 'explorer' if len(calls)<3 else 'browser'
        pix=QPixmap(20,20);pix.fill(Qt.GlobalColor.blue)
        with patch.object(windows_foreground,'foreground_kind',side_effect=foreground),patch.object(windows_foreground,'focus_kind',return_value=True) as focus,patch.object(type(self.app.primaryScreen()),'grabWindow',return_value=pix):
            code,report=self.run_steps([step('bildschirmfoto',name='browser-proof',vordergrund='browser',fokussieren=True,timeout_s=2)])
        self.assertEqual(code,0,report)
        focus.assert_called_once_with('browser')
        self.assertEqual(report['schritte'][0]['messwerte']['vordergrund'],'browser')
        self.assertFalse(report['schritte'][0]['messwerte']['file_station_markierung_bestaetigt'])

    def test_validation_limits_real_execution_and_ambiguous_ref_schemas(self):
        for value in (step('aktion',name='oeffnen',ausfuehren=True),step('aktion',name='in_drive',ausfuehren=True),
                step('markiere_mehrere',namen=['a'],treffer=[dict(name='a')]),
                step('warten_bis',zustand='unvollstaendig'),step('warten_bis',zustand='fertig',grund_enthaelt='x')):
            with self.subTest(value=value),self.assertRaises(ConfigurationError):validate_plan([value])
        for action in ('in_file_station','im_ordner_zeigen'):
            validate_plan([step('aktion',name=action,ausfuehren=True)])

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
        from document_search.testlauf_widgets import menu_data
        w=self.window
        cases=[('universal','/Beispiele/Beispiel.pdf',False),('drive','/mydrive/Beispiel.pdf',False),
               ('drive','/shared-with-me/Beispiel.pdf',False),('universal','/Beispiele/Ordner',True)]
        for source,path,is_dir in cases:
            w.model.clear()
            hit=SearchHit('Ordner' if is_dir else 'Beispiel.pdf',path,'',is_dir,source=source,doc_id=source+':synthetic')
            w.model.append_rows([(hit,None)]);w.table.setCurrentIndex(w.proxy.index(0,0))
            menu=w.result_context_menu(hit,None)
            data=[a for a in menu_data(menu) if not a['trenner']]
            expected=['Öffnen','Im Ordner zeigen','Herunterladen','Mit OCR verarbeiten …','Kopieren','Dateiinformationen']
            expected+=([] if is_dir else ['Vorschau laden (Größe unbekannt)'])
            expected+=['Im Browser anzeigen','In File Station zeigen','In Synology Drive öffnen','Pfadzuordnung prüfen']
            self.assertEqual(next(a for a in data if a['text']=='In Synology Drive öffnen')['aktiv'],source=='drive')
            self.assertEqual(next(a for a in data if a['text']=='In File Station zeigen')['aktiv'],source!='drive')
            self.assertEqual([a['text'] for a in data],expected)
            self.assertFalse(next(a for a in data if a['text']=='Im Ordner zeigen')['aktiv'])
            self.assertTrue(next(a for a in data if a['text']=='Im Ordner zeigen')['tooltip'])
            columns=w.result_column_menu()
            self.assertIs(columns.parent(),w)
            column=[action for action in columns.column_categories['Allgemein'].actions() if action.isCheckable()][1]
            before=column.isChecked();column.trigger()
            self.assertNotEqual(before,column.isChecked())
            columns.deleteLater()
            menu.deleteLater()
        self.add_hits(2,local=True)
        w.table.selectAll();hit,path=w.selected()
        menu=w.result_context_menu(hit,path)
        self.assertEqual([a.text() for a in menu.actions() if not a.isSeparator()],
            ['Öffnen','Im Ordner zeigen','Herunterladen','Mit OCR verarbeiten …','Kopieren','Dateiinformationen','Vorschauen für Auswahl laden','Auswahl aufheben'])
        menu.deleteLater()

    def test_shipped_targeted_plans_validate_and_limit_external_effects(self):
        from pathlib import Path
        import json
        plans=list((Path(__file__).resolve().parents[1]/'tests/fixtures/beispiele/abnahme-0271').glob('*.json'))
        self.assertEqual(len(plans),5)
        real=[]
        for path in plans:
            value=json.loads(path.read_text(encoding='utf-8'))
            validate_plan(value)
            real.extend(s['name'] for s in value['schritte'] if s.get('ausfuehren'))
        self.assertEqual(real,['im_ordner_zeigen','in_file_station'])

    def test_report_separates_parallel_http_durations_from_ui_wall_time(self):
        from document_search.testlauf_report import RunReport,RecordedTransport
        from tests.test_client import FakeTransport
        import json
        report=RunReport();transport=RecordedTransport(FakeTransport(*[dict(success=True,data={})]*3),report)
        for api,method in (('SYNO.API.Info','query'),('SYNO.Finder.FileIndexing.Search','search'),('SYNO.Finder.File.Thumbnail','get')):
            transport.post(dict(api=api,method=method))
        report.write(self.root/'timing')
        value=json.loads((self.root/'timing/bericht.json').read_text(encoding='utf-8'))
        self.assertTrue(value['netzwerk_summe_ist_keine_wandzeit'])
        self.assertEqual(set(value['netzwerk_zeitgruppen']),{'suche','miniatur','metadaten'})
        for group in value['netzwerk_zeitgruppen'].values():
            self.assertEqual(group['aufrufe'],1)
            self.assertGreaterEqual(group['summe_ms'],0)

    def test_drive_hit_limit_remains_incomplete_after_production_status_formatting(self):
        from document_search.drive.api import DriveResult
        w=self.window;w.drive.enabled=True
        with patch.object(w.drive,'current',return_value=True):
            w.drive.completed(1,'drive',(True,DriveResult((),False,'Treffergrenze erreicht'),(),[]))
        code,report=self.run_steps([step('warten_bis',zustand='fertig',timeout_s=2)])
        self.assertEqual(code,1)
        code,report=self.run_steps([step('warten_bis',zustand='unvollstaendig',grund_enthaelt='Treffergrenze',timeout_s=2)])
        self.assertEqual(code,0,report)
