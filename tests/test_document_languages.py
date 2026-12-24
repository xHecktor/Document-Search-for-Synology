"""Task 43 C: languages of the documents as a separate setting (``document_languages``)."""
import json
from pathlib import Path
import unittest

from document_search.search import hunspell
from tests import document_languages_fixture as fixture
from tests.vocabulary_fixture import VocabularyDirectory


def needs_hunspell(case):
    if hunspell.library() is None:
        case.skipTest('libhunspell is missing')


class DictionaryCase(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        needs_hunspell(self)
        folder = VocabularyDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)


class NotSetTests(DictionaryCase):
    def test_every_word_as_before_the_setting(self):
        """The reference was recorded with the code before the setting existed."""
        expected = fixture.REFERENCE.read_text(encoding='utf-8').splitlines()
        actual = fixture.reference_text(fixture.snapshot(self.root)).splitlines()
        different = [(json.loads(old), json.loads(new)) for old, new in zip(expected, actual) if old != new]
        self.assertEqual(different[:5], [])
        self.assertEqual(len(expected), len(actual))


if __name__ == '__main__':
    unittest.main()
