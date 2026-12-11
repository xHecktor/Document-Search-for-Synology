"""Real optional LibreOffice layout smoke with synthetic documents, no NAS access."""

import argparse
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
import tempfile
import threading
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from document_search.preview.office import find_office
from document_search.preview.reader import read_preview
from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QApplication


def fixtures(root):
    docx = root / "sample.docx"
    with zipfile.ZipFile(docx, "w") as archive:
        archive.writestr("[Content_Types].xml", '''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>''')
        archive.writestr("_rels/.rels", '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>''')
        archive.writestr("word/document.xml", '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Rechnung Müller</w:t></w:r></w:p><w:tbl><w:tblPr/><w:tblGrid><w:gridCol w:w="4000"/><w:gridCol w:w="4000"/></w:tblGrid><w:tr><w:tc><w:p><w:r><w:t>Urlaub</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>123 EUR</w:t></w:r></w:p></w:tc></w:tr></w:tbl><w:sectPr/></w:body></w:document>''')
    odt = root / "sample.odt"
    with zipfile.ZipFile(odt, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
        archive.writestr("META-INF/manifest.xml", '''<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"><manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.text"/><manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/></manifest:manifest>''')
        archive.writestr("content.xml", '''<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2"><office:body><office:text><text:h text:outline-level="1">Rechnung Müller</text:h><text:p>Urlaub 123 EUR</text:p></office:text></office:body></office:document-content>''')
    xlsx = root / "sample.xlsx"
    with zipfile.ZipFile(xlsx, "w") as archive:
        archive.writestr("[Content_Types].xml", '''<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>''')
        archive.writestr("_rels/.rels", '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>''')
        archive.writestr("xl/workbook.xml", '''<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Rechnung" sheetId="1" r:id="rId1"/></sheets></workbook>''')
        archive.writestr("xl/_rels/workbook.xml.rels", '''<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>''')
        archive.writestr("xl/worksheets/sheet1.xml", '''<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Rechnung</t></is></c><c r="B1" t="inlineStr"><is><t>Müller</t></is></c></row><row r="2"><c r="A2" t="inlineStr"><is><t>Urlaub</t></is></c><c r="B2"><v>123</v></c></row></sheetData></worksheet>''')
    return (docx, odt, xlsx)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-office", action="store_true")
    args = parser.parse_args()
    executable = find_office()
    if executable is None:
        print("Office smoke not run: LibreOffice is not installed.")
        return 1 if args.require_office else 0
    app = QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory() as directory:
        for path in fixtures(Path(directory)):
            result = read_preview(path, threading.Event(), office_executable=str(executable))
            assert result.kind == "pdf", path.suffix
            document = QPdfDocument()
            buffer = QBuffer(); buffer.setData(QByteArray(result.content)); buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            document.load(buffer)
            deadline = time.monotonic() + 5
            while document.status() == QPdfDocument.Status.Loading and time.monotonic() < deadline:
                app.processEvents()
            assert document.status() == QPdfDocument.Status.Ready, path.suffix
            assert document.pageCount() >= 1, path.suffix
            text = " ".join(document.getAllText(page).text() for page in range(document.pageCount()))
            assert "Rechnung" in text and "Urlaub" in text and "Müller" in text, (path.suffix, text)
            document.close(); buffer.close()
            print("Office layout smoke passed:", path.suffix, "converted PDF with Unicode and document content.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
