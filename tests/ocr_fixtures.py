"""Synthetic text/scan fixtures; never real personal documents."""

import zlib
from pypdf import PdfWriter
from pypdf.generic import (
    DictionaryObject,
    NameObject,
    NumberObject,
    ArrayObject,
    FloatObject,
    DecodedStreamObject,
    ByteStringObject,
)


def pdf(path, *, text=False, scan=False, blank=False, signed=False, encrypted=False):
    from PySide6.QtGui import QImage, QPainter, QFont, QColor

    writer = PdfWriter()
    if text:
        from document_search.self_test import portable_pdf
        from pypdf import PdfReader
        import io

        writer.add_page(PdfReader(io.BytesIO(portable_pdf())).pages[0])
    if scan:
        from pathlib import Path

        image = QImage(
            str(Path(__file__).with_name("fixtures") / "ocr_scan.png")
        ).convertToFormat(QImage.Format.Format_RGB888)
        assert not image.isNull(), "Synthetic OCR fixture is missing"
        raw = bytes(image.constBits())
        stream = DecodedStreamObject()
        stream.set_data(raw)
        stream.update(
            {
                NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(1240),
                NameObject("/Height"): NumberObject(1754),
                NameObject("/ColorSpace"): NameObject("/DeviceRGB"),
                NameObject("/BitsPerComponent"): NumberObject(8),
            }
        )
        reference = writer._add_object(stream.flate_encode())
        page = writer.add_blank_page(width=595, height=842)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/XObject"): DictionaryObject({NameObject("/Scan"): reference})}
        )
        contents = DecodedStreamObject()
        contents.set_data(b"q 595 0 0 842 0 0 cm /Scan Do Q")
        page[NameObject("/Contents")] = writer._add_object(contents)
    if blank or not len(writer.pages):
        writer.add_blank_page(width=595, height=842)
    if signed:
        signature = DictionaryObject(
            {
                NameObject("/FT"): NameObject("/Sig"),
                NameObject("/Type"): NameObject("/Annot"),
                NameObject("/T"): ByteStringObject(b"Synthetic signature field"),
            }
        )
        writer._root_object[NameObject("/AcroForm")] = writer._add_object(
            DictionaryObject(
                {NameObject("/Fields"): ArrayObject([writer._add_object(signature)])}
            )
        )
    if encrypted:
        writer.encrypt("synthetic test only")
    with path.open("wb") as output:
        writer.write(output)
    return path
