"""Add Tesseract's invisible text without rewriting the original content streams."""
from contextlib import contextmanager
import math

from PySide6.QtCore import QObject

from ..errors import ConfigurationError
from ..pdf_audit.readability import unusable_character
from ..pdf_audit.special import A2

DPI = 300


class OcrOverlayTexts(QObject):
    pass


def overlay_message(key, page=0):
    """Text for an overlay failure; the worker process reports only key and page."""
    if key == 'render_document':
        return OcrOverlayTexts.tr("The PDF could not be rendered for text recognition.")
    if key == 'page_format':
        return OcrOverlayTexts.tr("Page %1 has no valid page format.").replace('%1', str(page))
    if key == 'page_size':
        return OcrOverlayTexts.tr("Page %1: page size not supported for text recognition.").replace('%1', str(page))
    if key == 'render_page':
        return OcrOverlayTexts.tr("Page %1 could not be rendered for text recognition.").replace('%1', str(page))
    if key == 'save_page':
        return OcrOverlayTexts.tr("Page %1 could not be saved for text recognition.").replace('%1', str(page))
    if key == 'layer_size':
        return OcrOverlayTexts.tr("Invalid page size while overlaying the text layer.")
    if key == 'no_layer':
        return OcrOverlayTexts.tr("Page %1: Tesseract did not deliver a PDF text layer.").replace('%1', str(page))
    if key == 'not_text_only':
        return OcrOverlayTexts.tr("Tesseract did not create a text-only layer.")
    if key == 'shrink_page':
        return OcrOverlayTexts.tr("Page %1 could not be reduced.").replace('%1', str(page))
    return OcrOverlayTexts.tr("PDF text layers could not be inserted.")


class OverlayError(ConfigurationError):
    """Overlay failure with a stable key, so isolated workers need no translation."""

    def __init__(self, key, page=0):
        super().__init__(lambda: overlay_message(key, page))
        self.key = key
        self.page = page


@contextmanager
def render_document(path):
    from PySide6.QtPdf import QPdfDocument

    document = QPdfDocument()
    try:
        if document.load(str(path)) != QPdfDocument.Error.None_:
            raise OverlayError('render_document')
        yield document
    finally:
        document.close()


def render_image(document, number):
    from PySide6.QtCore import QSize

    size = document.pagePointSize(number - 1)
    short, long = sorted((size.width(), size.height()))
    if short <= 0:
        raise OverlayError('page_format', number)
    scale = min(1.0, A2[0] / short, A2[1] / long)
    dpi = max(1, math.floor(DPI * scale))
    width, height = round(size.width() * dpi / 72), round(size.height() * dpi / 72)
    if not 0 < width * height <= 75_000_000:
        raise OverlayError('page_size', number)
    pixels = QSize(width, height)
    if pixels.isEmpty() or pixels.width() * pixels.height() > 75_000_000:
        raise OverlayError('page_size', number)
    image = document.render(number - 1, pixels)
    if image.isNull():
        raise OverlayError('render_page', number)
    image.setDotsPerMeterX(round(dpi / .0254))
    image.setDotsPerMeterY(round(dpi / .0254))
    return image, dpi


def render_page(document, number, target):
    image, dpi = render_image(document, number)
    if not image.save(str(target)):
        raise OverlayError('save_page', number)
    return dpi


def layer_transform(page, lw, lh):
    crop, media = page.cropbox, page.mediabox
    left, bottom = max(crop.left, media.left), max(crop.bottom, media.bottom)
    width, height = min(crop.right, media.right) - left, min(crop.top, media.top) - bottom
    if min(width, height, lw, lh) <= 0:
        raise OverlayError('layer_size')
    return {
        0: (width / lw, 0, 0, height / lh, left, bottom),
        90: (0, height / lw, -width / lh, 0, left + width, bottom),
        180: (-width / lw, 0, 0, -height / lh, left + width, bottom + height),
        270: (0, -height / lw, width / lh, 0, left, bottom + height),
    }[page.rotation % 360]


def add_text_layer(writer, number, path):
    from pypdf import PdfReader
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject

    if not path.is_file():
        raise OverlayError('no_layer', number)
    reader = PdfReader(path)
    if len(reader.pages) != 1 or reader.pages[0].images:
        raise OverlayError('not_text_only')
    layer = reader.pages[0]
    text = layer.extract_text() or ''
    if not any(character.isalnum() and not unusable_character(character) for character in text):
        return ''
    page = writer.pages[number - 1]
    form = DecodedStreamObject()
    form.set_data(layer.get_contents().get_data())
    form.update({
        NameObject('/Type'): NameObject('/XObject'),
        NameObject('/Subtype'): NameObject('/Form'),
        NameObject('/BBox'): layer.mediabox.clone(writer),
        NameObject('/Resources'): layer['/Resources'].clone(writer),
    })
    # Page resources can be inherited or shared. Give this page its own dictionaries.
    resources = DictionaryObject(page.get('/Resources', DictionaryObject()).get_object())
    xobjects = DictionaryObject(resources.get('/XObject', DictionaryObject()).get_object())
    name = NameObject('/SDSOcrText')
    while name in xobjects:
        name = NameObject(name + '_')
    xobjects[name] = writer._add_object(form)
    resources[NameObject('/XObject')] = xobjects
    page[NameObject('/Resources')] = resources

    def stream(content):
        value = DecodedStreamObject()
        value.set_data(content.encode('ascii'))
        return writer._add_object(value)

    original = page.get('/Contents')
    contents = original.get_object() if original is not None else None
    parts = ArrayObject([stream('q\n')])
    if isinstance(contents, ArrayObject):
        parts.extend(contents)
    elif contents is not None:
        parts.append(original if hasattr(original, 'idnum') else writer._add_object(contents))
    matrix = ' '.join(f'{value:.9f}' for value in layer_transform(page, layer.mediabox.width, layer.mediabox.height))
    parts.append(stream(f'\nQ\nq\n{matrix} cm\n{name} Do\nQ\n'))
    page[NameObject('/Contents')] = parts
    return text


def rasterize_large_pages(path, target, numbers, cancelled):
    """Bound the raster input to OCRmyPDF for pages it will already rasterize."""
    from PySide6.QtCore import QBuffer, QIODevice
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject, NumberObject
    from ..errors import UserCancelled

    writer = PdfWriter(clone_from=path)
    with render_document(path) as document:
        for number in sorted(numbers):
            if cancelled.is_set():
                raise UserCancelled()
            image, _ = render_image(document, number)
            buffer = QBuffer()
            buffer.open(QIODevice.OpenModeFlag.WriteOnly)
            if not image.save(buffer, 'JPEG', 92):
                raise OverlayError('shrink_page', number)
            encoded = DecodedStreamObject()
            encoded.set_data(bytes(buffer.data()))
            encoded.update({
                NameObject('/Type'): NameObject('/XObject'),
                NameObject('/Subtype'): NameObject('/Image'),
                NameObject('/ColorSpace'): NameObject('/DeviceRGB'),
                NameObject('/Width'): NumberObject(image.width()),
                NameObject('/Height'): NumberObject(image.height()),
                NameObject('/BitsPerComponent'): NumberObject(8),
                NameObject('/Filter'): NameObject('/DCTDecode'),
            })
            page = writer.pages[number - 1]
            page[NameObject('/Resources')] = DictionaryObject({
                NameObject('/XObject'): DictionaryObject({
                    NameObject('/SDSReduced'): writer._add_object(encoded),
                }),
            })
            matrix = ' '.join(f'{value:.9f}' for value in layer_transform(page, 1, 1))
            content = DecodedStreamObject()
            content.set_data(f'q\n{matrix} cm\n/SDSReduced Do\nQ\n'.encode('ascii'))
            page[NameObject('/Contents')] = writer._add_object(content)
    writer.write(target)
