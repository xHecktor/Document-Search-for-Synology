"""Recover horizontal PDF font character maps from an OCR character sample."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
import re
import unicodedata

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ContentStream, DecodedStreamObject, NameObject

from ..errors import UserCancelled
from .text_overlay import render_document, render_image

MIN_SIMILARITY = 0.96
MIN_CHARACTERS = 20
MIN_VOTE_SHARE = 0.8
MAX_GLYPHS = 6400
MAX_PAGE_CHARACTERS = 8000
CELL = 24
UNICODE = NameObject('/ToUnicode')


def _resource(resources, kind):
    entries = resources.get(kind, {})
    return entries.get_object() if entries else {}


def _code_width(font):
    """Bytes per character; 0 if the encoding of a composite font is not supported."""
    if font and font.get('/Subtype') == '/Type0':
        return 2 if font.get('/Encoding') == '/Identity-H' else 0
    return 1


def _shown_bytes(operands, operator):
    for string in operands[0] if operator == b'TJ' else operands[-1:]:
        if isinstance(string, bytes):
            yield string
        elif hasattr(string, 'original_bytes'):
            yield string.original_bytes


def codes_in(content, resources, pdf, depth=0, seen=frozenset()):
    """Font identity, character code and font of the shown text, also inside forms."""
    if content is None or depth > 8:
        return
    fonts, objects = _resource(resources, '/Font'), _resource(resources, '/XObject')
    font, stack = None, []
    for operands, operator in ContentStream(content, pdf).operations:
        if operator == b'q':
            stack.append(font)
        elif operator == b'Q' and stack:
            font = stack.pop()
        elif operator == b'Tf':
            reference = fonts.get(operands[0])
            font = reference.get_object() if reference is not None else None
        elif operator == b'Do':
            reference = objects.get(operands[0])
            form = reference.get_object() if reference is not None else {}
            if form.get('/Subtype') == '/Form' and id(form) not in seen:
                nested = form.get('/Resources', resources).get_object()
                yield from codes_in(form, nested, pdf, depth + 1, seen | {id(form)})
        elif font is not None and operator in {b'Tj', b'TJ', b"'", b'"'} and (width := _code_width(font)):
            for data in _shown_bytes(operands, operator):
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


def _page_resources(page):
    return page.get('/Resources', {}).get_object() if page.get('/Resources') else {}


def _used_codes(writer, cancelled):
    """Fonts by identity, their used codes, and the pairs of font and code on each page."""
    fonts, codes, pages = {}, defaultdict(set), {}
    for number, page in enumerate(writer.pages, 1):
        if cancelled.is_set():
            raise UserCancelled()
        pages[number] = set()
        for identity, code, font in codes_in(page.get_contents(), _page_resources(page), writer):
            fonts[identity] = font
            codes[identity].add(code)
            pages[number].add((identity, code))
    return fonts, codes, pages


def _write_marked(writer, fonts, markers, target):
    """Write a copy in which each code reads as its own marker, then restore the fonts."""
    by_font = defaultdict(dict)
    for marker, (identity, code) in markers.items():
        by_font[identity][code] = marker
    originals = {identity: fonts[identity].get(UNICODE) for identity in by_font}
    for identity, codes in by_font.items():
        cmap(writer, fonts[identity], codes)
    writer.write(target)
    for identity, original in originals.items():
        if original is not None:
            fonts[identity][UNICODE] = original
        else:
            del fonts[identity][UNICODE]


@dataclass
class Evidence:
    """What the OCR sample says about each pair of font and code."""
    votes: dict = field(default_factory=lambda: defaultdict(Counter))
    contexts: dict = field(default_factory=lambda: defaultdict(list))
    observed: set = field(default_factory=set)
    # By page number: the recognized characters and the text layer of the recognition.
    characters: dict = field(default_factory=dict)
    texts: dict = field(default_factory=dict)

    def add(self, keys, matches, expected, text):
        """Count the matches of a page; the order of the text decides if both agree on most characters."""
        context = context_for(text, expected)
        anchors = sum(match == character for match, character in zip(matches, expected))
        ordered = len(matches) == len(expected) and anchors >= len(matches) * .8
        for index, (key, character) in enumerate(zip(keys, matches)):
            if ordered:
                character = expected[index]
                if index in context:
                    self.contexts[key].append(context[index])
            if character:
                self.votes[key][character] += 1


def _compare(marked, samples, markers, hints, cancelled):
    """Match the marked glyphs of the sample pages with the recognized characters at their places."""
    evidence = Evidence()
    spacing = {marker for marker, (identity, code) in markers.items() if hints[identity].get(code) == (' ',)}
    with render_document(marked) as document:
        for number, (box_file, raster_width, raster_height) in samples.items():
            if cancelled.is_set():
                raise UserCancelled()
            size = document.pagePointSize(number - 1)
            expected, grid = ocr_sample(box_file, size.width(), size.height(), raster_width, raster_height)
            selection = document.getAllText(number - 1)
            keys, matches = [], []
            for index, marker in enumerate(selection.text()[:MAX_PAGE_CHARACTERS]):
                if marker not in markers or marker in spacing:
                    continue
                glyph = document.getSelectionAtIndex(number - 1, selection.startIndex() + index, 1)
                keys.append(markers[marker])
                matches.append(match_character(glyph.boundingRectangle(), grid))
            evidence.observed.update(keys)
            evidence.characters[number] = expected
            layer = box_file.with_suffix('.pdf')
            if layer.is_file():
                evidence.texts[number] = PdfReader(layer).pages[0].extract_text()
            evidence.add(keys, matches, expected, evidence.texts.get(number, ''))
    return evidence


def _character(counter, hints, contexts, dictionary):
    """Character of one code, or '' if the evidence is not clear enough."""
    if not counter:
        return hints[0] if len(hints) == 1 else ''
    character, count = counter.most_common(1)[0]
    if count / counter.total() >= MIN_VOTE_SHARE:
        return character
    agreeing = [hint for hint in hints if hint in counter]
    return agreeing[0] if len(agreeing) == 1 else contextual_value(counter, contexts, dictionary)


def _font_map(identity, codes, sampled, hints, evidence, dictionary):
    """Character of every used code of a font, or {} if one stays unknown."""
    learned = consistent_named_map(identity, codes, hints, evidence.votes)
    if learned:
        return learned
    for code in sampled:
        character = _character(evidence.votes[identity, code], hints.get(code, ()),
                               evidence.contexts[identity, code], dictionary)
        if character:
            learned[code] = character
    missing = codes - learned.keys()
    if len(missing) == 1 and missing <= sampled and all((identity, code) not in evidence.observed for code in missing):
        # PDFium normalizes spacing glyphs while building its text selection.
        # Require that final extraction agrees with OCR before keeping this.
        learned[missing.pop()] = ' '
    return learned if learned.keys() == codes else {}


def _translated(source, writer, maps):
    """A fresh clone with the new maps, so temporary marker CMaps never reach the output file."""
    output = PdfWriter(clone_from=source)
    done = set()
    for before, after in zip(writer.pages, output.pages):
        old_resources = before['/Resources'] if '/Resources' in before else {}
        new_resources = after['/Resources'] if '/Resources' in after else {}
        old = codes_in(before.get_contents(), old_resources, writer)
        new = codes_in(after.get_contents(), new_resources, output)
        for (identity, _, _), (_, _, font) in zip(old, new):
            if identity in maps and identity not in done:
                cmap(output, font, maps[identity])
                done.add(identity)
    return output


def _plausible(text, ocr_text, dictionary):
    """Whether enough words are known and the words agree with the text layer of the recognition."""
    words = re.findall(r'[^\W\d_]{3,}', text)
    if dictionary and words:
        attested = sum(dictionary.has_word(word) or bool(dictionary.inflections(word)) for word in words)
        if attested / len(words) < .25:
            return False
    if ocr_text is None:
        return True
    actual, expected = (' '.join(unicodedata.normalize('NFKC', value).split()) for value in (text, ocr_text))
    return SequenceMatcher(None, actual, expected, autojunk=False).ratio() >= MIN_SIMILARITY


def repair(source, target, samples, cancelled, *, dictionary=None):
    """Write a candidate copy. Return the verified pages and OCR similarity."""
    writer = PdfWriter(clone_from=source)
    fonts, codes, page_keys = _used_codes(writer, cancelled)
    keys = sorted(set().union(*(page_keys[number] for number in samples)))
    if not 0 < len(keys) <= MAX_GLYPHS:
        return (), {}
    markers = {chr(0xE000 + index): key for index, key in enumerate(keys)}
    hints = {identity: named_codes(fonts[identity]) for identity, _ in keys}
    marked = Path(target).with_name('glyph-probe.pdf')
    _write_marked(writer, fonts, markers, marked)
    evidence = _compare(marked, samples, markers, hints, cancelled)
    maps = {}
    for identity in hints:
        sampled = {code for font, code in keys if font == identity}
        learned = _font_map(identity, codes[identity], sampled, hints[identity], evidence, dictionary)
        if learned:
            maps[identity] = learned
    if not maps:
        return (), {}
    output = _translated(source, writer, maps)
    similarities, verified = {}, []
    for number, characters in evidence.characters.items():
        if cancelled.is_set():
            raise UserCancelled()
        if not any(identity in maps for identity, _ in page_keys[number]):
            continue
        text = output.pages[number - 1].extract_text()
        recognized = normalized(''.join(characters))
        if len(recognized) < MIN_CHARACTERS:
            continue
        similarity = SequenceMatcher(None, normalized(text), recognized, autojunk=False).ratio()
        similarities[number] = round(similarity, 4)
        if similarity >= MIN_SIMILARITY and _plausible(text, evidence.texts.get(number), dictionary):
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
