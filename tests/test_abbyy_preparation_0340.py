"""No license, no automatic submit and no real external actions in these tests."""
from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock,patch
from PySide6.QtWidgets import QApplication
from pypdf import PdfWriter,PdfReader
from pypdf.generic import DictionaryObject,NameObject,DecodedStreamObject
from document_search.config.settings import Config
from document_search.ocr.abbyy import AbbyyProvider,PreparedAbbyyJob,JOB_STATES
from document_search.errors import ConfigurationError
from scripts import abbyy_hotfolder_pruefung as probe


class AbbyyPreparationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup)
        self.root=Path(self.folder.name);self.event=threading.Event()
    def provider(self,config=None,records=()):return AbbyyProvider(config or Config(),registry=lambda:records)
    def test_missing_abbyy_and_incomplete_registry_never_enable_automatic_ocr(self):
        for records in ((),({'DisplayName':'ABBYY FineReader 14','Publisher':'ABBYY'},)):
            provider=self.provider(records=records);caps=provider.capabilities(self.event);info=provider.probe(self.event)
            self.assertFalse(caps.automatic_hot_folder);self.assertFalse(caps.direct_automation)
            self.assertEqual(info.action,'');self.assertFalse(info.functional)
            self.assertEqual(caps.hot_folder,'')
    def test_selected_path_works_without_registry_and_hotfolder_is_separate(self):
        fine=self.root/'FineReader.exe';fine.write_bytes(b'synthetic')
        provider=self.provider(Config(abbyy_executable=str(fine)))
        caps=provider.capabilities(self.event)
        self.assertEqual(caps.fine_reader,str(fine));self.assertEqual(caps.hot_folder,'')
        hot=self.root/'Hot Folder'/'HotFolder.exe';hot.parent.mkdir();hot.write_bytes(b'synthetic')
        caps=provider.capabilities(self.event)
        self.assertEqual(caps.hot_folder,str(hot));self.assertEqual(caps.hot_folder_start,'Nicht geprüft')
        self.assertFalse(provider.probe(self.event).functional)
    def test_display_icon_candidate_is_not_executed_and_registry_is_not_function_proof(self):
        fine=self.root/'FineReaderPDF.exe';fine.write_bytes(b'synthetic')
        records=({'DisplayName':'ABBYY FineReader PDF','Publisher':'ABBYY','DisplayVersion':'16.0','DisplayIcon':'"'+str(fine)+'",0'},)
        with patch('document_search.external.open_program') as launch:
            info=self.provider(records=records).probe(self.event)
        launch.assert_not_called();self.assertEqual(info.path,str(fine));self.assertEqual(info.version,'16.0')
        self.assertFalse(info.functional);self.assertFalse(info.validated)
    def test_prepared_jobs_cannot_enter_transfer_manager_and_cancel_is_only_requested(self):
        manager=Mock();job=PreparedAbbyyJob(state='submitted',externally_submitted=True)
        self.assertEqual(job.cancel().state,'cancel_requested');self.assertTrue(job.cancel().externally_submitted)
        self.assertFalse(hasattr(job,'enqueue'))
        manager.add.assert_not_called();self.assertEqual(len(JOB_STATES),6)
    def test_synthetic_preparation_never_launches_or_overwrites_and_has_no_text_layer(self):
        root=self.root/'private-probe'
        with patch('document_search.external.open_program') as launch:
            result=probe.prepare(root)
        launch.assert_not_called();self.assertFalse(result['automatische_faehigkeit'])
        reader=PdfReader(root/'Eingang'/probe.SAMPLE);self.assertEqual(len(reader.pages),1)
        self.assertFalse(reader.pages[0].extract_text())
        with self.assertRaises(ConfigurationError):probe.prepare(root)
        self.assertEqual(probe.verify(root,timeout=0)['status'],'ausgabe_oder_textschicht_nicht_bestaetigt')
    def test_output_integrity_and_exact_test_text_required_no_private_filename_reported(self):
        root=self.root/'private-probe';probe.prepare(root)
        target=root/'Ausgabe'/probe.SAMPLE
        target.write_bytes(b'not a PDF')
        ticks=iter((0,0,1,2))
        result=probe.verify(root,timeout=1,clock=lambda:next(ticks),wait=lambda value:None)
        self.assertFalse(result['textschicht'])
        writer=PdfWriter();page=writer.add_blank_page(200,200)
        fonts=DictionaryObject({NameObject('/F1'):DictionaryObject({NameObject('/Type'):NameObject('/Font'),NameObject('/Subtype'):NameObject('/Type1'),NameObject('/BaseFont'):NameObject('/Helvetica')})})
        page[NameObject('/Resources')]=DictionaryObject({NameObject('/Font'):fonts})
        stream=DecodedStreamObject();stream.set_data(b'BT /F1 14 Tf 20 100 Td (SDS 4826 SYNTHETISCH) Tj ET');page[NameObject('/Contents')]=writer._add_object(stream)
        with target.open('wb') as handle:writer.write(handle)
        ticks=iter((0,0,1,1,1))
        result=probe.verify(root,timeout=5,clock=lambda:next(ticks),wait=lambda value:None)
        self.assertTrue(result['textschicht']);self.assertFalse(result['automatische_faehigkeit'])
        self.assertNotIn(str(root),str(result));self.assertNotIn(probe.SAMPLE,str(result))
    def test_reparse_output_and_unowned_directory_rejected(self):
        root=self.root/'private-probe';root.mkdir()
        with self.assertRaises(ConfigurationError):probe.verify(root,0)
        root.rmdir();probe.prepare(root)
        foreign=self.root/'foreign.pdf';foreign.write_bytes(b'synthetic')
        (root/'Ausgabe'/probe.SAMPLE).symlink_to(foreign)
        with self.assertRaises(ConfigurationError):probe.verify(root,0)
        self.assertEqual(foreign.read_bytes(),b'synthetic')
