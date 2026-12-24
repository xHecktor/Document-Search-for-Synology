"""Checks the spelling check of the app against ``tests/data/spelling_expected.json``.

Data: ``python scripts/spelling_test_data.py --fetch`` (LibreOffice de_DE_frami and en_US, FrequencyWords
2018). The module skips when they are missing. Rules from the file: same first suggestion, same “among the first
three”, same “automatically”, same “known”, correct words never marked; each with German and with English as main
language. As in the app, the suggestion search is built in a process of its own (once, afterwards from the folder
``build`` of the test data).
"""
import hashlib
import json
import os
from pathlib import Path
import unittest
from threading import Event

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = ROOT / 'tests' / 'data' / 'spelling_expected.json'


def data_folder():
    return Path(os.environ.get('SDS_SPELLING_DATA') or Path.home() / '.cache' / 'sds-spelling')


def prepared():
    """``(dictionaries, {language: file})`` from the test data, or ``None`` (with the reason)."""
    from document_search.search import hunspell, wordlists
    from document_search.search.mythes import discover_spelling

    if hunspell.library() is None:
        return None, 'libhunspell is missing'
    expected = json.loads(EXPECTED.read_text(encoding='utf-8'))
    base = data_folder()
    for name, checksum in expected['sources'].items():
        path = base / name
        if not path.is_file():
            return None, f'Test data is missing ({path}); spelling_test_data.py --fetch'
        if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
            return None, f'Test data differs: {name}'
    items = discover_spelling([base])
    engines = {}
    for item in items:
        code = wordlists.code_for(item.language)
        source = base / 'listen' / wordlists.SOURCES[code][0]
        target = wordlists.engine_path(base / 'build', code, item.dictionary, item.affix, source)
        if not target.is_file():
            wordlists.run_build(dict(code=code, dictionary=str(item.dictionary), affix=str(item.affix),
                                     source=str(source), target=str(target)), Event())
        engines[code] = target
    return (items, engines), ''


class ExpectedResultsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data, reason = prepared()
        if data is None:
            raise unittest.SkipTest(reason)
        cls.items, cls.paths = data
        cls.expected = json.loads(EXPECTED.read_text(encoding='utf-8'))

    def spelling(self, main):
        from document_search.search.spelling_correction import Spelling
        from document_search.search.wordlists import Engine

        return Spelling(self.items, {code: Engine(path, code) for code, path in self.paths.items()}, main=main)

    def check_main_language(self, main):
        from document_search.search.spelling_correction import word_check

        spelling = self.spelling(main)
        problems, times = [], []
        for name, rows in self.expected['main_languages'][main].items():
            for row in rows:
                result = word_check(row['typed'], spelling, Event(), main=main)
                times.append(result['elapsed_ms'])
                candidates = [value.casefold() for value in result['candidates']]
                found = dict(reason=result['reason'], suggestions=candidates, automatic=result['unique'])
                if (row['meant'].casefold() in candidates[:3]) != row['among_first_three']:
                    problems.append((name, row['typed'], 'among the first three', found, row['suggestions']))
                if candidates[:1] != [value.casefold() for value in row['suggestions'][:1]]:
                    problems.append((name, row['typed'], 'first suggestion', found, row['suggestions']))
                if (result['reason'] == 'bekannt') != (row['reason'] == 'bekannt'):
                    problems.append((name, row['typed'], 'known', found, row['reason']))
                if result['unique'] != row['automatic']:
                    problems.append((name, row['typed'], 'automatic', found, row['automatic']))
                if name == 'correct' and result['reason'] not in ('bekannt', 'ungeeignet'):
                    problems.append((name, row['typed'], 'correct word marked', found, row['reason']))
        self.assertEqual(problems, [])
        print(f'\nspelling_expected.json, main language {main}: {len(times)} words checked, '
              f'median {sorted(times)[len(times) // 2]:.1f} ms, maximum {max(times):.1f} ms')

    def test_main_language_german(self):
        self.check_main_language('de')

    def test_main_language_english(self):
        self.check_main_language('en')


class RealWayTests(unittest.TestCase):
    """Test plan 0470 locally: ``rechtschreibung_faelle`` through the search field with the test data."""

    @classmethod
    def setUpClass(cls):
        data, reason = prepared()
        if data is None:
            raise unittest.SkipTest(reason)
        cls.items, cls.paths = data

    def test_cases_step_over_the_search_field(self):
        from dataclasses import replace

        from document_search import testlauf_rechtschreibung as steps
        from tests.test_user_way_steps import window_runner

        runner = window_runner(self)
        runtime = runner.window._runtime
        from document_search.search.related_terms import Thesaurus
        dictionary = Thesaurus(runner.directory / 'OpenThesaurus.txt', background=True)
        dictionary.spelling = tuple(self.items)
        dictionary.spelling_engines = dict(self.paths)
        dictionary.sources_ready = True
        runtime.dictionary = dictionary
        runtime.config = replace(runtime.config, spelling_enabled=True)
        values = steps.cases_step(runner, dict(satz='fest', mindestens=32, falsch_ersetzt=0, hauptsprache='de'))
        self.assertGreaterEqual(values['unter_ersten_drei'], 32)
        right = steps.cases_step(runner, dict(satz='richtig', markiert_hoechstens=0, hauptsprache='de'))
        self.assertEqual(right['markiert'], [])
        english = steps.cases_step(runner, dict(satz='fest', hauptsprache='en', falsch_ersetzt_hoechstens=1))
        self.assertLessEqual(len(english['falsch_ersetzt']), 1)
        documents = steps.cases_step(runner, dict(satz='dokumentwoerter', mindestens=19, falsch_ersetzt=0))
        print(f"\nreal way: fixed {values['unter_ersten_drei']}/{values['faelle']} "
              f"(median {values['zeit_median_ms']} ms, maximum {values['zeit_max_ms']} ms), "
              f"document words {documents['unter_ersten_drei']}/{documents['faelle']}, "
              f"correct words marked {len(right['markiert'])}, English replaced wrongly {len(english['falsch_ersetzt'])}")


if __name__ == '__main__':
    unittest.main()
