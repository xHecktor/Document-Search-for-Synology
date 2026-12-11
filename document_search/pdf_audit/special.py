"""Document features that matter before OCR publishes another PDF."""
from hashlib import sha256
from pathlib import Path


HINTS = {
    'attachments': ('Anhänge', 'Enthält Anhänge (z. B. E-Rechnung).'),
    'forms': ('Formularwerte', 'Formularwerte nicht im Seitentext, Suche findet Eingaben nicht.'),
    'scant_scan': ('Scan mit wenig Text', 'Seiten mit großem Bild und einer kurzen sichtbaren Textebene.'),
    'graphics': ('Grafikseiten', 'Kein Text, vermutlich Grafik oder Text in Linien umgewandelt.'),
    'large': ('Große Seiten', 'Mindestens eine sichtbare Seite ist größer als A2.'),
    'image_text': ('Teile nur als Bild', 'Teile der Seite nur als Bild. Der Abgleich fand zusätzlichen Text im Seitenbild.'),
}
A2 = (420 * 72 / 25.4, 594 * 72 / 25.4)


def hint_labels(result, *, full=False):
    keys = (
        (result.attachments, 'attachments'), (result.form_pages, 'forms'),
        (result.scant_scan, 'scant_scan'), (result.graphics, 'graphics'),
        (result.large_pages, 'large'), (result.image_text, 'image_text'),
    )
    labels = tuple(HINTS[key][int(full)] for present, key in keys if present)
    return (*labels, result.comparison_note if full else 'Auffällig') if result.comparison_note else labels


def exceeds_a2(page):
    crop = page.cropbox
    width, height = sorted((float(crop.width) * page.user_unit, float(crop.height) * page.user_unit))
    return width > A2[0] + 1 or height > A2[1] + 1


def file_specs(reader):
    """Yield attachments from the name tree, associated files and page annotations."""
    root = reader.root_object
    seen = set()

    def describe(reference, label=None):
        spec = reference.get_object()
        identifier = id(spec)
        payload = spec.get('/EF')
        if not payload or identifier in seen:
            return None
        seen.add(identifier)
        return str(label if label is not None else spec.get('/UF', spec.get('/F', ''))), spec, payload.get_object()

    names = root.get('/Names')
    tree = names.get_object().get('/EmbeddedFiles') if names else None
    pending = [tree] if tree else []
    visited = set()
    while pending:
        node = pending.pop().get_object()
        if id(node) in visited:
            continue
        visited.add(id(node))
        if len(visited) > 10000:
            raise ValueError('Too many PDF attachment nodes')
        entries = node.get('/Names', ())
        for label, reference in zip(entries[::2], entries[1::2]):
            if (entry := describe(reference, label)) is not None:
                yield entry
        pending.extend(node.get('/Kids', ()))

    def associated(container):
        for reference in container.get('/AF', ()):
            if (entry := describe(reference)) is not None:
                yield entry

    yield from associated(root)
    for page in reader.pages:
        yield from associated(page)
        for reference in page.get('/Annots', ()):
            annotation = reference.get_object()
            if annotation.get('/Subtype') == '/FileAttachment' and annotation.get('/FS'):
                if (entry := describe(annotation['/FS'])) is not None:
                    yield entry
            yield from associated(annotation)


def attachment_manifest(path):
    from pypdf import PdfReader

    with Path(path).open('rb') as stream:
        reader = PdfReader(stream)
        return sorted(
            (label, str(spec.get('/UF', spec.get('/F', ''))),
             sorted({sha256(reference.get_object().get_data()).hexdigest() for reference in payload.values()}))
            for label, spec, payload in file_specs(reader)
        )


def filled_widgets(page):
    for reference in page.get('/Annots', ()):
        annotation = reference.get_object()
        if annotation.get('/Subtype') != '/Widget':
            continue
        value, kind = annotation.get('/V'), annotation.get('/FT')
        parent = annotation.get('/Parent')
        for _ in range(8):
            if parent is None or value is not None and kind is not None:
                break
            parent = parent.get_object()
            if value is None:
                value = parent.get('/V')
            if kind is None:
                kind = parent.get('/FT')
            parent = parent.get('/Parent')
        if kind != '/Sig' and value is not None and str(value) not in {'', '/Off', '[]'}:
            yield reference


def flatten_forms(reader, writer, selected=None):
    """Embed appearances in page content and remove the flattened field widgets."""
    from pypdf.generic import ArrayObject, NameObject

    values = {name: field['/V'] for name, field in (reader.get_fields() or {}).items()
              if field.get('/FT') != '/Sig' and '/V' in field and str(field['/V']) not in {'', '/Off', '[]'}}
    if not values:
        return
    for number, page in enumerate(writer.pages, 1):
        if selected is not None and number not in selected:
            continue
        flattened = tuple(filled_widgets(page))
        if flattened:
            writer.update_page_form_field_values(page, values, auto_regenerate=False, flatten=True)
            remaining = [reference for reference in page.get('/Annots', ()) if reference not in flattened]
            page[NameObject('/Annots')] = ArrayObject(remaining)
