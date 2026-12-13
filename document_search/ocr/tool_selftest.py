"""Only newly generated image/PDF data, using the production OCR protection pipeline."""
from dataclasses import replace
from pathlib import Path
from ..errors import ConfigurationError
from .private_temp import private_directory

from PySide6.QtCore import QObject


class OcrSelfTestTexts(QObject):
    pass


def synthetic_image(text=None,*,font=None):
    from PySide6.QtGui import QImage,QPainter,QFont,QColor
    image=QImage(1656,2339,QImage.Format.Format_RGB888)
    image.fill(QColor('white'))
    painter=QPainter(image)
    try:
        painter.setPen(QColor('black'));painter.setFont(font or QFont('Arial',48))
        painter.drawText(100,300,text or 'SYNTHETISCHER OCR TEST 4826')
        painter.drawText(100,420,'DEUTSCH ENGLISH')
    finally:painter.end()
    return image


def tesseract_test(path,config,event,runner):
    from .discovery import environment
    with private_directory(prefix='sds-tess-check-') as folder:
        source=Path(folder)/'synthetisch.png'
        if not synthetic_image().save(str(source)):raise ConfigurationError(OcrSelfTestTexts.tr("The synthetic test image could not be created."))
        code,text=runner([path,str(source),'stdout','-l',config.ocr_languages],event,timeout=60,env=environment(path,config.ocr_tessdata))
        if code or '4826' not in text or 'OCR' not in text.upper():
            raise ConfigurationError(OcrSelfTestTexts.tr("The synthetic Tesseract check failed."))


def ocr_test(config,event,*,probe=None,processor=None,image_factory=None,expected="4826"):
    import unicodedata
    from .discovery import probe as native_probe
    from .engine import process_pdf
    from pypdf import PdfWriter,PdfReader
    from pypdf.generic import DecodedStreamObject,DictionaryObject,NameObject,NumberObject
    tools=(probe or native_probe)(config if probe else replace(config,ocr_engine="tesseract"),event)
    if not tools.ready:raise ConfigurationError(tools.message)
    image=(image_factory or synthetic_image)()
    with private_directory(prefix='sds-ocr-check-') as folder:
        root=Path(folder);source=root/'synthetisch.pdf'
        writer=PdfWriter();page=writer.add_blank_page(width=595,height=842)
        stream=DecodedStreamObject();stream.set_data(bytes(image.constBits()))
        for key,value in {'/Type':NameObject('/XObject'),'/Subtype':NameObject('/Image'),
                '/Width':NumberObject(image.width()),'/Height':NumberObject(image.height()),
                '/ColorSpace':NameObject('/DeviceRGB'),'/BitsPerComponent':NumberObject(8)}.items():stream[NameObject(key)]=value
        page[NameObject('/Resources')]=DictionaryObject({NameObject('/XObject'):DictionaryObject({NameObject('/Scan'):writer._add_object(stream.flate_encode())})})
        content=DecodedStreamObject();content.set_data(b'q 595 0 0 842 0 0 cm /Scan Do Q')
        page[NameObject('/Contents')]=writer._add_object(content)
        with source.open('wb') as handle:writer.write(handle)
        result=(processor or process_pdf)(source,root,replace(config,ocr_timeout_seconds=min(config.ocr_timeout_seconds,120)),tools,event)
        if result.status!='created':raise ConfigurationError(OcrSelfTestTexts.tr("The synthetic OCR check failed. %1").replace('%1',result.message))
        document=PdfReader(result.output,strict=True)
        normalize=lambda value:' '.join(unicodedata.normalize('NFC',value.casefold()).split())
        if len(document.pages)!=1 or normalize(expected) not in normalize(document.pages[0].extract_text() or ''):
            raise ConfigurationError(OcrSelfTestTexts.tr("The synthetic OCR output contains no confirmed check text."))
    return tools
