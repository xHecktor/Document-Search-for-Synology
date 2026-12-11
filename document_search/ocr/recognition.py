"""Page numbers with actual OCR text in an OCRmyPDF sidecar."""
import re

MIN_RECOGNIZED_CHARACTERS = 20
MIN_FRAKTUR_WORDS = 3
FRAKTUR_VOWELLESS_FRACTION = 0.45
VOWELS = frozenset('aeiouyäöü')


def text_score(text):
    words = tuple(word for word in re.findall(r'[^\W\d_]+', text.casefold()) if len(word) >= 4)
    vowelless = sum(not any(character in VOWELS for character in word) for word in words)
    return sum(character.isalnum() for character in text), len(words), vowelless


def page_scores(path):
    if not path.is_file():
        return None
    skipped = re.compile(r'\[OCR skipped on page\(s\) (\d+)(?:-(\d+))?\]')
    pages = {}
    number = 1
    for entry in path.read_text(encoding='utf-8').split('\f'):
        gap = skipped.fullmatch(entry.strip())
        if gap and int(gap[1]) == number:
            number = int(gap[2] or gap[1]) + 1
            continue
        pages[number] = text_score(entry)
        number += 1
    return pages
