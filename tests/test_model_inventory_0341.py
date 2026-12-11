"""Actual file presence, recognition, proof and ownership remain independent."""
from dataclasses import replace
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from document_search.config.settings import Config
from document_search.external_tools import ToolInfo
from document_search.ocr.model_inventory import inventory,tesseract_inventory,paddle_inventory
from document_search.ocr import tool_models
from tests import test_paddle_runtime_278 as fixture


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.event=threading.Event()
    def test_external_presence_recognition_and_function_are_separate(self):
        for name in ('deu','eng','fra'):(self.root/(name+'.traineddata')).write_bytes(b'synthetic')
        provider=SimpleNamespace(config=Config(ocr_tessdata=str(self.root)))
        info=ToolInfo('tesseract',True,languages=('deu','eng'),functional=True,ready_languages=('deu',))
        rows={r.code:r for r in tesseract_inventory(provider,info,self.event)}
        self.assertTrue(rows['deu'].ready);self.assertFalse(rows['eng'].ready)
        self.assertTrue(rows['fra'].present);self.assertFalse(rows['fra'].recognized)
        for code in ('deu','eng','fra'):
            self.assertFalse(rows[code].managed);self.assertEqual(rows[code].action,'Extern verwaltet')
        self.assertFalse(rows['ita'].installed);self.assertEqual(rows['ita'].action,'Installieren')
    def test_default_directory_is_read_from_actual_tesseract_output(self):
        (self.root/'fra.traineddata').write_bytes(b'synthetic')
        provider=SimpleNamespace(config=Config(),call=Mock(return_value=(0,'List of available languages in "'+str(self.root)+'" (1):\nfra')))
        rows={r.code:r for r in tesseract_inventory(provider,ToolInfo('tesseract',True,path='synthetic-program'),self.event)}
        self.assertTrue(rows['fra'].present);self.assertTrue(rows['fra'].recognized)
        self.assertFalse(rows['fra'].ready);provider.call.assert_called_once()
    def test_own_unchanged_model_is_removable_but_external_duplicate_is_protected(self):
        own=self.root/'owned';external=self.root/'external';own.mkdir();external.mkdir()
        (own/'deu.traineddata').write_bytes(b'synthetic');(external/'deu.traineddata').write_bytes(b'synthetic')
        info=ToolInfo('tesseract',True,languages=('deu',))
        with patch.object(tool_models,'model_directory',return_value=own),patch.object(tool_models,'verified_model',return_value=True):
            rows={r.code:r for r in tesseract_inventory(SimpleNamespace(config=Config(ocr_tessdata=str(own))),info,self.event)}
            self.assertTrue(rows['deu'].managed);self.assertEqual(rows['deu'].action,'Entfernen')
            rows={r.code:r for r in tesseract_inventory(SimpleNamespace(config=Config(ocr_tessdata=str(external))),info,self.event)}
            self.assertFalse(rows['deu'].managed);self.assertEqual(rows['deu'].path,str(external/'deu.traineddata'))
    def test_hundreds_of_external_models_and_cancellation_are_supported(self):
        codes=['synthetic'+chr(97+i//26)+chr(97+i%26) for i in range(350)]
        for code in codes:(self.root/(code+'.traineddata')).write_bytes(b'synthetic')
        info=ToolInfo('tesseract',True,languages=tuple(codes));provider=SimpleNamespace(config=Config(ocr_tessdata=str(self.root)))
        rows=tesseract_inventory(provider,info,self.event)
        self.assertEqual(sum(r.installed for r in rows),350);self.assertEqual([r.name.casefold() for r in rows],sorted(r.name.casefold() for r in rows))
        self.event.set()
        from document_search.errors import UserCancelled
        with self.assertRaises(UserCancelled):tesseract_inventory(provider,info,self.event)
    def test_paddle_lists_languages_with_shared_bundle_instead_of_model_filenames(self):
        case=fixture.RuntimeTests();case.setUp();self.addCleanup(case.doCleanups)
        info=case.provider.execute(case.plan(),self.event)
        rows=paddle_inventory(case.provider,info,self.event)
        installed=[r for r in rows if r.installed]
        self.assertIn('Deutsch',[r.name for r in installed]);self.assertIn('Englisch',[r.name for r in installed])
        self.assertTrue(all(r.shared and r.managed and r.ready for r in installed))
        self.assertTrue(all(r.family=='latin' for r in installed))
        self.assertTrue(any(r.family=='eslav' and not r.installed for r in rows))
    def test_proof_only_survives_readonly_probe_when_identity_matches(self):
        previous=ToolInfo('tesseract',True,'5.5.0','synthetic-program',functional=True,languages=('deu',),ready_languages=('deu',))
        provider=SimpleNamespace(config=Config(ocr_tessdata=str(self.root)),probe=Mock(return_value=replace(previous,functional=False)))
        info,rows=inventory(provider,self.event,previous);self.assertTrue(info.functional)
        provider.probe.return_value=replace(previous,version='5.6.0',functional=False)
        info,rows=inventory(provider,self.event,previous);self.assertFalse(info.functional)
