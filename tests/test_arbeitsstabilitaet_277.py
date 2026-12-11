"""Synthetic reproductions of selection, truthful downloads and worker lifetime."""
from dataclasses import replace
import hashlib
import logging
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
from PySide6.QtCore import QTimer
from document_search import diagnostics
from document_search.errors import UserCancelled,ConfigurationError
from document_search.search.facets import counts
from document_search.search.result_filters import ResultFilters
from document_search.search.models import SearchPage,SearchHit
from document_search.search.service import SearchResults
from document_search.ui.workers import Task
from tests import test_testlauf_erweiterung as acceptance
from tests.test_testlauf_erweiterung import step
from tests import test_optional_ocr as ocr_fixture


class SelectionAndDownloads(unittest.TestCase):
    setUpClass=classmethod(acceptance.ExtendedUiTests.setUpClass.__func__)
    setUp=acceptance.ExtendedUiTests.setUp
    tearDown=acceptance.ExtendedUiTests.tearDown
    run_steps=acceptance.ExtendedUiTests.run_steps
    add_hits=acceptance.ExtendedUiTests.add_hits

    def test_pending_filter_and_collapsed_sources_preserve_the_whole_selection(self):
        own=self.add_hits(1);drive=self.add_hits(2,source='drive')
        self.window.proxy.set_sections(True);self.window.proxy.collapsed={'universal','drive'};self.window.proxy.rebuild()
        self.window.apply_filters(ResultFilters(name_all='Beispiel'))
        refs=[dict(name=own[0][0].name,quelle='universal'),*[dict(name=h.name,quelle='drive') for h,p in drive]]
        code,report=self.run_steps([step('markiere_mehrere',treffer=refs)])
        self.assertEqual(code,0,report);self.assertEqual(len(self.window.selected_rows()),3)
        self.assertFalse(self.window.filter_timer.isActive())

    def test_missing_ambiguous_and_filtered_references_have_distinct_private_safe_reasons(self):
        rows=self.add_hits(1,source='drive');name=rows[0][0].name
        code,report=self.run_steps([step('markiere_treffer',name='Synthetisch fehlt')])
        self.assertEqual(code,1);self.assertIn('nicht geladen',report['schritte'][0]['fehler']['meldung'])
        self.window.model.append_rows([(replace(rows[0][0],share_path='/synthetic/other/'+name,doc_id='drive:other'),None)])
        code,report=self.run_steps([step('markiere_treffer',name=name,quelle='drive')])
        self.assertEqual(code,1);self.assertIn('mehrdeutig',report['schritte'][0]['fehler']['meldung'])
        self.window.apply_filters(ResultFilters(extensions='pdf'))
        code,report=self.run_steps([step('markiere_treffer',name=name,quelle='drive')])
        self.assertEqual(code,1);self.assertIn('Ergebnisfilter ausgeschlossen',report['schritte'][0]['fehler']['meldung'])
        self.assertNotIn(name,report['schritte'][0]['fehler']['meldung'])

    def test_two_downloads_write_distinct_files_and_recomputed_digests(self):
        rows=self.add_hits(2,source='drive');payloads={h.name:('Synthetischer Inhalt '+str(i)).encode() for i,(h,p) in enumerate(rows)}
        def prepare(hit,event,**options):return None,len(payloads[hit.name]),True
        def export(hit,event):
            target=Path(self.window.config.download_directory)/hit.name;target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(payloads[hit.name]);return target
        with patch.object(self.window.files,'prepare',side_effect=prepare),patch.object(self.service,'download_to_folder',side_effect=export):
            code,report=self.run_steps([step('markiere_mehrere',treffer=[dict(name=h.name,quelle='drive') for h,p in rows]),step('aktion',name='herunterladen')])
        self.assertEqual(code,0,report)
        values=report['schritte'][-1]['messwerte'];self.assertTrue(values['datenpruefung'])
        self.assertEqual(len(values['heruntergeladen']),2)
        for file in values['heruntergeladen']:
            self.assertEqual(file['sha256'],hashlib.sha256(payloads[file['name']]).hexdigest())
            self.assertEqual(file['groesse'],len(payloads[file['name']]))

    def test_one_failed_transfer_is_a_failed_report_even_if_another_file_exists(self):
        rows=self.add_hits(2,source='drive')
        def export(hit,event):
            if hit.name==rows[1][0].name:raise ConfigurationError('Synthetische Übertragung fehlgeschlagen.')
            target=Path(self.window.config.download_directory)/hit.name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(b'synthetic');return target
        with patch.object(self.window.files,'prepare',return_value=(None,9,True)),patch.object(self.service,'download_to_folder',side_effect=export):
            code,report=self.run_steps([step('markiere_mehrere',treffer=[dict(name=h.name,quelle='drive') for h,p in rows]),step('aktion',name='herunterladen')])
        self.assertEqual(code,1);self.assertFalse(report['bestanden']);self.assertNotIn('datenpruefung',report['schritte'][-1]['messwerte'])

    def test_old_generation_and_closed_window_never_dispatch_queued_fetch(self):
        w=self.window
        with patch.object(w.search_flow_part,'fetch_results') as fetch:
            w.schedule_fetch(w.query_generation,100);w.stop_loading();self.app.processEvents();fetch.assert_not_called()
            w.closing=True;w.scheduled_fetch(w.query_generation,100);fetch.assert_not_called();w.closing=False


class ResourcesAndStatus(unittest.TestCase):
    def test_disposed_log_handler_cannot_reopen_a_temporary_windows_log(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            path=diagnostics.configure(folder);diagnostics.event('synthetic')
            handler=diagnostics.LOGGER.handlers[0];handler.flush();stream=handler.output.stream
            diagnostics.shutdown();self.assertTrue(stream.closed);self.assertEqual(diagnostics.LOGGER.handlers,[])
            path.unlink();handler.handle(logging.LogRecord('synthetic',logging.INFO,'',1,'late',(),None))
            self.assertFalse(path.exists())

    def test_cancelled_facet_scan_does_not_keep_using_search_workers(self):
        event=threading.Event();event.set()
        rows=[(SearchHit('synthetic.txt','/synthetic/a.txt','',False),None)]
        with self.assertRaises(UserCancelled):counts(rows,ResultFilters(),event)

    def test_tesseract_diagnosis_keeps_foreign_management_separate(self):
        case=ocr_fixture.OcrToolTests();case.setUp()
        try:
            case.managed=False;info=case.provider().probe(case.event)
            self.assertEqual(info.status,'Update nicht prüfbar');self.assertNotIn('defekt',info.status.casefold())
            checks=dict(info.checks);self.assertEqual(checks['Ausführbarkeit'],'Bestätigt');self.assertEqual(checks['Version'],'Vorhanden')
            self.assertIn('vorhanden',checks['Sprachpakete']);self.assertEqual(checks['Installationsherkunft'],'Nicht sicher zuordenbar')
            case.corrupt={'tess'};info=case.provider().probe(case.event)
            self.assertEqual(dict(info.checks)['Version'],'Nicht bestätigt');self.assertEqual(dict(info.checks)['Ausführbarkeit'],'Bestätigt')
        finally:case.doCleanups()
