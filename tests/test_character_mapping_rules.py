"""Rules for recovering the characters of fonts without a usable character map."""
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest

from pypdf import PdfReader, PdfWriter
from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject,
                           TextStringObject)

from document_search.errors import UserCancelled
from document_search.ocr.character_mapping import codes_in, repair
from document_search.ocr.text_overlay import render_document

TEXT = ('several simple words fill this page', 'another line follows below it')
SHIFT = 128


def name(value):
    return NameObject('/' + value)


def numeric(character):
    """Glyph name that holds the code of the character."""
    return 'space' if character == ' ' else f'G{ord(character):02X}'


def plain(character):
    """Glyph name that says nothing about the character."""
    return 'space' if character == ' ' else 'x' + character


def add_page(writer, lines, *, glyph=None, font=None, form=False):
    """A page whose text is stored under shifted codes; the glyphs still look right."""
    characters = sorted(set(''.join(lines)))
    glyph = glyph or (lambda character: 'space' if character == ' ' else character)
    if font is None:
        differences = [item for character in characters
                       for item in (NumberObject(ord(character) + SHIFT), name(glyph(character)))]
        font = DictionaryObject({
            name('Type'): name('Font'), name('Subtype'): name('Type1'), name('BaseFont'): name('Courier'),
            name('Encoding'): DictionaryObject({name('Type'): name('Encoding'), name('Differences'): ArrayObject(differences)}),
            name('FirstChar'): NumberObject(0), name('LastChar'): NumberObject(255),
            name('Widths'): ArrayObject([NumberObject(600)] * 256),
        })
    page = writer.add_blank_page(400, 200)
    rows = b''.join(b'1 0 0 1 20 %d Tm <%s> Tj ' % (150 - 30 * row, bytes(ord(c) + SHIFT for c in line).hex().encode())
                    for row, line in enumerate(lines))
    content = DecodedStreamObject()
    content.set_data(b'q BT /F1 14 Tf ' + rows + b'ET Q')
    resources = DictionaryObject({name('Font'): DictionaryObject({name('F1'): writer._add_object(font)})})
    if form:
        content.update({name('Type'): name('XObject'), name('Subtype'): name('Form'), name('Resources'): resources,
                        name('BBox'): ArrayObject(map(NumberObject, (0, 0, 400, 200)))})
        resources = DictionaryObject({name('XObject'): DictionaryObject({name('X1'): writer._add_object(content)})})
        content = DecodedStreamObject()
        content.set_data(b'/X1 Do')
    page[name('Resources')] = resources
    page[name('Contents')] = writer._add_object(content)
    return font


def boxes(lines, *, change=lambda index, character: character):
    """Box file as Tesseract writes it, 2 pixels per point; Courier is 0.6 em wide.

    The boxes are low because glyphs without an outline have no height."""
    rows, index = [], 0
    for row, line in enumerate(lines):
        for column, character in enumerate(line):
            if character == ' ':
                continue
            left, bottom = 20 + column * 8.4, 150 - 30 * row
            shown = change(index, character)
            index += 1
            if shown:
                rows.append(f'{shown} {round(left * 2)} {bottom * 2} {round((left + 8.4) * 2)} {(bottom + 4) * 2} 0')
    return '\n'.join(rows)


class RepairTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source, self.target = self.root / 'source.pdf', self.root / 'target.pdf'
        self.cancelled = threading.Event()

    def write(self, *pages, **options):
        writer = PdfWriter()
        for lines in pages:
            add_page(writer, lines, **options)
        writer.write(self.source)

    def sample(self, number, lines, **options):
        box = self.root / f'page-{number}.box'
        box.write_text(boxes(lines, **options), encoding='utf-8')
        return {number: (box, 800, 400)}

    def repair(self, samples, **options):
        result = repair(self.source, self.target, samples, self.cancelled, **options)
        self.assertEqual(self.target.exists(), bool(result[0]))
        return result

    def layer(self, lines, recognized):
        """Text layer of the recognition, with the recognized characters at the places of ``lines``."""
        characters = iter(recognized)
        shown = [''.join(' ' if character == ' ' else next(characters) for character in line) for line in lines]
        font = DictionaryObject({name('Type'): name('Font'), name('Subtype'): name('Type1'), name('BaseFont'): name('Courier')})
        writer = PdfWriter()
        page = writer.add_blank_page(400, 200)
        content = DecodedStreamObject()
        content.set_data(b'BT /F1 14 Tf ' + b' '.join(
            b'1 0 0 1 20 %d Tm (%s) Tj' % (150 - 30 * row, line.encode()) for row, line in enumerate(shown)) + b' ET')
        page[name('Resources')] = DictionaryObject({name('Font'): DictionaryObject({name('F1'): font})})
        page[name('Contents')] = writer._add_object(content)
        writer.write(self.root / 'page-1.pdf')

    def text(self, page=0):
        return PdfReader(self.target).pages[page].extract_text().split()

    def test_the_text_is_recovered_from_the_recognized_characters(self):
        self.write(TEXT, glyph=plain)
        self.assertNotIn('several', PdfReader(self.source).pages[0].extract_text())
        self.assertEqual(self.repair(self.sample(1, TEXT)), ((1,), {1: 1.0}))
        self.assertEqual(self.text(), ' '.join(TEXT).split())
        self.assertEqual(list(self.root.glob('glyph-probe.pdf')), [self.root / 'glyph-probe.pdf'])

    def test_text_in_a_form_is_recovered(self):
        self.write(TEXT, form=True)
        self.assertEqual(self.repair(self.sample(1, TEXT))[0], (1,))
        self.assertEqual(self.text(), ' '.join(TEXT).split())

    def test_numeric_glyph_names_replace_missing_characters(self):
        self.write(TEXT, glyph=numeric)
        letter = TEXT[0].replace(' ', '').index('m')
        verified, _ = self.repair(self.sample(1, TEXT, change=lambda index, character: '' if index == letter else character))
        self.assertEqual((verified, self.text()), ((1,), ' '.join(TEXT).split()))

    def test_the_recognition_wins_over_a_different_glyph_name(self):
        self.write(TEXT, glyph=numeric)
        letter = TEXT[0].replace(' ', '').index('m')
        self.repair(self.sample(1, TEXT, change=lambda index, character: 'n' if index == letter else character))
        self.assertIn('sinple', self.text())

    def test_an_ambiguous_letter_is_decided_by_its_glyph_name_or_by_known_words(self):
        """Every third l is recognized as I."""
        def change(index, character):
            seen.append(character)
            return 'I' if character == 'l' and seen.count('l') % 3 == 0 else character
        length = len(''.join(TEXT).replace(' ', ''))
        known = SimpleNamespace(has_word=lambda word: word in ' '.join(TEXT).split(), inflections=lambda word: ())
        for glyph, dictionary, expected in ((numeric, None, (1,)), (plain, None, ()), (plain, known, (1,))):
            with self.subTest(glyph=glyph.__name__, dictionary=bool(dictionary)):
                seen = []
                self.target.unlink(missing_ok=True)
                self.write(TEXT, glyph=glyph)
                samples = self.sample(1, TEXT, change=change)
                recognized = ''.join(line[0] for line in samples[1][0].read_text(encoding='utf-8').splitlines())
                self.assertEqual(len(recognized), length)
                self.layer(TEXT, recognized)
                self.assertEqual(self.repair(samples, dictionary=dictionary)[0], expected)
                if expected:
                    self.assertEqual(self.text(), ' '.join(TEXT).split())

    def test_pages_without_a_sample_stay_unconfirmed(self):
        self.write(TEXT, ('empty',))
        verified, similarity = self.repair(self.sample(1, TEXT))
        self.assertEqual((verified, set(similarity)), ((1,), {1}))

    def test_too_few_characters_prove_nothing(self):
        self.write(('short text',))
        self.assertEqual(self.repair(self.sample(1, ('short text',))), ((), {}))

    def test_a_different_recognition_is_not_accepted(self):
        self.write(TEXT)
        verified, similarity = self.repair(self.sample(1, TEXT, change=lambda index, character: 'xyz'[index % 3]))
        self.assertEqual(verified, ())
        self.assertFalse(self.target.exists())

    def test_a_missing_box_file_or_page_text_gives_no_result(self):
        self.write(TEXT)
        self.assertEqual(self.repair({1: (self.root / 'missing.box', 800, 400)}), ((), {}))
        writer = PdfWriter()
        writer.add_blank_page(400, 200)
        writer.write(self.source)
        self.assertEqual(self.repair(self.sample(1, TEXT)), ((), {}))

    def test_unknown_words_are_not_accepted_with_a_dictionary(self):
        self.write(TEXT)
        known = SimpleNamespace(has_word=lambda word: True, inflections=lambda word: ())
        unknown = SimpleNamespace(has_word=lambda word: False, inflections=lambda word: ())
        verified, similarity = self.repair(self.sample(1, TEXT), dictionary=unknown)
        self.assertEqual((verified, similarity), ((), {1: 1.0}))
        self.assertEqual(self.repair(self.sample(1, TEXT), dictionary=known)[0], (1,))

    def test_the_recognized_text_layer_must_agree(self):
        self.write(TEXT)
        for lines, expected in ((TEXT, (1,)), (('completely different content', 'on both lines'), ())):
            self.target.unlink(missing_ok=True)
            self.layer(lines, ''.join(lines).replace(' ', ''))
            self.assertEqual(self.repair(self.sample(1, TEXT))[0], expected)

    def test_cancelling_leaves_no_result(self):
        self.write(TEXT)
        self.cancelled.set()
        with self.assertRaises(UserCancelled):
            self.repair(self.sample(1, TEXT))
        self.assertFalse(self.target.exists())

    def test_the_original_is_never_changed(self):
        self.write(TEXT)
        before = self.source.read_bytes()
        self.repair(self.sample(1, TEXT))
        self.assertEqual(self.source.read_bytes(), before)
        with render_document(self.target) as document:
            self.assertEqual(document.pageCount(), 1)


class CodesTests(unittest.TestCase):
    def codes(self, data, *fonts):
        writer = PdfWriter()
        content = DecodedStreamObject()
        content.set_data(data)
        resources = DictionaryObject({name('Font'): DictionaryObject(
            {name(f'F{number}'): font for number, font in enumerate(fonts, 1)})})
        return [(code, fonts.index(font)) for _, code, font in codes_in(content, resources, writer)]

    def test_codes_of_simple_and_composite_fonts(self):
        simple = DictionaryObject({name('Subtype'): name('Type1'), name('BaseFont'): name('A')})
        composite = DictionaryObject({name('Subtype'): name('Type0'), name('Encoding'): name('Identity-H')})
        other = DictionaryObject({name('Subtype'): name('Type0'), name('Encoding'): name('Custom')})
        data = (b"BT /F1 9 Tf <4142> Tj q /F2 9 Tf [<00410042> -20 <0043>] TJ Q <43> ' 1 2 <44> \" "
                b"/F3 9 Tf <0044> Tj /F9 9 Tf <45> Tj ET")
        self.assertEqual(self.codes(data, simple, composite, other), [
            (b'A', 0), (b'B', 0), (b'\0A', 1), (b'\0B', 1), (b'\0C', 1), (b'C', 0), (b'D', 0)])

    def test_missing_content_and_text_without_a_font_have_no_codes(self):
        self.assertEqual(list(codes_in(None, DictionaryObject(), PdfWriter())), [])
        self.assertEqual(self.codes(b'BT <41> Tj ET'), [])

    def test_a_form_that_contains_itself_ends(self):
        writer = PdfWriter()
        form = DecodedStreamObject()
        form.set_data(b'BT /F1 9 Tf <41> Tj ET /X1 Do')
        font = DictionaryObject({name('Subtype'): name('Type1'), name('Name'): TextStringObject('font')})
        resources = DictionaryObject({name('Font'): DictionaryObject({name('F1'): font}),
                                      name('XObject'): DictionaryObject({name('X1'): form})})
        form.update({name('Subtype'): name('Form'), name('Resources'): resources})
        content = DecodedStreamObject()
        content.set_data(b'/X1 Do /X2 Do')
        self.assertEqual([code for _, code, _ in codes_in(content, resources, writer)], [b'A'])


if __name__ == '__main__':
    unittest.main()
