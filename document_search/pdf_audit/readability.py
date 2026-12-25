"""Recognize Unicode characters that cannot represent usable PDF text."""
import re
from unicodedata import category

MIN_TEXT_CHARACTERS = 20
UNREADABLE_FRACTION = 0.50
ASCII_CONTROL = re.compile(r'[\x00-\x08\x0e-\x1f\x7f]')
# pypdf outputs characters without a Unicode mapping as glyph names ("/G77/G111"),
# pdfminer as "(cid:77)". For the search they are as useless as control
# characters (seen on Windows with 0.42.0, a manual made with mPDF/FPDI).
GLYPH_PLACEHOLDER = re.compile(r'/[A-Za-z]{1,3}\d{1,5}|\(cid:\d+\)')


def placeholder_characters(text):
    if '/' not in text and '(cid:' not in text:
        return 0
    return sum(len(match) for match in GLYPH_PLACEHOLDER.findall(text))


def unusable_character(character):
    return character == '\ufffd' or (
        character not in '\t\r\n' and category(character) in {'Cc', 'Co', 'Cn'}
    )


def unusable_fraction(text):
    placeholders = placeholder_characters(text)
    if not placeholders and text.isascii() and not ASCII_CONTROL.search(text):
        return 0, 0.0
    nonspace = sum(not character.isspace() for character in text)
    unusable = placeholders + sum(not character.isalnum() and not character.isspace() and unusable_character(character)
                                  for character in text)
    return nonspace, unusable / nonspace if nonspace else 0.0


def is_unreadable(text):
    count, fraction = unusable_fraction(text)
    return count >= MIN_TEXT_CHARACTERS and fraction > UNREADABLE_FRACTION
