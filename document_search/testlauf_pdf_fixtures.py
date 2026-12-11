"""On-demand synthetic PDF files for the OCR test plan."""


def unreadable_pdf(path, *, keep_unicode=False, pages=1):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QFont, QPainter, QPdfWriter
    from pypdf import PdfReader, PdfWriter

    output = QPdfWriter(str(path))
    output.setResolution(72)
    painter = QPainter(output)
    painter.setFont(QFont('Sans Serif', 24))
    for number in range(pages):
        if number:
            output.newPage()
        painter.drawText(QPoint(48, 128), 'SYNTHETIC DOCUMENT TEST')
        painter.drawText(QPoint(48, 175), 'RECOGNITION SAMPLE')
    painter.end()
    del output

    if not keep_unicode:
        writer = PdfWriter(clone_from=PdfReader(path))
        for page in writer.pages:
            for font in page['/Resources']['/Font'].values():
                font.get_object().pop('/ToUnicode', None)
        writer.write(path)
    return path


def graphics_examples(scan, graphic, header_scan=None):
    from io import BytesIO
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, NameObject

    def write(path, content):
        writer = PdfWriter()
        page = writer.add_blank_page(595, 842)
        stream = DecodedStreamObject()
        stream.set_data(content)
        page[NameObject('/Contents')] = writer._add_object(stream)
        writer.write(path)

    image = b'q 595 0 0 842 0 0 cm BI /W 1 /H 1 /BPC 8 /CS /RGB ID \xff\xff\xff EI Q'
    write(scan, image)
    write(graphic, b'10 10 100 60 re f')
    if header_scan is not None:
        from .self_test import portable_pdf
        from pypdf import PdfReader

        writer = PdfWriter(clone_from=PdfReader(BytesIO(portable_pdf())))
        page = writer.pages[0]
        stream = DecodedStreamObject()
        stream.set_data(image + b'\n' + page.get_contents().get_data())
        page[NameObject('/Contents')] = writer._add_object(stream)
        writer.write(header_scan)


def add_invoice_attachment(path):
    from pypdf import PdfWriter

    writer = PdfWriter(clone_from=path)
    writer.add_attachment('factur-x.xml', b'<Invoice><ID>SYNTHETIC-001</ID></Invoice>')
    writer.write(path)
    return path


def special_examples(form, xfa, collection):
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject

    writer = PdfWriter()
    page = writer.add_blank_page(400, 600)
    widget = DictionaryObject({
        NameObject('/Type'): NameObject('/Annot'),
        NameObject('/Subtype'): NameObject('/Widget'),
        NameObject('/FT'): NameObject('/Tx'),
        NameObject('/T'): TextStringObject('Synthetic'),
        NameObject('/V'): TextStringObject('Formularwert 123'),
        NameObject('/Rect'): ArrayObject([NumberObject(value) for value in (30, 500, 250, 530)]),
    })
    reference = writer._add_object(widget)
    page[NameObject('/Annots')] = ArrayObject([reference])
    fields = DictionaryObject({
        NameObject('/Fields'): ArrayObject([reference]),
        NameObject('/DA'): TextStringObject('/Helv 12 Tf 0 g'),
    })
    writer.root_object[NameObject('/AcroForm')] = writer._add_object(fields)
    writer.write(form)
    fields[NameObject('/XFA')] = ArrayObject()
    writer.write(xfa)
    del writer.root_object['/AcroForm']
    writer.root_object[NameObject('/Collection')] = DictionaryObject()
    writer.write(collection)


def mismatched_pdf(path):
    """Keep the embedded glyphs while assigning their CIDs to other letters."""
    import re
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, NameObject, NumberObject

    unreadable_pdf(path, keep_unicode=True)
    writer = PdfWriter(clone_from=path)
    page = writer.pages[0]
    font = next(iter(page['/Resources']['/Font'].values())).get_object()
    text_stream = font['/ToUnicode'].get_data()
    letters = {}
    for block in re.findall(rb'beginbfrange(.*?)endbfrange', text_stream, re.DOTALL):
        for line in block.splitlines():
            codes = [int(code, 16) for code in re.findall(rb'<([0-9A-Fa-f]{4})>', line)]
            if len(codes) >= 3:
                start, end, first, *remaining = codes
                values = [first, *remaining] if b'[' in line else range(first, first + end - start + 1)
                letters.update(zip(range(start, end + 1), values))
    original_map = font['/DescendantFonts'][0].get_object()
    source_map = original_map.get('/CIDToGIDMap')
    data = source_map.get_object().get_data() if source_map and source_map != '/Identity' else None
    remapped = {cid: (ord('A') + ((value - ord('A') + 11) % 26) if ord('A') <= value <= ord('Z') else 32)
                for cid, value in letters.items()}
    remapped.pop(0, None)
    cidmap = bytearray(65536 * 2)
    for old, new in remapped.items():
        cidmap[2 * new:2 * new + 2] = data[2 * old:2 * old + 2] if data else old.to_bytes(2, 'big')
    mapping = DecodedStreamObject()
    mapping.set_data(bytes(cidmap))
    original_map[NameObject('/CIDToGIDMap')] = writer._add_object(mapping.flate_encode())
    start, widths = original_map['/W']
    original_map[NameObject('/W')] = ArrayObject(
        item for old, new in sorted(remapped.items())
        for item in (NumberObject(new), ArrayObject([widths[old - start]]))
    )
    font.pop('/ToUnicode')
    content = page.get_contents()
    rewritten = DecodedStreamObject()

    def substitute(match):
        source = match[1]
        if len(source) % 4:
            return match[0]
        values = (int(source[index:index + 4], 16) for index in range(0, len(source), 4))
        return ('<' + ''.join(f'{remapped.get(value, value):04x}' for value in values) + '>').encode('ascii')

    rewritten.set_data(re.sub(rb'<([0-9A-Fa-f]+)>', substitute, content.get_data()))
    page[NameObject('/Contents')] = writer._add_object(rewritten)
    writer.write(path)
    return path


def partial_image_text_pdf(path):
    from PySide6.QtCore import QPoint, QRect, Qt
    from PySide6.QtGui import QFont, QImage, QPainter, QPdfWriter

    image = QImage(1000, 820, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    pixels = QPainter(image)
    pixels.setFont(QFont('Sans Serif', 36))
    pixels.drawText(QPoint(36, 100), 'Additional words appear on this picture')
    pixels.drawText(QPoint(36, 192), 'Visible letters support comparison and reading')
    pixels.end()
    output = QPdfWriter(str(path))
    output.setResolution(72)
    painter = QPainter(output)
    painter.setFont(QFont('Sans Serif', 24))
    painter.drawText(QPoint(48, 128), 'SYNTHETIC DOCUMENT')
    painter.drawImage(QRect(36, 200, 500, 410), image)
    painter.end()
    del output
    return path


def character_map_cases(root):
    """Create rendered text whose extraction uses each supported font layout."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    from .ocr.character_mapping import cmap

    cases = {}
    for mode in ('identity', 'unvollstaendig', 'falsch', 'xobject'):
        path = unreadable_pdf(root / f'{mode}.pdf')
        writer = PdfWriter(clone_from=path)
        page = writer.pages[0]
        font = next(iter(page['/Resources']['/Font'].values())).get_object()
        if mode in {'unvollstaendig', 'falsch'}:
            cmap(writer, font, {b'\x00\x01': 'S' if mode == 'unvollstaendig' else '\ue100'})
        if mode == 'xobject':
            form = DecodedStreamObject()
            form.set_data(page.get_contents().get_data())
            form.update({
                NameObject('/Type'): NameObject('/XObject'),
                NameObject('/Subtype'): NameObject('/Form'),
                NameObject('/BBox'): page.mediabox,
                NameObject('/Resources'): page['/Resources'],
            })
            page[NameObject('/Resources')] = DictionaryObject({
                NameObject('/XObject'): DictionaryObject({NameObject('/Inner'): writer._add_object(form)})
            })
            content = DecodedStreamObject()
            content.set_data(b'/Inner Do')
            page[NameObject('/Contents')] = writer._add_object(content)
        writer.write(path)
        cases[mode] = path
    for mode in ('glyphnamen', 'differences'):
        path = root / f'{mode}.pdf'
        writer = PdfWriter()
        page = writer.add_blank_page(595, 842)
        letters = 'SYNTHETIC DOCUMENT TEST'
        label = 'RECOGNITION SAMPLE'
        alphabet = sorted(set(letters + label))
        offset = 128
        def name(character):
            if mode == 'differences':
                return NameObject('/space' if character == ' ' else f'/shape-{alphabet.index(character)}')
            return NameObject('/space' if character == ' ' else f'/G{ord(character)}')
        # A Type 3 font uses its own glyph names, even for familiar shapes.
        font = _synthetic_simple_font(writer, alphabet, name, offset)
        page[NameObject('/Resources')] = DictionaryObject({
            NameObject('/Font'): DictionaryObject({NameObject('/F'): writer._add_object(font)})
        })
        encoding = {character: offset + i for i, character in enumerate(alphabet)}
        content = DecodedStreamObject()
        body = [bytes(encoding[character] for character in line).hex() for line in (letters, label)]
        content.set_data(f'BT /F 24 Tf 48 714 Td <{body[0]}> Tj 0 -47 Td <{body[1]}> Tj ET'.encode())
        page[NameObject('/Contents')] = writer._add_object(content)
        writer.write(path)
        cases[mode] = path
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter, QPdfWriter
    from .ocr.text_overlay import render_document, render_image

    raster_path = root / 'raster.pdf'
    with render_document(cases['identity']) as document:
        image, _ = render_image(document, 1)
    raster = QPdfWriter(str(raster_path))
    raster.setResolution(72)
    painter = QPainter(raster)
    painter.drawImage(QRectF(0, 0, raster.width(), raster.height()), image)
    painter.end()
    del raster
    mixed = root / 'gemischt.pdf'
    writer = PdfWriter(clone_from=cases['identity'])
    writer.append(raster_path)
    writer.write(mixed)
    cases['gemischt'] = mixed
    return cases


def _synthetic_simple_font(writer, alphabet, name, offset):
    from PySide6.QtGui import QFont, QPainterPath, QRawFont
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject

    raw = QRawFont.fromFont(QFont('Sans Serif'))
    raw.setPixelSize(1000)
    chars = DictionaryObject()
    widths = ArrayObject()
    for character in alphabet:
        index = raw.glyphIndexesForString(character)[0]
        advance = raw.advancesForGlyphIndexes([index])[0].x()
        widths.append(FloatObject(advance))
        path = raw.pathForGlyph(index)
        commands = [f'{advance:g} 0 d0']
        pos = 0
        while pos < path.elementCount():
            element = path.elementAt(pos)
            xy = f'{element.x:g} {-element.y:g}'
            if element.isMoveTo():
                commands.append(xy + ' m')
            elif element.isLineTo():
                commands.append(xy + ' l')
            elif element.type == QPainterPath.ElementType.CurveToElement:
                control, end = path.elementAt(pos + 1), path.elementAt(pos + 2)
                commands.append(f'{xy} {control.x:g} {-control.y:g} {end.x:g} {-end.y:g} c')
                pos += 2
            pos += 1
        if len(commands) > 1:
            commands.append('f')
        stream = DecodedStreamObject()
        stream.set_data('\n'.join(commands).encode('ascii'))
        chars[name(character)] = writer._add_object(stream)
    return DictionaryObject({
        NameObject('/Type'): NameObject('/Font'),
        NameObject('/Subtype'): NameObject('/Type3'),
        NameObject('/FontBBox'): ArrayObject([NumberObject(x) for x in (-300, -300, 1200, 1300)]),
        NameObject('/FontMatrix'): ArrayObject([FloatObject(x) for x in (.001, 0, 0, .001, 0, 0)]),
        NameObject('/CharProcs'): chars,
        NameObject('/Encoding'): DictionaryObject({NameObject('/Differences'): ArrayObject(
            [NumberObject(offset), *(name(character) for character in alphabet)]
        )}),
        NameObject('/FirstChar'): NumberObject(offset),
        NameObject('/LastChar'): NumberObject(offset + len(alphabet) - 1),
        NameObject('/Widths'): widths,
    })


def fundstelle_pdf(path, lines):
    """Render literal code points, even when a font shaper would combine them."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    from .ocr.character_mapping import cmap

    writer = PdfWriter()
    baseline = max(360, 56 + 16 * (len(lines) - 1))
    page = writer.add_blank_page(595, max(842, baseline + 72))
    alphabet = sorted(set(''.join(lines)))
    names = {character: NameObject(f'/glyph{index}') for index, character in enumerate(alphabet)}
    font = _synthetic_simple_font(writer, alphabet, names.__getitem__, 32)
    codes = {character: bytes((index,)) for index, character in enumerate(alphabet, 32)}
    cmap(writer, font, {code: character for character, code in codes.items()})
    page[NameObject('/Resources')] = DictionaryObject({
        NameObject('/Font'): DictionaryObject({NameObject('/F'): writer._add_object(font)}),
    })
    content = DecodedStreamObject()
    rows = [b''.join(codes[char] for char in line).hex() for line in lines]
    commands = [f'BT /F 11 Tf 16 TL 35 {baseline} Td']
    commands.extend(f'<{line}> Tj T*' for line in rows)
    content.set_data(' '.join([*commands, 'ET']).encode('ascii'))
    page[NameObject('/Contents')] = writer._add_object(content)
    writer.write(path)
    return path
