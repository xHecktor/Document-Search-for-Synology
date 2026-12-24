"""Checks the spelling check of the app against ``tests/data/rechtschreibung_erwartet.json``.

Data: ``python scripts/rechtschreibung_testdaten.py --holen`` (LibreOffice de_DE_frami and en_US, FrequencyWords
2018). The module skips when they are missing. Rules from the file: same first suggestion, same “among the first
three”, same “automatically”, same “known”, correct words never marked; each with German and with English as main
language. As in the app, the suggestion search is built in a process of its own (once, afterwards from the folder
``aufbau`` of the test data).
"""
import hashlib
import json
import os
from pathlib import Path
import unittest
from threading import Event

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = ROOT / 'tests' / 'data' / 'rechtschreibung_erwartet.json'


def data_folder():
    return Path(os.environ.get('SDS_RECHTSCHREIBUNG_DATEN') or Path.home() / '.cache' / 'sds-rechtschreibung')


def prepared():
    """``(dictionaries, {language: file})`` from the test data, or ``None`` (with the reason)."""
    from document_search.search import hunspell, wordlists
    from document_search.search.mythes import discover_spelling

    if hunspell.library() is None:
        return None, 'libhunspell fehlt'
    expected = json.loads(EXPECTED.read_text(encoding='utf-8'))
    base = data_folder()
    for name, checksum in expected['quellen'].items():
        path = base / name
        if not path.is_file():
            return None, f'Testdaten fehlen ({path}); rechtschreibung_testdaten.py --holen'
        if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
            return None, f'Testdaten weichen ab: {name}'
    items = discover_spelling([base])
    engines = {}
    for item in items:
        code = wordlists.code_for(item.language)
        source = base / 'listen' / wordlists.SOURCES[code][0]
        target = wordlists.engine_path(base / 'aufbau', code, item.dictionary, item.affix, source)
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
        for name, rows in self.expected['hauptsprachen'][main].items():
            for row in rows:
                result = word_check(row['getippt'], spelling, Event(), main=main)
                times.append(result['elapsed_ms'])
                candidates = [value.casefold() for value in result['candidates']]
                found = dict(grund=result['reason'], vorschlaege=candidates, von_selbst=result['unique'])
                if (row['gemeint'].casefold() in candidates[:3]) != row['unter_ersten_drei']:
                    problems.append((name, row['getippt'], 'unter den ersten drei', found, row['vorschlaege']))
                if candidates[:1] != [value.casefold() for value in row['vorschlaege'][:1]]:
                    problems.append((name, row['getippt'], 'erster Vorschlag', found, row['vorschlaege']))
                if (result['reason'] == 'bekannt') != (row['grund'] == 'bekannt'):
                    problems.append((name, row['getippt'], 'bekannt', found, row['grund']))
                if result['unique'] != row['von_selbst']:
                    problems.append((name, row['getippt'], 'von selbst', found, row['von_selbst']))
                if name == 'richtig' and result['reason'] not in ('bekannt', 'ungeeignet'):
                    problems.append((name, row['getippt'], 'richtiges Wort markiert', found, row['grund']))
        self.assertEqual(problems, [])
        print(f'\nrechtschreibung_erwartet.json, Hauptsprache {main}: {len(times)} Wörter geprüft, '
              f'Median {sorted(times)[len(times) // 2]:.1f} ms, Maximum {max(times):.1f} ms')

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
        from tests.test_nachtrag_42_r import window_runner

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
        print(f"\nechter Weg: fest {values['unter_ersten_drei']}/{values['faelle']} "
              f"(Median {values['zeit_median_ms']} ms, Maximum {values['zeit_max_ms']} ms), "
              f"Dokumentwörter {documents['unter_ersten_drei']}/{documents['faelle']}, "
              f"richtig markiert {len(right['markiert'])}, Englisch falsch ersetzt {len(english['falsch_ersetzt'])}")


if __name__ == '__main__':
    unittest.main()
