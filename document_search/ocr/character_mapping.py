"""Recover horizontal PDF font character maps from an OCR character sample."""
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
import re
import unicodedata

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ContentStream, DecodedStreamObject, NameObject

from ..errors import UserCancelled

MIN_SIMILARITY = 0.96
MIN_CHARACTERS = 20
MIN_VOTE_SHARE = 0.8
MAX_GLYPHS = 6400
MAX_PAGE_CHARACTERS = 8000
CELL = 24
UNICODE = NameObject('/ToUnicode')


def codes_in(content, resources, pdf, depth=0, seen=frozenset()):
    if content is None or depth > 8:
        return
    fonts = resources.get('/Font', {})
    fonts = fonts.get_object() if fonts else {}
    objects = resources.get('/XObject', {})
    objects = objects.get_object() if objects else {}
    font, width, stack = None, 1, []
    for operands, operator in ContentStream(content, pdf).operations:
        if operator == b'q':
            stack.append((font, width))
        elif operator == b'Q' and stack:
            font, width = stack.pop()
        elif operator == b'Tf':
            reference = fonts.get(operands[0])
            font = reference.get_object() if reference is not None else None
            width = 1
            if font and font.get('/Subtype') == '/Type0':
                width = 2 if font.get('/Encoding') == '/Identity-H' else 0
        elif operator == b'Do':
            reference = objects.get(operands[0])
            if reference is not None:
                form = reference.get_object()
                if form.get('/Subtype') == '/Form' and id(form) not in seen:
                    nested = form.get('/Resources', resources).get_object()
                    yield from codes_in(form, nested, pdf, depth + 1, seen | {id(form)})
        elif font is not None and width and operator in {b'Tj', b'TJ', b"'", b'"'}:
            strings = operands[0] if operator == b'TJ' else operands[-1:]
            for string in strings:
                if isinstance(string, bytes):
                    data = string
                elif hasattr(string, 'original_bytes'):
                    data = string.original_bytes
                else:
                    continue
                for start in range(0, len(data) - width + 1, width):
                    yield id(font), data[start:start + width], font


def named_codes(font):
    """Interpret numeric glyph names as hints, subject to page validation."""
    encoding = font.get('/Encoding')
    encoding = encoding.get_object() if encoding is not None else None
    if not hasattr(encoding, 'get'):
        return {}
    codes = {}
    position = -1
    for item in encoding.get('/Differences', ()):
        if isinstance(item, int):
            position = int(item)
            continue
        if 0 <= position < 256:
            name = str(item).lstrip('/')
            if name == 'space':
                codes[bytes((position,))] = (' ',)
            elif match := re.fullmatch(r'(?:G|g|MT|cid)([0-9A-Fa-f]{2,6})', name):
                digits = match[1]
                numbers = ([int(digits, 10)] if digits.isdecimal() else []) + [int(digits, 16)]
                codes[bytes((position,))] = tuple(dict.fromkeys(
                    chr(number) for number in numbers
                    if number <= 0x10FFFF and not unicodedata.category(chr(number)).startswith('C')
                ))
        position += 1
    return codes


def consistent_named_map(identity, codes, hints, votes):
    """Prefer numeric glyph-name translation when the OCR sample corroborates it."""
    if not codes <= hints.keys() or any(not hints[code] for code in codes):
        return {}
    for index in (0, -1):
        candidate = {code: hints[code][index] for code in codes}
        total = sum(votes[identity, code].total() for code in codes)
        if total < MIN_CHARACTERS:
            continue
        if all(not votes[identity, code] or
               votes[identity, code][character] / votes[identity, code].total() >= MIN_VOTE_SHARE
               for code, character in candidate.items()):
            return candidate
    return {}


def cmap(writer, font, codes):
    entries = sorted(codes.items())
    width = len(entries[0][0])
    lines = [
        '/CIDInit /ProcSet findresource begin', '12 dict begin', 'begincmap',
        '/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def',
        '/CMapName /SDSUnicode def', '/CMapType 2 def', '1 begincodespacerange',
        f'<{"00" * width}> <{"FF" * width}>', 'endcodespacerange',
    ]
    for start in range(0, len(entries), 100):
        block = entries[start:start + 100]
        lines.append(f'{len(block)} beginbfchar')
        lines.extend(f'<{code.hex()}> <{character.encode("utf-16-be").hex()}>' for code, character in block)
        lines.append('endbfchar')
    lines.extend(('endcmap', 'CMapName currentdict /CMap defineresource pop', 'end', 'end'))
    stream = DecodedStreamObject()
    stream.set_data(('\n'.join(lines) + '\n').encode('ascii'))
    font[UNICODE] = writer._add_object(stream.flate_encode())


def ocr_sample(box_file, width, height, raster_width, raster_height):
    if not box_file.is_file() or box_file.stat().st_size > 1024 * 1024:
        return (), {}
    rows = []
    grid = defaultdict(list)
    for line in box_file.read_text(encoding='utf-8').splitlines()[:MAX_PAGE_CHARACTERS]:
        fields = line.rsplit(maxsplit=5)
        if len(fields) != 6 or len(fields[0]) != 1:
            continue
        character = fields[0]
        left, bottom, right, top, _ = map(int, fields[1:])
        x = (left + right) / 2 * width / raster_width
        y = (raster_height - (bottom + top) / 2) * height / raster_height
        grid[int(x // CELL), int(y // CELL)].append((x, y, character))
        rows.append(character)
    return rows, grid


def match_character(rectangle, grid):
    point = rectangle.center()
    x, y = point.x(), point.y()
    dx, dy = max(2.0, rectangle.width() * .55), max(3.0, rectangle.height() * .5)
    col, row = int(x // CELL), int(y // CELL)
    candidates = sorted(
        ((abs(x - bx) / dx + abs(y - by) / dy, character)
         for i in range(col - 1, col + 2) for j in range(row - 1, row + 2)
         for bx, by, character in grid.get((i, j), ())
         if abs(x - bx) <= dx and abs(y - by) <= dy)
    )
    if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] > .12):
        return candidates[0][1]
    return ''


def normalized(text):
    return ''.join(character for character in unicodedata.normalize('NFKC', text) if not character.isspace())


AMBIGUOUS_CHARACTERS = (set('lI1'), set('O0'))


def context_for(text, recognized):
    """Index the OCR word context only when text and box order agree."""
    if normalized(text) != ''.join(recognized):
        return {}
    result = {}
    offset = 0
    for word in unicodedata.normalize('NFKC', text).split():
        for index, character in enumerate(word):
            if any(character in group for group in AMBIGUOUS_CHARACTERS):
                result[offset + index] = word[:index], word[index + 1:]
        offset += len(word)
    return result


def contextual_value(candidates, contexts, dictionary):
    if not any(set(candidates) <= group for group in AMBIGUOUS_CHARACTERS):
        return ''
    scores = Counter()
    for before, after in contexts:
        neighbors = before + after
        for candidate in candidates:
            word = before + candidate + after
            if neighbors.isdecimal() and word.isdecimal():
                scores[candidate] += 1
            elif dictionary and (dictionary.has_word(word) or dictionary.inflections(word)):
                scores[candidate] += 1
    ranked = scores.most_common(2)
    if ranked and (len(ranked) == 1 or ranked[0][1] > ranked[1][1] * 2):
        return ranked[0][0]
    return ''


def repair(source, target, samples, cancelled, *, dictionary=None):
    """Write a candidate copy. Return the verified pages and OCR similarity."""
    from .text_overlay import render_document

    writer = PdfWriter(clone_from=source)
    fonts, all_codes = {}, defaultdict(set)
    page_keys = {}
    for number, page in enumerate(writer.pages, 1):
        if cancelled.is_set():
            raise UserCancelled()
        resources = page.get('/Resources', {}).get_object() if page.get('/Resources') else {}
        keys = set()
        for identity, code, font in codes_in(page.get_contents(), resources, writer):
            fonts[identity] = font
            all_codes[identity].add(code)
            keys.add((identity, code))
        page_keys[number] = keys
    candidates = sorted(set().union(*(page_keys[number] for number in samples)), key=lambda key: (key[0], key[1]))
    if not 0 < len(candidates) <= MAX_GLYPHS:
        return (), {}
    markers = {chr(0xE000 + index): key for index, key in enumerate(candidates)}
    by_font = defaultdict(dict)
    for marker, (identity, code) in markers.items():
        by_font[identity][code] = marker
    originals = {identity: fonts[identity].get(UNICODE) for identity in by_font}
    for identity, codes in by_font.items():
        cmap(writer, fonts[identity], codes)
    marked = Path(target).with_name('glyph-probe.pdf')
    writer.write(marked)
    votes, references, observed = defaultdict(Counter), {}, set()
    contexts, ocr_texts = defaultdict(list), {}
    hints_by_font = {identity: named_codes(fonts[identity]) for identity in by_font}
    spacing = {marker for marker, (identity, code) in markers.items()
               if hints_by_font[identity].get(code) == (' ',)}
    with render_document(marked) as document:
        for number, (box_file, raster_width, raster_height) in samples.items():
            if cancelled.is_set():
                raise UserCancelled()
            size = document.pagePointSize(number - 1)
            references[number], grid = ocr_sample(box_file, size.width(), size.height(), raster_width, raster_height)
            selection = document.getAllText(number - 1)
            glyphs = []
            for index, marker in enumerate(selection.text()[:MAX_PAGE_CHARACTERS]):
                if marker not in markers or marker in spacing:
                    continue
                observed.add(markers[marker])
                glyph = document.getSelectionAtIndex(number - 1, selection.startIndex() + index, 1)
                character = match_character(glyph.boundingRectangle(), grid)
                glyphs.append((marker, character))
            expected = references[number]
            layer = box_file.with_suffix('.pdf')
            if layer.is_file():
                ocr_texts[number] = PdfReader(layer).pages[0].extract_text()
            word_context = context_for(ocr_texts.get(number, ''), expected)
            anchors = sum(match == character for (_, match), character in zip(glyphs, expected))
            ordered = len(glyphs) == len(expected) and anchors >= len(glyphs) * .8
            for index, (marker, character) in enumerate(glyphs):
                if ordered:
                    character = expected[index]
                    if index in word_context:
                        contexts[markers[marker]].append(word_context[index])
                if character:
                    votes[markers[marker]][character] += 1
    for identity in by_font:
        if originals[identity] is not None:
            fonts[identity][UNICODE] = originals[identity]
        else:
            del fonts[identity][UNICODE]
    complete = {}
    for identity, codes in by_font.items():
        hints = hints_by_font[identity]
        learned = consistent_named_map(identity, all_codes[identity], hints, votes)
        if learned:
            complete[identity] = learned
            continue
        for code in codes:
            counter = votes[identity, code]
            if not counter and len(hints.get(code, ())) == 1:
                learned[code] = hints[code][0]
            if counter:
                character, count = counter.most_common(1)[0]
                if count / counter.total() >= MIN_VOTE_SHARE:
                    learned[code] = character
                else:
                    candidates = tuple(hint for hint in hints.get(code, ()) if hint in counter)
                    resolved = (candidates[0] if len(candidates) == 1 else
                                contextual_value(counter, contexts[identity, code], dictionary))
                    if resolved:
                        learned[code] = resolved
        missing = all_codes[identity] - learned.keys()
        if len(missing) == 1 and missing <= codes.keys() and all(
            (identity, code) not in observed for code in missing
        ):
            # PDFium normalizes spacing glyphs while building its text selection.
            # Require that final extraction agrees with OCR before keeping this.
            learned[missing.pop()] = ' '
        if learned.keys() == all_codes[identity]:
            complete[identity] = learned
    if not complete:
        return (), {}
    # Use a fresh clone so temporary marker CMaps never reach the output file.
    output = PdfWriter(clone_from=source)
    translated = {}
    for before, after in zip(writer.pages, output.pages):
        old_resources = before['/Resources'] if '/Resources' in before else {}
        new_resources = after['/Resources'] if '/Resources' in after else {}
        old = codes_in(before.get_contents(), old_resources, writer)
        new = codes_in(after.get_contents(), new_resources, output)
        for (identity, _, _), (_, _, font) in zip(old, new):
            if identity in complete and identity not in translated:
                cmap(output, font, complete[identity])
                translated[identity] = font
    similarities, verified = {}, []
    for number, characters in references.items():
        if cancelled.is_set():
            raise UserCancelled()
        if not any(identity in complete for identity, _ in page_keys[number]):
            continue
        text = output.pages[number - 1].extract_text()
        recognized = normalized(''.join(characters))
        actual = normalized(text)
        if len(recognized) < MIN_CHARACTERS:
            continue
        similarity = SequenceMatcher(None, actual, recognized, autojunk=False).ratio()
        similarities[number] = round(similarity, 4)
        words = re.findall(r'[^\W\d_]{3,}', text)
        if dictionary and words:
            attested = sum(dictionary.has_word(word) or bool(dictionary.inflections(word)) for word in words)
            if attested / len(words) < .25:
                continue
        if number in ocr_texts:
            ocr_text = ocr_texts[number]
            actual_words = ' '.join(unicodedata.normalize('NFKC', text).split())
            expected_words = ' '.join(unicodedata.normalize('NFKC', ocr_text).split())
            if SequenceMatcher(None, actual_words, expected_words, autojunk=False).ratio() < MIN_SIMILARITY:
                continue
        if similarity >= MIN_SIMILARITY:
            verified.append(number)
    if verified:
        output.write(target)
    return tuple(verified), similarities


def recommended_for(source, pages, config, tools, cancelled):
    """Check the first two affected pages of a private copy before a decision."""
    import time

    from ..pdf_audit.cache import signature
    from ..pdf_audit.engine import PLACEHOLDER, network_path
    from .engine import copy_bounded, run_process
    from .private_temp import private_directory
    from .text_overlay import render_document, render_image

    source = Path(source)
    if network_path(source) or source.is_symlink():
        return False
    metadata = source.stat(follow_symlinks=False)
    maximum = min(config.ocr_max_mb, 128) * 1024 * 1024
    if metadata.st_size > maximum or getattr(metadata, 'st_file_attributes', 0) & PLACEHOLDER:
        return False
    deadline = time.monotonic() + 45
    with private_directory(prefix='sds-glyph-probe-') as directory:
        root = Path(directory)
        copy = root / 'input.pdf'
        with source.open('rb') as incoming, copy.open('xb') as outgoing:
            copy_bounded(incoming, outgoing, maximum, cancelled)
        if signature(source.stat()) != signature(metadata):
            return False
        samples = {}
        with render_document(copy) as document:
            for number in pages[:2]:
                if not 1 <= number <= document.pageCount():
                    continue
                image, dpi = render_image(document, number)
                raster = root / f'page-{number}.png'
                layer = raster.with_suffix('')
                if image.save(str(raster)):
                    run_process([tools.tesseract, str(raster), str(layer), '-l', config.ocr_languages,
                                 '--dpi', str(dpi), '-c', 'textonly_pdf=1', '-c', 'tessedit_create_pdf=1',
                                 '-c', 'tessedit_create_boxfile=1'],
                                root, tools.tesseract, cancelled, deadline - time.monotonic(),
                                tessdata=config.ocr_tessdata)
                    samples[number] = (layer.with_suffix('.box'), image.width(), image.height())
        return bool(samples and repair(copy, root / 'repair.pdf', samples, cancelled)[0])
