"""Test data for the spelling check: fetch fixed sources and create the expected results.

Sources (verified by SHA256, so that expectation and check see the same data):
LibreOffice dictionaries de_DE_frami and en_US (github.com/LibreOffice/dictionaries) and
FrequencyWords 2018 (github.com/hermitdave/FrequencyWords, CC BY-SA 4.0).

    python scripts/spelling_test_data.py --fetch     # sources into the test folder
    python scripts/spelling_test_data.py --generate  # tests/data/spelling_expected.json (lead only)

Test folder: environment variable SDS_SPELLING_DATA, otherwise ~/.cache/sds-spelling.
Laid out like a LibreOffice installation (share/extensions/dict-de …), so that
``discover_spelling([folder])`` finds the dictionaries; lists are under ``listen/``.
The expectation comes from separate prototype code (Hunspell directly,
full lists); the app must reach it with its own code.
"""
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCES = {
    'share/extensions/dict-de/de_DE_frami.dic': (
        'https://raw.githubusercontent.com/LibreOffice/dictionaries/master/de/de_DE_frami.dic',
        '4ca3c958b0e5545910999bc246f668840bf8ede3df8e5e6790d05edd5a586c38'),
    'share/extensions/dict-de/de_DE_frami.aff': (
        'https://raw.githubusercontent.com/LibreOffice/dictionaries/master/de/de_DE_frami.aff',
        '646bf3333ac69c23e9d794533ee5241d6f755c359e8fe10a648f87613743d594'),
    'share/extensions/dict-en/en_US.dic': (
        'https://raw.githubusercontent.com/LibreOffice/dictionaries/master/en/en_US.dic',
        'f0b1a234bd178bdd01875b2a392a9647f888b8fe879f79c52aae62c2759b3647'),
    'share/extensions/dict-en/en_US.aff': (
        'https://raw.githubusercontent.com/LibreOffice/dictionaries/master/en/en_US.aff',
        'e746c882dd6f303c2c46e7452804b9201115a6942cfeb15f18f8edf774d2e24e'),
    'listen/de_50k.txt': (
        'https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/de/de_50k.txt',
        'd9e50546fd7e8b6fe6542a2b33c51d1331092b2a3916ec09f80d97856068705b'),
    'listen/en_50k.txt': (
        'https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/en/en_50k.txt',
        '5351ff405b1126ef555791dd4d9798a48e3e9a501a9fc481a9da957752cfb458'),
    'listen/de_full.txt': (
        'https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/de/de_full.txt',
        'a5fc13f4efaaf70fd9226d11295fd3cd4c2264852ee1fad22c0abaf64acec8dc'),
    'listen/en_full.txt': (
        'https://raw.githubusercontent.com/hermitdave/FrequencyWords/master/content/2018/en/en_full.txt',
        '7fea67ab954e2c01df6c608c9826e594cf36f8823b3243554f88245fb75dc506'),
}
EXPECTED = ROOT / 'tests' / 'data' / 'spelling_expected.json'
# The prototype code names its reasons in German.
PROTOTYPE_REASONS = {'bekannt': 'known', 'ungeeignet': 'unsuitable', 'vorschlag': 'suggestion',
                     'no_suggestion': 'no_suggestion'}


def folder():
    return Path(os.environ.get('SDS_SPELLING_DATA') or Path.home() / '.cache' / 'sds-spelling')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fetch():
    base = folder()
    for name, (url, expected) in SOURCES.items():
        target = base / name
        if target.is_file() and digest(target) == expected:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=120) as response:
            target.write_bytes(response.read())
        if digest(target) != expected:
            raise SystemExit(f'{name}: checksum differs (source changed); the expected results must be created again.')
        print('fetched:', name)
    print('Test data ready:', base)


def generate():
    """Expectation from the prototype code; main language German and English."""
    import threading
    from dataclasses import replace

    sys.path.insert(0, str(ROOT))
    sys.path.insert(1, str(ROOT / 'scripts' / 'labor'))
    import suggestion_probe as lab
    from document_search.search.mythes import discover_spelling
    from document_search.search.vocabulary_index import prepare_indexes

    base = folder()
    raw = discover_spelling([base])
    sources = [('hunspell', (item.dictionary, item.affix)) for item in raw]
    indexes = prepare_indexes(base / 'index', sources, threading.Event())
    dictionaries = [replace(item, indexed_path=indexes[key]) for item, key in zip(raw, sources)]
    if not all(hasattr(item, 'prepare_correction') for item in dictionaries):
        raise SystemExit('--generate needs the prototype code with the old reimplementation '
                         '(e.g. git worktree add ../labor b1c808f). --fetch and the tests run on every revision.')
    for item in dictionaries:
        item.prepare_correction()
    spell = {item.language.split('-')[0]: lab.DirectHunspell(item.affix, item.dictionary, item.language)
             for item in dictionaries}
    lab.FULL = lab.FULL_ALL = lab.HUNSPELL = lab.DIRECT = True
    engines, seen = {}, set()
    for item in dictionaries:
        code = item.language.split('-')[0]
        short = lab.frequency_words(base / 'listen' / f'{code}_50k.txt')
        full = lab.frequency_words(base / 'listen' / f'{code}_full.txt')
        kept = {word: count for word, count in full.items()
                if count >= lab.FULL_MIN and len(word) >= 3 and lab.enchant_known(spell[code], word)}
        engines[code], _ = lab.build(item, kept)
        seen.update(short)
        seen.update(word for word, count in full.items() if count >= lab.FULL_MIN)
    cases = {'fixed': lab.FIXED['de'] + lab.FIXED['en'], 'document_words': lab.DOCUMENT_COMPOUNDS,
             'correct': [(word, word) for word in lab.RIGHT]}
    result = {'sources': {name: value[1] for name, value in SOURCES.items()},
              'note': 'Created with scripts/spelling_test_data.py --generate from the prototype code.',
              'rules': {'top_three': 'the right word is among the first three exactly when “among_first_three” is true here',
                        'first': 'the first suggestion equals “suggestions[0]”',
                        'reason': '“known” is equal; otherwise any reason for a suggestion',
                        'replace': '“automatic” is equal',
                        'correct': 'never marked: reason “known” or “unsuitable” (e.g. a word with a hyphen)'},
              'main_languages': {}}
    for main in ('de', 'en'):
        ordered = {code: engines[code] for code in sorted(engines, key=lambda code: (code != main, code))}
        checker = lab.HunspellChecker(dictionaries, ordered, spell, main=main)
        checker.seen = seen
        rows = {}
        for name, items in cases.items():
            rows[name] = []
            for typed, right in items:
                outcome = checker(typed)
                rows[name].append({'typed': typed, 'meant': right, 'reason': PROTOTYPE_REASONS.get(outcome['reason'], outcome['reason']),
                                   'suggestions': outcome['candidates'],
                                   'among_first_three': right.casefold() in outcome['candidates'],
                                   'automatic': bool(outcome['unique_c'])})
        result['main_languages'][main] = rows
    EXPECTED.parent.mkdir(parents=True, exist_ok=True)
    EXPECTED.write_text(json.dumps(result, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    for main, rows in result['main_languages'].items():
        print(main, {name: (sum(row['among_first_three'] for row in items), len(items),
                            sum(row['automatic'] for row in items)) for name, items in rows.items()})
    print('written:', EXPECTED)


if __name__ == '__main__':
    if '--fetch' in sys.argv:
        fetch()
    if '--generate' in sys.argv:
        generate()
