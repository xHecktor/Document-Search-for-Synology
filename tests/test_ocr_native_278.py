"""Optional real engines, generated German image only, production PDF protection."""
import os
from pathlib import Path
import threading
import unittest
from PySide6.QtWidgets import QApplication
from document_search.config.settings import Config
from document_search.ocr.discovery import probe_tesseract
from document_search.ocr.tool_selftest import ocr_test,synthetic_image
from document_search.ocr.paddle_runtime import self_test

class NativeEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_real_paddle_german_image_to_searchable_pdf_and_back(self):
        root=os.environ.get('SDS_PADDLE_TEST_ROOT')
        if not root:
            if os.environ.get('SDS_REQUIRE_PADDLE')=='1':self.fail('The explicitly required Paddle runtime for the synthetic test is missing.')
            self.skipTest('optional isolated Paddle test runtime not given')
        self_test(Path(root),threading.Event())
    def test_real_tesseract_german_image_to_searchable_pdf_and_back(self):
        config=Config(ocr_engine='tesseract',ocr_tessdata=os.environ.get('TESSDATA_PREFIX',''))
        tools=probe_tesseract(config,threading.Event())
        if not tools.ready:
            if os.environ.get('SDS_REQUIRE_OCR')=='1':self.fail('explicitly required Tesseract runtime is missing: '+tools.status)
            self.skipTest('optional Tesseract runtime with German not ready: '+tools.status)
        ocr_test(config,threading.Event(),image_factory=lambda:synthetic_image('Grüße 4826'),expected='grüsse 4826')
