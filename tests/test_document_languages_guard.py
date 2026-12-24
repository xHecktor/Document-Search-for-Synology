"""Task 43 C: German is one document language among others, not built into the code.

Counts by AST every place in ``document_search/search/`` and in the UI modules of the language features that
compares with ``'de'`` or falls back to it, also through a constant with that value. New places ask
``search/document_languages.py``; what may stay is listed with its reason in ``ALLOWED``.

    python -m tests.test_document_languages_guard    # print the places
"""
import ast
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1] / 'document_search'
MODULES = (*sorted((ROOT / 'search').glob('*.py')), *(ROOT / 'ui' / name for name in (
    'related_terms_panel.py', 'terms_dialog.py', 'settings_dictionaries.py', 'main/related_flow.py',
    'main/search_content_spellings.py', 'main/spelling_flow.py', 'main/spelling_setup.py')))
GERMAN = re.compile(r'de(?:-.*)?', re.S)

CENTRAL = 'the one place that decides about the document languages'
WIKDICT = 'WikDict offers only pairs with German: file names, addresses and directions'
OPEN_THESAURUS = 'OpenThesaurus is a German dictionary; its words are German'
GERMAN_RULES = 'rule of the German language, runs only while German is chosen'

# (module, function or class) -> (number of places, reason)
ALLOWED = {
    ('search/document_languages.py', 'DocumentLanguages.first'): (1, CENTRAL),
    ('search/document_languages.py', 'DocumentLanguages.german'): (1, CENTRAL),
    ('search/document_languages.py', 'DocumentLanguages.main'): (2, CENTRAL),
    ('search/document_languages.py', 'DocumentLanguages.selected'): (1, CENTRAL),
    ('search/document_languages.py', 'DocumentLanguages.unmarked'): (1, CENTRAL),
    ('search/document_languages.py', 'first_start_languages'): (2, CENTRAL),
    ('search/interpretation.py', 'interpret'): (1, 'names of the search operators, not a document language'),
    ('search/related_terms.py', 'Thesaurus.load_sources'): (1, WIKDICT),
    ('search/related_terms.py', 'Thesaurus.open_word'): (2, OPEN_THESAURUS),
    ('search/related_terms.py', 'Thesaurus.read_word'): (1, OPEN_THESAURUS),
    ('search/related_terms.py', 'Thesaurus.translation_pairs'): (3, WIKDICT),
    ('search/related_terms.py', 'word_forms'): (1, GERMAN_RULES + ' (table WORD_FORM_RULES)'),
    ('search/spelling_correction.py', 'Spelling.parts'): (2, GERMAN_RULES + ' (compounds)'),
    ('search/wikdict.py', 'WikDict.check_update'): (1, WIKDICT),
    ('search/wikdict.py', 'WikDict.headword'): (1, WIKDICT),
    ('search/wikdict.py', 'WikDict.install'): (2, WIKDICT),
    ('search/wikdict.py', 'WikDict.meanings'): (1, WIKDICT),
    ('search/wikdict.py', 'WikDict.path'): (2, WIKDICT),
    ('search/wikdict.py', 'WikDict.unverified'): (1, WIKDICT),
    ('ui/main/search_content_spellings.py', 'german_known'): (1, GERMAN_RULES + ' (umlauts)'),
    ('ui/settings_dictionaries.py', 'german_status'): (2, 'row “German dictionary”'),
    ('ui/settings_dictionaries.py', 'offered_languages'): (1, OPEN_THESAURUS),
    ('ui/settings_dictionaries.py', 'search_options.refresh_locks'): (1, WIKDICT),
    ('ui/terms_dialog.py', 'DictionaryModel.language_codes'): (1, OPEN_THESAURUS),
    ('ui/terms_dialog.py', 'DictionaryModel.refilter'): (1, OPEN_THESAURUS),
    ('ui/terms_dialog.py', 'DictionaryModel.summary'): (2, WIKDICT),
    ('ui/terms_dialog.py', 'DictionaryModel.word_languages'): (1, OPEN_THESAURUS),
}


def german_names(tree):
    """Constants of a module with the value ``'de'``, own or imported from ``document_languages``."""
    names = {target.id for node in tree.body if isinstance(node, ast.Assign)
             and (german_constant(node.value) or isinstance(node.value, ast.Name) and node.value.id == 'GERMAN')
             for target in node.targets if isinstance(target, ast.Name)}
    return names | {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
                    for alias in node.names if alias.name in {'GERMAN', 'OPEN_THESAURUS_LANGUAGE'}}


def german_constant(node):
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and bool(GERMAN.fullmatch(node.value))


def places(source):
    """``[(function, line, kind)]``; kind is ``compare`` or ``fallback``. Tables (dictionaries and sets) at
    module level and the constants themselves are data, not decisions."""
    tree = ast.parse(source)
    names = german_names(tree)
    found = []

    def visit(node, owner, kind, table):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            owner, table = (f'{owner}.{node.name}' if owner else node.name), False
        elif isinstance(node, ast.Compare):
            kind = 'compare'
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and not owner:
            table = True
        elif isinstance(node, ast.Lambda):
            table = False
        if (german_constant(node) or isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)
                and node.id in names) and not table:
            found.append((owner, node.lineno, kind))
        for child in ast.iter_child_nodes(node):
            visit(child, owner, kind, table)

    visit(tree, '', 'fallback', False)
    return found


def all_places():
    result = {}
    for path in MODULES:
        for owner, line, kind in places(path.read_text(encoding='utf-8')):
            result.setdefault((path.relative_to(ROOT).as_posix(), owner), []).append((line, kind))
    return result


class DocumentLanguageGuardTests(unittest.TestCase):
    def test_german_is_decided_in_one_place(self):
        found = all_places()
        problems = [f'{module}:{line} {owner} ({kind})' for (module, owner), rows in sorted(found.items())
                    if len(rows) > ALLOWED.get((module, owner), (0, ''))[0] for line, kind in rows]
        self.assertEqual(problems, [], 'Ask search/document_languages.py instead of comparing with "de".')

    def test_list_has_reasons_and_no_leftovers(self):
        found = all_places()
        self.assertTrue(all(reason for _, reason in ALLOWED.values()))
        self.assertEqual({key: count for key, (count, _) in ALLOWED.items()},
                         {key: len(rows) for key, rows in found.items()})

    def test_comparisons_fallbacks_and_constants_are_found(self):
        source = ("GERMAN = 'de'\nNAMES = {'de': 'German'}\ndef one(code):\n    return code == 'de' or code in ('en', 'de')\n"
                  "def two(code):\n    return code or 'de'\ndef three(code):\n    return code != GERMAN\n"
                  "def four(code):\n    return code.startswith('de-')\n")
        self.assertEqual([(owner, kind) for owner, _, kind in places(source)], [
            ('one', 'compare'), ('one', 'compare'), ('two', 'fallback'), ('three', 'compare'), ('four', 'fallback')])


if __name__ == '__main__':
    total = all_places()
    for (module, owner), rows in sorted(total.items()):
        print(module, owner, rows)
    kinds = [kind for rows in total.values() for _, kind in rows]
    print(len(kinds), 'places:', kinds.count('compare'), 'comparisons,', kinds.count('fallback'), 'fallbacks')
