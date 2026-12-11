"""Acceptance recorder exercises production widgets and fake NAS reads offscreen."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QImage, QDesktopServices
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
from document_search import external, observations
from document_search.drive.paths import Availability, ResolvedPath
from document_search.errors import ConfigurationError
from document_search.search.models import SearchHit
from document_search.testlauf import validate_plan
from document_search.testlauf_widgets import menu_data
from document_search.testlauf_validation import EXTRA_KEYS
from document_search.preview.reader import Preview
from tests import test_testlauf as fixture
from tests.fakes import FakeToolCatalog
from tests.test_pdf_viewer import pages_pdf


def step(action,**values):
    return dict(aktion=action,**values)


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
            code,report=self.run_steps([step('oberflaeche',bereich='einrichtungshilfe',schritt=i) for i in range(1,6)])
        self.assertEqual(code,0,report);save.assert_not_called();request.assert_not_called()
        for index,record in enumerate(report['schritte'],1):
            values=record['messwerte'];self.assertEqual(values['schritt'],index)
            self.assertEqual(len(values['schritte']),5);self.assertIn('bild',values)
            self.assertIn('dauer_ms',values);self.assertFalse(values['modal'])

    def test_multi_selection_and_recursive_menu_order_failure(self):
        rows=self.add_hits()
        names=[h.name for h,_ in rows]
        code,report=self.run_steps([step('markiere_mehrere',namen=names),step('kontextmenue')])
        self.assertEqual(code,0,report)
        self.assertEqual(len(self.window.selected_rows()),2)
        entries=report['schritte'][-1]['messwerte']['eintraege']
        self.assertFalse(entries[0]['fett'])
        copy=next(e for e in entries if e['text']=='Kopieren')
        self.assertTrue(copy['untermenue'])
        expected=[e['text'] for e in entries if not e['trenner']]
        expected[0],expected[1]=expected[1],expected[0]
        code,report=self.run_steps([step('kontextmenue',erwartet=expected)])
        self.assertEqual(code,1)
        self.assertIn('Reihenfolge',report['schritte'][0]['fehler']['meldung'])
        self.assertTrue(report['schritte'][0]['messwerte']['eintraege'])

    def test_unique_folder_selection_and_display_assertions(self):
        rows=self.add_hits(1)
        h=rows[0][0]
        self.window.model.append_rows([(replace(h,nas_path='/Freigabe/Zwei/'+h.name,share_path='/Freigabe/Zwei/'+h.name),None)])
        code,report=self.run_steps([step('markiere_treffer',name=h.name,ordner_enthaelt='/Ordner'),
            step('pruefe',groesse_text='1 KB',oeffnen_ueber_enthaelt='Nur online')])
        self.assertEqual(code,0,report)
        self.assertEqual(self.window.selected()[0].share_path,h.share_path)

    def test_filter_picker_synonyms_and_real_single_editor_cancel(self):
        self.window.nas_filters.add(dict(field='SYNOMDExtension',operator='exact',value='txt',end=''))
        code,report=self.run_steps([step('filterauswahl',suchtext='format',waehle='SYNOMDExtension'),
            step('filterauswahl',suchtext='label'),step('filterauswahl',suchtext='ordner'),step('alle_filter')])
        self.assertEqual(code,0,report)
        measures=[s['messwerte'] for s in report['schritte']]
        self.assertEqual(measures[0]['eintraege'][0]['synonym_hinweis'],'Format')
        self.assertIn('filterdialog',measures[0])
        self.assertEqual(measures[0]['filterdialog']['zeilen'][0]['feldname'],'SYNOMDExtension')
        self.assertEqual(measures[1]['eintraege'][0]['synonym_hinweis'],'Label')
        self.assertTrue(measures[2]['eintraege'])
        self.assertIn('Gesucht wird mit',measures[3]['klartext'])
        self.assertIn('ueberlappung',measures[3]['zeilen'][0])
        self.assertEqual(len(self.window.nas_filters.extra_criteria),1)

    def test_special_field_dialogs_labels_and_kind_are_measured_and_cancelled(self):
        code,report=self.run_steps([step('filterauswahl',suchtext='label',waehle='labels'),
            step('filterauswahl',suchtext='ordner',waehle='kind')])
        self.assertEqual(code,0,report)
        self.assertEqual([r['messwerte']['filterdialog']['zeilen'][0]['feldname'] for r in report['schritte']],['labels','kind'])
        self.assertFalse(self.window.nas_filters.base.labels)
        self.assertEqual(self.window.nas_filters.kind,'all')

    def test_all_views_columns_settings_and_environment(self):
        original_layout_view = self.window.layout_settings.value('result_view')
        original_configured_view = self.window.config.result_view
        steps=[step('ansicht',wert=v) for v in ('details','fundstellen','kacheln_mittel','kacheln_gross')]
        steps += [step('spalten'),step('fenster'),step('einstellung',schluessel='result_view',wert='tiles_medium'),
                  step('einstellung',schluessel='doubleclick_action',wert='download'),step('einstellung',schluessel='hide_recycle',wert=False)]
        code,report=self.run_steps(steps)
        self.assertEqual(code,0,report)
        self.assertEqual(self.window.tiles.mode, 'tiles_medium')
        self.assertEqual(self.window.layout_settings.value('result_view'), original_layout_view)
        self.assertEqual(self.window.config.result_view, original_configured_view)
        self.assertTrue(self.window.filters.values().exclude_recycle)
        self.assertTrue(report['bildschirme'])
        self.assertIn('schriftgroesse',report)
        self.assertNotIn('dsm_url',report['einstellungen'])
        self.assertTrue(report['schritte'][4]['messwerte']['spalten'])
        self.assertIn('horizontaler_scrollbalken',report['schritte'][4]['messwerte'])

    def test_native_calls_counted_since_previous_assertion_and_step_attribution(self):
        code,report=self.run_steps([step('suchwort',wert='Beispiel'),step('suchen'),step('warten_bis',timeout_s=3),
            step('pruefe',nas_aufruf_anzahl=dict(api='SYNO.Finder.FileIndexing.Search',methode='search',vergleich='mindestens',wert=1)),
            step('pruefe',nas_aufruf_anzahl=dict(api='SYNO.Finder.FileIndexing.Search',methode='search',vergleich='gleich',wert=0))])
        self.assertEqual(code,0,report)
        self.assertTrue(all(isinstance(c['schritt'],int) and c['schritt']>0 for c in report['nas_aufrufe']))
        self.assertEqual(report['schritte'][-1]['messwerte']['nas_aufruf_anzahl'],0)
        code,report=self.run_steps([step('pruefe',nas_aufruf_anzahl=dict(api='x',methode='y',vergleich='gleich',wert=1))])
        self.assertEqual(code,1)

    def test_file_station_browser_recorded_complete_encoded_url(self):
        rows=self.add_hits(1)
        with patch.object(QDesktopServices,'openUrl',side_effect=AssertionError('Kein Browser')):
            code,report=self.run_steps([step('markiere_treffer',name=rows[0][0].name),step('aktion',name='in_file_station')])
        self.assertEqual(code,0,report)
        measure=report['schritte'][-1]['messwerte']
        self.assertEqual(measure['weg'],'browser')
        self.assertIn('launchParam=',measure['ziel'])
        self.assertIn('%20',measure['ziel'])
        self.assertFalse(measure['oeffnungen'][0]['ausgefuehrt'])

    def test_drive_browser_and_shift_doubleclick_use_actual_slots(self):
        rows=self.add_hits(1,source='drive')
        with patch.object(QDesktopServices,'openUrl') as opened:
            code,report=self.run_steps([step('markiere_treffer',name=rows[0][0].name),step('aktion',name='in_drive'),
                step('aktion',name='doppelklick',taste='umschalt')])
            opened.assert_not_called()
        self.assertEqual(code,0,report)
        self.assertTrue(all('launchParam=file_id%3D' in r['messwerte']['ziel'] for r in report['schritte'][1:]))

    def test_local_file_folder_local_browser_and_opt_in_dispatch(self):
        rows=self.add_hits(1,local=True)
        h,p=rows[0]
        self.local_resolver(rows)
        self.service.startfile=Mock()
        self.service.reveal_files=Mock()
        with patch('document_search.drive.windows_files.console_process') as process:
            code,report=self.run_steps([step('markiere_treffer',name=h.name),step('aktion',name='oeffnen'),step('aktion',name='im_ordner_zeigen')])
            process.popen.assert_not_called()
        self.assertEqual(code,0,report)
        self.service.startfile.assert_not_called()
        self.service.reveal_files.assert_not_called()
        self.assertEqual(report['schritte'][-1]['messwerte']['explorer_dateien'],[p.path])
        code,report=self.run_steps([step('aktion',name='im_ordner_zeigen',ausfuehren=True)])
        self.assertEqual(code,0,report)
        self.service.reveal_files.assert_called_once_with((p.path,))
        self.assertTrue(report['schritte'][0]['messwerte']['oeffnungen'][0]['ausgefuehrt'])
        # The actual browser helper must be intercepted before executable lookup.
        self.runner=__import__('document_search.testlauf',fromlist=['Testlauf']).Testlauf(self.window,[step('fenster')],self.root/'extra')
        self.runner.start()
        with patch('document_search.drive.windows_files.browser_executable',side_effect=AssertionError('Lookup verboten')):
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
        code,report=self.run_steps([step('markiere_treffer',name=h.name),step('aktion',name='herunterladen'),step('ablage',vorgang='liste')])
        self.assertEqual(code,0,report)
        measured=report['schritte'][1]['messwerte']
        self.assertFalse(measured['bestaetigung'])
        downloaded=measured['heruntergeladen'][0]
        self.assertEqual((self.root/'report/downloads'/downloaded['name']).read_bytes(),content)
        self.assertEqual(downloaded['sha256'],hashlib.sha256(content).hexdigest())
        self.assertEqual(len(report['schritte'][2]['messwerte']['eintraege']),1)
        self.assertEqual(self.service.config.download_directory,self.config.download_directory)
        self.assertNotIn('PRIVATE-SID',json.dumps(report))
        code,report=self.run_steps([step('ablage',vorgang='leeren',bestaetigt=True)])
        self.assertEqual(code,0,report)
        self.assertEqual(report['schritte'][0]['messwerte']['eintraege'],[])

    def test_pdf_search_reports_every_real_jump_visible_bounds_and_counter(self):
        pane=self.window.preview
        self.window.preview_button.setChecked(True)
        pane.show_preview(Preview('pdf',pages_pdf([['Synthetic match'],['Synthetic match again']])),'Beispiel.pdf')
        self.app.processEvents()
        code,report=self.run_steps([step('pdf_suche',wort='Synthetic',weiter=2,zurueck=1,timeout_s=3)])
        self.assertEqual(code,0,report)
        jumps=report['schritte'][0]['messwerte']['spruenge']
        self.assertEqual(len(jumps),4)
        self.assertEqual([r['zaehler'] for r in jumps],['1 / 2','2 / 2','1 / 2','2 / 2'])
        self.assertTrue(all(r['sichtbar'] and r['rechteck']['breite']>0 for r in jumps),jumps)
        self.assertEqual([r['seite'] for r in jumps],[1,2,1,2])

    def test_short_lived_unowned_window_detected_between_steps(self):
        transient=QWidget()
        transient.setWindowTitle('Synthetisches Kurzfenster')
        self.addCleanup(transient.close)
        QTimer.singleShot(60,lambda:(transient.show(),transient.hide()))
        code,report=self.run_steps([step('scrollen',richtung='runter',seiten=1,warten_ms=150),step('fenster')])
        self.assertEqual(code,0,report)
        events=report['schritte'][1]['messwerte']['erschienene_fenster']
        event=next(e for e in events if e['titel']=='Synthetisches Kurzfenster')
        self.assertFalse(event['besitzer_vorhanden'])
        self.assertNotIn('Synthetisches Kurzfenster',[e['titel'] for e in report['schritte'][1]['messwerte']['fenster']])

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
            # Auftrag 44 S: Leeren zu Beginn des Bildlauf-Schritts statt nach festen 350 ms, und erst wenn die
            # sichtbaren Kacheln ein Bild haben. Unter Last fiel das Leeren sonst in den Schritt „ansicht“ oder vor
            # die ersten Anfragen; dann zählte „scrollen“ keine wiederholte Anfrage.
            from document_search.testlauf_steps import ExtendedSteps
            original=ExtendedSteps.scroll_step
            def loaded():
                tiles=self.window.tiles
                visible=list(tiles.visible_indexes())
                hits=[i.data(Qt.ItemDataRole.UserRole) for i in visible]
                return bool(visible) and not tiles.jobs and all(
                    tiles.image(hit) is not None or tiles.key(hit) in tiles.failures for hit in hits)
            def scroll_step(runner,current):
                deadline=time.monotonic()+10
                while not loaded() and time.monotonic()<deadline:
                    QTest.qWait(20)
                self.assertTrue(loaded(),'Kacheln vor dem Bildlauf nicht geladen')
                QTimer.singleShot(0,evict)
                return original(runner,current)
            with patch.object(ExtendedSteps,'scroll_step',scroll_step):
                code,report=self.run_steps([step('ansicht',wert='kacheln_mittel'),step('scrollen',richtung='hoch',seiten=3,warten_ms=200)])
        self.assertEqual(code,0,report)
        stats=report['schritte'][1]['messwerte']
        self.assertGreaterEqual(stats['wiederholte_kachelanfragen'],1,stats)
        self.assertGreater(stats['zaehler']['nas_thumbnail'],1)
        self.assertIn('bild_vor_ersatz_geleert',stats['zaehler'])
        self.assertGreater(stats['zaehler']['cache_speicher'],0)

    def test_whole_screen_capture_saves_all_screens_as_one_artifact(self):
        from PySide6.QtGui import QPixmap
        pix=QPixmap(20,20);pix.fill(Qt.GlobalColor.blue)
        # Offscreen has no desktop pixels. Only the OS capture is faked.
        screen=self.app.primaryScreen()
        with patch.object(type(screen),'grabWindow',return_value=pix):
            code,report=self.run_steps([step('bildschirmfoto',name='bildschirm')])
        self.assertEqual(code,0,report)
        self.assertTrue((self.root/'report/bildschirm.png').is_file())
        self.assertEqual(report['schritte'][0]['messwerte']['bildschirme'],len(self.app.screens()))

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
        with patch('document_search.drive.windows_files.browser_executable',side_effect=AssertionError('Kein Browser')):
            code,report=self.run_steps([step('markiere_treffer',name=hit.name),
                step('aktion',name='vorschau_laden'),step('aktion',name='im_browser_anzeigen')])
        self.assertEqual(code,0,report)
        self.assertTrue(self.window.preview.content_ready())
        self.assertEqual(self.window.preview.image_pixmap.width(),2)
        self.assertEqual(report['schritte'][1]['messwerte']['weg'],'ablage')
        self.assertEqual(report['schritte'][2]['messwerte']['weg'],'browser')

    def test_ctrl_doubleclick_overrides_browser_preference(self):
        rows=self.add_hits(1,local=True)
        self.local_resolver(rows)
        self.service.startfile=Mock()
        code,report=self.run_steps([step('markiere_treffer',name=rows[0][0].name),
            step('einstellung',schluessel='doubleclick_action',wert='browser'),
            step('aktion',name='doppelklick',taste='strg')])
        self.assertEqual(code,0,report)
        self.assertEqual(report['schritte'][-1]['messwerte']['oeffnungen'][0]['art'],'datei')
        self.service.startfile.assert_not_called()

    def test_timed_out_action_cannot_open_during_next_opted_in_action(self):
        rows=self.add_hits(1,source='drive')
        extra=replace(rows[0][0],name='Zweite.txt',source='universal',share_path='/Beispiele/Zweite.txt',doc_id='synthetic-second')
        self.window.model.append_rows([(extra,None)])
        original=self.service.browser_lookup
        calls=[]
        def slow(hit,cancelled):
            calls.append(hit.doc_id)
            if len(calls)==1: time.sleep(.12)
            return original(hit,cancelled)
        with patch.object(self.service,'browser_lookup',side_effect=slow),patch.object(QDesktopServices,'openUrl',return_value=True) as opened:
            code,report=self.run_steps([step('markiere_treffer',name=rows[0][0].name),
                step('aktion',name='in_drive',timeout_s=.02),
                step('markiere_treffer',name=extra.name,quelle='universal'),
                step('aktion',name='in_file_station',ausfuehren=True)],policy='weiter')
        self.assertEqual(code,1,report)
        self.assertEqual(report['schritte'][1]['fehler']['typ'],'TimeoutError')
        self.assertTrue(report['schritte'][3]['ok'],report)
        opened.assert_called_once()
        events=report['schritte'][3]['messwerte']['oeffnungen']
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]['schritt'],4)

    def test_report_write_failure_restores_external_boundary(self):
        from document_search.testlauf import Testlauf
        runner=Testlauf(self.window,[step('fenster')],self.root/'cannot-write',report=self.report)
        self.runner=runner
        with patch.object(self.report,'write',side_effect=OSError('Synthetischer Schreibfehler')):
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
        self.assertEqual(counters.values.get('cache_datentraeger'),1)
        target=QPixmap(300,300);target.fill(Qt.GlobalColor.white)
        painter=QPainter(target)
        option=QStyleOptionViewItem();option.rect=target.rect();option.fontMetrics=tiles.view.fontMetrics()
        delegate=tiles.view.itemDelegate()
        delegate.paint(painter,option,index)
        tiles.cache.memory.clear();tiles.cache.bytes=0
        delegate.paint(painter,option,index)
        painter.end()
        self.assertEqual(counters.values.get('bild_vor_ersatz_geleert'),1)
        self.assertGreater(counters.values.get('cache_speicher',0),0)


class ValidationTests(unittest.TestCase):
    def test_complete_example_contains_every_new_step_and_validates(self):
        from document_search.testlauf import load_plan
        root = Path(__file__).resolve().parents[1]
        plans = (
            load_plan(root / 'tests/fixtures/beispiele/abnahme-beispiel.json'),
            load_plan(root / 'tests/fixtures/pruefplaene/0430-auftrag-41.json'),
            load_plan(root / 'tests/fixtures/pruefplaene/0440-auftrag-42.json'),
            load_plan(root / 'tests/fixtures/pruefplaene/0460-echter-weg.json'),
            load_plan(root / 'tests/fixtures/pruefplaene/0470-rechtschreibung.json'),  # Teil S-a
            load_plan(root / 'tests/fixtures/pruefplaene/0480-suchwoerter-bedienung.json'),  # Teil S-b
            load_plan(root / 'tests/fixtures/pruefplaene/0481-wie-getippt.json'),  # Teil S-c
            load_plan(root / 'tests/fixtures/pruefplaene/0490-schreibweisen.json'),  # Teil S-d
            load_plan(root / 'tests/fixtures/pruefplaene/0520-schreibweisen-inhalt.json'),  # Abnahme S-e
            load_plan(root / 'tests/fixtures/pruefplaene/0500a-haenger-messung.json'),  # Teil Q-a
            load_plan(root / 'tests/fixtures/pruefplaene/0500b-haenger-beheben.json'),  # Teil Q-b
            load_plan(root / 'tests/fixtures/pruefplaene/0500c-startbild.json'),  # Teil Q-c
            load_plan(root / 'tests/fixtures/pruefplaene/0540-zeichnen.json'),  # Teil Z1
            load_plan(root / 'tests/fixtures/pruefplaene/0530-laden-speicher.json'),  # Abnahme L
            load_plan(root / 'tests/fixtures/pruefplaene/0550-fundstelle.json'),  # Teil Z2
            load_plan(root / 'tests/fixtures/pruefplaene/0620-kleine-punkte.json'),  # Auftrag 44 K
            load_plan(root / 'tests/fixtures/pruefplaene/0610-begriffe.json'),  # Auftrag 44 B
            validate_plan([  # Auftrag 44 O1, Plan 0600 folgt separat.
                step('operatoren_funktion', suchtext='ODER(Rechnung; Angebot)',
                     anfrage='(Rechnung || Angebot)', woerter=['Rechnung', 'Angebot']),
                step('echt_operatoren_funktion', suchtext='ODER(Rechnung; Angebot)',
                     alte_form='Rechnung OR Angebot'),
            ]),
            validate_plan([  # Auftrag 44 O2, Ergänzungen für Plan 0600.
                step('operatoren_hilfe', muster=['ODER(Rechnung; Quittung)']),
                step('operatoren_argument', suchtext='ODER(a; ', cursor=8, funktion='ODER', fett='[Wort2]'),
                step('operatoren_fehler', suchtext='NICHT(a;b)', meldung='NICHT erwartet ein Argument', bereich=[7, 8]),
                step('operatoren_formel', suchtext='Strom a OR b', formel='Strom · ODER(a; b)', woerter=['Strom', 'a', 'b']),
                step('operatoren_umbruch', suchtext='ODER(a; b)', gekuerzt=False),
                step('operatoren_paar', suchtext='ODER(a; b) OR c', cursor=5, paar=[[4, 5], [9, 10]],
                     alte_operatoren=[[11, 13]]),
                step('operatoren_platzhalter', suchtext='ODER(a; [Wort2])', platzhalter=[[8, 15]], formel='ODER(a)'),
            ]),
            validate_plan([  # Auftrag 44 O3, Ergänzungen für Plan 0600.
                step('operatoren_begriffe', suchtext='ODER(Vertrag; Angebot) NICHT(Entwurf)',
                     begriffe={'Vertrag': ['Kontrakt'], 'Entwurf': ['Skizze']},
                     erwartet={'Vertrag': ['Kontrakt'], 'Entwurf': []}, weggelassen=0),
                step('operatoren_begriffe_menue', suchtext='ODER(Rechnung; Angebot)', wort='Rechnung',
                     begriffe_mindestens=1),
                step('echt_operatoren_begriffe', suchtext='ODER(Rechnung; Angebot)'),
            ]),
            validate_plan([  # Auftrag 44 Nacharbeit (Teil App, 9), Ergänzungen für Pläne 0600 und 0610.
                step('operatoren_namensliste', suchtext='Strom N', liste=['NICHT'], waehlen='enter',
                     danach='Strom NICHT('),
                step('operatoren_kontextmenue', suchtext='Strom Rechnung', cursor=8, eintrag='alternative',
                     text='Strom ODER(Rechnung; Begriff)', platzhalter=[[21, 28]], gesucht='Strom ODER(Rechnung)'),
                step('operatoren_umfang', suchtext='Strom', modus='name', sichtbar=True, angezeigt='im Dateinamen'),
                step('begriffe_filter', suchwort='test', rang=1),
                step('operatoren_fehler', suchtext='ODER(Rechnung; Angebot', hinweis='Klammer ergänzt'),
            ]),
        )
        actions = {step['aktion'] for plan in plans for step in plan['schritte']}
        self.assertFalse(set(EXTRA_KEYS) - actions)

    def test_every_new_action_rejects_unknown_parameters(self):
        for action in EXTRA_KEYS:
            with self.subTest(action=action),self.assertRaises(ConfigurationError):
                validate_plan([step(action,unbekannt=True)])

    def test_invalid_bounds_and_types_rejected_before_any_run(self):
        invalid=[step('scrollen',richtung='runter',seiten=v) for v in (0,51,True,1.5)]
        invalid += [step('scrollen',richtung='links',seiten=1),step('scrollen',richtung='hoch',seiten=1,warten_ms=-1),
            step('pdf_suche',wort='x',weiter=-1),step('pdf_suche',wort='',weiter=1),step('aktion',name='loeschen'),
            step('aktion',name='oeffnen',ausfuehren=1),step('ansicht',wert='riesig'),step('ablage',vorgang='leeren'),
            step('markiere_mehrere',namen=[]),step('markiere_mehrere',namen=['x','x']),
            step('bildschirmfoto',name='../escape'),step('filterauswahl',waehle='Unbekannt'),
            step('pruefe',nas_aufruf_anzahl=dict(api='x',methode='x',vergleich='gleich',wert=True)),
            step('einstellung',schluessel='hide_recycle',wert='nein')]
        for value in invalid:
            with self.subTest(step=value),self.assertRaises(ConfigurationError):validate_plan([value])

    def test_external_boundaries_including_native_shell_are_blocked(self):
        events=[]
        recorder=lambda kind,target:events.append((kind,target)) or False
        external.install(recorder)
        self.addCleanup(lambda:external.uninstall(recorder))
        with patch.object(QDesktopServices,'openUrl') as url,patch('os.startfile',create=True) as start,patch('document_search.drive.explorer.subprocess.Popen') as process:
            external.open_url('https://nas.example.invalid/?a=b%20c')
            external.open_file('synthetic.txt')
            external.reveal(['synthetic.txt'])
            from document_search.drive.explorer import reveal_files
            reveal_files(['synthetic.txt'])
            from document_search.drive.explorer import select_in_folder
            select_in_folder(['synthetic.txt'])
            url.assert_not_called();start.assert_not_called();process.assert_not_called()
        self.assertEqual([e[0] for e in events],['browser','datei','explorer','explorer','explorer'])


class CounterForTest:
    def __init__(self): self.values={}
    def count(self,kind,identity): self.values[kind]=self.values.get(kind,0)+1
