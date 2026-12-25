"""Small invented dictionaries in German, English and French for the languages of the documents.

``build`` writes LibreOffice packages (Hunspell and MyThes), OpenThesaurus and two WikDict pairs into a folder;
``snapshot`` reads everything the app derives from the document languages into plain JSON values. The reference
``tests/fixtures/dokumentsprachen/nicht_festgelegt.jsonl`` was recorded with the code of ``main`` before the
setting existed: without a chosen language nothing may differ from it.

    python -m tests.document_languages_fixture <file>    # record, only before a deliberate change
"""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from threading import Event

REFERENCE = Path(__file__).parent / 'fixtures' / 'dokumentsprachen' / 'nicht_festgelegt.jsonl'

# word (with Hunspell flags) and its meanings
WORDS = {
    'de_DE': {
        'Rechnung/N': ('Beleg|Quittung', 'Kalkulation'), 'Beleg': ('Rechnung',), 'Quittung': (), 'Haus': ('Heim',),
        'Baum': ('Pflanze',), 'Team/S': ('Mannschaft',), 'Gift': ('Toxin',), 'Prüfung/N': ('Test',),
        'Impfung/N': ('Spritze',), 'Maus': (), 'Kalkulation': (), 'konto/C': (), 'auszug/C': (), 'über': (),
    },
    'en_US': {
        'invoice': ('bill',), 'bill': (), 'house': ('home|building',), 'team': ('crew',), 'gift': ('present',),
        'city': ('town',), 'page': ('sheet',), 'box': ('container',), 'report': (), 'letter': (),
    },
    'fr_FR': {
        'facture': ('note',), 'note': (), 'maison': ('demeure',), 'ville': ('commune',), 'page': ('feuille',),
        'compte': (), 'lettre': (), 'rapport': (),
    },
}
AFFIXES = {
    'de_DE': 'COMPOUNDFLAG C\nCOMPOUNDMIN 3\nSFX N Y 1\nSFX N 0 en .\nSFX S Y 1\nSFX S 0 s .\n',
    'en_US': '', 'fr_FR': '',
}
OPEN_THESAURUS = 'Rechnung;Faktura;Beleg\nRechnung;Berechnung\nHaus;Gebäude\nUrlaub;Ferien\n'
# language, word, translations, score, position, is_good
PAIRS = {
    'en': [
        ('de', 'rechnung', 'invoice | bill', .9, 1, 1), ('de', 'rechnung', 'reckoning', .2, 2, 0),
        ('de', 'haus', 'house', .9, 1, 1), ('en', 'invoice', 'Rechnung', .9, 1, 1),
        ('en', 'house', 'Haus', .9, 1, 1), ('en', 'house', 'Hütte', .1, 2, 0), ('en', 'mouse', 'Maus', .9, 1, 1),
    ],
    'fr': [
        ('de', 'rechnung', 'facture', .9, 1, 1), ('fr', 'facture', 'Rechnung', .9, 1, 1),
        ('fr', 'souris', 'Maus', .9, 1, 1), ('fr', 'page', 'Seite', .9, 1, 1),
    ],
}
LOOKUPS = ('Rechnung', 'rechnung', 'Rechnungen', 'Haus', 'Urlaub', 'Impfung', 'Team', 'Gift', 'Baum', 'Pruefung',
           'invoice', 'house', 'city', 'box', 'page', 'mouse', 'facture', 'maison', 'souris', 'Unbekanntwort')
TYPOS = ('rechung', 'Rechung', 'prüfng', 'kontoauszgu', 'invoce', 'hous', 'citty', 'facure', 'maisn', 'lettre',
         'letter', 'lettr', 'pagge', 'qqqqqqqq', 'über')
REGIONS = ('de-de', 'en-us', 'fr-fr', 'it-it')
DISABLED = ((), ('fr',), ('en-us',), ('de', 'de-de'), ('en', 'fr'))


def _package(folder, package):
    data, offsets = bytearray(b'UTF-8\n'), []
    words = WORDS[package]
    for entry, senses in words.items():
        word = entry.split('/')[0]
        if senses:
            offsets.append(f'{word}|{len(data)}')
            data.extend('\n'.join([f'{word}|{len(senses)}', *(f'(n)|{sense}' for sense in senses), '']).encode())
    (folder / f'th_{package}.dat').write_bytes(data)
    (folder / f'th_{package}.idx').write_text('\n'.join(['UTF-8', str(len(offsets)), *offsets, '']), encoding='utf-8')
    (folder / f'{package}.aff').write_text('SET UTF-8\n' + AFFIXES[package], encoding='utf-8')
    (folder / f'{package}.dic').write_text('\n'.join([str(len(words)), *words, '']), encoding='utf-8')


def build(root, *, open_thesaurus=True, packages=tuple(WORDS), pairs=tuple(PAIRS), region='de-de'):
    """A foreground ``Thesaurus`` with everything found and ready."""
    from document_search.search.mythes import discover, discover_spelling
    from document_search.search.related_terms import Thesaurus
    from document_search.testlauf_vocabulary import fixture_engines

    root = Path(root)
    folder = root / 'share' / 'extensions' / 'dict-demo'
    folder.mkdir(parents=True, exist_ok=True)
    for package in packages:
        _package(folder, package)
    if open_thesaurus:
        (root / 'OpenThesaurus.txt').write_text(OPEN_THESAURUS, encoding='utf-8')
    dictionary = Thesaurus(root / 'OpenThesaurus.txt')
    dictionary.spelling_region = region
    dictionary.mythes = discover([root])
    dictionary.spelling = tuple(discover_spelling([root]))
    dictionary.spelling_engines = fixture_engines(root, dictionary.spelling)
    for code in pairs:
        path = dictionary.wikdict.path(code)
        path.parent.mkdir(exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE senses(language, word, translations, score, position, sense_num, sense, '
                       'importance, is_good)')
            db.executemany('INSERT INTO senses VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, ?)', PAIRS[code])
        dictionary.wikdict_status[code] = '2026-01-01'
    return dictionary


def lookups(dictionary, words=LOOKUPS):
    from document_search.search.expansion import SearchExpansionPlanner, variant_language_labels
    from document_search.search.nas_query import NasQuery
    from document_search.search.term_groups import term_groups

    result = {}
    for word in words:
        data = dictionary.read_word(word)
        variants = SearchExpansionPlanner(dictionary=dictionary, all_suggestions=True).plan(
            NasQuery(text=word, expand=True))
        labels = variant_language_labels(dictionary, variants)
        result[word] = dict(
            language=data.language, open_thesaurus=data.open_thesaurus, synonyms=data.synonyms,
            translations=[(code, [sense.terms for sense in senses]) for code, senses in data.translations],
            unverified=data.unverified, spelled=dictionary.dictionary_spelling(word),
            forms=dictionary.inflections(word), forms_name=dictionary.inflections(word, filename=True),
            terms=dictionary.terms(word), translated=list(dictionary.translations(word).items()),
            groups=[(group.kind, group.title, group.terms, group.language) for group in term_groups(word, dictionary)],
            planned=[(item.related_word, item.category, item.excluded, item.fixed,
                      item.meaning.language if item.meaning else '') for item in variants[1:]],
            searched=[item.related_word for item in SearchExpansionPlanner(dictionary=dictionary).plan(
                NasQuery(text=word, expand=True))[1:]],
            labels=sorted((term, label) for (_, term), label in labels.items()))
    return result


def checks(flow, words=TYPOS):
    """Spelling through ``SpellingFlow.spelling_inputs``, as in the window."""
    from document_search.search.spelling_correction import word_check

    spelling = flow.spelling_inputs()[2]
    result = {'main': spelling.main, 'dictionaries': [item.language for item in spelling.dictionaries],
              'engines': list(spelling.engines)}
    for word in words:
        found = word_check(word, spelling, Event())
        result[word] = (found['reason'], found['way'], found['candidates'], found['unique'])
    return result


def flow_for(dictionary):
    from types import SimpleNamespace

    from document_search.ui.main.spelling_flow import SpellingFlow
    from document_search.ui.main.spelling_setup import SpellingSetupFlow

    class Flow(SpellingFlow, SpellingSetupFlow):
        runtime = SimpleNamespace(dictionary=dictionary, config=SimpleNamespace(spelling_enabled=True))

    return Flow()


def left_list(dictionary):
    """Words, languages and language order of the window “Manage similar terms”."""
    from document_search.search.term_groups import word_languages

    return {word: sorted(codes) for word, codes in sorted(word_languages(dictionary).items())}


def reference_text(values):
    """One line per word or region, so that a change shows as a readable difference."""
    lines = []
    for scenario, parts in values.items():
        for part, content in parts.items():
            for key, value in content.items():
                lines.append(json.dumps([scenario, part, key, value], ensure_ascii=False))
    return '\n'.join(lines) + '\n'


def reference_lines():
    """Lines of the reference; it was recorded with the German names of the reasons and ways of the word check."""
    from document_search.testlauf_report_names import CHECK_WAYS, REASONS

    reasons, ways = ({german: name for name, german in table.items()} for table in (REASONS, CHECK_WAYS))
    lines = []
    for line in REFERENCE.read_text(encoding='utf-8').splitlines():
        scenario, part, key, value = json.loads(line)
        if part not in ('words', 'window') and key not in ('main', 'dictionaries', 'engines'):
            value[:2] = reasons.get(value[0], value[0]), ways.get(value[1], value[1])
        lines.append(json.dumps([scenario, part, key, value], ensure_ascii=False))
    return lines


def snapshot(root):
    result = {}
    for name, options in {'open': {}, 'office': dict(open_thesaurus=False),
                          'without_german_office': dict(packages=('en_US', 'fr_FR')),
                          'pairs_only': dict(open_thesaurus=False, packages=())}.items():
        dictionary = build(Path(root) / name, **options)
        try:
            for disabled in DISABLED if name == 'open' else ((), ('fr',)):
                dictionary.disabled_thesauri = disabled
                values = result[f'{name} without {",".join(disabled) or "-"}'] = dict(
                    words=lookups(dictionary), window=left_list(dictionary))
                if options.get('packages') != ():
                    for region in REGIONS:
                        dictionary.spelling_region = region
                        values[region] = checks(flow_for(dictionary))
                    dictionary.spelling_region = 'de-de'
        finally:
            dictionary.spelling_engines = {}
    return json.loads(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    from tests.vocabulary_fixture import VocabularyDirectory

    with VocabularyDirectory() as directory:
        text = reference_text(snapshot(directory))
    Path(sys.argv[1]).write_text(text, encoding='utf-8')
