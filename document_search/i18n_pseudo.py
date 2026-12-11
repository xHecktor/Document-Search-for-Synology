"""Pseudotranslate registered source strings at lookup time."""

import re

from PySide6.QtCore import QTranslator


PROTECTED = re.compile(r"(<[^>]+>|&(?:#[xX]?[0-9a-fA-F]+|[a-zA-Z]+);|%L?(?:[1-9]\d*|n)|%%)")
WORDS = re.compile(r"[A-Za-z]+")
ACCENTS = str.maketrans("AEIOUYaeiouyCcNnSs", "ÁÉÍÓÚÝáéíóúýÇçÑñŠš")


def pseudotext(source):
    def stretch(match):
        word = match.group().translate(ACCENTS)
        return word + "~" * round(len(word) * 0.4)

    parts = PROTECTED.split(source)
    parts[::2] = [WORDS.sub(stretch, part) for part in parts[::2]]
    return "[" + "".join(parts) + "]"


class PseudoTranslator(QTranslator):
    def __init__(self, parent, catalog):
        super().__init__(parent)
        self.catalog = QTranslator(self)
        self.catalog.load(str(catalog))

    def isEmpty(self):
        return self.catalog.isEmpty()

    def translate(self, context, sourceText, disambiguation=None, n=-1):
        if self.catalog.translate(context, sourceText, disambiguation, n):
            return pseudotext(sourceText)
        return None
