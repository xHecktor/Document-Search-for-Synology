"""Select candidate text pages and match their words against the rendered page."""
from dataclasses import replace
from pathlib import Path
import re
import unicodedata

from .readability import UNREADABLE_FRACTION

IMAGE_SUSPICION = 0.30
CONTROL_SUSPICION = 0.05
VOWELLESS_SUSPICION = 0.40
MIN_SUSPICIOUS_WORDS = 6
MIN_OCR_WORDS = 5
MISMATCH_OVERLAP = 0.25
IMAGE_TEXT_OVERLAP = 0.60
IMAGE_TEXT_RATIO = 1.5
MIN_EXTRA_WORDS = 5
WORDS = re.compile(r'[^\W\d_]{3,}')
LONG_WORDS = re.compile(r'[^\W\d_]{4,}')
VOWEL = re.compile(r'[aeiouyäöü]', re.IGNORECASE)


def custom_encoding(resources, depth=0, seen=None):
    """Schrift ohne ``/ToUnicode`` mit eigener Kodierung, auch in Formularobjekten
    (``/XObject /Form``), wie sie mPDF/FPDI für eingebundene Seiten erzeugen."""
    if not resources or depth > 8:
        return False
    seen = set() if seen is None else seen
    resources = resources.get_object()
    fonts = resources.get('/Font')
    for reference in (fonts.get_object().values() if fonts else ()):
        font = reference.get_object()
        encoding = font.get('/Encoding')
        if '/ToUnicode' not in font and encoding and (
            encoding.get_object() in ('/Identity-H', '/Identity-V')
            or hasattr(encoding.get_object(), 'get') and encoding.get_object().get('/Differences')
        ):
            return True
    objects = resources.get('/XObject')
    for reference in (objects.get_object().values() if objects else ()):
        identity = getattr(reference, 'idnum', None)
        if identity is not None:
            if identity in seen:
                continue
            seen.add(identity)
        item = reference.get_object()
        if item.get('/Subtype') == '/Form' and custom_encoding(item.get('/Resources'), depth + 1, seen):
            return True
    return False


def suspicion(text, resources, coverage, unusable):
    words = LONG_WORDS.findall(text) if len(text) >= MIN_SUSPICIOUS_WORDS * 4 else ()
    vowelless = (len(words) >= MIN_SUSPICIOUS_WORDS
                 and sum(not VOWEL.search(word) for word in words) > len(words) * VOWELLESS_SUSPICION)
    return (int(custom_encoding(resources)) * 2 + int(coverage >= IMAGE_SUSPICION)
            + int(CONTROL_SUSPICION <= unusable <= UNREADABLE_FRACTION) + int(vowelless))


def words(text):
    return set(WORDS.findall(unicodedata.normalize('NFKC', text).casefold()))


def compare_words(extracted, recognized):
    original, image = words(extracted), words(recognized)
    if not original or len(image) < MIN_OCR_WORDS:
        return ''
    common = len(original & image)
    if common / min(len(original), len(image)) < MISMATCH_OVERLAP:
        return 'mismatch'
    if (common / len(original) >= IMAGE_TEXT_OVERLAP and len(image) - len(original) >= MIN_EXTRA_WORDS
            and len(image) > len(original) * IMAGE_TEXT_RATIO):
        return 'image_text'
    return ''


def compare_results(results, config, cancelled, changed, progress, *, thorough=False, allow_smb=False):
    """Run at most one comparison per unchanged PDF, on the audit worker."""
    from ..errors import ConfigurationError, UserCancelled
    from ..ocr.discovery import capture, environment, find_tool
    from ..ocr.engine import copy_bounded, run_process
    from ..ocr.private_temp import private_directory
    from ..ocr.text_overlay import render_document, render_page
    from pypdf import PdfReader
    from .analyzer import MAX_BYTES
    from .cache import signature
    from .engine import network_path, PLACEHOLDER, REPARSE

    candidates = [(index, row, row.suspicious_page or (row.text_page if thorough else 0))
                  for index, row in enumerate(results) if not row.compared and row.status != 'uncheckable']
    candidates = [(index, row, page) for index, row, page in candidates if page]
    if not candidates:
        return
    tesseract = find_tool('tesseract', config.tesseract_executable)
    missing = 'Auffällig, Abgleich nicht möglich (Tesseract fehlt)'
    if tesseract:
        try:
            available = set(capture([tesseract, '--list-langs'], environment(tesseract, config.ocr_tessdata), cancelled).split())
            if set(config.ocr_languages.split('+')) - available:
                tesseract = None
                missing = 'Auffällig, Abgleich nicht möglich (OCR-Sprachpakete fehlen)'
        except (ValueError, OSError, TimeoutError):
            tesseract = None
    for number, (index, row, page) in enumerate(candidates, 1):
        if cancelled.is_set():
            raise UserCancelled()
        progress(number, len(candidates))
        if not tesseract:
            updated = replace(row, comparison_note=missing)
        else:
            source = Path(row.path)
            try:
                info = source.stat(follow_symlinks=False)
                if (source.is_symlink() or getattr(info, 'st_file_attributes', 0) & (PLACEHOLDER | REPARSE)
                        or network_path(source) and not allow_smb or signature(info, source) != row.identity):
                    continue
                with private_directory(prefix='sds-pdf-compare-') as folder:
                    root = Path(folder)
                    temporary = root / 'input.pdf'
                    with source.open('rb') as incoming, temporary.open('xb') as outgoing:
                        copy_bounded(incoming, outgoing, MAX_BYTES, cancelled)
                    if signature(source.stat(follow_symlinks=False), source) != row.identity:
                        continue
                    image = root / 'page.png'
                    with render_document(temporary) as document:
                        dpi = render_page(document, page, image)
                    target = root / 'text'
                    run_process([tesseract, str(image), str(target), '-l', config.ocr_languages, '--dpi', str(dpi)],
                                root, tesseract, cancelled, 30, tessdata=config.ocr_tessdata)
                    with temporary.open('rb') as stream:
                        original = PdfReader(stream).pages[page - 1].extract_text() or ''
                    recognized = target.with_suffix('.txt').read_text(encoding='utf-8')[:1_000_000]
                    evidence = compare_words(original, recognized)
                if signature(source.stat(follow_symlinks=False), source) != row.identity:
                    continue
                updated = replace(row, compared=True, comparison_note='',
                                  mismatch=(page,) if evidence == 'mismatch' else (),
                                  image_text=(page,) if evidence == 'image_text' else (),
                                  status='mismatch' if evidence == 'mismatch' and not row.unreadable else row.status)
            except UserCancelled:
                raise
            except (OSError, ValueError, ConfigurationError):
                updated = replace(row, comparison_note='Auffällig, Abgleich konnte nicht abgeschlossen werden.')
        results[index] = updated
        changed(index, updated)
