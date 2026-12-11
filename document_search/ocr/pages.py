"""Validated one-based OCR page selections for OCRmyPDF 17."""
from ..errors import ConfigurationError


def selected_pages(pages,total):
    if pages is None:return None
    if not isinstance(pages,(tuple,list)) or not pages or len(pages)>10000:
        raise ConfigurationError('Mindestens eine gültige Seite für OCR wählen.')
    if any(type(page) is not int or not 1<=page<=total for page in pages):
        raise ConfigurationError('Die Seitenwahl passt nicht mehr zur PDF-Datei. Prüfstand aktualisieren.')
    return tuple(sorted(set(pages)))


def page_argument(pages):
    values=tuple(sorted(set(pages)));ranges=[];start=last=values[0]
    for page in values[1:]:
        if page==last+1:last=page;continue
        ranges.append(str(start) if start==last else f'{start}-{last}');start=last=page
    ranges.append(str(start) if start==last else f'{start}-{last}')
    return ','.join(ranges)
