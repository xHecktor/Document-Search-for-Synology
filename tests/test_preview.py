import io
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import zipfile

from PySide6.QtWidgets import QApplication

from document_search.i18n import using_language, using_region
from document_search.preview.reader import read_preview, MAX_TEXT
from document_search.errors import ConfigurationError, UserCancelled


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.event = threading.Event()
        self.office_patch = patch("document_search.preview.reader.find_office", return_value=None)
        self.office_patch.start()
        self.addCleanup(self.office_patch.stop)

    def tearDown(self):
        self.directory.cleanup()

    def write(self, name, data):
        path = self.root / name; path.write_bytes(data); return path

    def test_text_unicode_bom_and_html_is_only_plain_text(self):
        for encoding in ("utf-8-sig", "utf-16"):
            result = read_preview(self.write("Büro.txt", "Müller & Urlaub".encode(encoding)), self.event)
            self.assertEqual(result.content, "Müller & Urlaub")
        result = read_preview(self.write("file.html", b"<script>alert('x')</script>"), self.event)
        self.assertEqual(result.kind, "text")
        self.assertIn("<script>", result.content)

    def test_docx_and_odt_extract_text_without_writing_archive_members(self):
        for extension, member, xml in (("docx", "word/document.xml", '<w:document xmlns:w="word"><w:p><w:r><w:t>Müller</w:t></w:r></w:p></w:document>'),
                                       ("odt", "content.xml", '<doc xmlns:t="text"><t:p>Urlaub</t:p></doc>')):
            path = self.root / ("document." + extension)
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr(member, xml.encode("utf-8"))
                archive.writestr("../should-not-exist.txt", "no extraction")
            result = read_preview(path, self.event)
            self.assertEqual(result.kind, "text")
            self.assertIn("Müller" if extension == "docx" else "Urlaub", result.content)
        self.assertFalse((self.root.parent / "should-not-exist.txt").exists())

    def test_limits_binary_xml_entities_and_cancellation(self):
        self.enterContext(using_region("de_DE"))
        app = QApplication.instance() or QApplication([])
        self.enterContext(using_language(app, "de"))
        large=read_preview(self.write("large.txt", b"x" * (MAX_TEXT+1)),self.event)
        self.assertEqual(len(large.content),MAX_TEXT)
        self.assertIn("Anfang der Datei (2 MB von", large.notice)
        paths = [self.write("binary.txt", b"a\0b"),
                 self.write("fake.pdf", b"not a pdf")]
        office = self.root / "unsafe.docx"
        with zipfile.ZipFile(office, "w") as archive:
            archive.writestr("word/document.xml", '<!DOCTYPE doc [<!ENTITY x "expand">]><doc>&x;</doc>')
        paths.append(office)
        for path in paths:
            with self.subTest(path=path.name), self.assertRaises(ConfigurationError):
                read_preview(path, self.event)
        self.event.set()
        with self.assertRaises(UserCancelled):
            read_preview(paths[0], self.event)

    def test_online_placeholders_are_rejected_before_file_read(self):
        with patch("document_search.preview.reader.os.stat", return_value=SimpleNamespace(st_size=1, st_file_attributes=0x400000)), \
             patch("builtins.open") as opened:
            with self.assertRaises(ConfigurationError):
                read_preview("online.txt", self.event)
            opened.assert_not_called()

    def test_image_preview_decodes_local_image_without_nas_or_index(self):
        from PySide6.QtGui import QImage, QColor
        image = QImage(40, 20, QImage.Format.Format_RGB32); image.fill(QColor("red"))
        path = self.root / "Urlaub.png"; self.assertTrue(image.save(str(path)))
        result = read_preview(path, self.event)
        self.assertEqual(result.kind, "image")
        self.assertEqual((result.content.width(), result.content.height()), (40, 20))

    def test_invalid_and_oversized_image_dimensions_are_rejected(self):
        from document_search.preview.reader import image_preview
        from PySide6.QtCore import QSize
        with self.assertRaises(ConfigurationError): image_preview(b"not an image", self.event)
        with patch("PySide6.QtGui.QImageReader.size", return_value=QSize(10000, 10000)):
            with self.assertRaises(ConfigurationError): image_preview(b"image", self.event)

    def test_office_pdf_conversion_is_used_when_available(self):
        with patch("document_search.preview.reader.find_office", return_value=Path("/example/soffice")), \
             patch("document_search.preview.reader.convert_pdf", return_value=b"%PDF-test") as converter:
            result = read_preview(self.write("sheet.xlsx", b"office"), self.event)
            self.assertEqual(result.kind, "pdf")
            self.assertEqual(converter.call_args.args[1], ".xlsx")

    def test_missing_office_binary_format_gives_install_instruction(self):
        with self.assertRaises(ConfigurationError) as caught:
            read_preview(self.write("sheet.xlsx", b"office"), self.event)
        self.assertIn("LibreOffice", str(caught.exception))
