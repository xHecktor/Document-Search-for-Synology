"""Convert test plans of version 0.47.0 and earlier (German keys) to the current names.

    python scripts/convert_test_plan.py old.json new.json
    python scripts/convert_test_plan.py old-folder new-folder

The originals stay unchanged and existing targets are not overwritten. ``test_plan_names.json`` holds the old and
new names. Search words, texts and names of files stay as they are. The output names files only, never contents.
"""
import argparse
import json
import re
import sys
from pathlib import Path

NAMES = Path(__file__).with_name('test_plan_names.json')
IDENTIFIER = re.compile('[a-z0-9_]+')
# Values of these keys are words, texts or names of the user; they are never translated.
DATA = set('wort tippen suche suchtext suchwort woerter enthaelt enthaelt_nicht liefert liefert_nicht unklar ersetzt '
           'grundformen eigenes_wort korrektur_gestellt erwartet_feld erwartet_text name_enthaelt text '
           'zweite_anfrage_enthaelt suchwort_der_variantensuche grund_enthaelt sprache pdf_text formel '
           'namen pfad ids zweck ordner_enthaelt begriffe angezeigt tooltip'.split())
# Steps whose ``wert`` is a search word or a filter value.
SEARCH_STEPS = {'suchwort', 'filter_hinzufuegen'}


def convert(value, table, key=None, action=None):
    names, phrases = table['names'], table['phrases']
    if isinstance(value, dict):
        action = value.get('aktion', action)
        # ``weiter`` is a number of steps in ``pdf_suche`` and otherwise the value of ``on_error``.
        return {'forward' if name == 'weiter' else names.get(name) or phrases.get(name, name):
                convert(item, table, name, action) for name, item in value.items()}
    if isinstance(value, list):
        return [convert(item, table, key, action) for item in value]
    if not isinstance(value, str) or key in DATA or (key == 'wert' and action in SEARCH_STEPS):
        return value
    return names.get(value, value) if IDENTIFIER.fullmatch(value) else phrases.get(value, value)


def load_names():
    """Table with ``names`` (lines "old new") and ``phrases``."""
    table = json.loads(NAMES.read_text(encoding='utf-8'))
    return dict(table, names=dict(line.split() for line in table['names']))


def is_old(plan):
    steps = plan.get('schritte') if isinstance(plan, dict) else plan
    return isinstance(steps, list) and any(isinstance(step, dict) and 'aktion' in step for step in steps)


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('source', type=Path, help='old plan or folder with old plans')
    parser.add_argument('target', type=Path, help='new plan or new folder')
    options = parser.parse_args(arguments)
    table = load_names()
    folder = options.source.is_dir()
    sources = sorted(options.source.glob('*.json')) if folder else [options.source]
    problems = converted = 0
    for source in sources:
        target = options.target / source.name if folder else options.target
        try:
            plan = json.loads(source.read_text(encoding='utf-8-sig'))
        except ValueError:
            print(f'{source.name}: no valid JSON')
            problems += 1
            continue
        if not is_old(plan):
            print(f'{source.name}: no plan with the old names, skipped')
            continue
        if target.exists():
            print(f'{target.name}: exists already, not overwritten')
            problems += 1
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(convert(plan, table), ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        converted += 1
        print(f'{source.name}: converted')
    print(f'Converted: {converted}; problems: {problems}')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
